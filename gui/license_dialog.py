from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QVBoxLayout,
)

from adb.license_manager import (
    format_key, hapus_license_lokal, muat_license_tersimpan,
    normalize_key, simpan_license_lokal,
)
from adb.thread_manager import LicenseCheckThread


class LicenseDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Verifikasi Lisensi - OPF")
        self.setMinimumWidth(420)
        self.setModal(True)

        self._check_thread: LicenseCheckThread | None = None
        self.license_valid = False
        self.hasil_terakhir: dict = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        judul = QLabel("Masukkan License Key")
        judul.setStyleSheet("font-size: 12pt; font-weight: 700;")
        layout.addWidget(judul)

        self.input_key = QLineEdit()
        self.input_key.setPlaceholderText("XXXXX-XXXXX-XXXXX-XXXXX")
        self.input_key.setMaxLength(30)  # toleransi kalau user ketik pakai tanda hubung
        layout.addWidget(self.input_key)

        self.label_status = QLabel("")
        self.label_status.setWordWrap(True)
        self.label_status.setStyleSheet("color: #F44336;")
        layout.addWidget(self.label_status)
        
        # TAMBAHAN INFORMASI HARGA LISENSI
        info_harga = QLabel(
            "Harga Lisensi Key OPF:\n"
            "• 1 Minggu : Rp50.000\n"
            "• 1 Bulan  : Rp150.000"
        )
        info_harga.setWordWrap(True)
        info_harga.setStyleSheet(
            "font-size: 9.75pt;"
        )
        layout.addWidget(info_harga)


        # TAMBAHAN TOMBOL PEMBELIAN LISENSI
        self.btn_beli = QPushButton("💬 Belum punya lisensi? Hubungi WhatsApp Pembuat")
        self.btn_beli.clicked.connect(self.buka_whatsapp)
        self.btn_beli.setStyleSheet(
            """
            QPushButton {
                background-color: #25D366;
                color: white;
                padding: 8px;
                border-radius: 6px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1ebe5d;
            }
            """
        )
        layout.addWidget(self.btn_beli)

        tombol_row = QHBoxLayout()
        self.btn_keluar = QPushButton("Keluar")
        self.btn_keluar.clicked.connect(self.reject)
        tombol_row.addWidget(self.btn_keluar)

        tombol_row.addStretch()

        self.btn_verifikasi = QPushButton("🔑  Verifikasi")
        self.btn_verifikasi.setObjectName("btnPrimary")
        self.btn_verifikasi.clicked.connect(self.verifikasi)
        tombol_row.addWidget(self.btn_verifikasi)

        layout.addLayout(tombol_row)

        # Kalau ada key tersimpan, otomatis coba verifikasi ulang saat dialog dibuka
        tersimpan = muat_license_tersimpan()
        if tersimpan and tersimpan.get("license_key"):
            self.input_key.setText(format_key(tersimpan["license_key"]))
            self._mulai_cek(tersimpan["license_key"], otomatis=True)

    # TAMBAHAN FUNGSI WHATSAPP
    def buka_whatsapp(self) -> None:
        pesan = (
            "Assalamualaikum, kak saya mau membeli lisensi "
            "untuk aplikasi OPF (Otomasi Perangkat ADB)"
        )

        nomor = "6282319192604"

        url = (
            f"https://wa.me/{nomor}"
            f"?text={pesan.replace(' ', '%20')}"
        )

        QDesktopServices.openUrl(QUrl(url))

    def verifikasi(self) -> None:
        key = normalize_key(self.input_key.text())
        if len(key) != 20:
            self.label_status.setStyleSheet("color: #F44336;")
            self.label_status.setText("License key harus 20 karakter huruf/angka.")
            return
        self._mulai_cek(key, otomatis=False)

    def _mulai_cek(self, key: str, otomatis: bool) -> None:
        if self._check_thread and self._check_thread.isRunning():
            return

        self.btn_verifikasi.setEnabled(False)
        self.btn_verifikasi.setText("⏳  Memverifikasi...")
        self.label_status.setStyleSheet("color: #9A9A9A;")
        self.label_status.setText(
            "Memeriksa license key tersimpan..." if otomatis else "Memverifikasi ke server..."
        )

        self._check_thread = LicenseCheckThread(key)
        self._check_thread.selesai.connect(lambda hasil: self._on_hasil(key, hasil))
        self._check_thread.start()

    def _on_hasil(self, key: str, hasil: dict) -> None:
        self.btn_verifikasi.setEnabled(True)
        self.btn_verifikasi.setText("🔑  Verifikasi")
        self.hasil_terakhir = hasil

        if hasil.get("valid"):
            simpan_license_lokal(key, hasil)
            self.license_valid = True
            sisa = hasil.get("sisa_hari")
            self.label_status.setStyleSheet("color: #4CAF50;")
            self.label_status.setText(
                f"License valid. Sisa {sisa} hari (expired {hasil.get('expired')})."
            )
            self.accept()
            return

        # Invalid: kalau sebelumnya ada key tersimpan yang ternyata invalid, hapus
        # supaya tidak terus-menerus auto-check key yang sudah tidak berlaku.
        if not hasil.get("error_koneksi"):
            hapus_license_lokal()

        self.label_status.setStyleSheet("color: #F44336;")
        self.label_status.setText(hasil.get("pesan", "License tidak valid."))

    def reject(self) -> None:
        konfirmasi = QMessageBox.question(
            self, "Keluar", "Tanpa license valid, aplikasi tidak bisa dibuka. Keluar sekarang?"
        )
        if konfirmasi == QMessageBox.Yes:
            if self._check_thread and self._check_thread.isRunning():
                self._check_thread.terminate()
                self._check_thread.wait(2000)
            super().reject()