
from __future__ import annotations

import os
import sys

from PySide6.QtWidgets import QApplication, QDialog

from adb.paths import pastikan_folder_data_siap
from gui.license_dialog import LicenseDialog
from gui.main_window import MainWindow

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
THEME_PATH = os.path.join(BASE_DIR, "assets", "theme", "dark_theme.qss")


def muat_stylesheet(app: QApplication) -> None:
    # THEME_PATH pakai __file__ (folder bundled saat .exe), karena file
    # tema ini bawaan/read-only, bukan data yang berubah -> aman tetap di
    # dalam .exe seperti biasa.
    if os.path.exists(THEME_PATH):
        with open(THEME_PATH, "r", encoding="utf-8") as f:
            # @@TEMA@@ = lokasi folder tema (untuk gambar centang checkbox).
            tema_dir = os.path.dirname(THEME_PATH).replace("\\", "/")
            app.setStyleSheet(f.read().replace("@@TEMA@@", tema_dir))


def main() -> None:
    # PENTING: siapkan folder config/ & data/ eksternal (di sebelah .exe)
    # SEBELUM modul lain manapun mencoba baca/tulis license.json,
    # config.json, listlink.txt, atau proxy.txt. Lihat adb/paths.py untuk
    # penjelasan lengkap kenapa ini perlu untuk build .exe.
    pastikan_folder_data_siap()

    app = QApplication(sys.argv)
    app.setApplicationName("OPF (Otomasi Perangkat ADB) - Dibuat oleh ObodSC")
    muat_stylesheet(app)

    # ── Verifikasi lisensi sebelum aplikasi dibuka ──
    dialog_lisensi = LicenseDialog()
    if dialog_lisensi.exec() != QDialog.Accepted:
        sys.exit(0)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
