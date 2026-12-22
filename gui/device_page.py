"""
Halaman Perangkat
====================
Menampilkan tabel seluruh device ADB yang terhubung (Serial, Model, Android,
Baterai, Status berwarna) beserta checkbox "Dikecualikan" per baris, sehingga
pengguna cukup mencentang tanpa membuka menu terpisah (menggantikan Menu 5
"Pengecualian Device" pada versi CLI, tapi logikanya - DeviceManager - sama).
"""

from __future__ import annotations

import re
import uuid

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from adb.adb_manager import METODE_PEMBUKAAN_VALID
from adb.automation import (
    CARA_KOORDINAT, NAMA_CARA_KOORDINAT, NAMA_METODE, metode_device,
    normalisasi_metode_pembukaan, opsi_koordinat_semua, rencana_pencarian_semua,
    siapkan_pengaturan_keyword,
)
from adb.device_manager import DeviceInfo, DeviceManager
from adb.logger import logger
from adb.thread_manager import DeviceRefreshThread
from gui.settings_page import muat_config, simpan_config
from gui.widgets import JudulHalaman, StatusBadge

KOLOM = ["No", "Serial", "Model", "Android", "Baterai", "Status",
         "Metode Pembukaan", "Koordinat Kolom Pencarian", "Pemilihan Video", "Dikecualikan"]
(K_NO, K_SERIAL, K_MODEL, K_ANDROID, K_BATERAI, K_STATUS,
 K_METODE, K_KOORDINAT, K_VIDEO, K_KECUALI) = range(len(KOLOM))

# Kolom pendek dibuat ramping (lebar tetap) supaya kolom lain mendapat ruang lebih.
LEBAR_KOLOM_RAMPING = {K_NO: 42, K_ANDROID: 72, K_BATERAI: 72, K_STATUS: 84,
                       K_METODE: 170, K_VIDEO: 290, K_KECUALI: 96}


POLA_XY = re.compile(r"^\s*(\d{1,4})\s*[,;xX ]\s*(\d{1,4})\s*$")


class ComboKoordinat(QComboBox):
    """Dropdown profil koordinat. Roda mouse hanya bekerja saat difokus, supaya
    scroll tabel tidak mengganti pilihan tanpa sengaja."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(28)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def ringkas_rencana_cari(r: dict) -> str:
    """Ringkasan singkat sebuah rencana ketuk kolom pencarian, untuk label dropdown."""
    return "Otomatis" if r["cara"] == "otomatis" else f"x {r['x']}, y {r['y']}"


def ringkas_video(kw: dict) -> str:
    """Ringkasan cara memilih video menurut Pengaturan (untuk label 'Ikuti Pengaturan')."""
    if kw["cara_pilih_hasil"] == "otomatis":
        return "Otomatis"
    if kw["ketuk_koordinat_kedua"]:
        return f"koordinat x {kw['koordinat_kedua_x']}, y {kw['koordinat_kedua_y']}"
    return "tanpa ketuk"


class DialogEditOpsi(QDialog):
    """Tambah / ubah satu opsi koordinat pencarian (nama + cara Otomatis atau Manual)."""

    def __init__(self, nama_dipakai: set, opsi: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ubah Opsi Koordinat" if opsi else "Tambah Opsi Koordinat")
        self.setMinimumWidth(460)
        self._nama_dipakai = nama_dipakai
        form = QFormLayout()
        form.setSpacing(10)

        self.edit_nama = QLineEdit(opsi["nama"] if opsi else "")
        self.edit_nama.setPlaceholderText("mis. HP layar kecil, Samsung A12, Beranda...")
        form.addRow("Nama opsi:", self.edit_nama)

        self.combo_cara = QComboBox()
        for kode in CARA_KOORDINAT:
            self.combo_cara.addItem(NAMA_CARA_KOORDINAT[kode], kode)
        form.addRow("Cara:", self.combo_cara)

        self.spin_x, self.spin_y = QSpinBox(), QSpinBox()
        for spin in (self.spin_x, self.spin_y):
            spin.setRange(0, 9999)
        baris_xy = QWidget()
        lay_xy = QHBoxLayout(baris_xy)
        lay_xy.setContentsMargins(0, 0, 0, 0)
        lay_xy.addWidget(QLabel("x"))
        lay_xy.addWidget(self.spin_x)
        lay_xy.addWidget(QLabel("y"))
        lay_xy.addWidget(self.spin_y)
        lay_xy.addStretch()
        form.addRow("Koordinat:", baris_xy)

        if opsi:
            self.combo_cara.setCurrentIndex(self.combo_cara.findData(opsi["cara"]))
            self.spin_x.setValue(int(opsi.get("x", 0)))
            self.spin_y.setValue(int(opsi.get("y", 0)))
        else:
            self.spin_x.setValue(690)
            self.spin_y.setValue(40)
        self.combo_cara.currentIndexChanged.connect(self._cara_berubah)
        self._cara_berubah()

        tombol = QHBoxLayout()
        tombol.addStretch()
        btn_batal = QPushButton("Batal")
        btn_batal.clicked.connect(self.reject)
        btn_simpan = QPushButton("Simpan")
        btn_simpan.setObjectName("btnPrimary")
        btn_simpan.clicked.connect(self._simpan)
        tombol.addWidget(btn_batal)
        tombol.addWidget(btn_simpan)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(tombol)

    def _cara_berubah(self) -> None:
        manual = self.combo_cara.currentData() == "manual"
        self.spin_x.setEnabled(manual)
        self.spin_y.setEnabled(manual)

    def _simpan(self) -> None:
        nama = self.edit_nama.text().strip()
        if not nama:
            QMessageBox.warning(self, "Nama kosong", "Isi nama opsi terlebih dahulu.")
            return
        if nama.lower() in self._nama_dipakai:
            QMessageBox.warning(self, "Nama sudah ada", f"Sudah ada opsi bernama '{nama}'.")
            return
        self.accept()

    def hasil(self) -> dict:
        manual = self.combo_cara.currentData() == "manual"
        return {"nama": self.edit_nama.text().strip(), "cara": self.combo_cara.currentData(),
                "x": self.spin_x.value() if manual else 0,
                "y": self.spin_y.value() if manual else 0}


class DialogOpsiKoordinat(QDialog):
    """Kelola daftar opsi koordinat pencarian (seperti preset). Tiap perubahan langsung
    disimpan ke config; opsi dipilih per HP di kolom 'Koordinat Kolom Pencarian'."""

    berubah = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Opsi Koordinat Pencarian")
        self.setMinimumSize(640, 420)

        self.tabel = QTableWidget(0, 3)
        self.tabel.setHorizontalHeaderLabels(["Nama", "Cara", "Koordinat"])
        cab = self.tabel.horizontalHeader()
        cab.setSectionResizeMode(0, QHeaderView.Stretch)
        cab.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        cab.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tabel.verticalHeader().setVisible(False)
        self.tabel.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel.setSelectionBehavior(QTableWidget.SelectRows)
        self.tabel.setSelectionMode(QTableWidget.SingleSelection)
        self.tabel.verticalHeader().setDefaultSectionSize(36)
        self.tabel.itemSelectionChanged.connect(self._perbarui_tombol)
        self.tabel.doubleClicked.connect(lambda _i: self._ubah())

        self.btn_tambah = QPushButton("＋  Tambah")
        self.btn_tambah.setObjectName("btnPrimary")
        self.btn_tambah.clicked.connect(self._tambah)
        self.btn_ubah = QPushButton("Ubah")
        self.btn_ubah.clicked.connect(self._ubah)
        self.btn_hapus = QPushButton("Hapus")
        self.btn_hapus.clicked.connect(self._hapus)
        btn_tutup = QPushButton("Tutup")
        btn_tutup.clicked.connect(self.accept)

        baris = QHBoxLayout()
        baris.addWidget(self.btn_tambah)
        baris.addWidget(self.btn_ubah)
        baris.addWidget(self.btn_hapus)
        baris.addStretch()
        baris.addWidget(btn_tutup)

        lay = QVBoxLayout(self)
        lay.addWidget(self.tabel, stretch=1)
        lay.addLayout(baris)
        self._isi()

    def _isi(self) -> None:
        self._opsi = opsi_koordinat_semua(muat_config())
        self.tabel.setRowCount(len(self._opsi))
        for i, o in enumerate(self._opsi):
            koordinat = f"x {o['x']}, y {o['y']}" if o["cara"] == "manual" else "dicari otomatis"
            for kolom, teks in enumerate((o["nama"], "Otomatis" if o["cara"] == "otomatis" else "Manual",
                                          koordinat)):
                self.tabel.setItem(i, kolom, QTableWidgetItem(teks))
        self._perbarui_tombol()

    def _terpilih(self) -> int:
        baris = self.tabel.currentRow()
        return baris if 0 <= baris < len(self._opsi) else -1

    def _perbarui_tombol(self) -> None:
        ada = self._terpilih() >= 0
        self.btn_ubah.setEnabled(ada)
        self.btn_hapus.setEnabled(ada)

    def _simpan(self, opsi: list, hapus_id: str | None = None) -> None:
        config = muat_config()
        config["opsi_koordinat"] = opsi
        if hapus_id is not None:   # HP yang memakai opsi ini kembali mengikuti Pengaturan
            semua = config.get("koordinat_semua")
            if isinstance(semua, dict) and semua.get("opsi") == hapus_id:
                config.pop("koordinat_semua", None)
            per = config.get("koordinat_per_device")
            if isinstance(per, dict):
                config["koordinat_per_device"] = {
                    k: v for k, v in per.items()
                    if not (isinstance(v, dict) and v.get("opsi") == hapus_id)}
        simpan_config(config)
        self._isi()
        self.berubah.emit()

    def _nama_lain(self, kecuali_id: str | None = None) -> set:
        return {o["nama"].lower() for o in self._opsi if o["id"] != kecuali_id}

    def _tambah(self) -> None:
        dlg = DialogEditOpsi(self._nama_lain(), None, self)
        if dlg.exec() != QDialog.Accepted:
            return
        baru = dict(dlg.hasil(), id=uuid.uuid4().hex[:8])
        self._simpan(self._opsi + [baru])
        logger.log(f"Opsi koordinat pencarian '{baru['nama']}' ditambahkan.", "sukses")

    def _ubah(self) -> None:
        i = self._terpilih()
        if i < 0:
            return
        lama = self._opsi[i]
        dlg = DialogEditOpsi(self._nama_lain(lama["id"]), lama, self)
        if dlg.exec() != QDialog.Accepted:
            return
        daftar = list(self._opsi)
        daftar[i] = dict(dlg.hasil(), id=lama["id"])
        self._simpan(daftar)
        logger.log(f"Opsi koordinat pencarian '{daftar[i]['nama']}' diperbarui.", "info")

    def _hapus(self) -> None:
        i = self._terpilih()
        if i < 0:
            return
        o = self._opsi[i]
        per = muat_config().get("koordinat_per_device")
        dipakai = sum(1 for v in (per or {}).values() if isinstance(v, dict) and v.get("opsi") == o["id"])
        semua = muat_config().get("koordinat_semua")
        if isinstance(semua, dict) and semua.get("opsi") == o["id"]:
            dipakai += 1
        teks = f"Hapus opsi '{o['nama']}'?"
        if dipakai:
            teks += f"\n\n{dipakai} HP memakai opsi ini; HP tersebut akan kembali mengikuti koordinat umum di Pengaturan."
        if QMessageBox.question(self, "Hapus opsi", teks) != QMessageBox.Yes:
            return
        self._simpan([x for x in self._opsi if x["id"] != o["id"]], hapus_id=o["id"])
        logger.log(f"Opsi koordinat pencarian '{o['nama']}' dihapus.", "info")


class DevicePage(QWidget):
    metode_diubah = Signal()  # metode bawaan/per-HP berubah -> halaman Pengaturan menyesuaikan
    koordinat_semua_diubah = Signal()  # pilihan koordinat pencarian "semua perangkat" berubah

    def __init__(self, device_manager: DeviceManager, parent=None):
        super().__init__(parent)
        self.device_manager = device_manager
        self._refresh_thread: DeviceRefreshThread | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.addWidget(JudulHalaman("Perangkat"))
        header_row.addStretch()

        self.input_cari = QLineEdit()
        self.input_cari.setPlaceholderText("Cari serial atau model...")
        self.input_cari.setFixedWidth(240)
        self.input_cari.textChanged.connect(self._filter_tabel)
        header_row.addWidget(self.input_cari)

        self.btn_opsi_koordinat = QPushButton("⚙  Opsi Koordinat Pencarian")
        self.btn_opsi_koordinat.clicked.connect(self._buka_opsi_koordinat)
        header_row.addWidget(self.btn_opsi_koordinat)

        self.btn_refresh = QPushButton("⟳  Refresh Device")
        self.btn_refresh.setObjectName("btnPrimary")
        self.btn_refresh.clicked.connect(self.refresh_device)
        header_row.addWidget(self.btn_refresh)

        layout.addLayout(header_row)

        # ── Pengaturan untuk SEMUA device sekaligus: satu dropdown, tertutup secara bawaan ──
        self.btn_semua = QPushButton("▶  Pengaturan Semua Perangkat")
        self.btn_semua.setCheckable(True)
        self.btn_semua.setStyleSheet("text-align: left; padding: 8px 12px;")
        self.btn_semua.toggled.connect(self._toggle_semua)
        layout.addWidget(self.btn_semua)

        self.panel_semua = QFrame()
        self.panel_semua.setObjectName("card")
        grid = QGridLayout(self.panel_semua)
        grid.setContentsMargins(16, 10, 16, 10)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        grid.addWidget(QLabel("Metode pembukaan:"), 0, 0)
        self.combo_metode_semua = ComboKoordinat()
        for kode in METODE_PEMBUKAAN_VALID:
            self.combo_metode_semua.addItem(NAMA_METODE[kode], kode)
        grid.addWidget(self.combo_metode_semua, 0, 1)
        self.btn_terapkan_metode = QPushButton("Terapkan ke Semua")
        self.btn_terapkan_metode.clicked.connect(self.terapkan_metode_ke_semua)
        grid.addWidget(self.btn_terapkan_metode, 0, 3)

        grid.addWidget(QLabel("Koordinat pencarian:"), 1, 0)
        self.combo_cari_semua = ComboKoordinat()
        self.combo_cari_semua.setMinimumWidth(300)
        self.combo_cari_semua.activated.connect(lambda _i: self._pilihan_semua_berubah("cari"))
        grid.addWidget(self.combo_cari_semua, 1, 1)
        self.edit_cari_semua = QLineEdit()
        self.edit_cari_semua.setPlaceholderText("x, y")
        self.edit_cari_semua.setFixedWidth(110)
        self.edit_cari_semua.setMinimumHeight(28)
        grid.addWidget(self.edit_cari_semua, 1, 2)
        self.btn_terapkan_cari = QPushButton("Terapkan ke Semua")
        self.btn_terapkan_cari.clicked.connect(self.terapkan_cari_ke_semua)
        grid.addWidget(self.btn_terapkan_cari, 1, 3)

        grid.addWidget(QLabel("Pemilihan video:"), 2, 0)
        self.combo_video_semua = ComboKoordinat()
        self.combo_video_semua.setMinimumWidth(300)
        self.combo_video_semua.activated.connect(lambda _i: self._pilihan_semua_berubah("video"))
        grid.addWidget(self.combo_video_semua, 2, 1)
        self.edit_video_semua = QLineEdit()
        self.edit_video_semua.setPlaceholderText("x, y")
        self.edit_video_semua.setFixedWidth(110)
        self.edit_video_semua.setMinimumHeight(28)
        grid.addWidget(self.edit_video_semua, 2, 2)
        self.btn_terapkan_video = QPushButton("Terapkan ke Semua")
        self.btn_terapkan_video.clicked.connect(self.terapkan_video_ke_semua)
        grid.addWidget(self.btn_terapkan_video, 2, 3)
        grid.setColumnStretch(4, 1)
        self.panel_semua.setVisible(False)
        layout.addWidget(self.panel_semua)

        self.tabel = QTableWidget(0, len(KOLOM))
        self.tabel.setHorizontalHeaderLabels(KOLOM)
        header = self.tabel.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        for kolom, lebar in LEBAR_KOLOM_RAMPING.items():
            header.setSectionResizeMode(kolom, QHeaderView.Fixed)
            self.tabel.setColumnWidth(kolom, lebar)
        # Serial & Model secukupnya isi; seluruh sisa ruang untuk Koordinat Kolom Pencarian.
        header.setSectionResizeMode(K_SERIAL, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(K_MODEL, QHeaderView.ResizeToContents)
        # Koordinat: lebarnya dihitung dari teks terpanjang di dropdown (lihat
        # _sesuaikan_lebar_koordinat) supaya teks tidak terpotong; kolom lain boleh bergeser.
        header.setSectionResizeMode(K_KOORDINAT, QHeaderView.Fixed)
        header.setSectionResizeMode(K_VIDEO, QHeaderView.Fixed)
        header.setMinimumSectionSize(40)
        self.tabel.verticalHeader().setVisible(False)
        self.tabel.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tabel.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        self.tabel.viewport().installEventFilter(self)
        self.tabel.setAlternatingRowColors(True)
        self.tabel.setSelectionBehavior(QTableWidget.SelectRows)
        self.tabel.verticalHeader().setDefaultSectionSize(40)
        layout.addWidget(self.tabel)

        self.label_ringkasan = QLabel("Belum ada data device. Klik 'Refresh Device'.")
        self.label_ringkasan.setObjectName("subtitle")
        layout.addWidget(self.label_ringkasan)

        self._isi_combo_semua()
        self._sesuaikan_lebar_koordinat()

    def _toggle_semua(self, terbuka: bool) -> None:
        self.panel_semua.setVisible(terbuka)
        self.btn_semua.setText(f"{'▼' if terbuka else '▶'}  Pengaturan Semua Perangkat")

    def refresh_device(self) -> None:
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("⏳  Memindai...")
        self._refresh_thread = DeviceRefreshThread(self.device_manager)
        self._refresh_thread.selesai.connect(self._on_refresh_selesai)
        self._refresh_thread.error.connect(self._on_refresh_error)
        self._refresh_thread.start()

    def _on_refresh_selesai(self, devices: list[DeviceInfo]) -> None:
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("⟳  Refresh Device")
        self._isi_tabel(devices)

    def _on_refresh_error(self, pesan: str) -> None:
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("⟳  Refresh Device")
        self.label_ringkasan.setText(f"Gagal memindai device: {pesan}")

    def _isi_tabel(self, devices: list[DeviceInfo]) -> None:
        config = muat_config()
        self.tabel.setRowCount(0)
        for i, d in enumerate(devices):
            self.tabel.insertRow(i)
            self.tabel.setItem(i, K_NO, QTableWidgetItem(str(i + 1)))
            self.tabel.setItem(i, K_SERIAL, QTableWidgetItem(d.serial))
            self.tabel.setItem(i, K_MODEL, QTableWidgetItem(d.model))
            self.tabel.setItem(i, K_ANDROID, QTableWidgetItem(d.android))
            self.tabel.setItem(i, K_BATERAI, QTableWidgetItem(d.baterai))

            badge = StatusBadge(d.status_runtime)
            self.tabel.setCellWidget(i, K_STATUS, badge)

            # Pilihan metode pembukaan untuk HP ini
            combo_metode = ComboKoordinat()
            for kode in METODE_PEMBUKAAN_VALID:
                combo_metode.addItem(NAMA_METODE[kode], kode)
            combo_metode.setCurrentIndex(combo_metode.findData(metode_device(config, d.serial)))
            self.tabel.setCellWidget(i, K_METODE, combo_metode)

            # Cara mengetuk kolom pencarian untuk HP ini: ikut Pengaturan, salah satu opsi
            # (Otomatis / Manual, dikelola lewat tombol 'Opsi Koordinat Pencarian'), atau
            # koordinat sendiri (isi "x, y", mis. 690, 40).
            sel_koordinat = QWidget()
            lay_koordinat = QHBoxLayout(sel_koordinat)
            lay_koordinat.setContentsMargins(0, 0, 0, 0)
            lay_koordinat.setSpacing(6)
            combo_koordinat = ComboKoordinat()
            edit = QLineEdit()
            edit.setMinimumHeight(28)
            edit.setFixedWidth(96)
            edit.setPlaceholderText("x, y")
            edit.setToolTip("Isi koordinat x, y lalu tekan Enter untuk menyimpan. "
                            "Kosongkan untuk kembali mengikuti Pengaturan.")
            combo_koordinat.setMinimumWidth(230)
            lay_koordinat.addWidget(combo_koordinat, stretch=1)
            lay_koordinat.addWidget(edit)
            self._isi_combo_koordinat(combo_koordinat, edit, d.serial, config)
            combo_koordinat.setToolTip(combo_koordinat.currentText())
            combo_koordinat.currentIndexChanged.connect(
                lambda _i, c=combo_koordinat: c.setToolTip(c.currentText())
            )
            combo_koordinat.activated.connect(
                lambda _i, serial=d.serial, c=combo_koordinat, e=edit:
                    self._on_pilihan_koordinat(serial, c, e)
            )
            # editingFinished hanya karena USER selesai mengetik (bukan saat tabel diisi)
            edit.editingFinished.connect(
                lambda serial=d.serial, c=combo_koordinat, e=edit:
                    self._on_koordinat_diedit(serial, c, e)
            )
            self.tabel.setCellWidget(i, K_KOORDINAT, sel_koordinat)
            # Cara memilih video untuk HP ini: ikut Pengaturan / Otomatis / koordinat sendiri.
            sel_video = QWidget()
            lay_video = QHBoxLayout(sel_video)
            lay_video.setContentsMargins(0, 0, 0, 0)
            lay_video.setSpacing(6)
            combo_video = ComboKoordinat()
            edit_video = QLineEdit()
            edit_video.setMinimumHeight(28)
            edit_video.setFixedWidth(96)
            edit_video.setPlaceholderText("x, y")
            edit_video.setToolTip("Isi koordinat x, y video yang diketuk lalu tekan Enter. "
                                  "Kosongkan untuk kembali mengikuti Pengaturan.")
            lay_video.addWidget(combo_video, stretch=1)
            lay_video.addWidget(edit_video)
            self._isi_combo_video(combo_video, edit_video, d.serial, config)
            combo_video.activated.connect(
                lambda _i, serial=d.serial, c=combo_video, e=edit_video:
                    self._on_pilihan_video(serial, c, e)
            )
            edit_video.editingFinished.connect(
                lambda serial=d.serial, c=combo_video, e=edit_video:
                    self._on_video_diedit(serial, c, e)
            )
            self.tabel.setCellWidget(i, K_VIDEO, sel_video)
            # Koordinat pencarian & pemilihan video hanya relevan untuk metode Kata pencarian
            aktif_keyword = combo_metode.currentData() == "keyword"
            sel_koordinat.setEnabled(aktif_keyword)
            sel_video.setEnabled(aktif_keyword)
            combo_metode.activated.connect(
                lambda _i, serial=d.serial, cm=combo_metode, ck=[sel_koordinat, sel_video]:
                    self._on_metode_diganti(serial, cm, ck)
            )

            chk_widget = QWidget()
            chk_layout = QHBoxLayout(chk_widget)
            chk_layout.setContentsMargins(0, 0, 0, 0)
            chk_layout.setAlignment(Qt.AlignCenter)
            chk = QCheckBox()
            chk.setChecked(d.dikecualikan)
            chk.stateChanged.connect(
                lambda state, serial=d.serial: self.device_manager.set_pengecualian(
                    serial, state != 0
                )
            )
            chk_layout.addWidget(chk)
            self.tabel.setCellWidget(i, K_KECUALI, chk_widget)

        self._sesuaikan_lebar_koordinat()

        jumlah_dikecualikan = sum(1 for d in devices if d.dikecualikan)
        self.label_ringkasan.setText(
            f"Total: {len(devices)} device  |  Aktif: {len(devices) - jumlah_dikecualikan}  |  "
            f"Dikecualikan: {jumlah_dikecualikan}"
        )

    # ── Lebar kolom koordinat ──
    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.tabel.viewport() and event.type() == QEvent.Resize:
            self._sesuaikan_lebar_koordinat()
        return super().eventFilter(obj, event)

    def _sesuaikan_lebar_koordinat(self) -> None:
        """Lebarkan kolom 'Koordinat Kolom Pencarian' selebar teks terpanjang di
        dropdown-nya (ditambah kotak x, y), sehingga teks selalu terlihat penuh. Bila
        ruang tabel lebih luas, kolom mengisi sisanya; bila kurang, kolom lain bergeser
        keluar layar dan tabel bisa digeser (scroll) ke samping."""
        tabel = self.tabel
        butuh = 0
        for baris in range(tabel.rowCount()):
            sel = tabel.cellWidget(baris, K_KOORDINAT)
            combo = sel.findChild(QComboBox) if sel else None
            if combo is None:
                continue
            fm = combo.fontMetrics()
            teks_terpanjang = max(
                (fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())),
                default=0)
            lebar_combo = teks_terpanjang + 56   # padding + panah dropdown
            combo.setMinimumWidth(lebar_combo)
            butuh = max(butuh, lebar_combo + 6 + 96 + 12)  # + jarak, kotak x,y, margin sel
        # Selalu cukup lebar untuk judul kolomnya (juga saat belum ada device); kalau tidak,
        # judul terpotong dan hanya bagian tengahnya yang tampak ("...olo...").
        butuh = max(butuh, tabel.horizontalHeader().fontMetrics().horizontalAdvance(
            KOLOM[K_KOORDINAT]) + 48, 300)
        header = tabel.horizontalHeader()
        lain = sum(header.sectionSize(k) for k in range(header.count()) if k != K_KOORDINAT)
        sisa = tabel.viewport().width() - lain
        tabel.setColumnWidth(K_KOORDINAT, max(butuh, sisa))

    # ── Koordinat kolom pencarian ──
    def _isi_combo_semua(self) -> None:
        """Isi pilihan metode 'semua perangkat'; terpilih = metode bawaan tersimpan."""
        config = muat_config()
        self.combo_metode_semua.setCurrentIndex(
            self.combo_metode_semua.findData(normalisasi_metode_pembukaan(config.get("mode_pembukaan"))))
        self._isi_combo_cari_semua(config)
        self._isi_combo_video_semua(config)

    def _isi_combo_cari_semua(self, config: dict) -> None:
        """Pilihan koordinat pencarian 'semua perangkat'; terpilih = yang tersimpan terakhir
        (belum pernah diterapkan = Ikuti Pengaturan)."""
        umum = siapkan_pengaturan_keyword(config)
        combo = self.combo_cari_semua
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(f"Ikuti Pengaturan (x {umum['koordinat_pencarian_x']}, "
                      f"y {umum['koordinat_pencarian_y']})", "umum")
        for o in opsi_koordinat_semua(config):
            detail = "dicari otomatis" if o["cara"] == "otomatis" else f"x {o['x']}, y {o['y']}"
            combo.addItem(f"{o['nama']} — {detail}", f"opsi:{o['id']}")
        combo.addItem("Koordinat baru (x, y)…", "baru")
        tersimpan = config.get("koordinat_semua")
        indeks, teks = 0, ""
        if isinstance(tersimpan, dict) and "opsi" in tersimpan:
            indeks = max(0, combo.findData(f"opsi:{tersimpan['opsi']}"))
        elif isinstance(tersimpan, dict) and "x" in tersimpan and "y" in tersimpan:
            indeks, teks = combo.findData("baru"), f"{tersimpan['x']}, {tersimpan['y']}"
        combo.setCurrentIndex(indeks)
        combo.blockSignals(False)
        self.edit_cari_semua.setText(teks)
        self.edit_cari_semua.setVisible(combo.currentData() == "baru")

    def _isi_combo_video_semua(self, config: dict) -> None:
        """Pilihan cara memilih video 'semua perangkat' (belum diterapkan = Ikuti Pengaturan)."""
        combo = self.combo_video_semua
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(f"Ikuti Pengaturan ({ringkas_video(siapkan_pengaturan_keyword(config))})", "umum")
        combo.addItem("Otomatis — baca layar, lewati iklan", "otomatis")
        combo.addItem("Koordinat baru (x, y)…", "baru")
        tersimpan = config.get("pilih_video_semua")
        indeks, teks = 0, ""
        if isinstance(tersimpan, dict) and tersimpan.get("cara") == "otomatis":
            indeks = combo.findData("otomatis")
        elif isinstance(tersimpan, dict) and tersimpan.get("cara") == "koordinat" \
                and "x" in tersimpan and "y" in tersimpan:
            indeks, teks = combo.findData("baru"), f"{tersimpan['x']}, {tersimpan['y']}"
        combo.setCurrentIndex(indeks)
        combo.blockSignals(False)
        self.edit_video_semua.setText(teks)
        self.edit_video_semua.setVisible(combo.currentData() == "baru")

    def _pilihan_semua_berubah(self, jenis: str) -> None:
        """Dropdown 'semua perangkat' diganti: kotak x, y hanya tampil untuk 'Koordinat baru'."""
        combo, edit = ((self.combo_cari_semua, self.edit_cari_semua) if jenis == "cari"
                       else (self.combo_video_semua, self.edit_video_semua))
        baru = combo.currentData() == "baru"
        edit.setVisible(baru)
        if baru:
            edit.setFocus()

    def terapkan_cari_ke_semua(self) -> None:
        """Terapkan pilihan koordinat pencarian ke semua HP (pilihan tiap HP dikosongkan)."""
        pilihan = self.combo_cari_semua.currentData()
        config = muat_config()
        if pilihan == "umum":
            config.pop("koordinat_semua", None)
            pesan = "Koordinat pencarian semua perangkat: ikut Pengaturan."
        elif pilihan == "baru":
            cocok = POLA_XY.match(self.edit_cari_semua.text().strip())
            if not cocok:
                QMessageBox.warning(self, "Koordinat tidak valid",
                                    "Isi koordinat baru dengan format: x, y (contoh 690, 40).")
                return
            x, y = int(cocok.group(1)), int(cocok.group(2))
            config["koordinat_semua"] = {"x": x, "y": y}
            pesan = f"Koordinat pencarian semua perangkat: x {x}, y {y}."
        else:
            config["koordinat_semua"] = {"opsi": pilihan.split(":", 1)[1]}
            pesan = f"Koordinat pencarian semua perangkat: opsi '{self.combo_cari_semua.currentText()}'."
        config["koordinat_per_device"] = {}   # semua HP mengikuti pilihan ini
        simpan_config(config)
        self.segarkan_koordinat()
        self.koordinat_semua_diubah.emit()   # dropdown yang sama di Pengaturan ikut berubah
        logger.log(pesan, "sukses")

    def terapkan_video_ke_semua(self) -> None:
        """Terapkan cara memilih video ke semua HP (pilihan tiap HP dikosongkan)."""
        pilihan = self.combo_video_semua.currentData()
        config = muat_config()
        if pilihan == "umum":
            config.pop("pilih_video_semua", None)
            pesan = "Pemilihan video semua perangkat: ikut Pengaturan."
        elif pilihan == "otomatis":
            config["pilih_video_semua"] = {"cara": "otomatis"}
            pesan = "Pemilihan video semua perangkat: otomatis (baca layar, lewati iklan)."
        else:
            cocok = POLA_XY.match(self.edit_video_semua.text().strip())
            if not cocok:
                QMessageBox.warning(self, "Koordinat tidak valid",
                                    "Isi koordinat baru dengan format: x, y (contoh 190, 180).")
                return
            x, y = int(cocok.group(1)), int(cocok.group(2))
            config["pilih_video_semua"] = {"cara": "koordinat", "x": x, "y": y}
            pesan = f"Pemilihan video semua perangkat: ketuk koordinat x {x}, y {y}."
        config["pilih_video_per_device"] = {}   # semua HP mengikuti pilihan ini
        simpan_config(config)
        self.segarkan_koordinat()
        logger.log(pesan, "sukses")

    def segarkan_koordinat(self) -> None:
        """Dipanggil setelah Pengaturan disimpan: koordinat umum di teks petunjuk ikut berubah."""
        self._isi_combo_semua()
        devices = self.device_manager.get_devices()
        if devices:
            self._isi_tabel(devices)

    def _opsi_koordinat_berubah(self) -> None:
        self.segarkan_koordinat()
        self.koordinat_semua_diubah.emit()

    def _buka_opsi_koordinat(self) -> None:
        dlg = DialogOpsiKoordinat(self)
        dlg.berubah.connect(self._opsi_koordinat_berubah)
        dlg.exec()

    def _isi_combo_koordinat(self, combo: QComboBox, edit: QLineEdit, serial: str,
                             config: dict) -> None:
        """Isi pilihan koordinat sebuah HP dan pilih yang sesuai config tersimpan."""
        umum = siapkan_pengaturan_keyword(config)
        semua = rencana_pencarian_semua(config)
        combo.blockSignals(True)
        combo.clear()
        if semua is not None:
            combo.addItem(f"Ikuti semua perangkat ({ringkas_rencana_cari(semua)})", "umum")
        else:
            combo.addItem(
                f"Ikuti Pengaturan (x {umum['koordinat_pencarian_x']}, y {umum['koordinat_pencarian_y']})",
                "umum")
        for o in opsi_koordinat_semua(config):
            detail = "dicari otomatis" if o["cara"] == "otomatis" else f"x {o['x']}, y {o['y']}"
            combo.addItem(f"{o['nama']} — {detail}", f"opsi:{o['id']}")
        combo.addItem("Koordinat sendiri (x, y)…", "sendiri")

        per = config.get("koordinat_per_device")
        tersimpan = per.get(serial) if isinstance(per, dict) else None
        indeks, teks_edit = 0, ""
        if isinstance(tersimpan, dict) and "opsi" in tersimpan:
            indeks = max(0, combo.findData(f"opsi:{tersimpan['opsi']}"))
        elif isinstance(tersimpan, dict) and "x" in tersimpan and "y" in tersimpan:
            indeks = combo.findData("sendiri")
            teks_edit = f"{tersimpan['x']}, {tersimpan['y']}"
        combo.setCurrentIndex(indeks)
        combo.blockSignals(False)
        edit.setText(teks_edit)
        edit.setVisible(combo.currentData() == "sendiri")

    def _on_pilihan_koordinat(self, serial: str, combo: QComboBox, edit: QLineEdit) -> None:
        """User memilih cara koordinat untuk satu HP lewat dropdown."""
        pilihan = combo.currentData()
        if pilihan == "sendiri":
            edit.setVisible(True)   # disimpan setelah x, y diisi & Enter ditekan
            edit.setFocus()
            return
        edit.setVisible(False)
        edit.clear()
        config = muat_config()
        per_device = config.get("koordinat_per_device")
        if not isinstance(per_device, dict):
            per_device = {}
        if pilihan == "umum":
            if serial not in per_device:
                return
            del per_device[serial]
            pesan = f"Koordinat kolom pencarian {serial}: ikut Pengaturan."
        else:
            per_device[serial] = {"opsi": pilihan.split(":", 1)[1]}
            pesan = f"Koordinat kolom pencarian {serial}: opsi '{combo.currentText()}'."
        config["koordinat_per_device"] = per_device
        simpan_config(config)
        logger.log(pesan, "info")

    def _on_koordinat_diedit(self, serial: str, combo: QComboBox, edit: QLineEdit) -> None:
        """User selesai mengetik koordinat sendiri. Kosong = kembali ikut Pengaturan."""
        if combo.currentData() != "sendiri":
            return
        teks = edit.text().strip()
        config = muat_config()
        per_device = config.get("koordinat_per_device")
        if not isinstance(per_device, dict):
            per_device = {}
        if not teks:
            per_device.pop(serial, None)
            pesan = f"Koordinat kolom pencarian {serial}: ikut Pengaturan."
        else:
            cocok = POLA_XY.match(teks)
            if not cocok:
                logger.log(f"Koordinat {serial} tidak valid ('{teks}'). Isi dengan format: x, y "
                           "(contoh 690, 40).", "warning")
                self._isi_combo_koordinat(combo, edit, serial, config)   # kembalikan ke yang tersimpan
                return
            x, y = int(cocok.group(1)), int(cocok.group(2))
            if per_device.get(serial) == {"x": x, "y": y}:
                edit.setText(f"{x}, {y}")
                return
            per_device[serial] = {"x": x, "y": y}
            edit.setText(f"{x}, {y}")
            pesan = f"Koordinat kolom pencarian {serial}: x {x}, y {y}."
        config["koordinat_per_device"] = per_device
        simpan_config(config)
        self._isi_combo_koordinat(combo, edit, serial, config)
        logger.log(pesan, "info")

    # ── Pemilihan video per HP ──
    def _isi_combo_video(self, combo: QComboBox, edit: QLineEdit, serial: str, config: dict) -> None:
        """Isi pilihan cara memilih video sebuah HP dan pilih yang sesuai config tersimpan."""
        semua = config.get("pilih_video_semua")
        combo.blockSignals(True)
        combo.clear()
        if isinstance(semua, dict) and semua.get("cara") == "otomatis":
            ikut = "Ikuti semua perangkat (Otomatis)"
        elif isinstance(semua, dict) and semua.get("cara") == "koordinat" and "x" in semua and "y" in semua:
            ikut = f"Ikuti semua perangkat (x {semua['x']}, y {semua['y']})"
        else:
            ikut = f"Ikuti Pengaturan ({ringkas_video(siapkan_pengaturan_keyword(config))})"
        combo.addItem(ikut, "umum")
        combo.addItem("Otomatis — baca layar, lewati iklan", "otomatis")
        combo.addItem("Koordinat sendiri…", "sendiri")
        per = config.get("pilih_video_per_device")
        tersimpan = per.get(serial) if isinstance(per, dict) else None
        indeks, teks_edit = 0, ""
        if isinstance(tersimpan, dict) and tersimpan.get("cara") == "otomatis":
            indeks = combo.findData("otomatis")
        elif isinstance(tersimpan, dict) and tersimpan.get("cara") == "koordinat" \
                and "x" in tersimpan and "y" in tersimpan:
            indeks = combo.findData("sendiri")
            teks_edit = f"{tersimpan['x']}, {tersimpan['y']}"
        combo.setCurrentIndex(indeks)
        combo.blockSignals(False)
        combo.setToolTip(combo.currentText())
        edit.setText(teks_edit)
        edit.setVisible(combo.currentData() == "sendiri")

    def _on_pilihan_video(self, serial: str, combo: QComboBox, edit: QLineEdit) -> None:
        """User memilih cara memilih video untuk satu HP lewat dropdown."""
        pilihan = combo.currentData()
        if pilihan == "sendiri":
            edit.setVisible(True)   # disimpan setelah x, y diisi & Enter ditekan
            edit.setFocus()
            return
        edit.setVisible(False)
        edit.clear()
        config = muat_config()
        per_device = config.get("pilih_video_per_device")
        if not isinstance(per_device, dict):
            per_device = {}
        if pilihan == "umum":
            if serial not in per_device:
                return
            del per_device[serial]
            pesan = f"Pemilihan video {serial}: ikut Pengaturan."
        else:
            per_device[serial] = {"cara": "otomatis"}
            pesan = f"Pemilihan video {serial}: otomatis (baca layar, lewati iklan)."
        config["pilih_video_per_device"] = per_device
        simpan_config(config)
        combo.setToolTip(combo.currentText())
        logger.log(pesan, "info")

    def _on_video_diedit(self, serial: str, combo: QComboBox, edit: QLineEdit) -> None:
        """User selesai mengetik koordinat video sebuah HP. Kosong = kembali ikut Pengaturan."""
        if combo.currentData() != "sendiri":
            return
        teks = edit.text().strip()
        config = muat_config()
        per_device = config.get("pilih_video_per_device")
        if not isinstance(per_device, dict):
            per_device = {}
        if not teks:
            per_device.pop(serial, None)
            pesan = f"Pemilihan video {serial}: ikut Pengaturan."
        else:
            cocok = POLA_XY.match(teks)
            if not cocok:
                logger.log(f"Koordinat video {serial} tidak valid ('{teks}'). Isi dengan format: x, y "
                           "(contoh 190, 180).", "warning")
                self._isi_combo_video(combo, edit, serial, config)   # kembalikan ke yang tersimpan
                return
            x, y = int(cocok.group(1)), int(cocok.group(2))
            if per_device.get(serial) == {"cara": "koordinat", "x": x, "y": y}:
                edit.setText(f"{x}, {y}")
                return
            per_device[serial] = {"cara": "koordinat", "x": x, "y": y}
            pesan = f"Pemilihan video {serial}: ketuk koordinat x {x}, y {y}."
        config["pilih_video_per_device"] = per_device
        simpan_config(config)
        self._isi_combo_video(combo, edit, serial, config)
        logger.log(pesan, "info")

    # ── Metode pembukaan ──
    def terapkan_metode_ke_semua(self) -> None:
        kode = self.combo_metode_semua.currentData()
        config = muat_config()
        config["mode_pembukaan"] = kode
        config["metode_per_device"] = {}  # semua HP mengikuti pilihan ini
        simpan_config(config)
        devices = self.device_manager.get_devices()
        if devices:
            self._isi_tabel(devices)
        self.metode_diubah.emit()
        logger.log(f"Metode pembukaan semua perangkat: {NAMA_METODE[kode]}.", "sukses")

    def _on_metode_diganti(self, serial: str, combo_metode: QComboBox, sel_koordinat) -> None:
        """User memilih metode lain untuk satu HP lewat dropdown."""
        kode = normalisasi_metode_pembukaan(combo_metode.currentData())
        config = muat_config()
        per_device = config.get("metode_per_device")
        if not isinstance(per_device, dict):
            per_device = {}
        per_device[serial] = kode
        config["metode_per_device"] = per_device
        simpan_config(config)
        for w in (sel_koordinat if isinstance(sel_koordinat, (list, tuple)) else [sel_koordinat]):
            w.setEnabled(kode == "keyword")
        self.metode_diubah.emit()
        logger.log(f"Metode pembukaan {serial}: {NAMA_METODE[kode]}.", "info")

    def _filter_tabel(self, teks: str) -> None:
        teks = teks.lower().strip()
        for row in range(self.tabel.rowCount()):
            serial = self.tabel.item(row, 1).text().lower() if self.tabel.item(row, 1) else ""
            model = self.tabel.item(row, 2).text().lower() if self.tabel.item(row, 2) else ""
            cocok = teks in serial or teks in model
            self.tabel.setRowHidden(row, not cocok)
