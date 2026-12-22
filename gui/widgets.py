"""
Widget-widget reusable yang dipakai di beberapa halaman GUI
(agar tidak ada duplikasi kode antar halaman).
"""

from __future__ import annotations

import os
import re
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QFontDatabase, QGuiApplication, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLayout,
    QLineEdit,
    QMessageBox, QPlainTextEdit, QProgressBar, QSizePolicy, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from adb.durasi import (
    DURASI_MIN_DETIK, detik_ke_menit, format_input, format_terbaca, menit_ke_detik,
    parse_durasi,
)

WARNA_STATUS = {
    "Online": "#4CAF50",
    "Running": "#00BCD4",
    "Waiting": "#FFC107",
    "Offline": "#F44336",
    "Unauthorized": "#F44336",
}


class StatCard(QFrame):
    """Kartu ringkasan angka untuk Dashboard & Statistik."""

    def __init__(self, judul: str, nilai_awal: str = "0", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumHeight(90)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)

        self.label_nilai = QLabel(nilai_awal)
        self.label_nilai.setObjectName("statCardValue")

        self.label_judul = QLabel(judul)
        self.label_judul.setObjectName("statCardLabel")

        layout.addWidget(self.label_nilai)
        layout.addWidget(self.label_judul)
        layout.addStretch()

    def set_nilai(self, nilai) -> None:
        self.label_nilai.setText(str(nilai))


class StatusBadge(QLabel):
    """Label status berwarna (Online/Running/Waiting/Offline)."""

    def __init__(self, status: str = "Offline", parent=None):
        super().__init__(parent)
        self.set_status(status)

    def set_status(self, status: str) -> None:
        warna = WARNA_STATUS.get(status, "#9A9A9A")
        self.setText(f"  {status}  ")
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet(
            f"background-color: {warna}22; color: {warna}; "
            f"border: 1px solid {warna}; border-radius: 8px; "
            f"padding: 2px 8px; font-weight: 600;"
        )


# Warna & nama kelompok tahap pada kolom "Proses Saat Ini" halaman Otomasi.
# Satu warna = satu jenis kegiatan, jadi user cukup melihat warnanya.
WARNA_AKSI = {
    "buka": "#2196F3",        # biru   : membuka aplikasi / link
    "klik_cari": "#AB47BC",   # ungu   : mencari (ketuk kolom, ketik, enter)
    "ketik": "#AB47BC",
    "enter": "#AB47BC",
    "pilih": "#AB47BC",       # ungu   : memilih video dari hasil pencarian
    "tonton": "#4CAF50",      # hijau  : menonton
    "tutup": "#FF9800",       # oranye : menutup aplikasi
    "jeda": "#00BCD4",        # cyan   : jeda sebelum tontonan berikutnya
    "selesai": "#9A9A9A",     # abu    : selesai / menunggu
    "dihentikan": "#F44336",  # merah  : dihentikan
}
NAMA_FASE_AKSI = {
    "buka": "Membuka", "klik_cari": "Mencari", "ketik": "Mencari", "enter": "Mencari", "pilih": "Mencari",
    "tonton": "Menonton", "tutup": "Menutup", "jeda": "Jeda", "selesai": "Selesai", "dihentikan": "Dihentikan",
}


def rgba_hex(warna: str, alpha: float = 0.15) -> str:
    """'#RRGGBB' -> 'rgba(r, g, b, a)'. Stylesheet Qt membaca hex 8 digit
    sebagai #AARRGGBB, jadi '#RRGGBB22' menghasilkan warna yang meleset."""
    warna = warna.lstrip("#")
    r, g, b = int(warna[0:2], 16), int(warna[2:4], 16), int(warna[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"


def _mmss(detik: float) -> str:
    detik = max(0, int(detik))
    m, s = divmod(detik, 60)
    return f"{m:02d}:{s:02d}"


class AksiWidget(QWidget):
    """Tampilan jelas untuk satu device pada tabel Otomasi:

        [Langkah 2/6 · Mencari]                         ⏱ 00:08
        Mengetuk kolom pencarian
        ▓▓▓▓▓▓▓░░░░░░░░░   (progress tahap ini)
        Selanjutnya: Mengetik kata pencarian

    Warna mengikuti jenis kegiatan (lihat WARNA_AKSI).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._warna = ""
        self.setStyleSheet("QWidget { background: transparent; }")
        self.setMinimumHeight(86)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(3)

        baris_atas = QHBoxLayout()
        baris_atas.setSpacing(8)
        self.label_fase = QLabel("")
        self.label_fase.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self.label_hitung = QLabel("")
        self.label_hitung.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.label_hitung.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        baris_atas.addWidget(self.label_fase, alignment=Qt.AlignLeft)
        baris_atas.addStretch()
        baris_atas.addWidget(self.label_hitung)
        lay.addLayout(baris_atas)

        self.label_judul = QLabel("-")
        self.label_judul.setWordWrap(True)
        lay.addWidget(self.label_judul)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)

        self.label_berikut = QLabel("")
        self.label_berikut.setWordWrap(True)
        self.label_berikut.setStyleSheet("color: #9A9A9A; font-size: 9pt;")
        lay.addWidget(self.label_berikut)

    def _terapkan_warna(self, warna: str) -> None:
        if warna == self._warna:
            return
        self._warna = warna
        self.label_fase.setStyleSheet(
            f"background-color: {rgba_hex(warna)}; color: {warna}; border: 1px solid {warna}; "
            f"border-radius: 8px; padding: 1px 8px; font-weight: 600; font-size: 9pt;"
        )
        self.label_judul.setStyleSheet(f"color: {warna}; font-weight: 600; font-size: 9.75pt;")
        self.label_hitung.setStyleSheet(f"color: {warna}; font-weight: 700; font-size: 9.75pt;")
        self.bar.setStyleSheet(
            "QProgressBar { background-color: #2D2D30; border: none; border-radius: 3px; }"
            f"QProgressBar::chunk {{ background-color: {warna}; border-radius: 3px; }}"
        )

    def set_data(self, data: dict) -> None:
        kunci = data.get("aksi_kunci", "")
        warna = WARNA_AKSI.get(kunci, "#9A9A9A")
        self._terapkan_warna(warna)

        nama_fase = NAMA_FASE_AKSI.get(kunci, "")
        nomor, jumlah = data.get("aksi_nomor", 0), data.get("aksi_jumlah", 0)
        if nomor and jumlah:
            self.label_fase.setText(f"Langkah {nomor}/{jumlah} · {nama_fase}")
        else:
            self.label_fase.setText(nama_fase or "-")

        aksi = data.get("aksi", "-") or "-"
        self.label_judul.setText(aksi)

        selesai = kunci in ("selesai", "dihentikan") or not nomor
        if selesai:
            self.label_hitung.setText("")
            self.bar.setValue(100 if kunci == "selesai" else 0)
            self.label_berikut.setText("")
            return

        sisa = float(data.get("aksi_sisa_detik", 0) or 0)
        total = float(data.get("aksi_durasi_detik", 0) or 0)
        if not data.get("aksi_menunggu"):
            self.label_hitung.setText("⚙ Menjalankan…")
            self.bar.setValue(0)
        elif sisa > 0:
            self.label_hitung.setText(f"⏱ {_mmss(sisa)}")
            self.bar.setValue(int(((total - sisa) / total) * 100) if total > 0 else 0)
        elif total <= 0 and "otomatis" in aksi.lower():
            # Tahap yang menunggu otomatis (tanpa jeda tetap): lamanya tidak diketahui.
            self.label_hitung.setText("⏳ Menunggu otomatis…")
            self.bar.setValue(0)
        else:
            self.label_hitung.setText("⚙ Memproses…")
            self.bar.setValue(100)

        berikut = data.get("aksi_berikut", "")
        self.label_berikut.setText(f"Selanjutnya: {berikut}" if berikut else "")


class JudulHalaman(QWidget):
    """Header standar tiap halaman: judul besar + subjudul kecil."""

    def __init__(self, judul: str, subjudul: str = "", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(2)

        label_judul = QLabel(judul)
        label_judul.setObjectName("judulHalaman")
        layout.addWidget(label_judul)

        if subjudul:
            label_sub = QLabel(subjudul)
            label_sub.setObjectName("subtitle")
            layout.addWidget(label_sub)


class EditorTeksDialog(QDialog):
    """Dialog editor teks multibaris dengan tombol Simpan & Batal."""

    def __init__(self, judul: str, petunjuk: str, teks: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(judul)
        self.resize(760, 540)

        layout = QVBoxLayout(self)
        label = QLabel(petunjuk)
        label.setObjectName("subtitle")
        label.setWordWrap(True)
        layout.addWidget(label)

        self.editor = QPlainTextEdit()
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.editor.setPlainText(teks)
        layout.addWidget(self.editor, stretch=1)

        tombol = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        tombol.button(QDialogButtonBox.Save).setText("💾  Simpan")
        tombol.button(QDialogButtonBox.Cancel).setText("Batal")
        tombol.accepted.connect(self.accept)
        tombol.rejected.connect(self.reject)
        layout.addWidget(tombol)

    def teks(self) -> str:
        return self.editor.toPlainText()


def edit_file_teks(parent: QWidget, judul: str, petunjuk: str, path: str,
                   konfirmasi: Optional[Callable[[str], bool]] = None) -> bool:
    """Buka `path` di EditorTeksDialog dan tulis kembali bila disimpan.
    Mengembalikan True hanya jika file benar-benar tertulis. Error baca/tulis
    ditampilkan sebagai pesan; `konfirmasi(teks)` (opsional) bisa membatalkan."""
    teks_awal = ""
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                teks_awal = f.read()
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(parent, "Gagal Membaca File", f"{path}\n\n{e}")
            return False

    dialog = EditorTeksDialog(judul, petunjuk, teks_awal, parent)
    if dialog.exec() != QDialog.Accepted:
        return False

    teks = dialog.teks()
    if teks and not teks.endswith("\n"):
        teks += "\n"
    if konfirmasi is not None and not konfirmasi(teks):
        return False

    sementara = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(sementara, "w", encoding="utf-8") as f:
            f.write(teks)
        os.replace(sementara, path)
    except Exception as e:  # noqa: BLE001
        try:
            if os.path.exists(sementara):
                os.remove(sementara)
        except OSError:
            pass
        QMessageBox.critical(parent, "Gagal Menyimpan File", f"{path}\n\n{e}")
        return False
    return True


ZWSP = "\u200b"  # zero-width space: titik patah baris yang tidak terlihat


def teks_bisa_wrap(teks: str, maks_tanpa_patah: int = 18) -> str:
    """Sisipkan titik patah tak terlihat pada teks tanpa spasi (URL, IPv6,
    hostname panjang) agar sel tabel bisa membungkusnya ke baris baru alih-alih
    memotongnya. Hanya untuk TAMPILAN; simpan teks asli di Qt.UserRole."""
    hasil, run = [], 0
    for ch in teks:
        hasil.append(ch)
        run = 0 if ch.isspace() else run + 1
        if ch in "/.:-_?&=,;" or run >= maks_tanpa_patah:
            hasil.append(ZWSP)
            run = 0
    return "".join(hasil)


def item_wrap(teks: str) -> QTableWidgetItem:
    """QTableWidgetItem yang teksnya bisa di-wrap penuh; teks asli di UserRole."""
    item = QTableWidgetItem(teks_bisa_wrap(teks))
    item.setData(Qt.UserRole, teks)
    return item


def set_teks_item(item: QTableWidgetItem, teks: str) -> None:
    item.setText(teks_bisa_wrap(teks))
    item.setData(Qt.UserRole, teks)


def bungkus_tengah(widget: QWidget) -> QWidget:
    """Taruh widget (mis. badge) di tengah sel tanpa ikut melar saat baris tinggi."""
    wadah = QWidget()
    wadah.setObjectName("selTengah")
    wadah.setStyleSheet("QWidget#selTengah { background: transparent; }")
    lay = QHBoxLayout(wadah)
    lay.setContentsMargins(6, 4, 6, 4)
    lay.addWidget(widget, alignment=Qt.AlignCenter)
    return wadah


class BarProgresKecil(QWidget):
    """Progress bar ramping untuk sel tabel. QProgressBar yang langsung
    dipasang sebagai cellWidget ikut melar setinggi baris (jadi terlihat
    besar), sehingga dibungkus dan dipusatkan secara vertikal dengan tinggi
    tetap kecil."""

    TINGGI = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("QWidget { background: transparent; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 0)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(self.TINGGI)
        self.bar.setStyleSheet(
            "QProgressBar { font-size: 7.5pt; border-radius: 4px; }"
            "QProgressBar::chunk { border-radius: 3px; }"
        )
        lay.addWidget(self.bar, alignment=Qt.AlignVCenter)

    def set_nilai(self, persen: int, teks: str) -> None:
        self.bar.setValue(persen)
        self.bar.setFormat(teks)


class ProgresMetodeWidget(QWidget):
    """Sel kolom Progress di tabel Otomasi:

        Kata pencarian (Beranda)        <- metode pembukaan HP ini
        ▓▓▓▓▓▓▓░░░░░  45% · sisa 01:05  <- progress berjalan
    """

    TINGGI = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("QWidget { background: transparent; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.setSpacing(4)
        lay.addStretch()

        self.label_metode = QLabel("-")
        self.label_metode.setWordWrap(True)
        self.label_metode.setStyleSheet("color: #4FC3F7; font-size: 8.25pt; font-weight: 600;")
        lay.addWidget(self.label_metode)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(self.TINGGI)
        self.bar.setStyleSheet(
            "QProgressBar { font-size: 7.5pt; border-radius: 4px; }"
            "QProgressBar::chunk { border-radius: 3px; }"
        )
        lay.addWidget(self.bar)
        lay.addStretch()

    def set_nilai(self, persen: int, teks: str, metode: str = "") -> None:
        if metode and self.label_metode.text() != metode:
            self.label_metode.setText(metode)
        self.bar.setValue(persen)
        self.bar.setFormat(teks)


class TabelWrap(QTableWidget):
    """QTableWidget yang menampilkan teks sel SECARA PENUH: teks panjang
    di-wrap ke baris berikutnya (tidak dipotong dengan "..."), dan tinggi
    baris otomatis menyesuaikan isi, termasuk saat lebar jendela berubah."""

    def __init__(self, baris: int, kolom: int, parent=None):
        super().__init__(baris, kolom, parent)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.ElideNone)
        self.setVerticalScrollMode(QTableWidget.ScrollPerPixel)
        self.horizontalHeader().sectionResized.connect(self._jadwalkan_resize)
        self._resize_dijadwalkan = False

    def _jadwalkan_resize(self, *_args) -> None:
        # Dikumpulkan jadi satu panggilan supaya tidak berat saat banyak event.
        if self._resize_dijadwalkan:
            return
        self._resize_dijadwalkan = True
        QTimer.singleShot(0, self.sesuaikan_tinggi)

    def sesuaikan_tinggi(self) -> None:
        self._resize_dijadwalkan = False
        self.resizeRowsToContents()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._jadwalkan_resize()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._jadwalkan_resize()


class RodaMenggulirHalaman(QObject):
    """Dipasang pada kotak pilihan/angka di dalam area scroll: roda mouse / touchpad
    menggulir HALAMAN, tidak mengubah nilai kotak yang kebetulan berada di bawah kursor.
    Nilai tetap bisa diubah dengan klik atau keyboard."""

    def __init__(self, area_scroll):
        super().__init__(area_scroll)
        self._area = area_scroll

    def pasang(self, *widget) -> None:
        for w in widget:
            w.installEventFilter(self)
            w.setFocusPolicy(Qt.StrongFocus if w.focusPolicy() == Qt.WheelFocus else w.focusPolicy())

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Wheel:
            QApplication.sendEvent(self._area.viewport(), event)
            return True
        return False


class LebarProporsional(QObject):
    """Atur lebar kolom tabel supaya seimbang saat ukuran jendela berubah:
    kolom `tetap` memakai lebar pasti, kolom `bobot` membagi sisa ruang sesuai bobotnya
    (tidak kurang dari `minimal`). Kolom tersembunyi diabaikan. Bila ruang tidak cukup,
    tabel bisa digeser kiri-kanan."""

    def __init__(self, tabel: QTableWidget, tetap: dict, bobot: dict, minimal: dict):
        super().__init__(tabel)
        self._tabel, self._tetap, self._bobot, self._minimal = tabel, tetap, bobot, minimal
        self._sedang = False
        tabel.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        tabel.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        tabel.viewport().installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Resize:
            QTimer.singleShot(0, self.atur)
        return False

    def atur(self) -> None:
        if self._sedang:
            return
        self._sedang = True
        try:
            t = self._tabel
            lebar = {k: w for k, w in self._tetap.items() if not t.isColumnHidden(k)}
            for k, m in self._minimal.items():
                if not t.isColumnHidden(k):
                    lebar[k] = m
            sisa = t.viewport().width() - sum(lebar.values())
            aktif = {k: b for k, b in self._bobot.items() if not t.isColumnHidden(k)}
            total = sum(aktif.values())
            if sisa > 0 and total > 0:
                for k, b in aktif.items():
                    lebar[k] += int(sisa * b / total)
            for k, w in lebar.items():
                t.setColumnWidth(k, w)
        finally:
            self._sedang = False


class TabelSalin(TabelWrap):
    """TabelWrap yang menampilkan tombol 'Salin' kecil HANYA saat kursor berada di atas
    sel link (kolom `kolom_salin`). Teks yang disalin = teks asli sel (UserRole)."""

    def __init__(self, baris: int, kolom: int, kolom_salin: tuple = (), parent=None):
        super().__init__(baris, kolom, parent)
        self._kolom_salin = tuple(kolom_salin)
        self._teks_salin = ""
        self._sel_aktif = None   # (baris, kolom) sel yang sedang di bawah kursor
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self._tombol_salin = QToolButton(self.viewport())
        self._tombol_salin.setText("📋 Salin")
        self._tombol_salin.setCursor(Qt.PointingHandCursor)
        self._tombol_salin.setStyleSheet(
            "QToolButton { background: #00BCD4; color: #101010; border: none; border-radius: 4px;"
            " padding: 2px 8px; font-size: 8.25pt; font-weight: 600; }"
            "QToolButton:hover { background: #26C6DA; }")
        self._tombol_salin.hide()
        self._tombol_salin.clicked.connect(self._salin)
        self._tombol_salin.installEventFilter(self)
        self.verticalScrollBar().valueChanged.connect(lambda *_: self._sembunyikan())
        self.horizontalScrollBar().valueChanged.connect(lambda *_: self._sembunyikan())

    def _teks_sel(self, baris: int, kolom: int) -> str:
        item = self.item(baris, kolom)
        if item is None:
            return ""
        teks = item.data(Qt.UserRole)
        teks = item.text().replace(ZWSP, "") if teks is None else str(teks)
        return teks.strip()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        idx = self.indexAt(event.position().toPoint())
        if not idx.isValid() or idx.column() not in self._kolom_salin:
            self._sembunyikan()
            return
        teks = self._teks_sel(idx.row(), idx.column())
        if not teks:
            self._sembunyikan()
            return
        self._sel_aktif = (idx.row(), idx.column())
        self._teks_salin = teks
        rect = self.visualRect(idx)
        self._tombol_salin.setText("📋 Salin")
        self._tombol_salin.adjustSize()
        self._tombol_salin.move(max(rect.left(), rect.right() - self._tombol_salin.width() - 4),
                                rect.top() + 4)
        self._tombol_salin.show()
        self._tombol_salin.raise_()

    def viewportEvent(self, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Leave:
            QTimer.singleShot(60, self._sembunyikan_jika_keluar)
        return super().viewportEvent(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._tombol_salin and event.type() == QEvent.Leave:
            QTimer.singleShot(60, self._sembunyikan_jika_keluar)
        return super().eventFilter(obj, event)

    def _sembunyikan_jika_keluar(self) -> None:
        """Sembunyikan bila kursor tidak lagi di atas sel link maupun tombolnya."""
        pos = self.viewport().mapFromGlobal(QCursor.pos())
        if self._tombol_salin.geometry().contains(pos):
            return
        if self._sel_aktif is not None:
            idx = self.model().index(*self._sel_aktif)
            if idx.isValid() and self.visualRect(idx).contains(pos):
                return
        self._sembunyikan()

    def _sembunyikan(self) -> None:
        self._sel_aktif = None
        self._tombol_salin.hide()

    def _salin(self) -> None:
        QGuiApplication.clipboard().setText(self._teks_salin)
        self._tombol_salin.setText("✓ Tersalin")
        self._tombol_salin.adjustSize()


class KotakKata(QPlainTextEdit):
    """Kotak isian beberapa kata kunci: satu kata kunci per baris (Enter = baris baru).
    Bila ada 2 kata kunci atau lebih, tiap baris diberi nomor 1., 2., ... Perubahan
    disimpan saat fokus keluar dari kotak (sinyal `selesai`)."""

    selesai = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.setStyleSheet("QPlainTextEdit:focus { border: 1px solid #00BCD4; }")
        self._awal = ""

    def set_daftar(self, daftar: list) -> None:
        teks = teks_bernomor(daftar)
        if self.toPlainText() != teks:
            self.setPlainText(teks)
        self._awal = teks

    def daftar(self) -> list:
        """Kata kunci dari isi kotak (nomor di awal baris dibuang)."""
        hasil = []
        for baris in self.toPlainText().split("\n"):
            k = _POLA_NOMOR.sub("", baris)
            k = " ".join(k.split())
            if k:
                hasil.append(k)
        return hasil

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        if self.toPlainText() != self._awal:
            self.selesai.emit()


_POLA_NOMOR = re.compile(r"^\s*\d{1,3}\.\s+")


def teks_bernomor(daftar: list) -> str:
    """['a', 'b'] -> '1. a\n2. b'. Satu kata kunci saja tampil tanpa nomor."""
    daftar = [str(k) for k in daftar if str(k).strip()]
    if len(daftar) <= 1:
        return "\n".join(daftar)
    return "\n".join(f"{i}. {k}" for i, k in enumerate(daftar, 1))


class FlowLayout(QLayout):
    """Layout yang memindahkan widget ke baris baru bila lebar tidak cukup,
    sehingga deretan tombol tidak pernah terpotong/tertimpa."""

    def __init__(self, parent=None, jarak: int = 8):
        super().__init__(parent)
        self._items = []
        self._jarak = jarak
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, lebar: int) -> int:  # noqa: N802
        return self._atur(QRect(0, 0, lebar, 0), hanya_hitung=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._atur(rect, hanya_hitung=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        ukuran = QSize()
        for item in self._items:
            ukuran = ukuran.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return ukuran + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _atur(self, rect: QRect, hanya_hitung: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, tinggi_baris = area.x(), area.y(), 0
        for item in self._items:
            w = item.sizeHint()
            x_berikut = x + w.width() + self._jarak
            if x_berikut - self._jarak > area.right() + 1 and tinggi_baris > 0:
                x = area.x()
                y += tinggi_baris + self._jarak
                x_berikut = x + w.width() + self._jarak
                tinggi_baris = 0
            if not hanya_hitung:
                item.setGeometry(QRect(QPoint(x, y), w))
            x = x_berikut
            tinggi_baris = max(tinggi_baris, w.height())
        return y + tinggi_baris - rect.y() + m.bottom()


def baris_tombol(*tombol: QWidget) -> QWidget:
    """Bungkus beberapa tombol dalam FlowLayout. Lebar tiap tombol dipatok
    sebesar teksnya, jadi tulisan tombol selalu terlihat penuh."""
    wadah = QWidget()
    wadah.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
    layout = FlowLayout(wadah)
    for t in tombol:
        t.setMinimumWidth(t.sizeHint().width())
        layout.addWidget(t)
    return wadah


class InputDurasi(QWidget):
    """Isian durasi format "Menit,Detik" (mis. 0,30 = 30 detik; 2,15 = 2 menit
    15 detik; 3 = 3 menit) dengan keterangan langsung di sebelahnya, supaya
    pengguna tidak salah mengira desimal menit (0,30 menit = 18 detik)."""

    def __init__(self, menit_awal: float = 3.0, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.kotak = QLineEdit()
        self.kotak.setFixedWidth(110)
        self.kotak.setPlaceholderText("menit,detik")
        self.kotak.setValidator(QRegularExpressionValidator(r"[0-9]{0,3}[,.:]?[0-9]{0,2}", self))
        self.kotak.setToolTip(
            "Format Menit,Detik.\n0,30 = 30 detik\n1,15 = 1 menit 15 detik\n3 = 3 menit")
        self.label = QLabel("")
        self.label.setObjectName("subtitle")
        lay.addWidget(self.kotak)
        lay.addWidget(self.label, stretch=1)
        self.kotak.textChanged.connect(self._perbarui_label)
        self.set_menit(menit_awal)

    def _perbarui_label(self, *_args) -> None:
        total = parse_durasi(self.kotak.text())
        if total is None:
            self.label.setText(f"⚠ Format menit,detik (detik 00–59, minimal 0,{DURASI_MIN_DETIK:02d})")
            self.label.setStyleSheet("color: #FFC107;")
        else:
            self.label.setText(f"= {format_terbaca(total)}")
            self.label.setStyleSheet("")

    def set_menit(self, menit: float) -> None:
        """Isi dari nilai `durasi_menit` di config (desimal menit)."""
        try:
            detik = menit_ke_detik(float(menit))
        except (TypeError, ValueError):
            detik = 180.0
        self.kotak.setText(format_input(detik))

    def valid(self) -> bool:
        return parse_durasi(self.kotak.text()) is not None

    def detik(self) -> int | None:
        return parse_durasi(self.kotak.text())

    def menit(self) -> float | None:
        """Nilai untuk disimpan/dipakai sebagai durasi_menit (None bila tidak valid)."""
        total = self.detik()
        return None if total is None else detik_ke_menit(total)

    def periksa(self, parent: QWidget | None = None) -> bool:
        """True bila valid; kalau tidak, tampilkan pesan & fokus ke isian."""
        if self.valid():
            return True
        QMessageBox.warning(
            parent or self, "Durasi Tidak Valid",
            "Isi durasi dengan format Menit,Detik.\n\n"
            "Contoh:  0,30 = 30 detik   |   1,15 = 1 menit 15 detik   |   3 = 3 menit\n"
            f"Detik harus 00–59 dan durasi minimal 0,{DURASI_MIN_DETIK:02d}.")
        self.kotak.setFocus()
        return False
