"""
Main Window
=============
Jendela utama aplikasi: Toolbar Atas, Sidebar Kiri, Halaman Konten
(QStackedWidget), Panel Log (QDockWidget di bawah), dan Status Bar.
Menghubungkan seluruh halaman GUI ke backend ADB/automation yang sudah ada.
"""

from __future__ import annotations

import os
from datetime import date, datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QAction
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QSpinBox, QStackedWidget, QToolBar, QVBoxLayout, QWidget,
)

from adb.adb_manager import restart_adb_server
from adb.automation import AutomationEngine, konten_tanpa_durasi, susun_rencana_device
from adb.durasi import parse_durasi_konten
from adb.link_store import baca_entri
from adb.ui_hasil import ambil_layar_xml, analisis_layar, simpan_dump_debug
from adb.device_manager import DeviceManager
from adb.jadwal import jendela_aktif, normalisasi_jadwal, ringkas_jadwal
from adb.license_manager import hapus_license_lokal, muat_license_tersimpan
from adb.logger import logger
from adb.thread_manager import ThreadMonitor

from gui.automation_page import AutomationPage
from gui.dashboard import DashboardPage
from gui.device_page import DevicePage
from gui.license_dialog import LicenseDialog
from gui.link_page import LinkPage, baca_link
from gui.log_page import LogPage
from gui.proxy_page import ProxyPage
from gui.settings_page import SettingsPage, muat_config
from gui.statistics_page import StatisticsPage
from gui.widgets import InputDurasi

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_DIR = os.path.join(BASE_DIR, "assets", "icon")

HALAMAN = [
    ("Dashboard", "🏠"),
    ("Perangkat", "📱"),
    ("Proxy", "🌐"),
    ("Otomasi", "⚙️"),
    ("Daftar Link", "🔗"),
    ("Log Aktivitas", "📝"),
    ("Statistik", "📊"),
    ("Pengaturan", "🛠️"),
]


class DialogMulai(QDialog):
    """Dialog kecil pengganti input() durasi & putaran pada versi CLI."""

    WARNA_DURASI = "#FFB300"   # sama dengan warna Durasi di halaman Pengaturan

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Mulai Automation")
        self.setMinimumWidth(420)
        self._config = config

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.combo_mode_durasi = QComboBox()
        self.combo_mode_durasi.addItem("Manual — durasi yang sama untuk semua link", "manual")
        self.combo_mode_durasi.addItem("Sesuai durasi konten", "konten")
        self.combo_mode_durasi.setCurrentIndex(1 if config.get("mode_durasi") == "konten" else 0)
        form.addRow("Durasi menonton:", self.combo_mode_durasi)

        # Isian durasi hanya ada pada mode Manual. Mode "Sesuai durasi konten" memakai
        # Durasi Konten tiap link (harus sudah di-convert; dicek saat Mulai).
        self.input_durasi = InputDurasi(config.get("durasi_menit", 3.0))
        form.addRow("Durasi per link (menit,detik):", self.input_durasi)
        # Mode "Sesuai durasi konten": durasi tambahan (opsional). Kosong = menonton tepat
        # sepanjang durasi konten; diisi = durasi konten + tambahan ini.
        self.input_tambahan = QLineEdit()
        self.input_tambahan.setPlaceholderText("kosong = sesuai durasi konten")
        self.input_tambahan.setValidator(QRegularExpressionValidator(r"[0-9]{0,3}[,.:]?[0-9]{0,2}", self))
        self.input_tambahan.setToolTip("Format menit,detik (0,30 = tambah 30 detik).")
        form.addRow("Durasi tambahan (menit,detik):", self.input_tambahan)
        self._form = form
        for kotak, teks, anak in ((self.combo_mode_durasi, "Durasi menonton", False),
                                  (self.input_durasi, "Durasi per link (menit,detik)", True),
                                  (self.input_tambahan, "Durasi tambahan (menit,detik)", True)):
            label = form.labelForField(kotak)
            label.setTextFormat(Qt.RichText)
            label.setText(f'<span style="color:{self.WARNA_DURASI}">'
                          f'{"&nbsp;&nbsp;↳&nbsp;" if anak else "●&nbsp;"}{teks}</span>')
        self.combo_mode_durasi.currentIndexChanged.connect(self._atur_tampilan_durasi)
        self._atur_tampilan_durasi()

        self.spin_putaran = QSpinBox()
        self.spin_putaran.setRange(0, 999999)
        self.spin_putaran.setSpecialValueText("Tak terbatas")
        self.spin_putaran.setValue(config.get("jumlah_putaran", 0))
        form.addRow("Jumlah putaran (0=tak terbatas):", self.spin_putaran)

        layout.addLayout(form)

        tombol = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        tombol.accepted.connect(self._periksa)
        tombol.rejected.connect(self.reject)
        layout.addWidget(tombol)

    def _atur_tampilan_durasi(self, *_args) -> None:
        manual = self.mode_durasi() != "konten"
        for kotak, tampil in ((self.input_durasi, manual), (self.input_tambahan, not manual)):
            kotak.setVisible(tampil)
            label = self._form.labelForField(kotak)
            if label is not None:
                label.setVisible(tampil)

    def _periksa(self) -> None:
        if self.mode_durasi() == "konten":
            teks = self.input_tambahan.text().strip()
            if teks and parse_durasi_konten(teks) is None:
                QMessageBox.warning(
                    self, "Durasi Tambahan Tidak Valid",
                    "Isi durasi tambahan dengan format menit,detik (contoh 0,30 = 30 detik), "
                    "atau kosongkan.")
                return
            self.accept()
        elif self.input_durasi.periksa(self):
            self.accept()

    def tambahan_detik(self) -> int:
        """Durasi tambahan (detik) di atas durasi konten; 0 bila kosong / mode Manual."""
        if self.mode_durasi() != "konten":
            return 0
        return parse_durasi_konten(self.input_tambahan.text().strip()) or 0

    def nilai(self) -> tuple[float, int]:
        menit = self.input_durasi.menit()
        if menit is None or self.mode_durasi() == "konten":
            menit = float(self._config.get("durasi_menit", 3.0))
        return menit, self.spin_putaran.value()

    def mode_durasi(self) -> str:
        return self.combo_mode_durasi.currentData()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("OPF - Otomasi Perangkat ADB")
        self.resize(1280, 800)

        # ── Backend ──
        self.device_manager = DeviceManager()
        self.automation = AutomationEngine(self.device_manager)
        self.thread_monitor = ThreadMonitor()

        self._bangun_ui()
        self._bangun_toolbar()
        self._hubungkan_signal()

        # ── Jadwal otomatis: dicek tiap 15 detik ──
        self._jadwal_dijalankan: date | None = None   # jendela jadwal yang sudah ditangani (sekali per jendela)
        self._jadwal_peringatan: tuple | None = None  # supaya peringatan tidak diulang tiap pengecekan
        self._timer_jadwal = QTimer(self)
        self._timer_jadwal.setInterval(15000)
        self._timer_jadwal.timeout.connect(self._cek_jadwal)
        self._timer_jadwal.start()
        QTimer.singleShot(4000, self._cek_jadwal)

        # Scan device pertama kali saat start
        QTimer.singleShot(300, self.aksi_refresh_device)

    # ── UI ──
    def _bangun_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)
        layout_utama = QHBoxLayout(central)
        layout_utama.setContentsMargins(0, 0, 0, 0)
        layout_utama.setSpacing(0)

        # Sidebar
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(210)
        for nama, ikon in HALAMAN:
            item = QListWidgetItem(f"{ikon}   {nama}")
            self.sidebar.addItem(item)
        self.sidebar.currentRowChanged.connect(self._pindah_halaman)
        layout_utama.addWidget(self.sidebar)

        # Stacked pages
        self.stack = QStackedWidget()

        self.link_page = LinkPage()
        self.dashboard_page = DashboardPage(self.device_manager, self.automation, baca_link)
        self.device_page = DevicePage(self.device_manager)
        self.proxy_page = ProxyPage(self.device_manager)
        self.automation_page = AutomationPage(self.automation, self.device_manager, self.thread_monitor)
        self.log_page_full = LogPage()
        self.statistics_page = StatisticsPage(self.automation)
        self.settings_page = SettingsPage()
        self.settings_page.keluar_lisensi.connect(self.aksi_keluar_lisensi)
        self.settings_page.config_tersimpan.connect(self.device_page.segarkan_koordinat)
        # Pilihan koordinat pencarian "semua perangkat" sama di Pengaturan & Perangkat
        self.device_page.koordinat_semua_diubah.connect(self.settings_page.segarkan_koordinat_semua)
        self.device_page.metode_diubah.connect(self.settings_page.segarkan_metode)
        self.settings_page.tes_baca_layar.connect(self.tes_baca_layar)

        for page in (
            self.dashboard_page, self.device_page, self.proxy_page, self.automation_page,
            self.link_page, self.log_page_full, self.statistics_page,
            self.settings_page,
        ):
            self.stack.addWidget(page)

        layout_utama.addWidget(self.stack, stretch=1)
        self.sidebar.setCurrentRow(0)

        self.statusBar().showMessage("Siap. Silakan refresh device untuk memulai.")

    def _bangun_toolbar(self) -> None:
        toolbar = QToolBar("Toolbar Utama")
        toolbar.setMovable(False)
        toolbar.setIconSize(toolbar.iconSize())
        self.addToolBar(toolbar)

        self.aksi_mulai = QAction("▶  Mulai", self)
        self.aksi_pause = QAction("⏸  Pause", self)
        self.aksi_resume = QAction("▶  Resume", self)
        self.aksi_stop = QAction("■  Stop", self)
        self.aksi_refresh = QAction("⟳  Refresh Device", self)
        self.aksi_restart_adb = QAction("⟳  Restart ADB", self)
        self.aksi_bersihkan_log = QAction("🗑  Bersihkan Log", self)

        self.aksi_mulai.triggered.connect(self.aksi_mulai_automation)
        self.aksi_pause.triggered.connect(self.automation.pause)
        self.aksi_resume.triggered.connect(self.automation.resume)
        self.aksi_stop.triggered.connect(self.aksi_stop_automation)
        self.aksi_refresh.triggered.connect(self.aksi_refresh_device)
        self.aksi_restart_adb.triggered.connect(self.aksi_restart_adb_server)
        self.aksi_bersihkan_log.triggered.connect(self.aksi_bersihkan_log_func)

        for aksi in (
            self.aksi_mulai, self.aksi_pause, self.aksi_resume, self.aksi_stop,
        ):
            toolbar.addAction(aksi)
        toolbar.addSeparator()
        toolbar.addAction(self.aksi_refresh)
        toolbar.addAction(self.aksi_restart_adb)
        toolbar.addSeparator()
        toolbar.addAction(self.aksi_bersihkan_log)

        self._perbarui_state_toolbar("berhenti")

    def _hubungkan_signal(self) -> None:
        self.automation.status_berubah.connect(self._perbarui_state_toolbar)
        self.automation.status_berubah.connect(self._on_status_berubah)
        self.automation.automation_selesai.connect(self._on_automation_selesai)

    # ── Navigasi ──
    def _pindah_halaman(self, index: int) -> None:
        self.stack.setCurrentIndex(index)

    # ── Aksi Toolbar ──
    def tes_baca_layar(self) -> None:
        """Baca layar HP pertama & tampilkan mana yang dideteksi iklan / video,
        supaya pengguna bisa memastikan deteksi cocok di HP-nya."""
        devices = self.device_manager.get_device_aktif_ids()
        if not devices:
            QMessageBox.warning(self, "Tidak Ada Device", "Tidak ada device aktif untuk dites.")
            return
        dev = devices[0]
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            xml = ambil_layar_xml(dev)
            info = analisis_layar(xml)
        finally:
            QApplication.restoreOverrideCursor()
        path = simpan_dump_debug(dev, xml)

        if not info.valid:
            QMessageBox.warning(
                self, "Layar Tidak Terbaca",
                f"Layar HP {dev} tidak bisa dibaca.\n\nPastikan layar menyala & tidak terkunci, lalu "
                "coba lagi. Bila sedang memutar video, hentikan sebentar (UI Automator gagal saat "
                "layar sedang animasi).")
            return
        baris = [f"HP: {dev}   |   Aplikasi di layar: {info.paket or '-'}", ""]
        if not info.kandidat:
            baris.append("Tidak ada hasil video yang terdeteksi.\n"
                         "Buka dulu halaman hasil pencarian YouTube di HP, lalu coba lagi.")
        for i, k in enumerate(info.kandidat, 1):
            tanda = (f"IKLAN — dilewati ({k.alasan_iklan})" if k.iklan
                     else "SHORTS — dilewati" if k.shorts else "VIDEO — bisa dipilih")
            baris.append(f"{i}. [{tanda}]\n    {k.ringkas(110)}")
        if path:
            baris += ["", f"XML layar disimpan di: {path}"]
        kotak = QMessageBox(self)
        kotak.setWindowTitle("Hasil Tes Baca Layar")
        kotak.setText(f"Terdeteksi {len(info.kandidat)} baris hasil, "
                      f"{sum(1 for k in info.kandidat if k.iklan)} di antaranya iklan.")
        kotak.setInformativeText("\n".join(baris))
        kotak.exec()

    def aksi_mulai_automation(self) -> None:
        if self.automation.sedang_berjalan:
            QMessageBox.information(self, "Info", "Automation sedang berjalan.")
            return

        entri = baca_entri()
        if not entri:
            QMessageBox.warning(self, "Tidak Ada Link", "Tambahkan link atau kata kunci terlebih dahulu di halaman Daftar Link.")
            return

        devices_aktif = self.device_manager.get_device_aktif_ids()
        if not devices_aktif:
            QMessageBox.warning(
                self, "Tidak Ada Device",
                "Tidak ada device aktif. Refresh device atau periksa pengecualian di halaman Perangkat."
            )
            return

        config = muat_config()
        dialog = DialogMulai(config, self)
        if dialog.exec() != QDialog.Accepted:
            return
        durasi_menit, jumlah_putaran = dialog.nilai()
        config["mode_durasi"] = dialog.mode_durasi()   # berlaku untuk proses ini saja
        config["durasi_tambahan_detik"] = dialog.tambahan_detik()   # idem

        # Tiap HP punya metode sendiri (YouTube langsung / Chrome langsung / Kata
        # pencarian): HP bermetode kata pencarian memakai kata kunci, yang lain memakai URL.
        rencana, info = susun_rencana_device(entri, devices_aktif, config)
        kosong = info["device_kosong"]
        if len(kosong) == len(devices_aktif):
            QMessageBox.warning(
                self, "Tidak Ada Bahan",
                "Tidak ada perangkat yang punya bahan untuk dijalankan.\n\n"
                "Perangkat bermetode 'Kata pencarian' butuh kata kunci (isi manual atau klik "
                "'Convert Link ke Keyword' di Daftar Link). Perangkat bermetode YouTube/Chrome "
                "langsung butuh URL link."
            )
            return

        if not self._durasi_konten_lengkap(rencana, config):
            return

        catatan = []
        if kosong:
            catatan.append(f"{len(kosong)} perangkat dilewati karena tidak punya bahan "
                           "(kata kunci/URL kosong sesuai metodenya).")
        if info["tanpa_kata"]:
            catatan.append(f"Untuk perangkat bermetode Kata pencarian, {info['tanpa_kata']} baris "
                           "tanpa kata kunci akan dilewati.")
        if info["tanpa_url"]:
            catatan.append(f"Untuk perangkat bermetode YouTube/Chrome langsung, {info['tanpa_url']} baris "
                           "tanpa URL akan dilewati.")
        if catatan:
            if QMessageBox.question(
                self, "Sebagian Baris Dilewati", "\n".join(catatan) + "\n\nLanjutkan?"
            ) != QMessageBox.Yes:
                return

        self.automation_page.reset_tabel()
        berhasil = self.automation.mulai(rencana, durasi_menit, jumlah_putaran, pengaturan=config)
        if not berhasil:
            QMessageBox.critical(self, "Gagal Memulai", "Automation gagal dimulai. Periksa device & link.")
            return

        self.automation.dimulai_jadwal = False
        self._tandai_jendela_jadwal()
        devices_aktif = [d for d in devices_aktif if d not in kosong]
        self.sidebar.setCurrentRow(3)  # Pindah otomatis ke halaman Otomasi
        self.statusBar().showMessage(f"Automation berjalan dengan {len(devices_aktif)} device...")

    def _durasi_konten_lengkap(self, rencana: dict, config: dict) -> bool:
        """Mode 'Sesuai durasi konten': semua konten yang dijalankan harus sudah punya Durasi
        Konten. Bila belum, tampilkan pesan dan JANGAN memulai."""
        if config.get("mode_durasi") != "konten":
            return True
        hilang, total = konten_tanpa_durasi(rencana)
        if not hilang:
            return True
        daftar = "".join(
            f"<li><b>{h['id']}</b>" + (f" <span style='color:#9A9A9A'>— {h['channel']}</span>" if h["channel"] else "")
            + "</li>" for h in hilang[:8])
        lebih = f"<li>… dan {len(hilang) - 8} lainnya</li>" if len(hilang) > 8 else ""
        kotak = QMessageBox(self)
        kotak.setIcon(QMessageBox.Warning)
        kotak.setWindowTitle("Durasi Konten Belum Di-convert")
        kotak.setTextFormat(Qt.RichText)
        kotak.setText(
            f"<span style='color:#FFB300'><b>Durasi Konten belum di-convert</b></span><br>"
            f"{len(hilang)} dari {total} konten belum punya durasi:"
            f"<ul>{daftar}{lebih}</ul>"
            "Klik <b>Convert Durasi</b> di Daftar Link (atau isi kolom Durasi Konten secara "
            "manual), atau pilih durasi <b>Manual</b> di Pengaturan.<br><br>"
            "<span style='color:#9A9A9A'>Automation tidak dimulai.</span>")
        btn_buka = kotak.addButton("Buka Daftar Link", QMessageBox.AcceptRole)
        kotak.addButton("Tutup", QMessageBox.RejectRole)
        kotak.exec()
        if kotak.clickedButton() is btn_buka:
            self.sidebar.setCurrentRow(4)   # Daftar Link
        return False

    def aksi_stop_automation(self) -> None:
        if not self.automation.sedang_berjalan:
            return
        konfirmasi = QMessageBox.question(self, "Stop Automation", "Yakin ingin menghentikan automation?")
        if konfirmasi == QMessageBox.Yes:
            self._tandai_jendela_jadwal()  # Stop manual -> jadwal tidak memulai ulang di jendela ini
            self.automation.stop()

    # ── Jadwal otomatis ──
    def _tandai_jendela_jadwal(self) -> None:
        """Catat bahwa jendela jadwal yang sedang berlangsung sudah ditangani (dimulai
        manual atau dihentikan manual), supaya jadwal tidak memulai otomasi lagi di jendela itu."""
        di_dalam, awal = jendela_aktif(muat_config().get("jadwal"), datetime.now())
        if di_dalam:
            self._jadwal_dijalankan = awal

    def _peringatan_jadwal(self, kunci: tuple, pesan: str) -> None:
        if self._jadwal_peringatan != kunci:
            self._jadwal_peringatan = kunci
            logger.log(f"Jadwal: {pesan}", "warning")

    def _cek_jadwal(self) -> None:
        """Dipanggil tiap 15 detik: mulai otomasi saat jendela jadwal tiba (sekali per jendela),
        dan hentikan (halus/langsung) saat jam berhenti tiba untuk otomasi yang dimulai jadwal."""
        try:
            config = muat_config()
            jadwal = normalisasi_jadwal(config.get("jadwal"))
            di_dalam, awal = jendela_aktif(jadwal, datetime.now())
            if di_dalam:
                if self.automation.sedang_berjalan or self._jadwal_dijalankan == awal:
                    return
                if self._mulai_oleh_jadwal(config, awal):
                    self._jadwal_dijalankan = awal
                    self._jadwal_peringatan = None
                return
            self._jadwal_peringatan = None
            if jadwal["aktif"] and self.automation.sedang_berjalan and self.automation.dimulai_jadwal:
                logger.log(f"Jadwal: jam berhenti tiba ({jadwal['berhenti']}).", "info")
                if jadwal["tunggu_selesai"]:
                    self.automation.berhenti_halus()
                else:
                    self.automation.stop()
                self.automation.dimulai_jadwal = False
        except Exception as e:  # noqa: BLE001 - jadwal tidak boleh membuat aplikasi crash
            logger.log(f"Jadwal: error saat memeriksa jadwal: {e}", "error")

    def _mulai_oleh_jadwal(self, config: dict, awal: date) -> bool:
        """Mulai otomasi tanpa dialog (memakai durasi & putaran dari pengaturan tersimpan).
        Mengembalikan True bila otomasi benar-benar dimulai."""
        kunci = (awal,)
        entri = baca_entri()
        if not entri:
            self._peringatan_jadwal(kunci + ("link",), "tidak dimulai: Daftar Link kosong.")
            return False
        devices_aktif = self.device_manager.get_device_aktif_ids()
        if not devices_aktif:
            self._peringatan_jadwal(kunci + ("device",),
                                    "tidak dimulai: belum ada device aktif. Mencoba lagi sebentar lagi...")
            self.aksi_refresh_device()
            return False
        rencana, info = susun_rencana_device(entri, devices_aktif, config)
        if len(info["device_kosong"]) == len(devices_aktif):
            self._peringatan_jadwal(kunci + ("bahan",),
                                    "tidak dimulai: tidak ada perangkat yang punya bahan (kata kunci/URL).")
            return False
        if config.get("mode_durasi") == "konten":
            hilang, _total = konten_tanpa_durasi(rencana)
            if hilang:
                self._peringatan_jadwal(
                    kunci + ("durasi",),
                    f"tidak dimulai: {len(hilang)} konten belum punya Durasi Konten "
                    "(klik Convert Durasi di Daftar Link atau pilih durasi Manual).")
                return False
        self.automation_page.reset_tabel()
        berhasil = self.automation.mulai(
            rencana, config.get("durasi_menit", 3.0), int(config.get("jumlah_putaran", 0)),
            pengaturan=config)
        if not berhasil:
            self._peringatan_jadwal(kunci + ("gagal",), "otomasi gagal dimulai.")
            return False
        self.automation.dimulai_jadwal = True
        logger.log(f"Jadwal: otomasi dimulai otomatis ({ringkas_jadwal(config.get('jadwal'))}).", "sukses")
        return True

    def aksi_refresh_device(self) -> None:
        self.device_page.refresh_device()
        self.statusBar().showMessage("Memindai device...")

    def aksi_restart_adb_server(self) -> None:
        self.statusBar().showMessage("Merestart ADB server...")
        _, err = restart_adb_server()
        logger.log("ADB server berhasil di-restart.", "sukses")
        self.statusBar().showMessage("ADB server berhasil di-restart.")
        self.aksi_refresh_device()

    def aksi_bersihkan_log_func(self) -> None:
        konfirmasi = QMessageBox.question(self, "Bersihkan Log", "Hapus tampilan log & file log.txt?")
        if konfirmasi != QMessageBox.Yes:
            return
        self.log_page_full.bersihkan()
        try:
            from adb.logger import LOG_FILE
            open(LOG_FILE, "w", encoding="utf-8").close()
        except Exception:  # noqa: BLE001
            pass
        logger.log("Log dibersihkan oleh pengguna.", "info")

    def aksi_keluar_lisensi(self) -> None:
        """Logout dari lisensi aktif: hapus license.json lokal, lalu tampilkan
        LicenseDialog lagi persis seperti saat aplikasi pertama kali dibuka.
        Kalau isi lisensi baru berhasil -> lanjut pakai app ini (data device
        baru langsung ke-refresh). Kalau dibatalkan -> aplikasi ditutup total."""
        konfirmasi = QMessageBox.question(
            self, "Keluar Lisensi",
            "Anda akan logout dari lisensi ini. Aplikasi akan meminta license "
            "key baru. Lanjutkan?"
        )
        if konfirmasi != QMessageBox.Yes:
            return

        hapus_license_lokal()
        logger.log("Logout dari lisensi. Menunggu license key baru...", "info")

        self.hide()
        dialog_lisensi = LicenseDialog()
        if dialog_lisensi.exec() != QDialog.Accepted:
            # Dibatalkan / gagal verifikasi -> tutup aplikasi sepenuhnya
            QApplication.instance().quit()
            return

        # Lisensi baru berhasil diverifikasi -> tampilkan lagi jendela utama
        # dan segarkan banner sambutan (nama_device & durasi) di Dashboard,
        # serta info lisensi di halaman Pengaturan.
        self.dashboard_page.banner_lisensi.refresh()
        self.settings_page.muat_info_lisensi()
        self.show()
        self.statusBar().showMessage("Lisensi berhasil diganti.")

    # ── State & pengaturan ──
    def _perbarui_state_toolbar(self, status: str) -> None:
        berjalan = status == "berjalan"
        pause = status == "pause"
        self.aksi_mulai.setEnabled(not (berjalan or pause))
        self.aksi_pause.setEnabled(berjalan)
        self.aksi_resume.setEnabled(pause)
        self.aksi_stop.setEnabled(berjalan or pause)

    def _on_status_berubah(self, status: str) -> None:
        teks = {"berjalan": "Automation sedang berjalan...",
                "pause": "Automation dijeda.",
                "berhenti": "Automation berhenti."}
        self.statusBar().showMessage(teks.get(status, ""))

    def _on_automation_selesai(self) -> None:
        logger.log("Automation selesai.", "sukses")

    def closeEvent(self, event) -> None:
        if self.automation.sedang_berjalan:
            konfirmasi = QMessageBox.question(
                self, "Keluar", "Automation masih berjalan. Yakin ingin keluar?"
            )
            if konfirmasi != QMessageBox.Yes:
                event.ignore()
                return
            self.automation.stop()

        # Selain automation, ada beberapa proses lain yang jalan di QThread
        # terpisah (refresh device, cek/terapkan proxy). Kalau aplikasi
        # ditutup persis saat salah satunya masih berjalan, thread itu bisa
        # "dibunuh paksa" oleh Qt tanpa peringatan -> berisiko warning/crash
        # saat proses keluar, khususnya di build .exe.
        proses_aktif = self._daftar_thread_aktif()
        if proses_aktif:
            konfirmasi = QMessageBox.question(
                self, "Keluar",
                "Proses berikut masih berjalan di background:\n"
                f"{', '.join(proses_aktif)}\n\n"
                "Menutup aplikasi sekarang akan menghentikan proses ini secara "
                "paksa. Lanjutkan keluar?"
            )
            if konfirmasi != QMessageBox.Yes:
                event.ignore()
                return
            self._hentikan_semua_thread_background()

        event.accept()

    def _daftar_thread_aktif(self) -> list:
        """Cek semua QThread yang mungkin masih jalan di halaman Perangkat
        & Proxy. Dipakai closeEvent() untuk memberi peringatan ke user."""
        aktif = []
        if getattr(self.device_page, "_refresh_thread", None) and \
                self.device_page._refresh_thread.isRunning():
            aktif.append("Refresh Device")
        if getattr(self.proxy_page, "_check_thread", None) and \
                self.proxy_page._check_thread.isRunning():
            aktif.append("Cek Proxy")
        if getattr(self.proxy_page, "_apply_thread", None) and \
                self.proxy_page._apply_thread.isRunning():
            aktif.append("Terapkan/Reset Proxy ke Device")
        if getattr(self.link_page, "_konversi_thread", None) and \
                self.link_page._konversi_thread.isRunning():
            aktif.append("Konversi Link ke Keyword")
        if getattr(self.link_page, "_durasi_thread", None) and \
                self.link_page._durasi_thread.isRunning():
            aktif.append("Convert Durasi")
        return aktif

    def _hentikan_semua_thread_background(self) -> None:
        """Paksa hentikan thread yang masih aktif (dipanggil setelah user
        konfirmasi keluar walau proses belum selesai)."""
        for thread in (
            getattr(self.device_page, "_refresh_thread", None),
            getattr(self.proxy_page, "_check_thread", None),
            getattr(self.proxy_page, "_apply_thread", None),
            getattr(self.link_page, "_konversi_thread", None),
            getattr(self.link_page, "_durasi_thread", None),
        ):
            if thread and thread.isRunning():
                thread.terminate()
                thread.wait(2000)
