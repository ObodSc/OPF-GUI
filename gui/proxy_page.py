"""
Halaman Proxy
================
Mengelola daftar proxy: load dari data/proxy.txt, cek status (paralel),
auto-assign round-robin ke device, terapkan ke device via ADB, dan reset.
Mengikuti pola halaman lain (DevicePage/AutomationPage): tampilan tabel +
tombol aksi, kerja berat dijalankan lewat QThread agar GUI tidak freeze.
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from adb.device_manager import DeviceManager
from adb.logger import logger
from adb.proxy_manager import (
    PROXY_FILE_DEFAULT, ProxyInfo, assign_proxies_round_robin,
    hitung_ringkasan_sharing, parse_proxy_file,
)
from adb.thread_manager import ProxyApplyThread, ProxyCheckThread
from gui.widgets import (
    JudulHalaman, TabelWrap, baris_tombol, bungkus_tengah, edit_file_teks, item_wrap,
)

KOLOM_PROXY = ["No", "Host", "Port", "Status", "Negara", "IP Terdeteksi"]
KOLOM_ASSIGN = ["Device", "Proxy Ditugaskan", "Status Proxy"]

WARNA_PROXY_STATUS = {
    "OK": "#4CAF50",
    "GAGAL": "#F44336",
    "unchecked": "#9A9A9A",
}

# Teks yang mudah dibaca untuk status proxy pada pilihan dropdown
TEKS_PROXY_DROPDOWN = {"OK": "🟢 Aktif", "GAGAL": "🔴 Mati", "unchecked": "⚪ Belum dicek"}

# Teks yang mudah dibaca untuk kolom "Status Proxy" pada tabel assignment
TEKS_STATUS_ASSIGN = {
    "belum di-assign": "Belum ada proxy",
    "assigned": "Belum diterapkan ke HP",
    "diubah": "Diganti — belum diterapkan ke HP",
    "diterapkan": "✔ Sudah diterapkan",
    "gagal": "✖ Gagal diterapkan",
}


def label_proxy_dropdown(p: ProxyInfo) -> str:
    """Contoh: '103.10.20.30:8080   ·   🟢 Aktif · ID'"""
    teks = f"{p.alamat}   ·   {TEKS_PROXY_DROPDOWN.get(p.status, p.status)}"
    if p.country:
        teks += f" · {p.country}"
    return teks


class ComboProxy(QComboBox):
    """Dropdown pilihan proxy per device. Roda mouse hanya mengubah pilihan
    saat dropdown sedang difokus, supaya scroll tabel tidak mengganti proxy
    tanpa sengaja."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(30)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class ProxyPage(QWidget):
    def __init__(self, device_manager: DeviceManager, parent=None):
        super().__init__(parent)
        self.device_manager = device_manager
        self.proxies: list[ProxyInfo] = []
        self._baris_assign: dict[str, int] = {}  # serial device -> nomor baris tabel assignment
        self._path_proxy_aktif = PROXY_FILE_DEFAULT  # file yang sedang dimuat

        self._check_thread: ProxyCheckThread | None = None
        self._apply_thread: ProxyApplyThread | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.addWidget(
            JudulHalaman("Proxy")
        )
        header_row.addStretch()
        layout.addLayout(header_row)

        # ── Baris tombol aksi (FlowLayout: turun ke baris baru bila sempit,
        #    sehingga tulisan tombol tidak pernah terpotong) ──
        self.btn_load = QPushButton("📂  Muat proxy.txt")
        self.btn_load.clicked.connect(self.muat_proxy_file)

        self.btn_cek = QPushButton("🔎  Cek Semua Proxy")
        self.btn_cek.setObjectName("btnPrimary")
        self.btn_cek.clicked.connect(self.cek_semua_proxy)

        self.btn_assign = QPushButton("🔀  Auto-Assign ke Device")
        self.btn_assign.clicked.connect(self.assign_ke_device)

        self.btn_terapkan = QPushButton("📲  Terapkan ke Device")
        self.btn_terapkan.setObjectName("btnPrimary")
        self.btn_terapkan.clicked.connect(self.terapkan_ke_device)

        self.btn_reset = QPushButton("♻  Reset Proxy Device")
        self.btn_reset.clicked.connect(self.reset_proxy_device)

        self.btn_editor = QPushButton("📝  Edit Daftar Proxy")
        self.btn_editor.clicked.connect(self.buka_editor_proxy)

        layout.addWidget(baris_tombol(
            self.btn_load, self.btn_cek, self.btn_assign,
            self.btn_terapkan, self.btn_reset, self.btn_editor,
        ))

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        # ── Tabel proxy ──
        self.label_daftar_proxy = QLabel("Daftar Proxy")
        layout.addWidget(self.label_daftar_proxy)
        self.tabel_proxy = TabelWrap(0, len(KOLOM_PROXY))
        self.tabel_proxy.setHorizontalHeaderLabels(KOLOM_PROXY)
        hp = self.tabel_proxy.horizontalHeader()
        hp.setSectionResizeMode(0, QHeaderView.ResizeToContents)   # No
        hp.setSectionResizeMode(1, QHeaderView.Stretch)            # Host
        hp.setSectionResizeMode(2, QHeaderView.ResizeToContents)   # Port
        hp.setSectionResizeMode(3, QHeaderView.Fixed)              # Status (badge)
        hp.setSectionResizeMode(4, QHeaderView.ResizeToContents)   # Negara
        hp.setSectionResizeMode(5, QHeaderView.Stretch)            # IP Terdeteksi
        self.tabel_proxy.setColumnWidth(3, 120)
        self.tabel_proxy.verticalHeader().setVisible(False)
        self.tabel_proxy.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel_proxy.setAlternatingRowColors(True)
        layout.addWidget(self.tabel_proxy, stretch=1)

        self.label_ringkasan_proxy = QLabel("Belum ada proxy dimuat. Klik 'Muat proxy.txt'.")
        self.label_ringkasan_proxy.setObjectName("subtitle")
        layout.addWidget(self.label_ringkasan_proxy)

        # ── Tabel assignment device <-> proxy (dropdown) ──
        # Klik untuk membuka: Assignment mengambil tempat Daftar Proxy (Daftar Proxy
        # disembunyikan sementara). Klik lagi untuk menutup: Daftar Proxy kembali tampil.
        self.btn_assign_dropdown = QPushButton("▶  Assignment Device ↔ Proxy")
        self.btn_assign_dropdown.setCheckable(True)
        self.btn_assign_dropdown.setStyleSheet("text-align: left; padding: 8px 12px;")
        self.btn_assign_dropdown.toggled.connect(self._toggle_assignment)
        layout.addWidget(self.btn_assign_dropdown)
        self.tabel_assign = TabelWrap(0, len(KOLOM_ASSIGN))
        self.tabel_assign.setHorizontalHeaderLabels(KOLOM_ASSIGN)
        ha = self.tabel_assign.horizontalHeader()
        ha.setSectionResizeMode(0, QHeaderView.Stretch)            # Device
        ha.setSectionResizeMode(1, QHeaderView.Stretch)            # Proxy Ditugaskan
        ha.setSectionResizeMode(2, QHeaderView.ResizeToContents)   # Status Proxy
        self.tabel_assign.verticalHeader().setVisible(False)
        self.tabel_assign.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel_assign.setAlternatingRowColors(True)
        self.tabel_assign.setVisible(False)
        layout.addWidget(self.tabel_assign, stretch=1)

        # Coba muat proxy.txt default saat halaman dibuat (kalau ada)
        if os.path.exists(PROXY_FILE_DEFAULT):
            self._muat_dari_path(PROXY_FILE_DEFAULT)

    # ── 1. Muat file proxy.txt ──
    def muat_proxy_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Pilih file proxy.txt", os.path.dirname(PROXY_FILE_DEFAULT),
            "Text Files (*.txt);;Semua File (*)"
        )
        if not path:
            # Kalau dibatalkan, coba tetap pakai lokasi default
            path = PROXY_FILE_DEFAULT
        self._muat_dari_path(path)

    # ── Editor langsung daftar proxy ──
    def buka_editor_proxy(self) -> None:
        path = self._path_proxy_aktif
        if edit_file_teks(
            self, "Edit Daftar Proxy",
            "Format tiap baris: host:port. Baris kosong atau diawali '#' diabaikan. "
            f"File: {path}",
            path,
        ):
            self._muat_dari_path(path)
            if self.proxies:
                QMessageBox.information(
                    self, "Tersimpan",
                    f"Daftar proxy disimpan. {len(self.proxies)} proxy valid dimuat ulang.\n"
                    "Status cek proxy direset; jalankan 'Cek Semua Proxy' bila perlu."
                )

    def _muat_dari_path(self, path: str) -> None:
        self._path_proxy_aktif = path
        self.proxies = parse_proxy_file(path)
        self._isi_tabel_proxy()
        self._segarkan_pilihan_assign()
        if not self.proxies:
            QMessageBox.warning(
                self, "Tidak Ada Proxy",
                f"Tidak ada proxy valid ditemukan di:\n{path}\n\n"
                "Format tiap baris: host:port"
            )

    # ── 2. Cek semua proxy (paralel, background thread) ──
    def cek_semua_proxy(self) -> None:
        if not self.proxies:
            QMessageBox.warning(self, "Belum Ada Proxy", "Muat proxy.txt terlebih dahulu.")
            return
        if self._check_thread and self._check_thread.isRunning():
            return

        self._set_tombol_enabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, len(self.proxies))
        self.progress_bar.setValue(0)
        self.label_ringkasan_proxy.setText("Mengecek proxy...")

        self._check_thread = ProxyCheckThread(self.proxies)
        self._check_thread.progress.connect(self._on_progress_cek)
        self._check_thread.selesai.connect(self._on_cek_selesai)
        self._check_thread.error.connect(self._on_cek_error)
        self._check_thread.start()

    def _on_progress_cek(self, done: int, total: int, proxy: ProxyInfo) -> None:
        self.progress_bar.setValue(done)
        self._isi_tabel_proxy()

    def _on_cek_selesai(self, proxies: list) -> None:
        self.proxies = proxies
        self._set_tombol_enabled(True)
        self.progress_bar.setVisible(False)
        self._isi_tabel_proxy()
        self._segarkan_pilihan_assign()

    def _on_cek_error(self, pesan: str) -> None:
        self._set_tombol_enabled(True)
        self.progress_bar.setVisible(False)
        QMessageBox.critical(self, "Gagal Cek Proxy", pesan)

    # ── 3. Auto-assign round-robin ke device ──
    def assign_ke_device(self) -> None:
        if not self.proxies:
            QMessageBox.warning(self, "Belum Ada Proxy", "Muat proxy.txt terlebih dahulu.")
            return

        if not any(p.status == "OK" for p in self.proxies):
            QMessageBox.warning(
                self, "Belum Ada Proxy Aktif",
                "Belum ada proxy yang dicek aktif. Klik 'Cek Semua Proxy' terlebih dahulu.\n"
                "Hanya proxy aktif yang bisa di-assign ke device."
            )
            return

        devices = self.device_manager.get_devices()
        if not devices:
            QMessageBox.warning(
                self, "Tidak Ada Device",
                "Belum ada device terdeteksi. Refresh device di halaman Perangkat dahulu."
            )
            return

        try:
            assign_proxies_round_robin(devices, self.proxies)
        except ValueError as e:
            QMessageBox.warning(self, "Gagal Assign", str(e))
            return

        self._isi_tabel_assign(devices)
        logger.log(f"Proxy di-assign round-robin ke {len(devices)} device.", "sukses")

    # ── 4. Terapkan proxy ke device via ADB (paralel, background thread) ──
    def terapkan_ke_device(self) -> None:
        devices = [
            d for d in self.device_manager.get_devices()
            if getattr(d, "assigned_proxy", None) and d.status_adb == "device"
        ]
        if not devices:
            QMessageBox.warning(
                self, "Belum Ada Assignment",
                "Belum ada device dengan proxy ter-assign. Klik 'Auto-Assign ke Device' dahulu."
            )
            return

        konfirmasi = QMessageBox.question(
            self, "Terapkan Proxy",
            f"Terapkan proxy ke {len(devices)} device via ADB sekarang?"
        )
        if konfirmasi != QMessageBox.Yes:
            return

        self._jalankan_apply_thread(devices, mode="apply")

    def reset_proxy_device(self) -> None:
        devices = [d for d in self.device_manager.get_devices() if d.status_adb == "device"]
        if not devices:
            QMessageBox.warning(self, "Tidak Ada Device", "Tidak ada device online untuk direset.")
            return

        konfirmasi = QMessageBox.question(
            self, "Reset Proxy",
            f"Hapus setting proxy pada {len(devices)} device (kembali ke koneksi langsung)?"
        )
        if konfirmasi != QMessageBox.Yes:
            return

        self._jalankan_apply_thread(devices, mode="clear")

    def _jalankan_apply_thread(self, devices: list, mode: str) -> None:
        if self._apply_thread and self._apply_thread.isRunning():
            return

        self._set_tombol_enabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, len(devices))
        self.progress_bar.setValue(0)

        self._apply_thread = ProxyApplyThread(devices, mode=mode)
        self._apply_thread.progress.connect(self._on_progress_apply)
        self._apply_thread.selesai.connect(lambda hasil: self._on_apply_selesai(hasil, mode))
        self._apply_thread.error.connect(self._on_apply_error)
        self._apply_thread.start()

    def _on_progress_apply(self, done: int, total: int, hasil: dict) -> None:
        self.progress_bar.setValue(done)
        self._isi_tabel_assign(self.device_manager.get_devices())

    def _on_apply_selesai(self, hasil: list, mode: str) -> None:
        self._set_tombol_enabled(True)
        self.progress_bar.setVisible(False)
        self._isi_tabel_assign(self.device_manager.get_devices())

        sukses = sum(1 for h in hasil if h["status"] == "OK")
        gagal = len(hasil) - sukses
        aksi = "diterapkan" if mode == "apply" else "direset"
        QMessageBox.information(
            self, "Selesai",
            f"Proxy {aksi} ke {sukses} device, gagal {gagal} device.\n"
            f"Lihat halaman Log Aktivitas untuk detail."
        )

    def _on_apply_error(self, pesan: str) -> None:
        self._set_tombol_enabled(True)
        self.progress_bar.setVisible(False)
        QMessageBox.critical(self, "Gagal", pesan)

    # ── Dropdown Assignment ──
    def _toggle_assignment(self, terbuka: bool) -> None:
        self.tabel_assign.setVisible(terbuka)
        # Daftar Proxy (judul, tabel, ringkasan) memberi tempat saat Assignment terbuka.
        self.label_daftar_proxy.setVisible(not terbuka)
        self.tabel_proxy.setVisible(not terbuka)
        self.label_ringkasan_proxy.setVisible(not terbuka)
        self.btn_assign_dropdown.setText(f"{'▼' if terbuka else '▶'}  Assignment Device ↔ Proxy")

    # ── Helper tampilan ──
    def _set_tombol_enabled(self, enabled: bool) -> None:
        for btn in (self.btn_load, self.btn_cek, self.btn_assign,
                    self.btn_terapkan, self.btn_reset, self.btn_editor):
            btn.setEnabled(enabled)
        self.tabel_assign.setEnabled(enabled)  # dropdown proxy dikunci saat proses berjalan

    def _isi_tabel_proxy(self) -> None:
        self.tabel_proxy.setRowCount(0)
        for i, p in enumerate(self.proxies):
            self.tabel_proxy.insertRow(i)
            self.tabel_proxy.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.tabel_proxy.setItem(i, 1, item_wrap(p.host))
            self.tabel_proxy.setItem(i, 2, QTableWidgetItem(str(p.port)))

            # StatusBadge memakai palet warna khusus status device, jadi untuk
            # status proxy (OK/GAGAL/unchecked) kita bikin badge label manual.
            badge = QLabel()
            warna = WARNA_PROXY_STATUS.get(p.status, "#9A9A9A")
            badge.setText(f"  {p.status}  ")
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(
                f"background-color: {warna}22; color: {warna}; "
                f"border: 1px solid {warna}; border-radius: 8px; "
                f"padding: 2px 8px; font-weight: 600;"
            )
            self.tabel_proxy.setCellWidget(i, 3, bungkus_tengah(badge))

            self.tabel_proxy.setItem(i, 4, item_wrap(p.country or "-"))
            self.tabel_proxy.setItem(i, 5, item_wrap(p.ip or "-"))

        self.tabel_proxy.resizeRowsToContents()

        ok = sum(1 for p in self.proxies if p.status == "OK")
        gagal = sum(1 for p in self.proxies if p.status == "GAGAL")
        belum = len(self.proxies) - ok - gagal
        self.label_ringkasan_proxy.setText(
            f"Total: {len(self.proxies)} proxy  |  OK: {ok}  |  Gagal: {gagal}  |  Belum dicek: {belum}"
        )

    def _segarkan_pilihan_assign(self) -> None:
        """Daftar proxy berubah (dimuat ulang / selesai dicek) -> isi ulang
        dropdown di tabel assignment kalau tabel itu sudah terisi."""
        if self.tabel_assign.rowCount() > 0:
            self._isi_tabel_assign(self.device_manager.get_devices())

    def _isi_tabel_assign(self, devices: list) -> None:
        self.tabel_assign.setRowCount(0)
        self._baris_assign.clear()
        for i, d in enumerate(devices):
            self.tabel_assign.insertRow(i)
            self._baris_assign[d.serial] = i
            self.tabel_assign.setItem(i, 0, item_wrap(d.serial))

            # Dropdown proxy: user bisa mengganti proxy device setelah di-assign.
            combo = ComboProxy()
            combo.addItem("— Tanpa proxy —", None)
            # Pilihan HANYA proxy yang sudah dicek dan aktif. Proxy mati / belum
            # dicek tidak ditawarkan.
            for p in self.proxies:
                if p.status == "OK":
                    combo.addItem(label_proxy_dropdown(p), p.alamat)
            proxy = getattr(d, "assigned_proxy", None)
            if proxy:
                idx = combo.findData(proxy.alamat)
                if idx < 0:
                    # Proxy yang sedang dipakai HP ini sudah tidak aktif / tidak ada
                    # di daftar: hanya ditampilkan sebagai penanda (tidak bisa dipilih
                    # lagi) supaya pengguna tahu perlu menggantinya.
                    combo.addItem(f"⚠ {proxy.alamat}   ·   tidak aktif — silakan ganti", proxy.alamat)
                    idx = combo.count() - 1
                    combo.model().item(idx).setEnabled(False)
                combo.setCurrentIndex(idx)
            # `activated` hanya terpancar karena pilihan USER (bukan saat tabel diisi)
            combo.activated.connect(
                lambda _i, serial=d.serial, c=combo: self._on_proxy_diganti(serial, c)
            )
            self.tabel_assign.setCellWidget(i, 1, combo)

            status = getattr(d, "proxy_status", "belum di-assign")
            self.tabel_assign.setItem(i, 2, QTableWidgetItem(TEKS_STATUS_ASSIGN.get(status, status)))
        self.tabel_assign.resizeRowsToContents()

    def _on_proxy_diganti(self, serial: str, combo: QComboBox) -> None:
        """User memilih proxy lain untuk satu device lewat dropdown."""
        device = next((d for d in self.device_manager.get_devices() if d.serial == serial), None)
        if device is None:
            return
        alamat = combo.currentData()
        lama = getattr(device, "assigned_proxy", None)
        if (lama.alamat if lama else None) == alamat:
            return  # tidak ada perubahan

        if alamat is None:
            device.assigned_proxy = None
            device.proxy_status = "belum di-assign"
            logger.log(f"Proxy {serial} dilepas dari daftar assignment.", "info")
        else:
            proxy = next((p for p in self.proxies if p.alamat == alamat), None)
            if proxy is None:
                return
            device.assigned_proxy = proxy
            # Kalau sebelumnya sudah diterapkan ke HP, tandai perlu diterapkan ulang.
            sebelumnya = getattr(device, "proxy_status", "")
            device.proxy_status = "diubah" if sebelumnya in ("diterapkan", "diubah") else "assigned"
            logger.log(f"Proxy {serial} diganti ke {alamat}. Klik 'Terapkan ke Device' agar berlaku.", "info")

        baris = self._baris_assign.get(serial)
        item = self.tabel_assign.item(baris, 2) if baris is not None else None
        if item is not None:
            item.setText(TEKS_STATUS_ASSIGN.get(device.proxy_status, device.proxy_status))
