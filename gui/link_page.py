"""
Halaman Daftar Link
======================
Mengelola data/listlink.txt lewat tabel. Tiap baris punya:
  - ID Konten       (2 angka + 3 huruf, + 2 kata judul setelah Convert; bisa diubah)
  - URL Link        (boleh kosong bila hanya ingin memakai kata kunci)
  - Nama Channel    (terisi saat Convert Link ke Keyword)
  - Durasi Konten   (terisi saat Convert Durasi; bisa diubah; kolom muncul setelah itu)
  - Kata Kunci      (kotak isian; satu atau BEBERAPA kata kunci, satu per baris)
Tabel di bawahnya untuk Convert Link ke Keyword: semua keyword berperingkat #1
langsung terpilih dan mengisi kotak Kata Kunci di samping URL.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from gui.settings_page import muat_config, simpan_config
from gui.widgets import (
    JudulHalaman, KotakKata, LebarProporsional, TabelSalin, baris_tombol, bungkus_tengah,
    edit_file_teks, item_wrap, teks_bernomor,
)

from adb import konten_store
from adb.durasi import format_input, parse_durasi_konten
from adb.keyword_converter import (
    JUMLAH_KEYWORD, JUMLAH_HASIL, indeks_terpilih, keywords_terpilih, label_posisi,
    muat_hasil_keyword, simpan_hasil_keyword, urutkan_kandidat,
)
from adb.link_store import LINK_FILE, EntriLink, baca_entri, normalisasi_kata, simpan_entri
from adb.logger import logger
from adb.thread_manager import KonversiDurasiThread, KonversiLinkThread

# Kolom tabel utama
(K_NO, K_ID, K_URL, K_CHANNEL, K_DURASI, K_KATA) = range(6)
# Kolom tabel Hasil Konversi Keyword
(H_NO, H_ID, H_LINK, H_STATUS, H_PERINGKAT, H_KEYWORD, H_GANTI) = range(7)


def baca_link(nama_file: str = LINK_FILE) -> list[str]:
    """Daftar pengenal tiap entri (URL, atau kata kunci bila tanpa URL).
    Dipakai Dashboard untuk menghitung jumlah entri."""
    return [e.tampil for e in baca_entri(nama_file)]


def _warna_posisi(posisi) -> str:
    """Warna label peringkat: #1 hijau, #2-#3 biru muda, lainnya kuning, tak ada abu-abu."""
    if not isinstance(posisi, int):
        return "#9A9A9A"
    if posisi == 1:
        return "#4CAF50"
    return "#00BCD4" if posisi <= 3 else "#FFC107"


def _url_valid(url: str) -> bool:
    return url.startswith("http://") or url.startswith("https://")


class DialogEntri(QDialog):
    """Dialog Tambah / Edit: URL (opsional) + Kata kunci (opsional)."""

    def __init__(self, judul: str, url: str = "", kata: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(judul)
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.input_url = QLineEdit(url)
        self.input_url.setPlaceholderText("https://youtu.be/...  (boleh dikosongkan bila hanya kata kunci)")
        self.input_kata = QPlainTextEdit(kata)
        self.input_kata.setPlaceholderText("Kata kunci yang dicari di YouTube, satu per baris  (boleh dikosongkan, bisa di-Convert)")
        self.input_kata.setFixedHeight(84)
        self.input_kata.setTabChangesFocus(True)
        form.addRow("URL Link:", self.input_url)
        form.addRow("Kata Kunci:", self.input_kata)
        layout.addLayout(form)
        tombol = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        tombol.accepted.connect(self._periksa)
        tombol.rejected.connect(self.reject)
        layout.addWidget(tombol)

    def _periksa(self) -> None:
        url, kata = self.input_url.text().strip(), normalisasi_kata(self.input_kata.toPlainText())
        if not url and not kata:
            QMessageBox.warning(self, "Kosong", "Isi URL link atau kata kunci (minimal salah satu).")
            return
        if url and not _url_valid(url):
            QMessageBox.warning(self, "URL Tidak Valid", "URL harus diawali dengan http/https.")
            return
        self.accept()

    def nilai(self) -> EntriLink:
        return EntriLink(self.input_url.text().strip(), normalisasi_kata(self.input_kata.toPlainText()))


class DialogPilihKeyword(QDialog):
    """Pilih satu atau beberapa keyword untuk satu link (centang = dipakai), diurutkan
    dari peringkat terbaik. Keyword manual yang sedang dipakai tetap bisa dipertahankan."""

    def __init__(self, link: str, kandidat: list, posisi_list: list, dipakai: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pilih Keyword")
        self.setMinimumSize(640, 380)
        self._kandidat = kandidat
        lay = QVBoxLayout(self)
        judul = QLabel(link)
        judul.setObjectName("subtitle")
        judul.setWordWrap(True)
        lay.addWidget(judul)

        self.daftar = QListWidget()
        self.daftar.setStyleSheet(
            "QListWidget::item { padding: 6px 4px; }"
            "QListWidget::indicator { width: 16px; height: 16px; border: 1px solid #7A7A7A;"
            " border-radius: 3px; background: #2D2D30; }"
            "QListWidget::indicator:checked { background: #00BCD4; border-color: #00BCD4; }")
        ada_peringkat = bool(posisi_list)
        sudah = {k.lower() for k in dipakai}
        urutan = (urutkan_kandidat(kandidat, posisi_list) if ada_peringkat
                  else [(i, k, None) for i, k in enumerate(kandidat)])
        for idx, kata, pos in urutan:
            label = label_posisi(pos) if ada_peringkat else f"{idx + 1}."
            self._tambah(f"{label}   {kata}", ("kandidat", idx, pos), kata.lower() in sudah)
        daftar_kandidat = {k.lower() for k in kandidat}
        for k in dipakai:
            if k.lower() not in daftar_kandidat:
                self._tambah(f"manual   {k}", ("manual", k, None), True)
        lay.addWidget(self.daftar, stretch=1)

        baris = QHBoxLayout()
        if ada_peringkat:
            btn_satu = QPushButton("Pilih semua #1")
            btn_satu.clicked.connect(self._pilih_semua_satu)
            baris.addWidget(btn_satu)
        baris.addStretch()
        tombol = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        tombol.accepted.connect(self._periksa)
        tombol.rejected.connect(self.reject)
        baris.addWidget(tombol)
        lay.addLayout(baris)

    def _tambah(self, teks: str, data: tuple, centang: bool) -> None:
        item = QListWidgetItem(teks)
        item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        item.setCheckState(Qt.Checked if centang else Qt.Unchecked)
        item.setData(Qt.UserRole, data)
        self.daftar.addItem(item)

    def _pilih_semua_satu(self) -> None:
        for i in range(self.daftar.count()):
            item = self.daftar.item(i)
            item.setCheckState(Qt.Checked if item.data(Qt.UserRole)[2] == 1 else Qt.Unchecked)

    def _terpilih(self) -> list:
        return [self.daftar.item(i).data(Qt.UserRole) for i in range(self.daftar.count())
                if self.daftar.item(i).checkState() == Qt.Checked]

    def _periksa(self) -> None:
        if not self._terpilih():
            QMessageBox.warning(self, "Belum Ada yang Dipilih", "Centang minimal satu keyword.")
            return
        self.accept()

    def hasil(self) -> tuple:
        """(daftar kata kunci terpilih, daftar indeks kandidat terpilih)."""
        kata, indeks = [], []
        for jenis, nilai, _pos in self._terpilih():
            if jenis == "kandidat":
                kata.append(self._kandidat[nilai])
                indeks.append(nilai)
            else:
                kata.append(nilai)
        return kata, indeks


class SelKata(QWidget):
    """Sel tabel berisi KotakKata. Tinggi sel mengikuti jumlah baris kata kunci dan
    lebar kolom, supaya semua kata kunci terlihat penuh."""

    def __init__(self, kotak: KotakKata, tabel: QTableWidget, kolom: int):
        super().__init__()
        self.kotak, self._tabel, self._kolom = kotak, tabel, kolom
        self.setObjectName("selKotak")
        self.setStyleSheet("QWidget#selKotak { background: transparent; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.addWidget(kotak)

    def sizeHint(self) -> QSize:  # noqa: N802
        lebar = max(160, self._tabel.columnWidth(self._kolom) - 12)
        teks = self.kotak.toPlainText() or " "
        r = self.kotak.fontMetrics().boundingRect(QRect(0, 0, lebar - 30, 10000), Qt.TextWordWrap, teks)
        return QSize(lebar, max(54, r.height() + 46))


class LinkPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._konversi_thread: KonversiLinkThread | None = None
        self._durasi_thread: KonversiDurasiThread | None = None
        self._gagal: dict[str, str] = {}         # link -> pesan error konversi keyword (sesi ini saja)
        self._gagal_durasi: dict[str, str] = {}  # link -> pesan error deteksi durasi (sesi ini saja)
        self._entri: list[EntriLink] = []
        self._meta: dict = {}
        self._kotak: list[KotakKata] = []       # kotak Kata Kunci, urut sesuai self._entri
        self._kotak_id: list[QLineEdit] = []    # kotak ID Konten tabel utama
        self._kotak_durasi: list[QLineEdit | None] = []
        self._kotak_id2: list[tuple] = []       # (kotak, kunci) tabel Hasil Konversi

        self._migrasi_keyword_lama()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.addWidget(JudulHalaman("Daftar Link"))
        header_row.addStretch()

        self.input_cari = QLineEdit()
        self.input_cari.setPlaceholderText("Cari link, kata kunci, ID, atau channel...")
        self.input_cari.setFixedWidth(300)
        self.input_cari.textChanged.connect(self._filter_tabel)
        header_row.addWidget(self.input_cari)
        layout.addLayout(header_row)

        self.btn_tambah = QPushButton("➕  Tambah")
        self.btn_tambah.setObjectName("btnPrimary")
        self.btn_edit = QPushButton("✏️  Edit")
        self.btn_hapus = QPushButton("🗑  Hapus")
        self.btn_hapus.setObjectName("btnDanger")
        self.btn_import = QPushButton("📂  Import TXT")
        self.btn_editor = QPushButton("📝  Edit Daftar Link")
        self.btn_convert = QPushButton("🔤  Convert Link ke Keyword")
        self.btn_durasi = QPushButton("⏱  Convert Durasi")

        self.btn_editor.clicked.connect(self.buka_editor)
        self.btn_convert.clicked.connect(self.convert_semua)
        self.btn_durasi.clicked.connect(self.convert_durasi)
        self.btn_tambah.clicked.connect(self.tambah_link)
        self.btn_edit.clicked.connect(self.edit_link)
        self.btn_hapus.clicked.connect(self.hapus_link)
        self.btn_import.clicked.connect(self.import_txt)
        self._tombol_aksi = (self.btn_tambah, self.btn_edit, self.btn_hapus, self.btn_import,
                             self.btn_editor, self.btn_convert, self.btn_durasi)

        # FlowLayout: tombol turun ke baris baru bila sempit, tulisan tidak terpotong
        layout.addWidget(baris_tombol(*self._tombol_aksi))

        # Panel tabel utama: disembunyikan sementara saat dropdown "Hasil Konversi
        # Keyword" dibuka (keduanya berbagi ruang, seperti di Statistik).
        self.panel_url = QWidget()
        lay_url = QVBoxLayout(self.panel_url)
        lay_url.setContentsMargins(0, 0, 0, 0)
        lay_url.setSpacing(12)

        # No | ID Konten | URL Link | Nama Channel | Durasi Konten | Kata Kunci
        self.tabel = TabelSalin(0, 6, kolom_salin=(K_URL,))
        self.tabel.setHorizontalHeaderLabels(
            ["No", "ID Konten", "URL Link", "Nama Channel", "Durasi Konten", "Kata Kunci yang Dicari"])
        header = self.tabel.horizontalHeader()
        header.setSectionResizeMode(K_NO, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(K_ID, QHeaderView.Interactive)
        header.setSectionResizeMode(K_URL, QHeaderView.Stretch)
        header.setSectionResizeMode(K_CHANNEL, QHeaderView.Interactive)
        header.setSectionResizeMode(K_DURASI, QHeaderView.Interactive)
        header.setSectionResizeMode(K_KATA, QHeaderView.Stretch)
        self.tabel.setColumnWidth(K_ID, 260)
        self.tabel.setColumnWidth(K_CHANNEL, 150)
        self.tabel.setColumnWidth(K_DURASI, 120)
        # Lebar kolom seimbang: ID/channel/durasi secukupnya, sisa ruang dibagi URL : kata kunci
        self._lebar_tabel = LebarProporsional(
            self.tabel,
            tetap={K_NO: 46, K_ID: 200, K_CHANNEL: 140, K_DURASI: 126},
            bobot={K_URL: 1.0, K_KATA: 1.8}, minimal={K_URL: 200, K_KATA: 260})
        self.tabel.verticalHeader().setVisible(False)
        self.tabel.verticalHeader().setMinimumSectionSize(50)  # ruang untuk kotak isian
        self.tabel.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel.setSelectionBehavior(QTableWidget.SelectRows)
        self.tabel.setAlternatingRowColors(True)
        self.tabel.setColumnHidden(K_DURASI, True)   # muncul setelah Convert Durasi dijalankan
        lay_url.addWidget(self.tabel, stretch=1)

        self.label_ringkasan = QLabel()
        self.label_ringkasan.setObjectName("subtitle")
        lay_url.addWidget(self.label_ringkasan)
        layout.addWidget(self.panel_url, stretch=3)

        # ── Hasil konversi link -> keyword (dropdown) ──
        self.progress_konversi = QProgressBar()
        self.progress_konversi.setVisible(False)
        layout.addWidget(self.progress_konversi)
        self.btn_hasil_konversi = QPushButton()
        self.btn_hasil_konversi.setCheckable(True)
        self.btn_hasil_konversi.setStyleSheet("text-align: left; padding: 8px 12px;")
        self.btn_hasil_konversi.toggled.connect(self._toggle_hasil_konversi)
        layout.addWidget(self.btn_hasil_konversi)

        # Kolom: No | ID Konten | Link | Status | Peringkat | Keyword Dipakai | Ganti
        self.tabel_keyword = TabelSalin(0, 7, kolom_salin=(H_LINK,))
        self.tabel_keyword.setHorizontalHeaderLabels(
            ["No", "ID Konten", "Link", "Status", "Peringkat", "Keyword Dipakai", "Ganti"])
        header = self.tabel_keyword.horizontalHeader()
        header.setSectionResizeMode(H_NO, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(H_ID, QHeaderView.Interactive)
        header.setSectionResizeMode(H_LINK, QHeaderView.Stretch)
        header.setSectionResizeMode(H_STATUS, QHeaderView.Interactive)
        header.setSectionResizeMode(H_PERINGKAT, QHeaderView.Interactive)
        header.setSectionResizeMode(H_KEYWORD, QHeaderView.Stretch)
        header.setSectionResizeMode(H_GANTI, QHeaderView.Fixed)
        self.tabel_keyword.setColumnWidth(H_ID, 260)
        self.tabel_keyword.setColumnWidth(H_STATUS, 130)
        self.tabel_keyword.setColumnWidth(H_PERINGKAT, 100)
        self.tabel_keyword.setColumnWidth(H_GANTI, 130)   # cukup lebar agar tombol Ganti tampil penuh
        self._lebar_tabel_kw = LebarProporsional(
            self.tabel_keyword,
            tetap={H_NO: 46, H_ID: 200, H_STATUS: 130, H_PERINGKAT: 110, H_GANTI: 130},
            bobot={H_LINK: 1.0, H_KEYWORD: 1.5}, minimal={H_LINK: 200, H_KEYWORD: 240})
        self.tabel_keyword.verticalHeader().setVisible(False)
        # Tinggi baris minimal supaya tombol Ganti tidak terpotong (tombol + margin sel)
        self.tabel_keyword.verticalHeader().setMinimumSectionSize(50)
        self.tabel_keyword.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel_keyword.setSelectionBehavior(QTableWidget.SelectRows)
        self.tabel_keyword.setAlternatingRowColors(True)
        self.tabel_keyword.setVisible(False)
        layout.addWidget(self.tabel_keyword, stretch=3)
        self._toggle_hasil_konversi(False)

        self.muat_ulang()

    def _toggle_hasil_konversi(self, terbuka: bool) -> None:
        """Dropdown: terbuka -> hasil konversi memakai seluruh ruang (tabel utama
        disembunyikan); tertutup -> tabel utama kembali penuh."""
        self.tabel_keyword.setVisible(terbuka)
        self.panel_url.setVisible(not terbuka)
        self.btn_hasil_konversi.setText(f"{'▼' if terbuka else '▶'}  Hasil Konversi Keyword")

    # ── Migrasi sekali jalan ──
    @staticmethod
    def _migrasi_keyword_lama() -> None:
        """Versi lama menyimpan keyword terpilih hanya di keyword_hasil.json.
        Sekali saja, salin keyword itu ke kotak Kata Kunci (listlink.txt) supaya
        yang tampil di samping URL sama dengan yang dipakai saat automation."""
        try:
            config = muat_config()
            if config.get("migrasi_keyword_inline"):
                return
            entri = baca_entri()
            data = muat_hasil_keyword()
            berubah = False
            for e in entri:
                if e.url and not e.kata:
                    kata = keywords_terpilih(data.get(e.url) or {})
                    if kata:
                        e.kata = "\n".join(kata)
                        berubah = True
            if berubah:
                simpan_entri(entri)
            config["migrasi_keyword_inline"] = True
            simpan_config(config)
        except Exception as e:  # noqa: BLE001 - jangan sampai menghalangi aplikasi terbuka
            logger.log(f"Migrasi keyword lama dilewati: {e}", "warning")

    # ── Tabel utama ──
    def _simpan(self) -> None:
        simpan_entri(self._entri)

    def _info(self, e: EntriLink) -> dict:
        return konten_store.info_konten(self._meta, konten_store.kunci_entri(e))

    def muat_ulang(self) -> None:
        self._entri = baca_entri()
        self._meta = konten_store.pastikan_id(self._entri)   # tiap konten punya ID
        self.tabel.setRowCount(0)
        self._kotak, self._kotak_id, self._kotak_durasi = [], [], []
        for i, e in enumerate(self._entri):
            info = self._info(e)
            self.tabel.insertRow(i)
            self.tabel.setItem(i, K_NO, QTableWidgetItem(str(i + 1)))
            kotak_id = self._buat_kotak_id(info["id"], info["kunci"])
            self.tabel.setCellWidget(i, K_ID, self._bungkus_lebar(kotak_id))
            self._kotak_id.append(kotak_id)
            if e.url:
                self.tabel.setItem(i, K_URL, item_wrap(e.url))
            else:
                placeholder = item_wrap("(tanpa link — hanya kata kunci)")
                placeholder.setData(Qt.UserRole, "")   # bukan link: tidak ada tombol salin
                self.tabel.setItem(i, K_URL, placeholder)
            self.tabel.setItem(i, K_CHANNEL, item_wrap(info["channel"] or "-"))
            # Durasi Konten: terdeteksi lewat Convert Durasi (link YouTube) atau diisi manual.
            # Entri tanpa link tidak bisa dideteksi, jadi harus diisi manual.
            kd = QLineEdit(format_input(info["durasi"]) if info["durasi"] else "")
            kd.setPlaceholderText("menit,detik")
            kd.setValidator(QRegularExpressionValidator(r"[0-9]{0,3}[,.:]?[0-9]{0,2}", kd))
            kd.setToolTip("Format menit,detik (0,30 = 30 detik; 3,25 = 3 menit 25 detik). "
                          "Kosongkan untuk menghapus."
                          + ("" if e.url else "\nEntri tanpa link: isi manual."))
            kd.setMinimumHeight(32)
            kd.setMaximumHeight(36)
            kd.editingFinished.connect(lambda idx=i, k=kd: self._durasi_diketik(idx, k))
            self.tabel.setCellWidget(i, K_DURASI, self._bungkus_lebar(kd))
            self._kotak_durasi.append(kd)
            kotak = KotakKata()
            kotak.set_daftar(e.daftar_kata)
            kotak.setPlaceholderText("Ketik kata kunci...  (atau klik Convert)")
            kotak.selesai.connect(lambda idx=i, k=kotak: self._kata_diketik(idx, k))
            kotak.textChanged.connect(self._jadwalkan_tinggi)
            self.tabel.setCellWidget(i, K_KATA, SelKata(kotak, self.tabel, K_KATA))
            self._kotak.append(kotak)
        self.tabel.setColumnHidden(K_DURASI, not konten_store.ada_durasi(self._entri, self._meta))
        self._lebar_tabel.atur()
        self.tabel.resizeRowsToContents()
        self._perbarui_ringkasan()
        self._isi_tabel_keyword()
        self._filter_tabel(self.input_cari.text())

    def _jadwalkan_tinggi(self) -> None:
        QTimer.singleShot(0, self.tabel.sesuaikan_tinggi)

    def _buat_kotak_id(self, nilai: str, kunci: str) -> QLineEdit:
        kotak = QLineEdit(nilai)
        kotak.setPlaceholderText("ID Konten")
        kotak.setToolTip(nilai)
        kotak.setCursorPosition(0)
        kotak.setMinimumHeight(32)
        kotak.setMaximumHeight(36)
        kotak.editingFinished.connect(lambda k=kotak, kc=kunci: self._id_diedit(k, kc))
        return kotak

    @staticmethod
    def _bungkus_lebar(widget: QWidget) -> QWidget:
        """Taruh kotak isian di sel tabel dengan lebar penuh (rata tengah vertikal)."""
        wadah = QWidget()
        wadah.setObjectName("selKotak")
        wadah.setStyleSheet("QWidget#selKotak { background: transparent; }")
        lay = QHBoxLayout(wadah)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.addWidget(widget, alignment=Qt.AlignVCenter)
        wadah.setMinimumHeight(44)
        return wadah

    def _perbarui_ringkasan(self) -> None:
        total = len(self._entri)
        punya_kata = sum(1 for e in self._entri if e.daftar_kata)
        jumlah_kata = sum(len(e.daftar_kata) for e in self._entri)   # ada yang 5, ada yang 3, dst
        punya_url = sum(1 for e in self._entri if e.url)
        teks = (f"Total: {total}  |  Punya link: {punya_url}  |  "
                f"Punya kata kunci: {punya_kata} ({jumlah_kata} kata kunci)")
        durasi = [d for d in (self._info(e)["durasi"] for e in self._entri) if d]
        if durasi:   # muncul setelah durasi ada (hasil Convert Durasi atau isian manual)
            rata = sum(durasi) / len(durasi)
            menit, detik = divmod(int(round(rata)), 60)
            teks += f"  |  Rata-rata durasi: {menit} mnt {detik:02d} dtk"
        self.label_ringkasan.setText(teks)

    def _segarkan_kotak(self) -> None:
        """Samakan isi semua kotak (kata kunci, ID, durasi, channel) dengan data tanpa
        membangun ulang tabel, supaya kursor/fokus pengguna tidak hilang."""
        self._meta = konten_store.muat_meta()
        for i, (kotak, e) in enumerate(zip(self._kotak, self._entri)):
            if kotak.daftar() != e.daftar_kata or not kotak.hasFocus():
                kotak.set_daftar(e.daftar_kata)
            info = self._info(e)
            if i < len(self._kotak_id) and self._kotak_id[i].text() != info["id"] and not self._kotak_id[i].hasFocus():
                self._kotak_id[i].setText(info["id"])
                self._kotak_id[i].setToolTip(info["id"])
                self._kotak_id[i].setCursorPosition(0)
            kd = self._kotak_durasi[i] if i < len(self._kotak_durasi) else None
            if kd is not None and not kd.hasFocus():
                kd.setText(format_input(info["durasi"]) if info["durasi"] else "")
            item = self.tabel.item(i, K_CHANNEL)
            if item is not None:
                item.setText(info["channel"] or "-")
        self.tabel.setColumnHidden(K_DURASI, not konten_store.ada_durasi(self._entri, self._meta))
        self._lebar_tabel.atur()
        self.tabel.resizeRowsToContents()
        self._perbarui_ringkasan()

    def _segarkan_id_keyword(self) -> None:
        for kotak, kunci in self._kotak_id2:
            baru = konten_store.info_konten(self._meta, kunci)["id"]
            if kotak.text() != baru and not kotak.hasFocus():
                kotak.setText(baru)
                kotak.setToolTip(baru)

    def _id_diedit(self, kotak: QLineEdit, kunci: str) -> None:
        """User selesai mengubah ID Konten (tabel utama atau Hasil Konversi)."""
        lama = konten_store.info_konten(konten_store.muat_meta(), kunci)["id"]
        if kotak.text().strip() == lama:
            return
        ok, hasil = konten_store.ubah_id(kunci, kotak.text())
        if not ok:
            QMessageBox.warning(self, "ID Konten", hasil)
            kotak.setText(lama)
            return
        kotak.setText(hasil)
        kotak.setToolTip(hasil)
        self._segarkan_kotak()
        self._segarkan_id_keyword()

    def _durasi_diketik(self, indeks: int, kotak: QLineEdit) -> None:
        """User selesai mengubah Durasi Konten sebuah link (kosong = hapus)."""
        if not 0 <= indeks < len(self._entri):
            return
        e = self._entri[indeks]
        kunci = konten_store.kunci_entri(e)
        lama = self._info(e)["durasi"]
        teks = kotak.text().strip()
        if not teks:
            baru = None
        else:
            baru = parse_durasi_konten(teks)
            if baru is None:
                QMessageBox.warning(
                    self, "Durasi Tidak Valid",
                    "Isi durasi dengan format menit,detik.\nContoh: 0,30 = 30 detik  |  3,25 = 3 menit 25 detik")
                kotak.setText(format_input(lama) if lama else "")
                return
        if baru == lama:
            kotak.setText(format_input(lama) if lama else "")
            return
        konten_store.set_durasi(kunci, baru, manual=True)
        self._segarkan_kotak()

    def _kata_diketik(self, indeks: int, kotak: KotakKata) -> None:
        if not 0 <= indeks < len(self._entri):
            return
        entri = self._entri[indeks]
        daftar = kotak.daftar()
        baru = normalisasi_kata("\n".join(daftar))
        if baru == entri.kata:
            kotak.set_daftar(entri.daftar_kata)   # rapikan nomor
            return
        if not baru and not entri.url:
            # Entri tanpa link dan tanpa kata kunci tidak ada artinya
            kotak.set_daftar(entri.daftar_kata)
            QMessageBox.information(
                self, "Tidak Bisa Dikosongkan",
                "Entri ini tidak punya link, jadi kata kuncinya tidak boleh kosong. "
                "Gunakan tombol Hapus untuk menghapus entri.")
            return
        kunci_lama = konten_store.kunci_entri(entri)
        if not entri.url and len(baru.split("\n")) > 1:
            # Entri tanpa link: tiap kata kunci menjadi entri sendiri
            konten_store.pindah_kunci(kunci_lama, konten_store.kunci_konten("", baru.split("\n")[0]))
            self._entri[indeks:indeks + 1] = [EntriLink("", k) for k in baru.split("\n")]
            self._simpan()
            self.muat_ulang()
            return
        entri.kata = baru
        if not entri.url:
            konten_store.pindah_kunci(kunci_lama, konten_store.kunci_entri(entri))
        kotak.set_daftar(entri.daftar_kata)
        self._simpan()
        self._meta = konten_store.pastikan_id(self._entri)
        self._segarkan_kotak()
        self._isi_tabel_keyword()
        self.tabel.sesuaikan_tinggi()

    def _baris_terpilih(self) -> int | None:
        baris = self.tabel.currentRow()
        return baris if 0 <= baris < len(self._entri) else None

    @staticmethod
    def _pecah_entri(e: EntriLink) -> list:
        """Entri tanpa link berisi beberapa kata kunci dipecah: satu entri per kata kunci."""
        daftar = e.daftar_kata
        if not e.url and len(daftar) > 1:
            return [EntriLink("", k) for k in daftar]
        return [e]

    def tambah_link(self) -> None:
        dialog = DialogEntri("Tambah Link / Kata Kunci", parent=self)
        if dialog.exec() != QDialog.Accepted:
            return
        self._entri.extend(self._pecah_entri(dialog.nilai()))
        self._simpan()
        self.muat_ulang()

    def edit_link(self) -> None:
        baris = self._baris_terpilih()
        if baris is None:
            QMessageBox.information(self, "Info", "Pilih salah satu baris terlebih dahulu.")
            return
        lama = self._entri[baris]
        dialog = DialogEntri("Edit Link / Kata Kunci", lama.url, lama.kata, self)
        if dialog.exec() != QDialog.Accepted:
            return
        baru = dialog.nilai()
        if not lama.url and not baru.url and baru.daftar_kata:
            konten_store.pindah_kunci(konten_store.kunci_entri(lama), konten_store.kunci_entri(baru))
        self._entri[baris:baris + 1] = self._pecah_entri(baru)
        self._simpan()
        self.muat_ulang()

    def hapus_link(self) -> None:
        baris = self._baris_terpilih()
        if baris is None:
            QMessageBox.information(self, "Info", "Pilih salah satu baris terlebih dahulu.")
            return
        e = self._entri[baris]
        konfirmasi = QMessageBox.question(
            self, "Hapus Baris", f"Hapus:\n{e.tampil} ?"
        )
        if konfirmasi != QMessageBox.Yes:
            return
        self._entri.pop(baris)
        self._simpan()
        self.muat_ulang()

    def import_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import File TXT", "", "Text Files (*.txt)")
        if not path:
            return
        try:
            baru = baca_entri(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Gagal Import", str(e))
            return
        ada = {(e.url, e.kata) if not e.url else e.url for e in self._entri}
        ditambahkan = 0
        for e in baru:
            kunci = e.url if e.url else (e.url, e.kata)
            if kunci not in ada:
                self._entri.append(e)
                ada.add(kunci)
                ditambahkan += 1
        self._simpan()
        self.muat_ulang()
        QMessageBox.information(self, "Import Selesai", f"{ditambahkan} baris baru ditambahkan.")

    # ── Editor langsung daftar link ──
    def buka_editor(self) -> None:
        def konfirmasi(teks: str) -> bool:
            bukan_url = [
                b.strip() for b in teks.splitlines()
                if b.strip() and not b.strip().startswith("#")
                and not b.strip().startswith("http") and not b.strip().startswith("|")
            ]
            if not bukan_url:
                return True
            contoh = "\n".join(bukan_url[:5])
            return QMessageBox.question(
                self, "Ada Baris Tidak Dikenal",
                f"{len(bukan_url)} baris tidak diawali http/https atau '|', misalnya:\n{contoh}\n\n"
                "Tetap simpan?"
            ) == QMessageBox.Yes

        if edit_file_teks(
            self, "Edit Daftar Link",
            "Satu baris satu entri:  URL   atau   URL | kata kunci   atau   | kata kunci "
            "(tanpa URL). Beberapa kata kunci untuk satu link: ulangi URL-nya di baris lain. "
            f"Baris diawali '#' = komentar. File: {LINK_FILE}",
            LINK_FILE, konfirmasi,
        ):
            self.muat_ulang()
            QMessageBox.information(
                self, "Tersimpan", f"Daftar link disimpan. Total baris: {len(self._entri)}."
            )

    # ── Konversi link -> keyword ──
    @staticmethod
    def _indeks_dipakai(daftar_kata: list, kandidat: list) -> list:
        """Indeks kandidat untuk tiap kata kunci yang dipakai (None bila diketik manual /
        tidak ada di kandidat), sejajar dengan `daftar_kata`."""
        kecil = [k.lower() for k in kandidat]
        return [kecil.index(k.lower()) if k.lower() in kecil else None for k in daftar_kata]

    def _isi_tabel_keyword(self) -> None:
        data = muat_hasil_keyword()
        self._meta = konten_store.muat_meta()
        self.tabel_keyword.setRowCount(0)
        self._kotak_id2 = []
        baris = 0
        for i, e in enumerate(self._entri):
            if not e.url:
                continue  # hanya entri ber-link yang bisa dikonversi
            link = e.url
            info = self._info(e)
            self.tabel_keyword.insertRow(baris)
            self.tabel_keyword.setItem(baris, H_NO, QTableWidgetItem(str(i + 1)))
            kotak_id = self._buat_kotak_id(info["id"], info["kunci"])
            self.tabel_keyword.setCellWidget(baris, H_ID, self._bungkus_lebar(kotak_id))
            self._kotak_id2.append((kotak_id, info["kunci"]))
            self.tabel_keyword.setItem(baris, H_LINK, item_wrap(link))

            entri_json = data.get(link) or {}
            kandidat = entri_json.get("keywords") or []
            daftar_kata = e.daftar_kata
            if link in self._gagal:
                status = item_wrap("GAGAL: " + self._gagal[link])
                status.setToolTip(self._gagal[link])
            elif kandidat:
                status = QTableWidgetItem("OK")
                status.setToolTip(f"{entri_json.get('judul', '')} — {entri_json.get('channel', '')}")
            elif daftar_kata:
                status = QTableWidgetItem("Kata kunci manual")
            else:
                status = QTableWidgetItem("Belum dikonversi")
            self.tabel_keyword.setItem(baris, H_STATUS, status)

            # Peringkat keyword yang sedang dipakai (hasil uji ytsearch saat Convert)
            posisi_list = entri_json.get("posisi") or []
            idx_pakai = self._indeks_dipakai(daftar_kata, kandidat)
            posisi_pakai = [posisi_list[x] if x is not None and x < len(posisi_list) else None
                            for x in idx_pakai]
            if not daftar_kata or all(x is None for x in idx_pakai):
                teks_pos = "-"          # kata kunci manual / kosong
            elif not posisi_list:
                teks_pos = "?"          # hasil konversi lama, belum diuji peringkatnya
            else:
                teks_pos = ", ".join(label_posisi(p) for p in posisi_pakai)
            terbaik = min((p for p in posisi_pakai if isinstance(p, int)), default=None)
            item_pos = QTableWidgetItem(teks_pos)
            item_pos.setTextAlignment(Qt.AlignCenter)
            item_pos.setForeground(QBrush(QColor(_warna_posisi(terbaik))))
            fnt = item_pos.font()
            fnt.setBold(True)
            item_pos.setFont(fnt)
            if teks_pos == "-":
                item_pos.setToolTip("Kata kunci diisi manual (tidak ada peringkat).")
            elif teks_pos == "?":
                item_pos.setToolTip("Belum diuji. Klik Convert Link ke Keyword untuk mengetahui peringkatnya.")
            else:
                item_pos.setToolTip("\n".join(
                    f"{n}. {label_posisi(p) if p is not None or x is not None else '-'}  {k}"
                    for n, (k, x, p) in enumerate(zip(daftar_kata, idx_pakai, posisi_pakai), 1)))
            self.tabel_keyword.setItem(baris, H_PERINGKAT, item_pos)

            if daftar_kata:
                item_kw = item_wrap(teks_bernomor(daftar_kata))
                item_kw.setToolTip("\n".join(daftar_kata))
                self.tabel_keyword.setItem(baris, H_KEYWORD, item_kw)
            else:
                self.tabel_keyword.setItem(baris, H_KEYWORD, QTableWidgetItem("-"))

            if kandidat:
                tombol = QPushButton("Ganti ▼")
                # Padding lebih ramping & tinggi tetap agar tombol tampil penuh di dalam sel
                tombol.setStyleSheet("QPushButton { padding: 4px 12px; }")
                tombol.setFixedHeight(32)
                tombol.setMinimumWidth(max(tombol.sizeHint().width(), 96))
                tombol.clicked.connect(lambda _=False, l=link, k=kandidat: self._pilih_keyword(l, k))
                self.tabel_keyword.setCellWidget(baris, H_GANTI, bungkus_tengah(tombol))
            baris += 1
        self.tabel_keyword.resizeRowsToContents()

    def _pilih_keyword(self, link: str, kandidat: list) -> None:
        """Dialog centang: pilih satu atau beberapa keyword (urut peringkat terbaik).
        Hasilnya langsung mengisi kotak Kata Kunci di samping URL."""
        entri_json = muat_hasil_keyword().get(link) or {}
        posisi_list = entri_json.get("posisi") or []
        dipakai = next((e.daftar_kata for e in self._entri if e.url == link), [])
        dialog = DialogPilihKeyword(link, kandidat, posisi_list, dipakai, self)
        if dialog.exec() != QDialog.Accepted:
            return
        kata, indeks = dialog.hasil()
        self._simpan_pilihan(link, indeks)
        self._terapkan_kata_ke_link(link, kata)
        self._isi_tabel_keyword()

    def _terapkan_kata_ke_link(self, link: str, daftar: list) -> None:
        """Isi kata kunci SEMUA entri ber-link `link`, simpan, dan segarkan kotaknya."""
        teks = normalisasi_kata("\n".join(daftar))
        for e in self._entri:
            if e.url == link:
                e.kata = teks
        self._simpan()
        self._segarkan_kotak()

    def _simpan_pilihan(self, link: str, indeks: list) -> None:
        data = muat_hasil_keyword()
        if link not in data:
            return
        data[link]["terpilih"] = list(indeks)
        try:
            simpan_hasil_keyword(data)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Gagal Menyimpan Pilihan Keyword", str(e))

    def convert_semua(self) -> None:
        if self._sedang_konversi():
            return
        links = list(dict.fromkeys(e.url for e in self._entri if e.url))  # urutan tetap, tanpa duplikat
        if not links:
            QMessageBox.information(
                self, "Tidak Ada Link",
                "Tidak ada baris yang punya URL link untuk dikonversi.\n"
                "(Baris yang hanya berisi kata kunci tidak perlu dikonversi.)")
            return

        # Kata kunci yang diketik manual akan tergantikan hasil konversi -> konfirmasi
        data = muat_hasil_keyword()
        manual = 0
        for e in self._entri:
            kandidat = {k.lower() for k in ((data.get(e.url) or {}).get("keywords") or [])}
            if e.url and e.daftar_kata and any(k.lower() not in kandidat for k in e.daftar_kata):
                manual += 1
        if manual:
            if QMessageBox.question(
                self, "Timpa Kata Kunci Manual?",
                f"{manual} baris punya kata kunci yang Anda isi manual.\n"
                "Hasil konversi akan menggantikannya (jika konversi link itu berhasil).\n\n"
                "Lanjutkan Convert?"
            ) != QMessageBox.Yes:
                return

        try:
            jumlah_keyword = int(muat_config().get("jumlah_keyword", JUMLAH_KEYWORD))
        except (TypeError, ValueError):
            jumlah_keyword = JUMLAH_KEYWORD

        self._gagal.clear()
        self._set_tombol_konversi(False)
        self.progress_konversi.setVisible(True)
        self.progress_konversi.setRange(0, len(links))
        self.progress_konversi.setValue(0)
        self.label_ringkasan.setText(
            f"Mengonversi {len(links)} link ke keyword + menguji peringkatnya (bisa beberapa menit)...")
        logger.log(f"Konversi link ke keyword dimulai ({len(links)} link).", "proses")

        self._konversi_thread = KonversiLinkThread(links, jumlah_keyword)
        self._konversi_thread.status.connect(self._on_status_konversi)
        self._konversi_thread.progress.connect(self._on_progress_konversi)
        self._konversi_thread.selesai.connect(self._on_konversi_selesai)
        self._konversi_thread.error.connect(self._on_konversi_error)
        self._konversi_thread.start()

    def _sedang_konversi(self) -> bool:
        return bool((self._konversi_thread and self._konversi_thread.isRunning())
                    or (self._durasi_thread and self._durasi_thread.isRunning()))

    def _on_progress_konversi(self, done: int, total: int, hasil: dict) -> None:
        self.progress_konversi.setValue(done)
        link = hasil["link"]
        if hasil["status"] == "OK":
            data = muat_hasil_keyword()
            baru = hasil["keywords"]
            terpilih = [i for i in (hasil.get("terpilih") or [int(hasil.get("terbaik", 0))])
                        if 0 <= i < len(baru)] or [0]
            data[link] = {
                "judul": hasil["judul"],
                "channel": hasil["channel"],
                "keywords": baru,
                "posisi": hasil.get("posisi") or [],
                # Default: SEMUA keyword berperingkat #1 (bila tak ada #1: satu yang terbaik)
                "terpilih": terpilih,
            }
            try:
                simpan_hasil_keyword(data)
                # Judul & channel disimpan; ID Konten ditambah 2 kata judul
                konten_store.catat_konversi(link, hasil["judul"], hasil["channel"])
                # Kotak Kata Kunci di samping URL ikut berubah mengikuti hasil konversi
                self._terapkan_kata_ke_link(link, [baru[i] for i in terpilih])
                posisi = hasil.get("posisi") or [None] * len(baru)
                logger.log(f"Konversi OK ({done}/{total}): {link} -> {len(baru)} keyword, dipakai "
                           + "; ".join(f"{label_posisi(posisi[i])} {baru[i]}" for i in terpilih), "sukses")
            except Exception as e:  # noqa: BLE001
                self._gagal[link] = f"Gagal menyimpan hasil: {e}"
                logger.log(f"Konversi gagal simpan ({done}/{total}): {link} | {e}", "error")
        else:
            self._gagal[link] = hasil["error"] or "Gagal"
            logger.log(f"Konversi GAGAL ({done}/{total}): {link} | {hasil['error']}", "error")
        self._isi_tabel_keyword()

    def _on_status_konversi(self, teks: str) -> None:
        self.label_ringkasan.setText("Mengonversi: " + teks)

    def _on_konversi_selesai(self, hasil: list) -> None:
        self._set_tombol_konversi(True)
        self.progress_konversi.setVisible(False)
        self._segarkan_kotak()
        self._isi_tabel_keyword()
        gagal = len(self._gagal)
        ok = len(hasil) - gagal
        logger.log(f"Konversi selesai: {ok} berhasil, {gagal} gagal.", "info")
        ringkasan = f"Konversi selesai: {ok} berhasil, {gagal} gagal."
        if gagal:
            QMessageBox.warning(
                self, "Konversi Selesai",
                ringkasan + "\nLihat kolom Status & Log Aktivitas untuk link yang gagal."
            )
        else:
            QMessageBox.information(self, "Konversi Selesai", ringkasan)

    def _on_konversi_error(self, pesan: str) -> None:
        self._set_tombol_konversi(True)
        self.progress_konversi.setVisible(False)
        self.muat_ulang()
        QMessageBox.critical(self, "Konversi Gagal", pesan)

    # ── Convert Durasi: deteksi durasi asli konten ──
    def convert_durasi(self) -> None:
        if self._sedang_konversi():
            return
        # Satu video cukup dideteksi sekali walau linknya muncul beberapa kali
        per_konten: dict[str, str] = {}
        for e in self._entri:
            if e.url:
                per_konten.setdefault(konten_store.kunci_entri(e), e.url)
        links = list(per_konten.values())
        if not links:
            QMessageBox.information(self, "Tidak Ada Link", "Tidak ada baris yang punya URL link.")
            return
        meta = konten_store.muat_meta()
        diubah_manual = sum(1 for k in per_konten
                            if konten_store.info_konten(meta, k)["durasi_manual"])
        if diubah_manual and QMessageBox.question(
                self, "Timpa Durasi yang Diubah?",
                f"{diubah_manual} durasi pernah Anda ubah manual.\n"
                "Hasil deteksi (durasi asli konten) akan menggantikannya.\n\nLanjutkan?"
        ) != QMessageBox.Yes:
            return
        self._gagal_durasi.clear()
        self._set_tombol_konversi(False)
        self.progress_konversi.setVisible(True)
        self.progress_konversi.setRange(0, len(links))
        self.progress_konversi.setValue(0)
        self.label_ringkasan.setText(f"Mendeteksi durasi {len(links)} link (bisa beberapa menit)...")
        logger.log(f"Convert durasi dimulai ({len(links)} link).", "proses")
        self._durasi_thread = KonversiDurasiThread(links)
        self._durasi_thread.status.connect(lambda t: self.label_ringkasan.setText("Mendeteksi durasi: " + t))
        self._durasi_thread.progress.connect(self._on_progress_durasi)
        self._durasi_thread.selesai.connect(self._on_durasi_selesai)
        self._durasi_thread.error.connect(self._on_durasi_error)
        self._durasi_thread.start()

    def _on_progress_durasi(self, done: int, total: int, hasil: dict) -> None:
        self.progress_konversi.setValue(done)
        link = hasil["link"]
        if hasil["status"] == "OK":
            konten_store.set_durasi(konten_store.kunci_konten(link), hasil["durasi"], manual=False)
            logger.log(f"Durasi OK ({done}/{total}): {link} -> {format_input(hasil['durasi'])}", "sukses")
        else:
            self._gagal_durasi[link] = hasil["error"] or "Gagal"
            logger.log(f"Durasi GAGAL ({done}/{total}): {link} | {hasil['error']}", "error")
        self._segarkan_kotak()

    def _on_durasi_selesai(self, hasil: list) -> None:
        self._set_tombol_konversi(True)
        self.progress_konversi.setVisible(False)
        self._segarkan_kotak()
        gagal = len(self._gagal_durasi)
        ok = len(hasil) - gagal
        logger.log(f"Convert durasi selesai: {ok} berhasil, {gagal} gagal.", "info")
        ringkasan = f"Convert durasi selesai: {ok} berhasil, {gagal} gagal."
        if gagal:
            QMessageBox.warning(self, "Convert Durasi Selesai", ringkasan + "\nLihat Log Aktivitas untuk yang gagal.")
        else:
            QMessageBox.information(self, "Convert Durasi Selesai", ringkasan)

    def _on_durasi_error(self, pesan: str) -> None:
        self._set_tombol_konversi(True)
        self.progress_konversi.setVisible(False)
        self.muat_ulang()
        QMessageBox.critical(self, "Convert Durasi Gagal", pesan)

    def _set_tombol_konversi(self, aktif: bool) -> None:
        # Selama konversi, tombol yang mengubah daftar dimatikan agar data tidak bentrok.
        for t in self._tombol_aksi:
            t.setEnabled(aktif)

    def _filter_tabel(self, teks: str) -> None:
        teks = teks.lower().strip()
        for row, e in enumerate(self._entri):
            info = self._info(e)
            cocok = (not teks) or any(teks in x.lower() for x in (
                e.url, e.kata, info["id"], info["channel"], info["judul"]))
            self.tabel.setRowHidden(row, not cocok)
