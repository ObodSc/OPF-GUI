"""
Halaman Otomasi
==================
Halaman paling penting: menampilkan penanda status automation (Berjalan /
Dijeda / Berhenti) di atas, Progress Global, tabel Automation per device
(Device, Link Saat Ini, Progress + sisa waktu, Visit, Proses Saat Ini) dengan
ProgressBar per device, ditambah panel Queue Monitor dan Thread Monitor.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from adb.automation import AutomationEngine
from adb.device_manager import DeviceManager
from adb.thread_manager import ThreadMonitor
from gui.widgets import (
    AksiWidget, JudulHalaman, ProgresMetodeWidget, TabelSalin, WARNA_AKSI, item_wrap, rgba_hex, set_teks_item,
)

KOLOM = ["Device", "Link Saat Ini", "Progress", "Visit", "Proses Saat Ini"]
(K_DEVICE, K_LINK, K_PROGRESS, K_VISIT, K_AKSI) = range(len(KOLOM))

# Penanda status automation di bagian atas halaman: (teks, warna)
STATUS_AUTOMATION = {
    "awal": ("■  BELUM DIMULAI", "#9A9A9A"),
    "berjalan": ("●  BERJALAN", "#4CAF50"),
    "pause": ("⏸  DIJEDA", "#FFC107"),
    "berhenti": ("■  BERHENTI", "#F44336"),
}


def format_detik(detik: float) -> str:
    detik = max(0, int(detik))
    m, s = divmod(detik, 60)
    return f"{m:02d}:{s:02d}"


class AutomationPage(QWidget):
    def __init__(self, automation: AutomationEngine, device_manager: DeviceManager,
                 thread_monitor: ThreadMonitor, parent=None):
        super().__init__(parent)
        self.automation = automation
        self.device_manager = device_manager
        self.thread_monitor = thread_monitor
        self._baris_device: dict[str, int] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        self._layout_utama = layout

        # ── Judul + penanda status automation (Berjalan / Dijeda / Berhenti) ──
        header_row = QHBoxLayout()
        header_row.addWidget(JudulHalaman("Otomasi"))
        header_row.addStretch()
        self.label_status = QLabel()
        self.label_status.setAlignment(Qt.AlignCenter)
        header_row.addWidget(self.label_status, alignment=Qt.AlignTop)
        layout.addLayout(header_row)
        self._set_status_automation("awal")

        # ── Progress Global ──
        self.panel_progres = QWidget()
        progres_row = QHBoxLayout(self.panel_progres)
        progres_row.setContentsMargins(0, 0, 0, 0)
        progres_row.addWidget(QLabel("Progress Global (per Sesi):"))
        self.progress_global = QProgressBar()
        self.progress_global.setRange(0, 100)
        self.progress_global.setValue(0)
        self.progress_global.setFixedHeight(14)
        progres_row.addWidget(self.progress_global, stretch=1)
        self.label_progres_teks = QLabel("0 / 0 sesi")
        progres_row.addWidget(self.label_progres_teks)
        layout.addWidget(self.panel_progres)

        # ── Keterangan warna kolom "Proses Saat Ini" + tombol Bersihkan & Perbesar ──
        baris_legenda = QHBoxLayout()
        legenda = QLabel(
            "Arti warna proses:  "
            + "   ".join(
                f"<span style='color:{WARNA_AKSI[k]}'>●</span> {n}"
                for k, n in (("buka", "Membuka"), ("klik_cari", "Mencari (ketuk, ketik & pilih)"),
                             ("tonton", "Menonton"), ("tutup", "Menutup"),
                             ("dihentikan", "Dihentikan"))
            )
        )
        legenda.setTextFormat(Qt.RichText)
        legenda.setObjectName("subtitle")
        self.legenda = legenda
        legenda.setWordWrap(True)  # teks turun baris agar jendela muat di layar
        baris_legenda.addWidget(legenda, stretch=1)
        # Pencarian device: sama persis dengan halaman Perangkat
        self.input_cari = QLineEdit()
        self.input_cari.setPlaceholderText("Cari serial atau model...")
        self.input_cari.setFixedWidth(240)
        self.input_cari.textChanged.connect(self._filter_tabel)
        baris_legenda.addWidget(self.input_cari)
        self.btn_bersihkan = QPushButton("🧹  Bersihkan")
        self.btn_bersihkan.setToolTip("Kosongkan tabel (tersedia saat automation tidak berjalan)")
        self.btn_bersihkan.clicked.connect(self.bersihkan)
        self.btn_perbesar = QPushButton("⤢  Perbesar Tabel")
        self.btn_perbesar.setCheckable(True)
        self.btn_perbesar.toggled.connect(self._toggle_perbesar)
        baris_legenda.addWidget(self.btn_bersihkan)
        baris_legenda.addWidget(self.btn_perbesar)
        layout.addLayout(baris_legenda)

        # ── Tabel Automation ──
        self.tabel = TabelSalin(0, len(KOLOM), kolom_salin=(K_LINK,))
        self.tabel.setHorizontalHeaderLabels(KOLOM)
        header = self.tabel.horizontalHeader()
        # Kolom pendek: lebar tetap sesuai isi. Kolom Link & Aksi: berbagi sisa
        # lebar dan teksnya di-wrap (tidak dipotong).
        header.setSectionResizeMode(K_DEVICE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(K_LINK, QHeaderView.Stretch)
        header.setSectionResizeMode(K_PROGRESS, QHeaderView.Fixed)
        header.setSectionResizeMode(K_VISIT, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(K_AKSI, QHeaderView.Fixed)
        self.tabel.setColumnWidth(K_PROGRESS, 200)
        self.tabel.setColumnWidth(K_AKSI, 360)  # cukup lebar agar langkah, hitung mundur & teks terbaca
        self.tabel.verticalHeader().setVisible(False)
        self.tabel.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabel.setAlternatingRowColors(True)
        layout.addWidget(self.tabel, stretch=3)

        # ── Dropdown bawah: Queue Monitor & Thread Monitor ──
        # Klik judul untuk menampilkan, klik lagi untuk menyembunyikan.
        def buat_dropdown(judul: str, isi: QWidget) -> QWidget:
            wadah = QWidget()
            v = QVBoxLayout(wadah)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(4)
            tombol = QPushButton(f"▶  {judul}")
            tombol.setCheckable(True)
            tombol.setStyleSheet("text-align: left; padding: 8px 12px;")
            isi.setVisible(False)

            def ganti(terbuka: bool) -> None:
                isi.setVisible(terbuka)
                tombol.setText(f"{'▼' if terbuka else '▶'}  {judul}")

            tombol.toggled.connect(ganti)
            v.addWidget(tombol)
            v.addWidget(isi)
            return wadah

        self.list_queue = QListWidget()
        self.list_queue.setMaximumHeight(180)

        self.panel_thread = QWidget()
        thread_layout = QHBoxLayout(self.panel_thread)
        self.label_thread_aktif = QLabel("Thread Aktif: 0")
        self.label_thread_idle = QLabel("Thread Idle: 0")
        self.label_task_berjalan = QLabel("Task Berjalan: 0")
        self.label_task_selesai = QLabel("Task Selesai: 0")
        for w in (self.label_thread_aktif, self.label_thread_idle,
                  self.label_task_berjalan, self.label_task_selesai):
            w.setObjectName("subtitle")
            w.setStyleSheet("font-size: 9.75pt; color: #FFFFFF; padding: 8px;")
            thread_layout.addWidget(w)
        thread_layout.addStretch()

        self.panel_monitor = QWidget()
        lay_monitor = QVBoxLayout(self.panel_monitor)
        lay_monitor.setContentsMargins(0, 0, 0, 0)
        lay_monitor.setSpacing(14)
        lay_monitor.addWidget(buat_dropdown("📦  Queue Monitor", self.list_queue))
        lay_monitor.addWidget(buat_dropdown("🧵  Thread Monitor", self.panel_thread))
        layout.addWidget(self.panel_monitor)

        # ── Koneksi signal dari AutomationEngine ──
        self.automation.progres_device.connect(self._update_baris_device)
        self.automation.progres_global.connect(self._update_progress_global)
        self.automation.status_berubah.connect(self._on_status_berubah)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._update_monitor)
        self._timer.start()

    # ── Update tabel & queue tiap device menerima progres baru ──
    def _update_baris_device(self, device_id: str, data: dict) -> None:
        if device_id not in self._baris_device:
            row = self.tabel.rowCount()
            self.tabel.insertRow(row)
            self._baris_device[device_id] = row
            item_device = QTableWidgetItem(data["nama"])
            item_device.setData(Qt.UserRole, device_id)   # serial, untuk pencarian
            self.tabel.setItem(row, K_DEVICE, item_device)
            self.tabel.setItem(row, K_LINK, item_wrap(data["link_saat_ini"]))
            self.tabel.setCellWidget(row, K_PROGRESS, ProgresMetodeWidget())
            item_visit = QTableWidgetItem("0")
            item_visit.setTextAlignment(Qt.AlignCenter)
            self.tabel.setItem(row, K_VISIT, item_visit)
            self.tabel.setCellWidget(row, K_AKSI, AksiWidget())
            self._filter_tabel(self.input_cari.text())   # baris baru ikut aturan pencarian

        row = self._baris_device[device_id]
        set_teks_item(self.tabel.item(row, K_LINK), data["link_saat_ini"])

        # Metode pembukaan HP ini di atas bar; progress + sisa durasi link digabung
        # dalam satu bar kecil: "45% · sisa 01:05".
        # Hanya dihitung sejak aksi menonton; sebelum itu tetap 0% dengan sisa penuh.
        self.tabel.cellWidget(row, K_PROGRESS).set_nilai(
            data["progress_persen"],
            f"{data['progress_persen']}%  ·  sisa {format_detik(data['sisa_detik'])}",
            data.get("metode", ""))

        # Visit device ini selama automation berjalan (reset saat berhenti)
        item_visit = self.tabel.item(row, K_VISIT)
        item_visit.setText(str(data.get("visit", 0)))
        item_visit.setToolTip(
            f"Sukses: {data.get('visit_sukses', 0)}  ·  Gagal: {data.get('visit_gagal', 0)}"
        )

        self.tabel.cellWidget(row, K_AKSI).set_data(data)
        self.tabel.resizeRowToContents(row)  # tinggi baris ikut isi, teks tidak terpotong

        self._update_queue_monitor()

    def _filter_tabel(self, teks: str) -> None:
        """Sama dengan pencarian di halaman Perangkat: cocokkan serial atau model/nama."""
        teks = teks.lower().strip()
        for row in range(self.tabel.rowCount()):
            item = self.tabel.item(row, K_DEVICE)
            nama = item.text().lower() if item else ""
            serial = str(item.data(Qt.UserRole) or "").lower() if item else ""
            self.tabel.setRowHidden(row, not (teks in nama or teks in serial))

    def _update_progress_global(self, sesi_selesai: int, total_sesi: int) -> None:
        persen = int((sesi_selesai / total_sesi) * 100) if total_sesi else 0
        self.progress_global.setValue(persen)
        self.label_progres_teks.setText(f"{sesi_selesai} / {total_sesi} sesi")

    def _set_status_automation(self, status: str) -> None:
        teks, warna = STATUS_AUTOMATION.get(status, STATUS_AUTOMATION["awal"])
        self.label_status.setText(f"  {teks}  ")
        self.label_status.setStyleSheet(
            f"background-color: {rgba_hex(warna)}; color: {warna}; border: 1px solid {warna}; "
            f"border-radius: 10px; padding: 6px 14px; font-weight: 700; font-size: 10.5pt;"
        )

    def _toggle_perbesar(self, besar: bool) -> None:
        """Tabel device memakai seluruh ruang halaman (bawah & samping) untuk dirinya sendiri;
        klik lagi untuk kembali seperti semula. Sidebar kiri tidak ikut terpengaruh."""
        for w in (self.panel_progres, self.legenda, self.panel_monitor):
            w.setVisible(not besar)
        margin = 8 if besar else 24
        self._layout_utama.setContentsMargins(margin, margin, margin, margin)
        self.btn_perbesar.setText("⤡  Kecilkan Tabel" if besar else "⤢  Perbesar Tabel")

    def bersihkan(self) -> None:
        """Kosongkan tampilan Otomasi (tabel, antrian, progress global, penanda status)
        seperti semula. Hanya saat automation tidak berjalan."""
        if self.automation.sedang_berjalan:
            return
        self.reset_tabel()
        self.progress_global.setValue(0)
        self.label_progres_teks.setText("0 / 0 sesi")
        self._set_status_automation("awal")

    def _on_status_berubah(self, status: str) -> None:
        self._set_status_automation(status)
        self.btn_bersihkan.setEnabled(status not in ("berjalan", "pause"))
        if status == "berhenti":
            self.progress_global.setValue(0)
            self.label_progres_teks.setText("0 / 0 sesi")

    def _update_queue_monitor(self) -> None:
        self.list_queue.clear()
        progres = self.automation.get_progress_semua_device()
        for prog in progres.values():
            self.list_queue.addItem(
                f"{prog.nama}  ↓  link saat ini: {prog.link_saat_ini}  "
                f"(sisa antrian: {prog.sisa_antrian})"
            )

    def _update_monitor(self) -> None:
        progres = self.automation.get_progress_semua_device()
        task_berjalan = sum(1 for p in progres.values() if p.status == "Running")
        ringkasan = self.thread_monitor.ringkasan(task_berjalan)
        self.label_thread_aktif.setText(f"Thread Aktif: {ringkasan['thread_aktif']}")
        self.label_thread_idle.setText(f"Thread Idle: {ringkasan['thread_idle']}")
        self.label_task_berjalan.setText(f"Task Berjalan: {ringkasan['task_berjalan']}")
        self.label_task_selesai.setText(f"Task Selesai: {ringkasan['task_selesai']}")

    def reset_tabel(self) -> None:
        self.tabel.setRowCount(0)
        self._baris_device.clear()
        self.list_queue.clear()
