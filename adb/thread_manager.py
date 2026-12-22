"""
Modul Thread Manager
======================
Berisi wrapper QThread untuk operasi yang tidak boleh memblokir GUI
(scan device), serta helper ThreadMonitor untuk panel "Thread Monitor"
pada halaman Otomasi. Ini murni infrastruktur GUI tambahan dan tidak
menyentuh algoritma automation/ADB yang sudah ada.
"""

from __future__ import annotations

import threading
from typing import Callable, List

from PySide6.QtCore import QThread, Signal

from adb.device_manager import DeviceInfo, DeviceManager
from adb.proxy_manager import ProxyInfo


class DeviceRefreshThread(QThread):
    """Menjalankan device_manager.refresh() di background thread agar
    proses scan ADB (yang bisa memakan waktu beberapa detik) tidak
    membekukan tampilan GUI."""

    selesai = Signal(list)   # List[DeviceInfo]
    error = Signal(str)

    def __init__(self, device_manager: DeviceManager, parent=None):
        super().__init__(parent)
        self.device_manager = device_manager

    def run(self) -> None:
        try:
            hasil: List[DeviceInfo] = self.device_manager.refresh()
            self.selesai.emit(hasil)
        except Exception as e:  # noqa: BLE001
            self.error.emit(str(e))


class ProxyCheckThread(QThread):
    """Menjalankan check_all_proxies() di background thread agar proses
    cek banyak proxy (bisa memakan waktu beberapa detik/menit) tidak
    membekukan tampilan GUI. Mengikuti pola DeviceRefreshThread di atas."""

    progress = Signal(int, int, object)  # done, total, ProxyInfo
    selesai = Signal(list)               # List[ProxyInfo]
    error = Signal(str)

    def __init__(self, proxies: List[ProxyInfo], max_workers: int = 10, parent=None):
        super().__init__(parent)
        self.proxies = proxies
        self.max_workers = max_workers

    def run(self) -> None:
        from adb.proxy_manager import check_all_proxies
        try:
            hasil = check_all_proxies(
                self.proxies,
                max_workers=self.max_workers,
                progress_callback=lambda d, t, p: self.progress.emit(d, t, p),
            )
            self.selesai.emit(hasil)
        except Exception as e:  # noqa: BLE001
            self.error.emit(str(e))


class ProxyApplyThread(QThread):
    """Menjalankan apply_all_assigned_proxies() atau clear_all_proxies()
    di background thread, dipilih lewat parameter `mode`."""

    progress = Signal(int, int, dict)  # done, total, hasil_per_device
    selesai = Signal(list)             # List[dict]
    error = Signal(str)

    def __init__(self, devices: List[DeviceInfo], mode: str = "apply",
                 max_workers: int = 10, parent=None):
        super().__init__(parent)
        self.devices = devices
        self.mode = mode  # "apply" | "clear"
        self.max_workers = max_workers

    def run(self) -> None:
        from adb.proxy_manager import apply_all_assigned_proxies, clear_all_proxies
        try:
            fungsi = apply_all_assigned_proxies if self.mode == "apply" else clear_all_proxies
            hasil = fungsi(
                self.devices,
                max_workers=self.max_workers,
                progress_callback=lambda d, t, r: self.progress.emit(d, t, r),
            )
            self.selesai.emit(hasil)
        except Exception as e:  # noqa: BLE001
            self.error.emit(str(e))


class KonversiLinkThread(QThread):
    """Mengonversi daftar link menjadi keyword secara berurutan di background
    thread (pengambilan info video lewat yt_dlp butuh internet & lambat), agar
    GUI tidak freeze. Mengikuti pola thread lain di file ini."""

    progress = Signal(int, int, dict)  # done, total, hasil satu link
    status = Signal(str)               # keterangan langkah yang sedang berjalan
    selesai = Signal(list)             # List[dict]
    error = Signal(str)

    def __init__(self, links: List[str], jumlah_keyword: int, parent=None):
        super().__init__(parent)
        self.links = links
        self.jumlah_keyword = jumlah_keyword

    def run(self) -> None:
        from adb.keyword_converter import konversi_satu_link
        try:
            hasil: List[dict] = []
            total = len(self.links)
            for i, link in enumerate(self.links, 1):
                self.status.emit(f"Link {i}/{total}: mengambil info video...")
                data = konversi_satu_link(
                    link, self.jumlah_keyword,
                    progres=lambda teks, n=i: self.status.emit(f"Link {n}/{total}: {teks}"))
                hasil.append(data)
                self.progress.emit(i, total, data)
            self.selesai.emit(hasil)
        except Exception as e:  # noqa: BLE001
            self.error.emit(str(e))


class KonversiDurasiThread(QThread):
    """Mendeteksi durasi asli tiap link (yt_dlp) berurutan di background thread."""

    progress = Signal(int, int, dict)  # done, total, hasil satu link
    status = Signal(str)
    selesai = Signal(list)             # List[dict]
    error = Signal(str)

    def __init__(self, links: List[str], parent=None):
        super().__init__(parent)
        self.links = links

    def run(self) -> None:
        from adb.keyword_converter import konversi_durasi_satu_link
        try:
            hasil: List[dict] = []
            total = len(self.links)
            for i, link in enumerate(self.links, 1):
                self.status.emit(f"Link {i}/{total}: mendeteksi durasi...")
                data = konversi_durasi_satu_link(link)
                hasil.append(data)
                self.progress.emit(i, total, data)
            self.selesai.emit(hasil)
        except Exception as e:  # noqa: BLE001
            self.error.emit(str(e))


class LicenseCheckThread(QThread):
    """Menjalankan cek_license() di background thread agar request ke
    Google Apps Script tidak membekukan dialog lisensi saat startup."""

    selesai = Signal(dict)  # hasil dari license_manager.cek_license()

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key

    def run(self) -> None:
        from adb.license_manager import cek_license
        hasil = cek_license(self.key)
        self.selesai.emit(hasil)


class ThreadMonitor:
    """Memberikan ringkasan status thread yang sedang berjalan untuk
    ditampilkan pada panel Thread Monitor di halaman Otomasi."""

    def __init__(self) -> None:
        self.task_selesai = 0
        self._lock = threading.Lock()

    def tambah_task_selesai(self) -> None:
        with self._lock:
            self.task_selesai += 1

    def ringkasan(self, task_berjalan: int = 0) -> dict:
        thread_aktif = threading.active_count()
        with self._lock:
            selesai = self.task_selesai
        return {
            "thread_aktif": thread_aktif,
            "thread_idle": max(0, thread_aktif - task_berjalan - 1),
            "task_berjalan": task_berjalan,
            "task_selesai": selesai,
        }
