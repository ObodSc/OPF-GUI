"""
Modul Paths
=============
Menentukan lokasi folder `config/` dan `data/` (tempat license.json,
config.json, listlink.txt, proxy.txt, log.txt disimpan) secara PORTABLE:

- Mode development (dijalankan `python main.py`): folder root project,
  sama seperti sebelumnya. Tidak ada perubahan perilaku saat development.
- Mode .exe (hasil build PyInstaller): folder TEMPAT `.exe` itu berada
  secara fisik di disk (bukan folder temp ekstraksi PyInstaller yang
  otomatis terhapus tiap aplikasi ditutup).

Kenapa harus begini: PyInstaller (--onefile) mengekstrak seluruh isi
`.exe` ke folder temporary (`%TEMP%\\_MEIxxxxxx`) tiap kali dijalankan,
dan folder itu DIHAPUS OTOMATIS begitu aplikasi ditutup. Kalau
license.json/config.json/dll ditulis ke situ, semua perubahan akan
hilang setiap kali aplikasi ditutup.

Dengan pendekatan folder di sebelah .exe ini, data BERSIFAT PORTABLE:
- Tetap tersimpan antar sesi (buka-tutup aplikasi) selama foldernya ada.
- Kalau folder aplikasi (berisi .exe + config/ + data/) dihapus atau
  di-install ulang di lokasi baru -> data ikut hilang/mulai dari nol.
  (Sesuai kebutuhan: install ulang = bersih total, tanpa sisa data lama.)
"""

from __future__ import annotations

import os
import shutil
import sys


def get_base_dir() -> str:
    """Folder dasar aplikasi.

    - Frozen (.exe hasil PyInstaller): folder tempat .exe itu berada.
    - Development (python main.py): folder root project (2 level di atas
      file ini, yaitu adb/paths.py -> adb/ -> root project).
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_bundled_dir() -> str:
    """Folder tempat file bawaan/template hasil bundling PyInstaller berada
    (folder temp ekstraksi `_MEIPASS`). Dipakai HANYA untuk mengambil salinan
    default pertama kali, bukan untuk baca/tulis data yang berubah-ubah."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS  # type: ignore[attr-defined]
    return get_base_dir()


CONFIG_DIR = os.path.join(get_base_dir(), "config")
DATA_DIR = os.path.join(get_base_dir(), "data")

# Daftar file template default yang perlu disalin sekali di awal (kalau
# folder eksternal di sebelah .exe belum punya file itu sama sekali).
_TEMPLATE_FILES = {
    "config": ["config.json"],
    "data": ["proxy.txt", "listlink.txt"],
}

_sudah_warning_fallback_adb = False  # supaya warning cuma dicatat sekali, gak spam log


def get_adb_exe_path() -> str:
    """Path lengkap ke executable adb yang dipakai untuk menjalankan
    perintah ADB. Prioritas:
      1. adb.exe yang di-bundle di dalam .exe (lihat binaries=[...] di
         spec PyInstaller) -> supaya .exe benar-benar mandiri, tidak
         bergantung pada adb yang terinstall di sistem/PATH pengguna.
      2. Fallback ke 'adb' polos dari PATH sistem (dipakai saat
         development / kalau file bundled tidak ditemukan)."""
    global _sudah_warning_fallback_adb

    nama_adb = "adb.exe" if os.name == "nt" else "adb"
    kandidat = os.path.join(get_bundled_dir(), "adb", nama_adb)
    if os.path.exists(kandidat):
        return kandidat

    # Fallback ini sebelumnya senyap total. Kalau ini kejadian di build .exe
    # resmi (bukan mode development), biasanya artinya adb.exe lupa/gagal
    # ikut di-bundle saat build -> perlu ketauan dari Log Aktivitas, bukan
    # gagal diam-diam di semua fitur ADB.
    if getattr(sys, "frozen", False) and not _sudah_warning_fallback_adb:
        _sudah_warning_fallback_adb = True
        try:
            from adb.logger import logger  # import lokal, hindari circular import
            logger.log(
                "adb.exe bundled tidak ditemukan di dalam .exe, memakai 'adb' "
                "dari PATH sistem. Kalau ADB tidak berfungsi, pastikan "
                "adb.exe/AdbWinApi.dll/AdbWinUsbApi.dll ikut di-bundle saat build.",
                "warning",
            )
        except Exception:  # noqa: BLE001
            pass

    return "adb"


def pastikan_folder_data_siap() -> None:
    """Dipanggil SEKALI di paling awal main.py, sebelum modul lain membaca
    config/license/data apapun. Memastikan folder config/ & data/ ada di
    sebelah .exe, dan berisi file default kalau ini pertama kali dijalankan
    (folder/file belum pernah dibuat sebelumnya di lokasi ini)."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    os.makedirs(DATA_DIR, exist_ok=True)

    bundled = get_bundled_dir()
    for nama_folder, daftar_file in _TEMPLATE_FILES.items():
        folder_sumber = os.path.join(bundled, nama_folder)
        folder_tujuan = os.path.join(get_base_dir(), nama_folder)
        for nama_file in daftar_file:
            sumber = os.path.join(folder_sumber, nama_file)
            tujuan = os.path.join(folder_tujuan, nama_file)
            if os.path.exists(sumber) and not os.path.exists(tujuan):
                try:
                    shutil.copy2(sumber, tujuan)
                except Exception:  # noqa: BLE001
                    pass  # gagal copy default bukan fatal, biarkan file dibuat kosong oleh modul terkait
