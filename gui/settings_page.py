

from __future__ import annotations

import json
import os
import re

from PySide6.QtCore import Qt, QTime, Signal
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QTimeEdit,
    QVBoxLayout, QWidget,
)

from adb import preset_store
from adb.adb_manager import DEFAULT_PENGATURAN_KEYWORD
from adb.jadwal import DEFAULT_JADWAL, NAMA_HARI, normalisasi_jadwal
from adb.automation import (
    metode_yang_dipakai, normalisasi_urutan, opsi_koordinat_semua, siapkan_pengaturan_keyword,
)
from adb.license_manager import format_key, muat_license_tersimpan
from gui.widgets import InputDurasi, JudulHalaman, RodaMenggulirHalaman

from adb.paths import CONFIG_DIR

CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

# Koordinat "x, y" yang diketik pengguna (sama dengan halaman Perangkat)
POLA_XY = re.compile(r"^\s*(\d{1,4})\s*[,;xX ]\s*(\d{1,4})\s*$")

DEFAULT_CONFIG = {
    "durasi_menit": 3.0,
    # Lama menonton tiap link: "manual" (durasi_menit untuk semua link) atau
    # "konten" (sesuai Durasi Konten di Daftar Link; link tanpa durasi pakai durasi_menit)
    "mode_durasi": "manual",
    "jumlah_putaran": 0,
    **DEFAULT_PENGATURAN_KEYWORD,  # mode, koordinat, jeda, metode keluar YouTube
    # Koordinat kolom pencarian khusus per HP: {serial: {"x": n, "y": n}}. Diatur di
    # halaman Perangkat; HP yang tidak ada di sini memakai koordinat umum (Pengaturan).
    "koordinat_per_device": {},
    # Metode pembukaan per HP: {serial: "youtube" | "chrome" | "keyword"}. Diatur
    # di halaman Perangkat; HP yang tidak ada di sini memakai mode_pembukaan.
    "metode_per_device": {},
    # Urutan kunjungan link: "acak" (anti-double) atau "urut" (sesuai Daftar Link)
    "urutan_kunjungan": "acak",
    # Jadwal otomatis (lihat adb/jadwal.py). Tidak ikut tersimpan di Preset.
    "jadwal": dict(DEFAULT_JADWAL),
}

# Pengaturan yang disimpan di sebuah Preset (semua isian perilaku di halaman ini).
# Tidak termasuk: pengaturan per-HP, jadwal, daftar link, proxy, statistik.
PRESET_KUNCI = (
    "durasi_menit", "mode_durasi", "hasil_tunggu_mode", "hasil_batas_detik", "jumlah_putaran", "urutan_kunjungan", "mode_lanjut",
    "jeda_antar_tontonan", "coba_ulang_maks", "coba_ulang_jeda", "mode_pembukaan",
    "jumlah_keyword", "koordinat_pencarian_x", "koordinat_pencarian_y",
    "force_stop_mode_langsung", "koordinat_kedua_x", "koordinat_kedua_y",
    "ketuk_koordinat_kedua", "cara_pilih_hasil", "percobaan_baca_layar",
    "verifikasi_setelah_ketuk", "jeda_verifikasi", "jeda_buka_mode", "jeda_enter_mode",
    "jeda_setelah_buka", "jeda_setelah_klik_pencarian", "jeda_setelah_ketik",
    "jeda_setelah_enter", "metode_keluar_youtube", "jeda_pindah_aplikasi",
)


def migrasi_config(data: dict) -> dict:
    """Rapikan config lama: profil koordinat Beranda/Shorts sudah dihapus. Pilihan
    'shorts' sebuah HP diubah jadi koordinat X/Y miliknya sendiri; 'beranda' = koordinat umum."""
    per_device = data.get("koordinat_per_device")
    if isinstance(per_device, dict):
        baru = {}
        for serial, v in per_device.items():
            if isinstance(v, dict):
                baru[serial] = v
            elif str(v).lower() == "shorts" and "koordinat_shorts_x" in data:
                baru[serial] = {"x": int(data["koordinat_shorts_x"]), "y": int(data["koordinat_shorts_y"])}
        data["koordinat_per_device"] = baru
    for kunci in ("koordinat_shorts_x", "koordinat_shorts_y", "koordinat_profil_default"):
        data.pop(kunci, None)
    return data


def muat_config() -> dict:
    if not os.path.exists(CONFIG_FILE):
        simpan_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = migrasi_config(json.load(f))
        hasil = dict(DEFAULT_CONFIG)
        hasil.update(data)
        return hasil
    except Exception:  # noqa: BLE001
        return dict(DEFAULT_CONFIG)


def simpan_config(config: dict) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4, ensure_ascii=False)


class SettingsPage(QWidget):

    keluar_lisensi = Signal()  # dipancarkan saat tombol "Keluar Lisensi" diklik
    config_tersimpan = Signal()  # dipancarkan setelah pengaturan disimpan
    tes_baca_layar = Signal()    # tombol "Tes Baca Layar" diklik

    def __init__(self, on_simpan=None, parent=None):
        super().__init__(parent)
        self.on_simpan = on_simpan

        # Isi halaman dibungkus area scroll karena pengaturan Mode Keyword
        # menambah banyak baris.
        isi_halaman = QWidget()
        layout = QVBoxLayout(isi_halaman)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        area_scroll = QScrollArea()
        area_scroll.setWidgetResizable(True)
        area_scroll.setFrameShape(QFrame.NoFrame)
        area_scroll.setWidget(isi_halaman)
        self.area_scroll = area_scroll
        layout_luar = QVBoxLayout(self)
        layout_luar.setContentsMargins(0, 0, 0, 0)
        layout_luar.addWidget(area_scroll)

        layout.addWidget(JudulHalaman("Pengaturan"))

        # ── Preset: paket pengaturan bernama, ganti dengan sekali klik ──
        kartu_preset = QFrame()
        kartu_preset.setObjectName("card")
        lay_preset = QVBoxLayout(kartu_preset)
        lay_preset.setContentsMargins(16, 12, 16, 12)
        baris_p = QHBoxLayout()
        baris_p.addWidget(QLabel("Preset:"))
        self.combo_preset = QComboBox()
        self.combo_preset.setMinimumWidth(240)
        self.combo_preset.activated.connect(self._preset_dipilih)
        baris_p.addWidget(self.combo_preset)
        self.btn_preset_baru = QPushButton("➕  Simpan sebagai Preset")
        self.btn_preset_baru.clicked.connect(self._preset_baru)
        self.btn_preset_perbarui = QPushButton("🔄  Perbarui")
        self.btn_preset_perbarui.setToolTip("Ganti isi preset terpilih dengan isian pengaturan saat ini")
        self.btn_preset_perbarui.clicked.connect(self._preset_perbarui)
        self.btn_preset_nama = QPushButton("✏️  Ubah Nama")
        self.btn_preset_nama.clicked.connect(self._preset_ubah_nama)
        self.btn_preset_hapus = QPushButton("🗑  Hapus")
        self.btn_preset_hapus.clicked.connect(self._preset_hapus)
        for b in (self.btn_preset_baru, self.btn_preset_perbarui, self.btn_preset_nama,
                  self.btn_preset_hapus):
            baris_p.addWidget(b)
        baris_p.addStretch()
        lay_preset.addLayout(baris_p)
        self.label_preset = QLabel("")
        self.label_preset.setObjectName("subtitle")
        self.label_preset.setWordWrap(True)
        self.label_preset.setVisible(False)
        lay_preset.addWidget(self.label_preset)
        layout.addWidget(kartu_preset)

        form = QFormLayout()
        form.setSpacing(12)
        self._form_durasi = form

        # Format Menit,Detik: 0,30 = 30 detik (bukan desimal menit)
        self.combo_mode_durasi = QComboBox()
        self.combo_mode_durasi.addItem("Manual — durasi yang sama untuk semua link", "manual")
        self.combo_mode_durasi.addItem("Sesuai durasi konten — dari kolom Durasi Konten di Daftar Link", "konten")
        form.addRow("Durasi Menonton:", self.combo_mode_durasi)
        self.input_durasi = InputDurasi()
        form.addRow("Durasi Per Link (menit,detik):", self.input_durasi)
        # Isian durasi manual hanya tampil bila memilih "Manual"; durasi cadangan (untuk link
        # tanpa Durasi Konten) baru ditanyakan di dialog Mulai.
        self.combo_mode_durasi.currentIndexChanged.connect(self._atur_baris_durasi)
        self._warnai_label(form, self.combo_mode_durasi, self.WARNA_DURASI, "Durasi Menonton", False)
        self._warnai_label(form, self.input_durasi, self.WARNA_DURASI, "Durasi Per Link (menit,detik)", True)

        self.spin_putaran = QSpinBox()
        self.spin_putaran.setRange(0, 999999)
        self.spin_putaran.setSpecialValueText("Tak terbatas")
        form.addRow("Jumlah Putaran (0 = tak terbatas):", self.spin_putaran)

        self.combo_urutan = QComboBox()
        self.combo_urutan.addItem("Acak — tiap HP mengunjungi link dengan urutan acak", "acak")
        self.combo_urutan.addItem("Berurutan — sesuai urutan di Daftar Link (1, 2, 3, ...)", "urut")
        form.addRow("Urutan Kunjungan Link:", self.combo_urutan)

        self.combo_lanjut = QComboBox()
        self.combo_lanjut.addItem("Tunggu semua HP selesai dulu, baru lanjut bersama-sama", "tunggu_semua")
        self.combo_lanjut.addItem("Lanjut langsung — tiap HP jalan sendiri tanpa menunggu HP lain", "langsung")
        form.addRow("Lanjut ke Tontonan Berikutnya:", self.combo_lanjut)

        self.spin_jeda_tontonan = QDoubleSpinBox()
        self.spin_jeda_tontonan.setRange(0, 3600)
        self.spin_jeda_tontonan.setDecimals(1)
        self.spin_jeda_tontonan.setSingleStep(1)
        self.spin_jeda_tontonan.setSuffix(" detik")
        self.spin_jeda_tontonan.setToolTip("0 = langsung lanjut tanpa jeda")
        form.addRow("Jeda Sebelum Tontonan Berikutnya:", self.spin_jeda_tontonan)

        self.combo_ulang = QComboBox()
        self.combo_ulang.addItem("Mati — gagal langsung dicatat, tidak dicoba ulang", 0)
        self.combo_ulang.addItem("1 kali — coba ulang sekali bila gagal", 1)
        self.combo_ulang.addItem("2 kali — coba ulang sampai 2 kali bila gagal", 2)
        self.combo_ulang.addItem("3 kali — coba ulang sampai 3 kali bila gagal", 3)
        self.combo_ulang.setToolTip("Berapa kali sebuah tontonan yang gagal dicoba ulang otomatis")
        form.addRow("Coba Ulang Otomatis bila Gagal:", self.combo_ulang)
        self.spin_ulang_jeda = self._spin_jeda()
        form.addRow("Jeda Sebelum Coba Ulang:", self.spin_ulang_jeda)
        self._form_umum = form
        self._warnai_label(form, self.combo_ulang, self.WARNA_ULANG, "Coba Ulang Otomatis bila Gagal", False)
        self._warnai_label(form, self.spin_ulang_jeda, self.WARNA_ULANG, "Jeda Sebelum Coba Ulang", True)
        self.combo_ulang.currentIndexChanged.connect(self._atur_tampilan)

        layout.addLayout(form)

        # ── Metode pembukaan ──
        layout.addWidget(JudulHalaman("Metode Pembukaan"))
        form_metode = QFormLayout()
        form_metode.setSpacing(12)

        self.combo_mode = QComboBox()
        self.combo_mode.addItem("YouTube langsung — buka link di aplikasi YouTube", "youtube")
        self.combo_mode.addItem("Chrome langsung — buka link di browser Chrome", "chrome")
        self.combo_mode.addItem("Kata pencarian — cari di YouTube lalu putar hasilnya", "keyword")
        form_metode.addRow("Metode Pembukaan (bawaan):", self.combo_mode)

        layout.addLayout(form_metode)

        # ── Pengaturan khusus metode "YouTube langsung" & "Chrome langsung" ──
        self.panel_langsung = QWidget()
        layout_lg = QVBoxLayout(self.panel_langsung)
        layout_lg.setContentsMargins(0, 0, 0, 0)
        layout_lg.setSpacing(16)
        layout_lg.addWidget(JudulHalaman("Pengaturan Metode Langsung"))
        form_lg = QFormLayout()
        form_lg.setSpacing(12)
        self.combo_force_stop = QComboBox()
        self.combo_force_stop.addItem("", True)
        self.combo_force_stop.addItem("", False)
        form_lg.addRow("Setelah Selesai Menonton:", self.combo_force_stop)
        layout_lg.addLayout(form_lg)
        layout.addWidget(self.panel_langsung)

        # ── Pengaturan khusus metode "Kata pencarian" (disembunyikan untuk metode lain) ──
        self.panel_keyword = QWidget()
        layout_kw = QVBoxLayout(self.panel_keyword)
        layout_kw.setContentsMargins(0, 0, 0, 0)
        layout_kw.setSpacing(16)
        layout_kw.addWidget(JudulHalaman("Pengaturan Kata Pencarian"))
        form2 = QFormLayout()
        form2.setSpacing(12)
        self._form_keyword = form2

        # Urutan baris mengikuti alur program: buka YouTube -> ketuk kolom cari -> ketik ->
        # Enter -> pilih video -> tonton -> keluar. Warna yang sama = saling terhubung;
        # baris bertanda ↳ hanya tampil bila pilihan induknya memerlukannya.
        legenda = QLabel(
            "Warna sama = saling terhubung  ·  ↳ = muncul sesuai pilihan di atasnya")
        legenda.setObjectName("subtitle")
        layout_kw.addWidget(legenda)

        self.spin_jumlah_keyword = QSpinBox()
        self.spin_jumlah_keyword.setRange(1, 50)
        form2.addRow("Maks Keyword per Link:", self.spin_jumlah_keyword)

        # ── 1. Buka YouTube ──
        self.combo_jeda_buka = self._combo_mode_jeda(
            "Otomatis — langsung ketuk kolom pencarian begitu YouTube terbuka",
            "Manual — tunggu sesuai jeda (detik) yang saya isi")
        self.spin_jeda_buka = self._spin_jeda()
        form2.addRow("Jeda Setelah Buka YouTube:", self.combo_jeda_buka)
        form2.addRow("Lama Jeda Setelah Buka YouTube:", self.spin_jeda_buka)

        # ── 2. Ketuk kolom pencarian ──
        # Pilihan yang sama dengan "Koordinat pencarian untuk semua perangkat" di halaman
        # Perangkat (config["koordinat_semua"]); berubah di sini = berubah di sana.
        self.combo_cari_semua = QComboBox()
        self.edit_cari_semua = QLineEdit()
        self.edit_cari_semua.setPlaceholderText("x, y  (mis. 690, 40)")
        self.edit_cari_semua.setMinimumWidth(210)
        self.combo_cari_semua.currentIndexChanged.connect(
            lambda *_: self.edit_cari_semua.setVisible(self.combo_cari_semua.currentData() == "baru"))
        baris_cari_semua = QWidget()
        lay_cari_semua = QHBoxLayout(baris_cari_semua)
        lay_cari_semua.setContentsMargins(0, 0, 0, 0)
        lay_cari_semua.setSpacing(10)
        lay_cari_semua.addWidget(self.combo_cari_semua, stretch=3)
        lay_cari_semua.addWidget(self.edit_cari_semua, stretch=1)
        form2.addRow("Koordinat Pencarian Semua Perangkat:", baris_cari_semua)

        self.spin_cari_x, self.spin_cari_y = QSpinBox(), QSpinBox()
        self.spin_kedua_x, self.spin_kedua_y = QSpinBox(), QSpinBox()
        for spin in (self.spin_cari_x, self.spin_cari_y, self.spin_kedua_x, self.spin_kedua_y):
            spin.setRange(0, 9999)
        self._baris_cari_xy = self._baris_xy(self.spin_cari_x, self.spin_cari_y)
        form2.addRow("Koordinat Kolom Pencarian:", self._baris_cari_xy)

        self.spin_jeda_klik = self._spin_jeda()
        form2.addRow("Jeda Setelah Ketuk Kolom Cari:", self.spin_jeda_klik)

        # ── 3. Ketik, Enter, lalu pilih video dari hasil pencarian ──
        self.spin_jeda_ketik = self._spin_jeda()
        form2.addRow("Jeda Setelah Mengetik Keyword:", self.spin_jeda_ketik)

        self.combo_cara_pilih = QComboBox()
        self.combo_cara_pilih.addItem("Otomatis — baca layar, tunggu hasil tampil, lewati iklan, pilih judul paling cocok (disarankan)", "otomatis")
        self.combo_cara_pilih.addItem("Koordinat tetap — tunggu sekian detik lalu ketuk titik yang sama setiap kali", "koordinat")
        form2.addRow("Cara Memilih Video Hasil Pencarian:", self.combo_cara_pilih)

        # Hanya saat Otomatis: menunggu hasil tampil setelah Enter selamanya, atau ada batas
        # (lewat batas = gagal, Force Stop, lanjut ke video berikutnya).
        self.combo_tunggu_hasil = QComboBox()
        self.combo_tunggu_hasil.addItem("Tunggu selamanya — menunggu sampai hasil pencarian tampil", "selamanya")
        self.combo_tunggu_hasil.addItem("Ada batas waktu — gagal bila hasil tidak tampil, lanjut video berikutnya", "batas")
        form2.addRow("Menunggu Hasil Tampil:", self.combo_tunggu_hasil)
        self.spin_batas_hasil = QSpinBox()
        self.spin_batas_hasil.setRange(5, 600)
        self.spin_batas_hasil.setSuffix(" detik")
        form2.addRow("Batas Tunggu Hasil:", self.spin_batas_hasil)
        self.combo_tunggu_hasil.currentIndexChanged.connect(self._atur_tampilan)

        # Hanya saat Koordinat tetap: lama menunggu hasil tampil setelah Enter (detik).
        # Saat Otomatis program menunggu sendiri sampai hasil tampil, jadi baris ini hilang.
        self.spin_jeda_enter = self._spin_jeda()
        form2.addRow("Jeda Setelah Enter:", self.spin_jeda_enter)

        # Hanya saat Otomatis:
        self.spin_percobaan = QSpinBox()
        self.spin_percobaan.setRange(1, 10)
        self.spin_percobaan.setSuffix(" kali")
        form2.addRow("Percobaan Baca Layar:", self.spin_percobaan)
        self.chk_verifikasi = QCheckBox("Periksa setelah mengetuk; jika yang terbuka salah (mis. iklan), Back lalu coba video lain")
        form2.addRow("", self.chk_verifikasi)
        self.spin_jeda_verifikasi = self._spin_jeda()
        form2.addRow("Jeda Sebelum Pemeriksaan:", self.spin_jeda_verifikasi)
        self.btn_tes_baca = QPushButton("🔍  Tes Baca Layar (HP pertama)")
        self.btn_tes_baca.setToolTip(
            "Buka hasil pencarian YouTube di HP, lalu klik tombol ini untuk melihat mana yang "
            "terdeteksi sebagai iklan dan mana sebagai video.")
        self.btn_tes_baca.clicked.connect(self.tes_baca_layar.emit)
        form2.addRow("", self.btn_tes_baca)
        # Saat Otomatis: cadangan bila baca layar gagal. Saat Koordinat tetap: tidak tampil
        # (koordinat hasil pencarian selalu diketuk dan inputnya langsung muncul).
        self.chk_ketuk_kedua = QCheckBox("Bila pembacaan layar gagal, ketuk koordinat tetap (cadangan)")
        form2.addRow("", self.chk_ketuk_kedua)
        self._baris_kedua = self._baris_xy(self.spin_kedua_x, self.spin_kedua_y)
        form2.addRow("Koordinat Hasil Pencarian:", self._baris_kedua)

        # ── 4. Keluar dari YouTube ──
        self.combo_keluar = QComboBox()
        self.combo_keluar.addItem("Hapus dari layar aplikasi terbaru (tidak selalu menghentikan proses)", "recent_apps")
        self.combo_keluar.addItem("Force Stop YouTube", "force_stop")
        self.combo_keluar.addItem("Buka Play Store lalu Chrome (YouTube pindah ke background)", "playstore_chrome")
        form2.addRow("Metode Keluar dari YouTube:", self.combo_keluar)

        self.spin_jeda_pindah = self._spin_jeda()
        form2.addRow("Jeda Tiap Pindah Aplikasi (Play Store/Chrome):", self.spin_jeda_pindah)

        self._warnai_hubungan_keyword(form2)

        layout_kw.addLayout(form2)
        layout.addWidget(self.panel_keyword)

        # Tampilan menyesuaikan pilihan user
        self.combo_mode.currentIndexChanged.connect(self._atur_tampilan)
        self.chk_ketuk_kedua.toggled.connect(self._atur_tampilan)
        self.combo_cara_pilih.currentIndexChanged.connect(self._atur_tampilan)
        self.chk_verifikasi.toggled.connect(self._atur_tampilan)
        self.combo_keluar.currentIndexChanged.connect(self._atur_tampilan)
        self.combo_jeda_buka.currentIndexChanged.connect(self._atur_tampilan)
        self.combo_cari_semua.currentIndexChanged.connect(self._atur_tampilan)

        # ── Jadwal otomatis ──
        layout.addWidget(JudulHalaman("Jadwal Otomatis"))
        kartu_jadwal = QFrame()
        kartu_jadwal.setObjectName("card")
        lay_j = QVBoxLayout(kartu_jadwal)
        lay_j.setContentsMargins(16, 12, 16, 12)
        self.chk_jadwal = QCheckBox("Aktifkan jadwal otomatis")
        lay_j.addWidget(self.chk_jadwal)
        # Rincian jadwal hanya tampil bila jadwal diaktifkan
        self.panel_jadwal = QWidget()
        lay_pj = QVBoxLayout(self.panel_jadwal)
        lay_pj.setContentsMargins(0, 0, 0, 0)
        lay_j.addWidget(self.panel_jadwal)
        self.chk_jadwal.toggled.connect(self._atur_tampilan)
        baris_jam = QHBoxLayout()
        baris_jam.addWidget(QLabel("Mulai jam:"))
        self.jam_mulai = QTimeEdit()
        self.jam_mulai.setDisplayFormat("HH:mm")
        baris_jam.addWidget(self.jam_mulai)
        baris_jam.addSpacing(16)
        baris_jam.addWidget(QLabel("Berhenti jam:"))
        self.jam_berhenti = QTimeEdit()
        self.jam_berhenti.setDisplayFormat("HH:mm")
        baris_jam.addWidget(self.jam_berhenti)
        baris_jam.addStretch()
        lay_pj.addLayout(baris_jam)
        baris_hari = QHBoxLayout()
        baris_hari.addWidget(QLabel("Hari:"))
        self.chk_hari = []
        for nama_hari in NAMA_HARI:
            c = QCheckBox(nama_hari)
            self.chk_hari.append(c)
            baris_hari.addWidget(c)
        baris_hari.addStretch()
        lay_pj.addLayout(baris_hari)
        self.chk_jadwal_tunggu = QCheckBox(
            "Saat jam berhenti, selesaikan dulu tontonan yang sedang berjalan (tidak langsung memotong)")
        lay_pj.addWidget(self.chk_jadwal_tunggu)
        info_jadwal = QLabel(
            "Jadwal hanya berjalan selama program OPF terbuka dan komputer menyala. Memakai durasi & jumlah "
            "putaran dari pengaturan di atas (yang sudah disimpan). Jam berhenti hanya menghentikan otomasi "
            "yang dimulai oleh jadwal, bukan yang Anda mulai manual. Stop manual saat jendela jadwal berlangsung "
            "tidak akan dimulai ulang sampai jendela jadwal berikutnya. Tiap mulai oleh jadwal dihitung 1 putaran."
        )
        info_jadwal.setObjectName("subtitle")
        info_jadwal.setWordWrap(True)
        lay_pj.addWidget(info_jadwal)
        layout.addWidget(kartu_jadwal)

        self.btn_simpan = QPushButton("💾  Simpan Pengaturan")
        self.btn_simpan.setObjectName("btnPrimary")
        self.btn_simpan.clicked.connect(self.simpan)
        layout.addWidget(self.btn_simpan)

        # ── Section Lisensi ──
        garis = QFrame()
        garis.setFrameShape(QFrame.HLine)
        layout.addWidget(garis)

        layout.addWidget(JudulHalaman("Lisensi Aktif"))

        kartu_lisensi = QFrame()
        kartu_lisensi.setObjectName("card")
        isi_kartu = QVBoxLayout(kartu_lisensi)

        self.label_info_lisensi = QLabel("")
        self.label_info_lisensi.setWordWrap(True)
        isi_kartu.addWidget(self.label_info_lisensi)

        baris_tombol = QHBoxLayout()
        baris_tombol.addStretch()
        self.btn_keluar_lisensi = QPushButton("🚪  Keluar Lisensi")
        self.btn_keluar_lisensi.clicked.connect(self.keluar_lisensi.emit)
        baris_tombol.addWidget(self.btn_keluar_lisensi)
        isi_kartu.addLayout(baris_tombol)

        layout.addWidget(kartu_lisensi)

        layout.addStretch()

        # Roda mouse/touchpad di atas kotak pilihan atau angka menggulir halaman, tidak
        # mengubah isinya (mengubah nilai tetap lewat klik atau keyboard).
        self._roda = RodaMenggulirHalaman(area_scroll)
        self._roda.pasang(*self.findChildren(QAbstractSpinBox), *self.findChildren(QComboBox))

        self.muat()
        self.muat_info_lisensi()

    # ── Pewarnaan hubungan antar pengaturan ──
    WARNA_DURASI = "#FFB300"    # kuning : Durasi Menonton -> Durasi Per Link
    WARNA_BUKA = "#AB47BC"      # ungu   : Jeda Setelah Buka YouTube -> Lama Jeda
    WARNA_CARI = "#42A5F5"      # biru   : Koordinat Pencarian Semua Perangkat -> Koordinat Kolom Pencarian
    WARNA_PILIH = "#66BB6A"     # hijau  : Cara Memilih Video -> semua yang mengikutinya
    WARNA_KELUAR = "#FF9800"    # oranye : Metode Keluar -> Jeda Tiap Pindah Aplikasi
    WARNA_ULANG = "#26C6DA"     # tosca  : Coba Ulang Otomatis -> Jeda Sebelum Coba Ulang

    @staticmethod
    def _warnai_label(form: QFormLayout, field: QWidget, warna: str, teks: str, anak: bool) -> None:
        """Label baris berwarna: pilihan INDUK diawali ●, baris yang mengikutinya diawali ↳
        dengan warna yang sama, sehingga hubungannya terlihat."""
        label = form.labelForField(field)
        if label is None:
            return
        label.setTextFormat(Qt.RichText)
        awalan = "&nbsp;&nbsp;↳&nbsp;" if anak else "●&nbsp;"
        label.setText(f'<span style="color:{warna}">{awalan}{teks}</span>')

    @staticmethod
    def _warnai_centang(kotak: QCheckBox, warna: str) -> None:
        kotak.setText("↳ " + kotak.text())
        kotak.setStyleSheet(f"QCheckBox {{ color: {warna}; }}")

    def _warnai_hubungan_keyword(self, form: QFormLayout) -> None:
        w = self._warnai_label
        w(form, self.combo_jeda_buka, self.WARNA_BUKA, "Jeda Setelah Buka YouTube", False)
        w(form, self.spin_jeda_buka, self.WARNA_BUKA, "Lama Jeda Setelah Buka YouTube", True)
        w(form, self.combo_cari_semua.parentWidget(), self.WARNA_CARI,
          "Koordinat Pencarian Semua Perangkat", False)
        w(form, self._baris_cari_xy, self.WARNA_CARI, "Koordinat Kolom Pencarian", True)
        w(form, self.combo_cara_pilih, self.WARNA_PILIH, "Cara Memilih Video Hasil Pencarian", False)
        w(form, self.spin_jeda_enter, self.WARNA_PILIH, "Jeda Setelah Enter", True)
        w(form, self.combo_tunggu_hasil, self.WARNA_PILIH, "Menunggu Hasil Tampil", True)
        w(form, self.spin_batas_hasil, self.WARNA_PILIH, "Batas Tunggu Hasil", True)
        w(form, self.spin_percobaan, self.WARNA_PILIH, "Percobaan Baca Layar", True)
        w(form, self.spin_jeda_verifikasi, self.WARNA_PILIH, "Jeda Sebelum Pemeriksaan", True)
        w(form, self._baris_kedua, self.WARNA_PILIH, "Koordinat Hasil Pencarian", True)
        self._warnai_centang(self.chk_verifikasi, self.WARNA_PILIH)
        self._warnai_centang(self.chk_ketuk_kedua, self.WARNA_PILIH)
        w(form, self.combo_keluar, self.WARNA_KELUAR, "Metode Keluar dari YouTube", False)
        w(form, self.spin_jeda_pindah, self.WARNA_KELUAR,
          "Jeda Tiap Pindah Aplikasi (Play Store/Chrome)", True)

    @staticmethod
    def _spin_jeda() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0, 600)
        spin.setDecimals(1)
        spin.setSingleStep(0.5)
        spin.setSuffix(" detik")
        return spin

    @staticmethod
    def _combo_mode_jeda(teks_otomatis: str, teks_manual: str) -> QComboBox:
        combo = QComboBox()
        combo.addItem(teks_otomatis, "otomatis")
        combo.addItem(teks_manual, "manual")
        return combo

    @staticmethod
    def _baris_xy(spin_x: QSpinBox, spin_y: QSpinBox) -> QWidget:
        baris = QWidget()
        tata = QHBoxLayout(baris)
        tata.setContentsMargins(0, 0, 0, 0)
        tata.addWidget(QLabel("X:"))
        tata.addWidget(spin_x)
        tata.addWidget(QLabel("Y:"))
        tata.addWidget(spin_y)
        tata.addStretch()
        return baris

    def _durasi_manual_tampil(self) -> bool:
        return self.combo_mode_durasi.currentData() != "konten"

    def _atur_baris_durasi(self, *_args) -> None:
        tampil = self._durasi_manual_tampil()
        label = self._form_durasi.labelForField(self.input_durasi)
        if label is not None:
            label.setVisible(tampil)
        self.input_durasi.setVisible(tampil)

    def _periksa_durasi(self) -> bool:
        """Isian durasi hanya diperiksa saat tampil (mode Manual)."""
        return (not self._durasi_manual_tampil()) or self.input_durasi.periksa(self)

    def _menit_durasi(self) -> float:
        """Durasi manual untuk disimpan. Saat isiannya tersembunyi dan tidak valid,
        nilai tersimpan sebelumnya dipertahankan."""
        menit = self.input_durasi.menit()
        return menit if menit is not None else float(muat_config().get("durasi_menit", 3.0))

    def _tampilkan_baris(self, field: QWidget, tampil: bool, form: QFormLayout | None = None) -> None:
        """Tampilkan/sembunyikan satu baris form (label + isiannya)."""
        label = (form or self._form_keyword).labelForField(field)
        if label is not None:
            label.setVisible(tampil)
        field.setVisible(tampil)

    def _atur_tampilan(self, *_args) -> None:
        mode = self.combo_mode.currentData()
        # Panel tampil bila metodenya dipakai oleh metode bawaan ATAU oleh
        # minimal satu perangkat yang metodenya diganti manual di halaman Perangkat.
        dipakai = metode_yang_dipakai({
            "mode_pembukaan": mode,
            "metode_per_device": muat_config().get("metode_per_device"),
        })
        self.panel_keyword.setVisible("keyword" in dipakai)
        self.panel_langsung.setVisible(bool(dipakai & {"youtube", "chrome"}))
        langsung = dipakai & {"youtube", "chrome"}
        app = "Chrome" if langsung == {"chrome"} else (
            "YouTube / Chrome" if langsung == {"youtube", "chrome"} else "YouTube")
        self.combo_force_stop.setItemText(0, f"Force Stop {app} setelah selesai menonton")
        self.combo_force_stop.setItemText(1, f"Tanpa Force Stop ({app} dibiarkan terbuka)")
        # Jeda coba ulang hanya berarti bila coba ulang aktif; detail jadwal hanya bila jadwal aktif.
        self._tampilkan_baris(self.spin_ulang_jeda, int(self.combo_ulang.currentData() or 0) > 0,
                              self._form_umum)
        self.panel_jadwal.setVisible(self.chk_jadwal.isChecked())
        # Di dalam pengaturan kata pencarian, tampilkan hanya yang relevan dengan pilihan.
        otomatis = self.combo_cara_pilih.currentData() == "otomatis"
        # Cara memilih video OTOMATIS: program membaca layar & menunggu hasil tampil sendiri
        # -> hanya pengaturan baca layar yang tampil. KOORDINAT TETAP: hanya jeda (detik)
        # dan koordinat hasil yang tampil.
        self._tampilkan_baris(self.spin_jeda_enter, not otomatis)
        self._tampilkan_baris(self.combo_tunggu_hasil, otomatis)
        self._tampilkan_baris(self.spin_batas_hasil,
                              otomatis and self.combo_tunggu_hasil.currentData() == "batas")
        self._tampilkan_baris(self.spin_percobaan, otomatis)
        self.chk_verifikasi.setVisible(otomatis)
        self._tampilkan_baris(self.spin_jeda_verifikasi, otomatis and self.chk_verifikasi.isChecked())
        self.btn_tes_baca.setVisible(otomatis)
        self.chk_ketuk_kedua.setVisible(otomatis)
        self._tampilkan_baris(self._baris_kedua, (not otomatis) or self.chk_ketuk_kedua.isChecked())
        # Koordinat kolom pencarian hanya bila "semua perangkat" = Manual; pada Otomatis
        # (atau koordinat dari opsi/koordinat baru) isian ini tidak dipakai.
        self._tampilkan_baris(self._baris_cari_xy, self.combo_cari_semua.currentData() == "umum")
        # Isian detik hanya muncul bila memilih jeda MANUAL.
        self._tampilkan_baris(self.spin_jeda_buka, self.combo_jeda_buka.currentData() == "manual")
        self._tampilkan_baris(self.spin_jeda_pindah,
                              self.combo_keluar.currentData() == "playstore_chrome")

    @staticmethod
    def _pilih_data(combo: QComboBox, nilai: str) -> None:
        indeks = combo.findData(nilai)
        combo.setCurrentIndex(indeks if indeks >= 0 else 0)

    def muat(self) -> None:
        config = muat_config()
        self.input_durasi.set_menit(config["durasi_menit"])
        self._pilih_data(self.combo_mode_durasi, "konten" if config.get("mode_durasi") == "konten" else "manual")
        self._atur_baris_durasi()
        self.spin_putaran.setValue(config["jumlah_putaran"])
        self._pilih_data(self.combo_urutan, normalisasi_urutan(config.get("urutan_kunjungan")))

        kw = siapkan_pengaturan_keyword(config)  # nilai rusak di config.json -> nilai awal
        self._pilih_data(self.combo_lanjut, kw["mode_lanjut"])
        self.spin_jeda_tontonan.setValue(float(kw["jeda_antar_tontonan"]))
        self._pilih_data(self.combo_ulang, int(kw["coba_ulang_maks"]))
        self.spin_ulang_jeda.setValue(float(kw["coba_ulang_jeda"]))
        self._pilih_data(self.combo_mode, kw["mode_pembukaan"])
        self.spin_jumlah_keyword.setValue(int(kw["jumlah_keyword"]))
        self.spin_cari_x.setValue(int(kw["koordinat_pencarian_x"]))
        self.spin_cari_y.setValue(int(kw["koordinat_pencarian_y"]))
        self.combo_force_stop.setCurrentIndex(0 if kw["force_stop_mode_langsung"] else 1)
        self.spin_kedua_x.setValue(int(kw["koordinat_kedua_x"]))
        self.spin_kedua_y.setValue(int(kw["koordinat_kedua_y"]))
        self.chk_ketuk_kedua.setChecked(bool(kw["ketuk_koordinat_kedua"]))
        self._pilih_data(self.combo_cara_pilih, kw["cara_pilih_hasil"])
        self.spin_percobaan.setValue(int(kw["percobaan_baca_layar"]))
        self._pilih_data(self.combo_tunggu_hasil, kw["hasil_tunggu_mode"])
        self.spin_batas_hasil.setValue(int(kw["hasil_batas_detik"]))
        self.chk_verifikasi.setChecked(bool(kw["verifikasi_setelah_ketuk"]))
        self.spin_jeda_verifikasi.setValue(float(kw["jeda_verifikasi"]))
        self._pilih_data(self.combo_jeda_buka, kw["jeda_buka_mode"])
        self.spin_jeda_buka.setValue(float(kw["jeda_setelah_buka"]))
        self.spin_jeda_klik.setValue(float(kw["jeda_setelah_klik_pencarian"]))
        self.spin_jeda_ketik.setValue(float(kw["jeda_setelah_ketik"]))
        self.spin_jeda_enter.setValue(float(kw["jeda_setelah_enter"]))
        self._pilih_data(self.combo_keluar, kw["metode_keluar_youtube"])
        self.spin_jeda_pindah.setValue(float(kw["jeda_pindah_aplikasi"]))
        self._isi_combo_cari_semua(config)
        j = normalisasi_jadwal(config.get("jadwal"))
        self.chk_jadwal.setChecked(j["aktif"])
        self.jam_mulai.setTime(QTime.fromString(j["mulai"], "HH:mm"))
        self.jam_berhenti.setTime(QTime.fromString(j["berhenti"], "HH:mm"))
        for i, c in enumerate(self.chk_hari):
            c.setChecked(i in j["hari"])
        self.chk_jadwal_tunggu.setChecked(j["tunggu_selesai"])
        self._atur_tampilan()
        self._isi_combo_preset()

    def _nilai_dari_form(self) -> dict:
        """Semua isian pengaturan perilaku saat ini (sama persis dengan isi PRESET_KUNCI)."""
        return {
            "durasi_menit": self._menit_durasi(),
            "mode_durasi": self.combo_mode_durasi.currentData(),
            "jumlah_putaran": self.spin_putaran.value(),
            "urutan_kunjungan": self.combo_urutan.currentData(),
            "mode_lanjut": self.combo_lanjut.currentData(),
            "jeda_antar_tontonan": self.spin_jeda_tontonan.value(),
            "coba_ulang_maks": self.combo_ulang.currentData(),
            "coba_ulang_jeda": self.spin_ulang_jeda.value(),
            "mode_pembukaan": self.combo_mode.currentData(),
            "jumlah_keyword": self.spin_jumlah_keyword.value(),
            "koordinat_pencarian_x": self.spin_cari_x.value(),
            "koordinat_pencarian_y": self.spin_cari_y.value(),
            "force_stop_mode_langsung": bool(self.combo_force_stop.currentData()),
            "koordinat_kedua_x": self.spin_kedua_x.value(),
            "koordinat_kedua_y": self.spin_kedua_y.value(),
            # Koordinat tetap: koordinat hasil pencarian selalu diketuk
            "ketuk_koordinat_kedua": (self.combo_cara_pilih.currentData() != "otomatis"
                                      or self.chk_ketuk_kedua.isChecked()),
            "cara_pilih_hasil": self.combo_cara_pilih.currentData(),
            "percobaan_baca_layar": self.spin_percobaan.value(),
            "hasil_tunggu_mode": self.combo_tunggu_hasil.currentData(),
            "hasil_batas_detik": float(self.spin_batas_hasil.value()),
            "verifikasi_setelah_ketuk": self.chk_verifikasi.isChecked(),
            "jeda_verifikasi": self.spin_jeda_verifikasi.value(),
            "jeda_buka_mode": self.combo_jeda_buka.currentData(),
            # Otomatis = menunggu hasil tampil sendiri; Koordinat tetap = jeda detik
            "jeda_enter_mode": ("otomatis" if self.combo_cara_pilih.currentData() == "otomatis"
                                else "manual"),
            "jeda_setelah_buka": self.spin_jeda_buka.value(),
            "jeda_setelah_klik_pencarian": self.spin_jeda_klik.value(),
            "jeda_setelah_ketik": self.spin_jeda_ketik.value(),
            "jeda_setelah_enter": self.spin_jeda_enter.value(),
            "metode_keluar_youtube": self.combo_keluar.currentData(),
            "jeda_pindah_aplikasi": self.spin_jeda_pindah.value(),
        }

    # ── Koordinat pencarian semua perangkat (sinkron dengan halaman Perangkat) ──
    def _isi_combo_cari_semua(self, config: dict) -> None:
        combo = self.combo_cari_semua
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Manual — pakai Koordinat Kolom Pencarian di bawah", "umum")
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
        self._atur_tampilan()

    def segarkan_koordinat_semua(self) -> None:
        """Dipanggil saat pilihan 'semua perangkat' diubah dari halaman Perangkat."""
        self._isi_combo_cari_semua(muat_config())

    def _terapkan_cari_semua(self, config: dict) -> bool:
        """Salin pilihan dropdown ke config (kunci yang sama dengan halaman Perangkat)."""
        pilihan = self.combo_cari_semua.currentData()
        if pilihan == "umum":
            config.pop("koordinat_semua", None)
        elif pilihan == "baru":
            cocok = POLA_XY.match(self.edit_cari_semua.text().strip())
            if not cocok:
                QMessageBox.warning(self, "Koordinat tidak valid",
                                    "Isi koordinat baru dengan format: x, y (contoh 690, 40).")
                return False
            config["koordinat_semua"] = {"x": int(cocok.group(1)), "y": int(cocok.group(2))}
        elif pilihan:
            config["koordinat_semua"] = {"opsi": pilihan.split(":", 1)[1]}
        return True

    def simpan(self) -> None:
        if not self._periksa_durasi():
            return
        config = muat_config()  # pertahankan data lain (mis. koordinat per HP)
        config.update(self._nilai_dari_form())
        if not self._terapkan_cari_semua(config):
            return
        config["jadwal"] = {
            "aktif": self.chk_jadwal.isChecked(),
            "mulai": self.jam_mulai.time().toString("HH:mm"),
            "berhenti": self.jam_berhenti.time().toString("HH:mm"),
            "hari": [i for i, c in enumerate(self.chk_hari) if c.isChecked()],
            "tunggu_selesai": self.chk_jadwal_tunggu.isChecked(),
        }
        if config["jadwal"]["aktif"]:
            j = config["jadwal"]
            if not j["hari"]:
                QMessageBox.warning(self, "Jadwal", "Pilih minimal satu hari untuk jadwal otomatis.")
                return
            if j["mulai"] == j["berhenti"]:
                QMessageBox.warning(self, "Jadwal", "Jam mulai dan jam berhenti tidak boleh sama.")
                return
        simpan_config(config)
        QMessageBox.information(self, "Tersimpan", "Pengaturan berhasil disimpan.")
        self.config_tersimpan.emit()
        if self.on_simpan:
            self.on_simpan(config)

    # ── Preset ──
    def _isi_combo_preset(self, pilih: str | None = None) -> None:
        semua = preset_store.muat_semua()
        self.combo_preset.blockSignals(True)
        self.combo_preset.clear()
        self.combo_preset.addItem("— pilih preset —", None)
        for nama in semua:
            self.combo_preset.addItem(nama, nama)
        if pilih is not None and self.combo_preset.findData(pilih) >= 0:
            self.combo_preset.setCurrentIndex(self.combo_preset.findData(pilih))
        self.combo_preset.blockSignals(False)
        ada = self.combo_preset.currentData() is not None
        for b in (self.btn_preset_perbarui, self.btn_preset_nama, self.btn_preset_hapus):
            b.setEnabled(ada)
        if not ada:
            self._pesan_preset("")

    def _pesan_preset(self, teks: str) -> None:
        self.label_preset.setText(teks)
        self.label_preset.setVisible(bool(teks))

    def _nilai_preset_dari_form(self) -> dict:
        nilai = self._nilai_dari_form()
        return {k: nilai[k] for k in PRESET_KUNCI}

    def _preset_dipilih(self, _indeks: int = 0) -> None:
        nama = self.combo_preset.currentData()
        for b in (self.btn_preset_perbarui, self.btn_preset_nama, self.btn_preset_hapus):
            b.setEnabled(nama is not None)
        if nama is None:
            return
        nilai = preset_store.muat_semua().get(nama)
        if nilai is None:
            self._isi_combo_preset()
            return
        config = muat_config()
        for k in PRESET_KUNCI:
            if k in nilai:
                config[k] = nilai[k]
        simpan_config(config)
        self.muat()
        self._isi_combo_preset(nama)
        self._pesan_preset(f"✔ Preset '{nama}' diterapkan dan disimpan.")
        self.config_tersimpan.emit()

    def _preset_baru(self) -> None:
        if not self._periksa_durasi():
            return
        nama, ok = QInputDialog.getText(
            self, "Simpan Preset", "Nama preset (isinya diambil dari isian pengaturan saat ini):")
        if not ok:
            return
        try:
            nama = preset_store.simpan_baru(nama, self._nilai_preset_dari_form())
        except ValueError as e:
            QMessageBox.warning(self, "Preset", str(e))
            return
        self._isi_combo_preset(nama)
        self._pesan_preset(f"✔ Preset '{nama}' disimpan.")

    def _preset_perbarui(self) -> None:
        nama = self.combo_preset.currentData()
        if nama is None or not self._periksa_durasi():
            return
        if QMessageBox.question(
                self, "Perbarui Preset",
                f"Ganti isi preset '{nama}' dengan isian pengaturan saat ini?") != QMessageBox.Yes:
            return
        try:
            preset_store.perbarui(nama, self._nilai_preset_dari_form())
        except ValueError as e:
            QMessageBox.warning(self, "Preset", str(e))
            return
        self._pesan_preset(f"✔ Preset '{nama}' diperbarui.")

    def _preset_ubah_nama(self) -> None:
        nama = self.combo_preset.currentData()
        if nama is None:
            return
        baru, ok = QInputDialog.getText(self, "Ubah Nama Preset", "Nama baru:", text=nama)
        if not ok:
            return
        try:
            baru = preset_store.ganti_nama(nama, baru)
        except ValueError as e:
            QMessageBox.warning(self, "Preset", str(e))
            return
        self._isi_combo_preset(baru)
        self._pesan_preset(f"✔ Preset diganti namanya menjadi '{baru}'.")

    def _preset_hapus(self) -> None:
        nama = self.combo_preset.currentData()
        if nama is None:
            return
        if QMessageBox.question(self, "Hapus Preset", f"Hapus preset '{nama}'?") != QMessageBox.Yes:
            return
        try:
            preset_store.hapus(nama)
        except ValueError as e:
            QMessageBox.warning(self, "Preset", str(e))
            return
        self._isi_combo_preset()
        self._pesan_preset(f"Preset '{nama}' dihapus.")

    def segarkan_metode(self) -> None:
        """Dipanggil saat metode pembukaan diubah dari halaman Perangkat."""
        kw = siapkan_pengaturan_keyword(muat_config())
        self._pilih_data(self.combo_mode, kw["mode_pembukaan"])
        self._atur_tampilan()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._atur_tampilan()  # metode per perangkat mungkin berubah di halaman lain

    def get_config(self) -> dict:
        return muat_config()

    def muat_info_lisensi(self) -> None:
        data = muat_license_tersimpan()
        if not data:
            self.label_info_lisensi.setText("Tidak ada info lisensi tersimpan.")
            return

        key = data.get("license_key", "-")
        nama_device = data.get("nama_device") or "-"
        expired = data.get("expired") or "-"
        self.label_info_lisensi.setText(
            f"<b>Nama :</b> {nama_device}<br>"
            f"<b>License Key :</b> {format_key(key)}<br>"
            f"<b>Expired :</b> {expired}"
        )
