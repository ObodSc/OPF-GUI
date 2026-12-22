

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from typing import Optional

import requests

from adb.logger import logger

# ── GANTI URL INI setelah Apps Script di-deploy sebagai Web App ──
APPS_SCRIPT_URL = "https://script.google.com/macros/s/AKfycbyJEe9gCb8kAybsFrs-RYSbZGqCyHeaRg3x1LUNnupGdraBMXQswwOW1qy4LXkDAv2t7w/exec"

from adb.paths import CONFIG_DIR

LICENSE_FILE = os.path.join(CONFIG_DIR, "license.json")

PANJANG_KEY = 20


def normalize_key(key: str) -> str:
    """Buang spasi/tanda hubung, jadikan huruf besar. Supaya key yang
    ditulis dengan/tanpa format 'XXXXX-XXXXX-XXXXX-XXXXX' tetap dianggap sama."""
    return re.sub(r"[^A-Z0-9]", "", key.strip().upper())


def format_key(key: str) -> str:
    """Format tampilan: XXXXX-XXXXX-XXXXX-XXXXX."""
    key = normalize_key(key)
    return "-".join(key[i:i + 5] for i in range(0, len(key), 5))


# ---------- Penyimpanan lokal (config/license.json) ----------

def muat_license_tersimpan() -> Optional[dict]:
    if not os.path.exists(LICENSE_FILE):
        return None
    try:
        with open(LICENSE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def simpan_license_lokal(key: str, hasil_cek: dict) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    data = {
        "license_key": normalize_key(key),
        "terakhir_dicek": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "expired": hasil_cek.get("expired"),
        "nama_device": hasil_cek.get("nama_device"),
    }
    with open(LICENSE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def hapus_license_lokal() -> None:
    if os.path.exists(LICENSE_FILE):
        os.remove(LICENSE_FILE)


# ---------- Pengecekan ke server (Google Apps Script) ----------

def cek_license(key: str, timeout: int = 10) -> dict:
    """
    Mengecek satu license key ke Google Apps Script Web App.

    Return dict:
        {
            "valid": bool,
            "pesan": str,               # pesan untuk ditampilkan ke user
            "expired": str | None,      # "YYYY-MM-DD"
            "sisa_hari": int | None,
            "nama_device": str | None,
            "error_koneksi": bool,      # True kalau gagal karena jaringan, bukan karena key salah
        }
    """
    key_bersih = normalize_key(key)

    if len(key_bersih) != PANJANG_KEY:
        return {
            "valid": False,
            "pesan": f"Format key tidak valid (harus {PANJANG_KEY} karakter huruf/angka).",
            "error_koneksi": False,
        }

    if "PASTE_URL_WEB_APP" in APPS_SCRIPT_URL:
        return {
            "valid": False,
            "pesan": "APPS_SCRIPT_URL belum diisi di adb/license_manager.py. "
                      "Deploy Apps Script dulu, lalu tempel URL-nya.",
            "error_koneksi": False,
        }

    try:
        r = requests.get(APPS_SCRIPT_URL, params={"key": key_bersih}, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except Exception as e:  # noqa: BLE001
        logger.log(f"Gagal menghubungi server lisensi: {e}", "error")
        return {
            "valid": False,
            "pesan": f"Gagal menghubungi server lisensi. Periksa koneksi internet.\n({e})",
            "error_koneksi": True,
        }

    if not data.get("found"):
        return {"valid": False, "pesan": "License key tidak ditemukan.", "error_koneksi": False}

    status = str(data.get("status", "")).strip().lower()
    expired_str = data.get("expired")
    nama_device = data.get("nama_device")

    if status != "aktif":
        return {
            "valid": False,
            "pesan": f"License berstatus '{status}' (nonaktif/dicabut oleh admin).",
            "expired": expired_str,
            "nama_device": nama_device,
            "error_koneksi": False,
        }

    try:
        tgl_expired = datetime.strptime(str(expired_str), "%Y-%m-%d").date()
    except Exception:  # noqa: BLE001
        return {
            "valid": False,
            "pesan": "Format tanggal expired dari server tidak valid.",
            "error_koneksi": False,
        }

    if tgl_expired < date.today():
        return {
            "valid": False,
            "pesan": f"License sudah expired pada {expired_str}.",
            "expired": expired_str,
            "nama_device": nama_device,
            "error_koneksi": False,
        }

    sisa_hari = (tgl_expired - date.today()).days
    logger.log(f"License key valid, sisa {sisa_hari} hari.", "sukses")
    return {
        "valid": True,
        "pesan": "License aktif.",
        "expired": expired_str,
        "sisa_hari": sisa_hari,
        "nama_device": nama_device,
        "error_koneksi": False,
    }
