# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_submodules
import certifi

hiddenimports = collect_submodules("PySide6") + ["certifi"] + collect_submodules("yt_dlp")

a = Analysis(
    ['main.py'],
    pathex=[],

    binaries=[
        ('adb/adb.exe', 'adb'),
        ('adb/AdbWinApi.dll', 'adb'),  # dibutuhkan supaya adb bisa deteksi
                                           # device via kabel USB di sebagian
                                           # besar Windows
        ('adb/fastboot.exe', 'adb'),
    ],

    datas=[
        ('assets', 'assets'),
        ('config', 'config'),
        ('data', 'data'),
        (certifi.where(), 'certifi'),  # cacert.pem, dibutuhkan requests untuk HTTPS
    ],

    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='OPF by ObodSC',
    icon='assets/icon/logo.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)