"""
Preset Pengaturan
===================
Menyimpan beberapa "paket pengaturan" bernama di config/preset.json:
    {"Santai": {...nilai pengaturan...}, "Cepat": {...}}
Hanya pengaturan perilaku yang disimpan (lihat PRESET_KUNCI di settings_page);
daftar link, proxy, statistik, dan pengaturan per-HP TIDAK ikut.
"""

from __future__ import annotations

import json
import os

from adb.paths import CONFIG_DIR

PRESET_FILE = os.path.join(CONFIG_DIR, "preset.json")
PANJANG_NAMA_MAKS = 40


def _bersihkan_nama(nama: str) -> str:
    nama = " ".join(str(nama or "").split())
    if not nama:
        raise ValueError("Nama preset tidak boleh kosong.")
    if len(nama) > PANJANG_NAMA_MAKS:
        raise ValueError(f"Nama preset maksimal {PANJANG_NAMA_MAKS} karakter.")
    return nama


def _cari(semua: dict, nama: str):
    """Nama asli yang cocok tanpa membedakan huruf besar/kecil, atau None."""
    for k in semua:
        if k.lower() == nama.lower():
            return k
    return None


def muat_semua(path: str = PRESET_FILE) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError, OSError):
        return {}


def _tulis(semua: dict, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sementara = path + ".tmp"
    with open(sementara, "w", encoding="utf-8") as f:
        json.dump(semua, f, indent=2, ensure_ascii=False)
    os.replace(sementara, path)


def simpan_baru(nama: str, nilai: dict, path: str = PRESET_FILE) -> str:
    """Buat preset baru. Melempar ValueError bila namanya sudah dipakai."""
    nama = _bersihkan_nama(nama)
    semua = muat_semua(path)
    if _cari(semua, nama) is not None:
        raise ValueError(f"Preset '{nama}' sudah ada.")
    semua[nama] = dict(nilai)
    _tulis(semua, path)
    return nama


def perbarui(nama: str, nilai: dict, path: str = PRESET_FILE) -> None:
    """Ganti isi preset yang sudah ada dengan `nilai`."""
    semua = muat_semua(path)
    asli = _cari(semua, nama)
    if asli is None:
        raise ValueError(f"Preset '{nama}' tidak ditemukan.")
    semua[asli] = dict(nilai)
    _tulis(semua, path)


def ganti_nama(lama: str, baru: str, path: str = PRESET_FILE) -> str:
    baru = _bersihkan_nama(baru)
    semua = muat_semua(path)
    asli = _cari(semua, lama)
    if asli is None:
        raise ValueError(f"Preset '{lama}' tidak ditemukan.")
    bentrok = _cari(semua, baru)
    if bentrok is not None and bentrok != asli:
        raise ValueError(f"Preset '{baru}' sudah ada.")
    isi = semua.pop(asli)
    semua[baru] = isi
    _tulis(semua, path)
    return baru


def hapus(nama: str, path: str = PRESET_FILE) -> None:
    semua = muat_semua(path)
    asli = _cari(semua, nama)
    if asli is None:
        raise ValueError(f"Preset '{nama}' tidak ditemukan.")
    del semua[asli]
    _tulis(semua, path)
