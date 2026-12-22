"""
Halaman Statistik
====================
Menampilkan card: Total Visit, Sukses, Gagal, Putaran, dan Visit per Menit.
Data diambil dari class Statistik (AutomationEngine), disimpan permanen di
data/statistik.json dan hanya direset lewat tombol "Reset Statistik".
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QPushButton,
    QScrollArea, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout, QWidget,
)

from adb import konten_store, statistik_export
from adb.automation import AutomationEngine
from adb.statistik_export import format_durasi, teks_alasan
from gui.widgets import JudulHalaman, StatCard

BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def format_tanggal(dt: datetime) -> str:
    return f"{dt.day:02d} {BULAN[dt.month - 1]} {dt.year}"


def format_rata_durasi(detik: float) -> str:
    """Rata-rata durasi satu visit, contoh: '2 mnt 24 dtk'. Belum ada data -> '-'."""
    if detik <= 0:
        return "-"
    total = int(round(detik))
    menit, sisa = divmod(total, 60)
    if menit == 0:
        return f"{sisa} dtk"
    return f"{menit} mnt {sisa:02d} dtk"


def ke_qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def dari_qdate(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


def buat_edit_tanggal(awal: date) -> QDateEdit:
    e = QDateEdit(ke_qdate(awal))
    e.setCalendarPopup(True)
    e.setDisplayFormat("dd/MM/yyyy")
    return e


class DialogHapusData(QDialog):
    """Pilih rentang tanggal data statistik yang akan dihapus, dengan pratinjau jumlahnya."""

    def __init__(self, statistik, dari: date, sampai: date, parent=None):
        super().__init__(parent)
        self.statistik = statistik
        self.setWindowTitle("Hapus Data Statistik")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Pilih rentang tanggal data yang ingin dihapus (inklusif):"))
        form = QFormLayout()
        self.edit_dari = buat_edit_tanggal(dari)
        self.edit_sampai = buat_edit_tanggal(sampai)
        form.addRow("Dari tanggal:", self.edit_dari)
        form.addRow("Sampai tanggal:", self.edit_sampai)
        layout.addLayout(form)
        self.label_pratinjau = QLabel("")
        self.label_pratinjau.setWordWrap(True)
        layout.addWidget(self.label_pratinjau)
        catatan = QLabel("Data yang dihapus tidak bisa dikembalikan. Total, per device, dan grafik ikut "
                         "berkurang. Data lama yang belum tercatat per tanggal tidak ikut terhapus.")
        catatan.setObjectName("subtitle")
        catatan.setWordWrap(True)
        layout.addWidget(catatan)
        tombol = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        tombol.button(QDialogButtonBox.Ok).setText("Hapus")
        tombol.accepted.connect(self.accept)
        tombol.rejected.connect(self.reject)
        layout.addWidget(tombol)
        self.edit_dari.dateChanged.connect(self._perbarui)
        self.edit_sampai.dateChanged.connect(self._perbarui)
        self._perbarui()

    def rentang(self) -> tuple:
        dari, sampai = dari_qdate(self.edit_dari.date()), dari_qdate(self.edit_sampai.date())
        return (dari, sampai) if dari <= sampai else (sampai, dari)

    def _perbarui(self, *_args) -> None:
        dari, sampai = self.rentang()
        pr = self.statistik.pratinjau_hapus(dari, sampai)
        if pr["hari"] == 0:
            self.label_pratinjau.setText("Tidak ada data pada rentang ini.")
        else:
            self.label_pratinjau.setText(
                f"Akan dihapus: <b>{pr['hari']} hari</b> data — {pr['visit']} visit "
                f"({pr['sukses']} sukses, {pr['gagal']} gagal), {pr['putaran']} putaran.")


class GrafikHarian(QWidget):
    """Grafik batang visit per tanggal. Di bawah tiap batang tertulis tanggal
    dan di sampingnya jumlah visit hari itu. Arahkan kursor ke sebuah tanggal
    untuk melihat detail (total visit, sukses, gagal, putaran, visit/menit)."""

    LEBAR_MIN_KOLOM = 62

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: list[dict] = []
        self._hover = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(220)

    def set_data(self, data: list[dict]) -> None:
        self._data = data
        self.setMinimumWidth(max(1, len(data)) * self.LEBAR_MIN_KOLOM + 60)
        self.update()

    # ── geometri ──
    def _area_plot(self) -> QRectF:
        return QRectF(44, 14, max(10, self.width() - 56), max(10, self.height() - 14 - 40))

    def _kolom_di(self, x: float) -> int:
        area = self._area_plot()
        n = len(self._data)
        if n == 0 or x < area.left() or x > area.right():
            return -1
        return min(n - 1, int((x - area.left()) / (area.width() / n)))

    # ── mouse ──
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        idx = self._kolom_di(event.position().x())
        if idx != self._hover:
            self._hover = idx
            self.update()
        if idx >= 0:
            d = self._data[idx]
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"<b>{d['label_panjang']}</b><br>"
                f"Total Visit: {d['total']}<br>"
                f"Sukses: {d['sukses']}<br>"
                f"Gagal: {d['gagal']}<br>"
                f"Putaran: {d['putaran']}<br>"
                f"Visit per Menit: {d['vpm']:.1f}<br>"
                f"Rata-rata Durasi / Visit: {d['rata_durasi']}<br>"
                f"Lama Aktif: {d['lama_aktif']}"
                + (f"<br>Alasan gagal: {d['alasan_teks']}" if d.get("alasan_teks") else ""),
                self,
            )
        else:
            QToolTip.hideText()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = -1
        QToolTip.hideText()
        self.update()

    # ── gambar ──
    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        area = self._area_plot()
        teks = QColor("#A0A0A0")
        garis = QColor("#333333")
        font = QFont(self.font())
        font.setPointSize(8)
        p.setFont(font)

        if not self._data:
            p.setPen(teks)
            p.drawText(self.rect(), Qt.AlignCenter, "Belum ada data")
            return

        maks = max(1, max(d["total"] for d in self._data))
        # Skala sumbu Y dibulatkan agar angkanya enak dibaca.
        langkah_kasar = maks / 4
        besar = 10 ** (len(str(int(max(1, langkah_kasar)))) - 1)
        langkah = max(1, int(-(-langkah_kasar // besar) * besar))
        puncak = langkah * 4
        if puncak < maks:
            puncak = langkah * 5

        # grid + label Y
        for i in range(0, int(puncak // langkah) + 1):
            nilai = i * langkah
            y = area.bottom() - (nilai / puncak) * area.height()
            p.setPen(QPen(garis, 1))
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            p.setPen(teks)
            p.drawText(QRectF(0, y - 8, area.left() - 6, 16), Qt.AlignRight | Qt.AlignVCenter, str(nilai))

        n = len(self._data)
        lebar_kol = area.width() / n
        lebar_batang = min(40.0, lebar_kol * 0.6)
        fm = QFontMetrics(font)
        for i, d in enumerate(self._data):
            x_tengah = area.left() + lebar_kol * (i + 0.5)
            tinggi_total = (d["total"] / puncak) * area.height()
            tinggi_gagal = (d["gagal"] / puncak) * area.height()
            x0 = x_tengah - lebar_batang / 2
            if i == self._hover:
                p.fillRect(QRectF(area.left() + lebar_kol * i, area.top(), lebar_kol, area.height()),
                           QColor(255, 255, 255, 18))
            # sukses (cyan) di bawah, gagal (merah) di atas
            if d["total"] > 0:
                p.fillRect(QRectF(x0, area.bottom() - tinggi_total, lebar_batang, tinggi_total - tinggi_gagal),
                           QColor("#00BCD4"))
                if tinggi_gagal > 0:
                    p.fillRect(QRectF(x0, area.bottom() - tinggi_gagal, lebar_batang, tinggi_gagal),
                               QColor("#F44336"))
            # label bawah: tanggal + (di sampingnya) jumlah visit
            p.setPen(QColor("#FFFFFF") if i == self._hover else teks)
            label = f"{d['label_pendek']} · {d['total']}"
            if fm.horizontalAdvance(label) <= lebar_kol - 4:
                p.drawText(QRectF(area.left() + lebar_kol * i, area.bottom() + 6, lebar_kol, 16),
                           Qt.AlignCenter, label)
            else:
                p.save()
                p.translate(x_tengah + fm.height() / 2 - 2, area.bottom() + 6)
                p.rotate(45)
                p.drawText(QPointF(0, 0), label)
                p.restore()
        p.end()


class TabelChannel(QTableWidget):
    """Tabel Channel dengan lebar kolom yang rapi: tiap kolom minimal selebar judulnya
    (tidak ada judul terpotong), kolom Nama Channel & ID Konten memakai sisa ruang bila
    ada. Bila ruang tidak cukup, tabel bisa digeser ke kiri/kanan."""

    LEBAR_DASAR = {0: 56, 1: 170, 2: 120, 3: 150, 4: 220, 5: 100, 6: 80, 7: 80, 8: 190}
    BOBOT_SISA = {1: 1.0, 4: 1.4}   # kolom yang diberi sisa ruang, dan porsinya

    def __init__(self, kolom: list, parent=None):
        super().__init__(0, len(kolom), parent)
        self.setHorizontalHeaderLabels(kolom)
        self.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        cab = self.horizontalHeader()
        cab.setSectionResizeMode(QHeaderView.Fixed)
        cab.setStretchLastSection(False)
        self._mengatur = False
        self.atur_lebar()

    def atur_lebar(self) -> None:
        if self._mengatur:
            return
        self._mengatur = True
        try:
            fm = self.horizontalHeader().fontMetrics()
            lebar = {}
            for k in range(self.columnCount()):
                judul = self.horizontalHeaderItem(k).text() if self.horizontalHeaderItem(k) else ""
                lebar[k] = max(self.LEBAR_DASAR.get(k, 100), fm.horizontalAdvance(judul) + 32)
            sisa = self.viewport().width() - sum(lebar.values())
            if sisa > 0:
                total_bobot = sum(self.BOBOT_SISA.values())
                for k, bobot in self.BOBOT_SISA.items():
                    lebar[k] += int(sisa * bobot / total_bobot)
            for k, w in lebar.items():
                self.setColumnWidth(k, w)
        finally:
            self._mengatur = False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.atur_lebar()


class StatisticsPage(QWidget):
    def __init__(self, automation: AutomationEngine, parent=None):
        super().__init__(parent)
        self.automation = automation
        self._semua = True            # True = tampilkan seluruh data (otomatis sampai hari ini)
        self._cache_tabel = None      # isi tabel terakhir, supaya tidak dibangun ulang tiap detik
        self._cache_tabel_link = None  # idem untuk tabel peringkat konten
        self._cache_tabel_channel = None  # idem untuk tabel channel
        self._resolver = konten_store.ResolverKonten()   # kunci statistik -> ID Konten & channel

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        layout.addWidget(JudulHalaman("Statistik"))

        # ── Keterangan periode data + tombol reset ──
        kartu_periode = QFrame()
        kartu_periode.setObjectName("card")
        baris_periode = QHBoxLayout(kartu_periode)
        baris_periode.setContentsMargins(16, 10, 16, 10)
        self.label_periode = QLabel("")
        self.label_periode.setTextFormat(Qt.RichText)
        self.label_periode.setWordWrap(True)
        baris_periode.addWidget(self.label_periode, stretch=1)
        self.btn_reset = QPushButton("🗑  Reset Statistik")
        self.btn_reset.clicked.connect(self.reset_statistik)
        baris_periode.addWidget(self.btn_reset)
        layout.addWidget(kartu_periode)

        # ── Filter tanggal (kalender) + hapus data + ekspor ──
        baris_filter = QHBoxLayout()
        baris_filter.setSpacing(8)
        baris_filter.addWidget(QLabel("📅  Tampilkan:"))
        hari_ini = date.today()
        self.edit_dari = buat_edit_tanggal(hari_ini)
        self.edit_sampai = buat_edit_tanggal(hari_ini)
        baris_filter.addWidget(self.edit_dari)
        baris_filter.addWidget(QLabel("s/d"))
        baris_filter.addWidget(self.edit_sampai)
        # Lebarkan kotak tanggal supaya tahun (2026) tampil penuh, tidak terpotong.
        self.edit_dari.setMinimumWidth(150)
        self.edit_sampai.setMinimumWidth(150)
        self.edit_dari.dateChanged.connect(self._tanggal_diubah)
        self.edit_sampai.dateChanged.connect(self._tanggal_diubah)
        for teks, fungsi in (("Hari ini", lambda: self._pilih_cepat(0)),
                             ("7 Hari", lambda: self._pilih_cepat(6)),
                             ("30 Hari", lambda: self._pilih_cepat(29)),
                             ("Semua", self._pilih_semua)):
            b = QPushButton(teks)
            b.setStyleSheet("padding: 8px 10px;")  # sedikit lebih ramping agar muat di layar
            b.clicked.connect(fungsi)
            baris_filter.addWidget(b)
        baris_filter.addStretch()
        self.btn_hapus_data = QPushButton("🗑  Hapus Data...")
        self.btn_hapus_data.setToolTip("Hapus data statistik pada rentang tanggal tertentu")
        self.btn_hapus_data.clicked.connect(self.hapus_data)
        baris_filter.addWidget(self.btn_hapus_data)
        self.btn_ekspor = QPushButton("📤  Ekspor")
        menu = QMenu(self.btn_ekspor)
        menu.addAction("Excel (.xlsx)", lambda: self.ekspor("xlsx"))
        menu.addAction("CSV (.csv)", lambda: self.ekspor("csv"))
        self.btn_ekspor.setMenu(menu)
        baris_filter.addWidget(self.btn_ekspor)
        layout.addLayout(baris_filter)

        grid = QGridLayout()
        grid.setSpacing(8)
        self.card_total_visit = StatCard("Total Visit")
        self.card_sukses = StatCard("Sukses")
        self.card_gagal = StatCard("Gagal")
        self.card_putaran = StatCard("Putaran")
        self.card_visit_per_menit = StatCard("Visit per Menit")
        # Lama otomasi benar-benar berjalan (beda dengan "Lama Program Berjalan" di Dashboard).
        self.card_lama_aktif = StatCard("Lama Aktif")

        for i, kartu in enumerate([
            self.card_total_visit, self.card_sukses, self.card_gagal,
            self.card_putaran, self.card_visit_per_menit, self.card_lama_aktif,
        ]):
            # Kartu dibuat kecil/ringkas supaya ruang untuk grafik lebih luas.
            kartu.setMinimumHeight(0)
            kartu.setMaximumHeight(58)
            kartu.layout().setContentsMargins(10, 6, 10, 6)
            kartu.layout().setSpacing(0)
            kartu.label_nilai.setStyleSheet("font-size: 12pt;")
            kartu.label_judul.setStyleSheet("font-size: 7.5pt;")
            grid.addWidget(kartu, 0, i)
        layout.addLayout(grid)

        # ── Grafik harian (per tanggal) ──
        self.grafik = GrafikHarian()
        area_grafik = QScrollArea()
        area_grafik.setWidgetResizable(True)
        area_grafik.setFrameShape(QFrame.NoFrame)
        area_grafik.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area_grafik.setWidget(self.grafik)
        self.area_grafik = area_grafik
        layout.addWidget(area_grafik, stretch=3)

        self.tabel_per_device = QTableWidget(0, 6)
        self.tabel_per_device.setHorizontalHeaderLabels(
            ["No", "Device", "Sukses", "Gagal", "Total", "Rata-rata Durasi / Visit"])
        cab = self.tabel_per_device.horizontalHeader()
        cab.setSectionResizeMode(0, QHeaderView.Fixed)
        self.tabel_per_device.setColumnWidth(0, 70)
        # Kolom Device dibuat lebar (mengisi sisa ruang) supaya serial device terlihat utuh.
        cab.setSectionResizeMode(1, QHeaderView.Stretch)
        for kolom in (2, 3, 4):
            cab.setSectionResizeMode(kolom, QHeaderView.Fixed)
            self.tabel_per_device.setColumnWidth(kolom, 110)
        cab.setSectionResizeMode(5, QHeaderView.Fixed)
        self.tabel_per_device.setColumnWidth(5, 240)
        self.tabel_per_device.verticalHeader().setVisible(False)
        self.tabel_per_device.setEditTriggers(QTableWidget.NoEditTriggers)
        # Dropdown: klik untuk membuka tabel per device (besar & jelas, grafik
        # disembunyikan sementara), klik lagi untuk menutup dan kembali ke grafik.
        self.tabel_per_device.setStyleSheet("font-size: 12pt;")
        self.tabel_per_device.verticalHeader().setDefaultSectionSize(40)
        self.tabel_per_device.setVisible(False)
        self.btn_per_device = QPushButton("▶  Sukses && Gagal per Device")
        self.btn_per_device.setCheckable(True)
        self.btn_per_device.setStyleSheet("text-align: left; padding: 8px 12px;")
        self.btn_per_device.toggled.connect(self._toggle_per_device)

        # Dropdown ke-2 (di samping dropdown per device): peringkat link paling sering dikunjungi.
        self.tabel_link = QTableWidget(0, 5)
        self.tabel_link.setHorizontalHeaderLabels(["Peringkat", "ID Konten", "Dikunjungi", "Sukses", "Gagal"])
        cab_link = self.tabel_link.horizontalHeader()
        cab_link.setSectionResizeMode(0, QHeaderView.Fixed)
        cab_link.setSectionResizeMode(1, QHeaderView.Stretch)
        for kolom in (2, 3, 4):
            cab_link.setSectionResizeMode(kolom, QHeaderView.Fixed)
        self.tabel_link.setColumnWidth(0, 125)
        self.tabel_link.setColumnWidth(2, 120)
        self.tabel_link.setColumnWidth(3, 110)
        self.tabel_link.setColumnWidth(4, 110)
        self.tabel_link.verticalHeader().setVisible(False)
        self.tabel_link.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel_link.setStyleSheet("font-size: 12pt;")
        self.tabel_link.verticalHeader().setDefaultSectionSize(40)
        self.tabel_link.setVisible(False)
        self.btn_link = QPushButton("▶  ID Konten Paling Sering Dikunjungi")
        self.btn_link.setCheckable(True)
        self.btn_link.setStyleSheet("text-align: left; padding: 8px 12px;")
        self.btn_link.toggled.connect(self._toggle_link)

        # Dropdown ke-3: nama channel, berisi ID Konten miliknya (sel channel digabung).
        KOLOM_CHANNEL = ["No", "Nama Channel", "Total Channel", "Rata-rata Channel", "ID Konten",
                         "Dikunjungi", "Sukses", "Gagal", "Rata-rata Durasi / Visit"]
        self.tabel_channel = TabelChannel(KOLOM_CHANNEL)
        self.tabel_channel.verticalHeader().setVisible(False)
        self.tabel_channel.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel_channel.setSelectionMode(QTableWidget.NoSelection)
        self.tabel_channel.setStyleSheet("font-size: 12pt;")
        self.tabel_channel.verticalHeader().setDefaultSectionSize(40)
        self.tabel_channel.setVisible(False)
        self.btn_channel = QPushButton("▶  Channel")
        self.btn_channel.setCheckable(True)
        self.btn_channel.setStyleSheet("text-align: left; padding: 8px 12px;")
        self.btn_channel.toggled.connect(self._toggle_channel)

        baris_dropdown = QHBoxLayout()
        baris_dropdown.setSpacing(8)
        baris_dropdown.addWidget(self.btn_per_device, stretch=1)
        baris_dropdown.addWidget(self.btn_link, stretch=1)
        baris_dropdown.addWidget(self.btn_channel, stretch=1)
        layout.addLayout(baris_dropdown)
        layout.addWidget(self.tabel_per_device, stretch=3)
        layout.addWidget(self.tabel_link, stretch=3)
        layout.addWidget(self.tabel_channel, stretch=3)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

        self.refresh()

    # ── Filter tanggal ──
    def _rentang(self) -> tuple:
        """(dari, sampai) yang sedang ditampilkan, dibatasi dari tanggal mulai data s/d hari ini."""
        stat = self.automation.statistik
        mulai, hari_ini = stat.tanggal_mulai.date(), date.today()
        if self._semua:
            return mulai, hari_ini
        dari, sampai = dari_qdate(self.edit_dari.date()), dari_qdate(self.edit_sampai.date())
        dari, sampai = max(dari, mulai), min(sampai, hari_ini)
        if dari > sampai:
            dari = sampai
        return dari, sampai

    def _set_edit(self, dari: date, sampai: date) -> None:
        for edit, nilai in ((self.edit_dari, dari), (self.edit_sampai, sampai)):
            edit.blockSignals(True)
            if edit.date() != ke_qdate(nilai):
                edit.setDate(ke_qdate(nilai))
            edit.blockSignals(False)

    def _tanggal_diubah(self, *_args) -> None:
        """User memilih tanggal lewat kalender."""
        self._semua = False
        dari, sampai = dari_qdate(self.edit_dari.date()), dari_qdate(self.edit_sampai.date())
        if dari > sampai:  # urutan terbalik -> samakan sisi yang lain
            if self.sender() is self.edit_dari:
                self._set_edit(dari, dari)
            else:
                self._set_edit(sampai, sampai)
        self.refresh()

    def _pilih_cepat(self, mundur_hari: int) -> None:
        hari_ini = date.today()
        self._semua = False
        self._set_edit(hari_ini - timedelta(days=mundur_hari), hari_ini)
        self.refresh()

    def _pilih_semua(self) -> None:
        self._semua = True
        self.refresh()

    # ── Aksi ──
    def reset_statistik(self) -> None:
        """Kosongkan statistik & mulai pencatatan baru (misal tiap awal bulan)."""
        if self.automation.sedang_berjalan:
            QMessageBox.warning(
                self, "Automation Berjalan",
                "Statistik tidak bisa di-reset saat automation sedang berjalan.\n"
                "Hentikan automation terlebih dahulu."
            )
            return
        stat = self.automation.statistik
        konfirmasi = QMessageBox.question(
            self, "Reset Statistik",
            f"Hapus semua data statistik ({stat.total_sukses + stat.total_gagal} visit, "
            f"sejak {format_tanggal(stat.tanggal_mulai)}) dan mulai pencatatan baru dari hari ini?\n\n"
            "Data yang dihapus tidak bisa dikembalikan."
        )
        if konfirmasi != QMessageBox.Yes:
            return
        stat.reset()
        self._semua = True
        self.refresh()

    def hapus_data(self) -> None:
        """Hapus data statistik pada rentang tanggal pilihan user."""
        if self.automation.sedang_berjalan:
            QMessageBox.warning(
                self, "Automation Berjalan",
                "Data statistik tidak bisa dihapus saat automation sedang berjalan.\n"
                "Hentikan automation terlebih dahulu."
            )
            return
        stat = self.automation.statistik
        dari, sampai = self._rentang()
        dialog = DialogHapusData(stat, dari, sampai, self)
        if dialog.exec() != QDialog.Accepted:
            return
        dari, sampai = dialog.rentang()
        pr = stat.pratinjau_hapus(dari, sampai)
        if pr["hari"] == 0:
            QMessageBox.information(self, "Hapus Data", "Tidak ada data pada rentang tanggal itu.")
            return
        konfirmasi = QMessageBox.question(
            self, "Hapus Data Statistik",
            f"Hapus data {format_tanggal(datetime(dari.year, dari.month, dari.day))} s/d "
            f"{format_tanggal(datetime(sampai.year, sampai.month, sampai.day))}?\n\n"
            f"{pr['hari']} hari, {pr['visit']} visit ({pr['sukses']} sukses, {pr['gagal']} gagal).\n"
            "Data yang dihapus tidak bisa dikembalikan."
        )
        if konfirmasi != QMessageBox.Yes:
            return
        stat.hapus_rentang(dari, sampai)
        self.refresh()

    def ekspor(self, jenis: str) -> None:
        """Ekspor data pada rentang tanggal yang sedang ditampilkan ke Excel / CSV."""
        stat = self.automation.statistik
        dari, sampai = self._rentang()
        nama_awal = f"statistik_{dari.isoformat()}_{sampai.isoformat()}"
        if jenis == "xlsx":
            path, _ = QFileDialog.getSaveFileName(
                self, "Ekspor ke Excel", nama_awal + ".xlsx", "Excel (*.xlsx)")
        else:
            path, _ = QFileDialog.getSaveFileName(
                self, "Ekspor ke CSV", nama_awal + ".csv", "CSV (*.csv)")
        if not path:
            return
        harian = stat.snapshot_harian()
        try:
            if jenis == "xlsx":
                if not path.lower().endswith(".xlsx"):
                    path += ".xlsx"
                statistik_export.tulis_excel(path, harian, dari, sampai)
                hasil = path
            else:
                hasil = "\n".join(statistik_export.tulis_csv(path, harian, dari, sampai))
        except ImportError:
            QMessageBox.warning(
                self, "Library Belum Terpasang",
                "Ekspor Excel membutuhkan library openpyxl.\n\nJalankan: pip install openpyxl\n"
                "(atau pakai ekspor CSV).")
            return
        except OSError as e:
            QMessageBox.critical(self, "Gagal Mengekspor", f"File tidak bisa ditulis:\n{e}")
            return
        QMessageBox.information(self, "Ekspor Selesai", f"Data tersimpan di:\n{hasil}")

    def _toggle_dropdown(self, btn: QPushButton, tabel: QTableWidget, judul: str, terbuka: bool) -> None:
        """Satu dropdown terbuka pada satu waktu; grafik disembunyikan selama ada yang terbuka."""
        if terbuka:
            for lain in (self.btn_per_device, self.btn_link, self.btn_channel):
                if lain is not btn and lain.isChecked():
                    lain.setChecked(False)
        tabel.setVisible(terbuka)
        btn.setText(f"{'▼' if terbuka else '▶'}  {judul}")
        self._segarkan_tampilan_dropdown()

    def _toggle_per_device(self, terbuka: bool) -> None:
        self._toggle_dropdown(self.btn_per_device, self.tabel_per_device, "Sukses && Gagal per Device", terbuka)

    def _toggle_link(self, terbuka: bool) -> None:
        self._toggle_dropdown(self.btn_link, self.tabel_link, "ID Konten Paling Sering Dikunjungi", terbuka)

    def _toggle_channel(self, terbuka: bool) -> None:
        self._toggle_dropdown(self.btn_channel, self.tabel_channel, "Channel", terbuka)

    def _segarkan_tampilan_dropdown(self) -> None:
        """Grafik disembunyikan selama salah satu dropdown terbuka."""
        ada_terbuka = (self.btn_per_device.isChecked() or self.btn_link.isChecked()
                       or self.btn_channel.isChecked())
        self.area_grafik.setVisible(not ada_terbuka)

    # ── Tampilan ──
    def refresh(self) -> None:
        stat = self.automation.statistik
        hari_ini = date.today()
        mulai = stat.tanggal_mulai.date()

        # Batas pilihan kalender mengikuti data yang ada.
        for edit in (self.edit_dari, self.edit_sampai):
            edit.blockSignals(True)
            edit.setMinimumDate(ke_qdate(mulai))
            edit.setMaximumDate(ke_qdate(hari_ini))
            edit.blockSignals(False)
        dari, sampai = self._rentang()
        if self._semua:
            self._set_edit(dari, sampai)

        r = stat.ringkasan_rentang(dari, sampai)
        if self._semua:
            # Seluruh data: pakai total kumulatif (sudah termasuk data lama tanpa rincian tanggal).
            sukses, gagal, putaran = stat.total_sukses, stat.total_gagal, stat.total_putaran
            detik = stat.detik_berjalan()
            with stat.lock:
                per_device = {n: dict(d) for n, d in stat.per_device.items()}
            for nama, d in per_device.items():
                rd = r["per_device"].get(nama, {})
                d["alasan"] = rd.get("alasan", {})
                d["detik"], d["n_detik"] = rd.get("detik", 0.0), rd.get("n_detik", 0)
            with stat.lock:
                per_link = {k: dict(v) for k, v in stat.per_link.items()}
        else:
            sukses, gagal, putaran, detik = r["sukses"], r["gagal"], r["putaran"], r["detik"]
            per_device = r["per_device"]
            per_link = r["per_link"]

        total_visit = sukses + gagal
        self.card_total_visit.set_nilai(total_visit)
        self.card_sukses.set_nilai(sukses)
        self.card_gagal.set_nilai(gagal)
        self.card_putaran.set_nilai(putaran)
        self.card_visit_per_menit.set_nilai(f"{(total_visit / (detik / 60)) if detik > 0 else 0.0:.1f}")
        self.card_lama_aktif.set_nilai(format_durasi(detik))

        hari = stat.jumlah_hari()
        self.label_periode.setText(
            f"📅  Data statistik dari <b>{format_tanggal(stat.tanggal_mulai)}</b> "
            f"sampai sekarang <b>{format_tanggal(datetime.now())}</b>  ·  "
            f"sudah <b>{hari} hari</b>"
        )

        self._perbarui_grafik(r)
        self._perbarui_tabel(per_device, dari, sampai, sukses, gagal)
        self._perbarui_tabel_link(per_link)   # sekaligus tabel Channel

    def _perbarui_grafik(self, r: dict) -> None:
        """Satu batang per tanggal pada rentang yang ditampilkan."""
        data = []
        for h in r["hari"]:
            tgl = h["tanggal"]
            total = h["sukses"] + h["gagal"]
            data.append({
                "label_pendek": f"{tgl.day:02d} {BULAN[tgl.month - 1]}",
                "label_panjang": format_tanggal(datetime(tgl.year, tgl.month, tgl.day)),
                "total": total, "sukses": h["sukses"], "gagal": h["gagal"],
                "putaran": h["putaran"],
                "vpm": (total / (h["detik"] / 60)) if h["detik"] > 0 else 0.0,
                "rata_durasi": format_rata_durasi(
                    (h["detik_visit"] / h["n_visit"]) if h.get("n_visit", 0) > 0 else 0.0),
                "lama_aktif": format_durasi(h["detik"]),
                "alasan_teks": teks_alasan(h["alasan"]),
            })
        if data != self.grafik._data:
            self.grafik.set_data(data)

    def _perbarui_tabel(self, per_device: dict, dari: date, sampai: date,
                        total_sukses: int, total_gagal: int) -> None:
        # Terbanyak di atas: urut sukses terbanyak (lalu total), diberi nomor urut.
        baris = sorted(
            ((nama, d["sukses"], d["gagal"],
              (d.get("detik", 0.0) / d["n_detik"]) if d.get("n_detik", 0) > 0 else 0.0)
             for nama, d in per_device.items()),
            key=lambda b: (-b[1], -(b[1] + b[2]), b[0]))
        total_detik = sum(d.get("detik", 0.0) for d in per_device.values())
        total_n = sum(d.get("n_detik", 0) for d in per_device.values())
        rata_total = (total_detik / total_n) if total_n > 0 else 0.0
        kunci = (tuple(baris), total_sukses, total_gagal, rata_total)
        if kunci == self._cache_tabel:
            return  # tidak ada perubahan -> posisi scroll tabel tidak ikut melompat
        self._cache_tabel = kunci
        self.tabel_per_device.setRowCount(0)
        for i, (nama, sukses, gagal, rata) in enumerate(baris):
            self.tabel_per_device.insertRow(i)
            for kolom, nilai in enumerate((i + 1, nama, sukses, gagal, sukses + gagal, format_rata_durasi(rata))):
                self.tabel_per_device.setItem(i, kolom, QTableWidgetItem(str(nilai)))
        # Baris total untuk periode yang dipilih.
        n = len(baris)
        self.tabel_per_device.insertRow(n)
        tebal = QFont(self.tabel_per_device.font())
        tebal.setBold(True)
        for kolom, nilai in enumerate(
                ("", "TOTAL", total_sukses, total_gagal, total_sukses + total_gagal,
                 format_rata_durasi(rata_total))):
            item = QTableWidgetItem(str(nilai))
            item.setFont(tebal)
            self.tabel_per_device.setItem(n, kolom, item)

    def _gabung_konten(self, per_link: dict) -> list:
        """Satukan data kunjungan per KONTEN: keyword berbeda dari konten yang sama sudah
        tercatat di konten itu; data lama (URL / kata kunci) dicocokkan ke kontennya.
        Hasil: [{id, channel, sukses, gagal, detik, n_detik}]."""
        self._resolver.segarkan()
        gabung: dict = {}
        for kunci_stat, v in per_link.items():
            if v["sukses"] + v["gagal"] <= 0:
                continue
            info = self._resolver.cari(kunci_stat)
            if info:
                kunci, id_konten = info["kunci"], info["id"]
                channel = info["channel"] or v.get("channel", "")
            else:
                kunci, id_konten, channel = kunci_stat, v.get("id") or kunci_stat, v.get("channel", "")
            g = gabung.setdefault(kunci, {"id": id_konten, "channel": channel, "sukses": 0,
                                          "gagal": 0, "detik": 0.0, "n_detik": 0})
            g["sukses"] += v["sukses"]
            g["gagal"] += v["gagal"]
            g["detik"] += v.get("detik", 0.0)
            g["n_detik"] += v.get("n_detik", 0)
            g["channel"] = g["channel"] or channel
        return list(gabung.values())

    def _perbarui_tabel_link(self, per_link: dict) -> None:
        """Peringkat ID Konten berdasarkan jumlah kunjungan (sukses + gagal), terbanyak di atas."""
        konten = self._gabung_konten(per_link)
        self._perbarui_tabel_channel(konten)
        urut = sorted(((g["id"], g["sukses"], g["gagal"]) for g in konten),
                      key=lambda x: (-(x[1] + x[2]), -x[1], x[0]))
        kunci = tuple(urut)
        if kunci == self._cache_tabel_link:
            return
        self._cache_tabel_link = kunci
        self.tabel_link.setRowCount(len(urut))
        for i, (id_konten, sukses, gagal) in enumerate(urut):
            for kolom, nilai in enumerate((i + 1, id_konten, sukses + gagal, sukses, gagal)):
                item = QTableWidgetItem(str(nilai))
                if kolom == 1:
                    item.setToolTip(str(id_konten))
                self.tabel_link.setItem(i, kolom, item)

    def _perbarui_tabel_channel(self, konten: list) -> None:
        """Tabel Channel: channel dengan total kunjungan terbanyak di atas (jumlah seluruh
        kontennya), tiap channel menampung semua ID Konten miliknya (sel channel digabung)."""
        grup: dict = {}
        for g in konten:
            nama = g["channel"].strip() or "(Channel belum diketahui)"
            gr = grup.setdefault(nama.lower(), {"nama": nama, "konten": []})
            gr["konten"].append(g)
        daftar = []
        for gr in grup.values():
            isi = sorted(gr["konten"], key=lambda g: (-(g["sukses"] + g["gagal"]), -g["sukses"], g["id"]))
            total = sum(g["sukses"] + g["gagal"] for g in isi)
            detik, n = sum(g["detik"] for g in isi), sum(g["n_detik"] for g in isi)
            daftar.append({"nama": gr["nama"], "isi": isi, "total": total,
                           "rata": (detik / n) if n > 0 else 0.0})
        daftar.sort(key=lambda gr: (-gr["total"], gr["nama"].lower()))
        kunci = tuple((gr["nama"], gr["total"], gr["rata"],
                       tuple((g["id"], g["sukses"], g["gagal"], g["detik"], g["n_detik"]) for g in gr["isi"]))
                      for gr in daftar)
        if kunci == self._cache_tabel_channel:
            return
        self._cache_tabel_channel = kunci
        tabel = self.tabel_channel
        tabel.clearSpans()
        tabel.setRowCount(sum(len(gr["isi"]) for gr in daftar))
        tebal = QFont(tabel.font())
        tebal.setBold(True)
        baris = 0
        for no, gr in enumerate(daftar, 1):
            awal = baris
            for g in gr["isi"]:
                rata = (g["detik"] / g["n_detik"]) if g["n_detik"] > 0 else 0.0
                for kolom, nilai in ((4, g["id"]), (5, g["sukses"] + g["gagal"]), (6, g["sukses"]),
                                     (7, g["gagal"]), (8, format_rata_durasi(rata))):
                    item = QTableWidgetItem(str(nilai))
                    if kolom == 4:
                        item.setToolTip(str(nilai))
                    tabel.setItem(baris, kolom, item)
                baris += 1
            # Kolom channel (No, Nama, Total, Rata-rata) digabung setinggi semua ID Konten-nya.
            for kolom, nilai in ((0, no), (1, gr["nama"]), (2, gr["total"]),
                                 (3, format_rata_durasi(gr["rata"]))):
                item = QTableWidgetItem(str(nilai))
                item.setFont(tebal)
                item.setTextAlignment(Qt.AlignCenter if kolom != 1 else Qt.AlignLeft | Qt.AlignVCenter)
                item.setToolTip(gr["nama"] if kolom == 1 else "")
                tabel.setItem(awal, kolom, item)
                if baris - awal > 1:
                    tabel.setSpan(awal, kolom, baris - awal, 1)
