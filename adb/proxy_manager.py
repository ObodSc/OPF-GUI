"""
Modul Proxy Manager
======================
Fitur: parsing file proxy.txt, cek status proxy (paralel, dari PC tanpa
lewat device), auto-assign round-robin ke device, dan terapkan proxy ke
device via ADB (global http_proxy setting).

Diintegrasikan ke struktur project (memakai `logger` yang sama dengan
modul lain, serta bekerja langsung dengan objek `DeviceInfo` dari
DeviceManager, bukan dict terpisah) supaya nyambung dengan tabel
Perangkat & GUI yang sudah ada.
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Dict, List, Optional, Tuple

import requests

from adb.adb_manager import jalankan_adb
from adb.device_manager import DeviceInfo
from adb.logger import logger

from adb.paths import DATA_DIR

PROXY_FILE_DEFAULT = os.path.join(DATA_DIR, "proxy.txt")


# ---------- 1. STRUKTUR DATA PROXY ----------

class ProxyInfo:
    """Struktur data satu proxy. Menggantikan dict polos supaya konsisten
    dengan gaya class DeviceInfo/DeviceManager yang sudah ada di project."""

    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.status = "unchecked"   # unchecked | OK | GAGAL
        self.country: Optional[str] = None
        self.ip: Optional[str] = None
        self.error: Optional[str] = None

    @property
    def alamat(self) -> str:
        return f"{self.host}:{self.port}"

    def __repr__(self) -> str:  # pragma: no cover - debug only
        return f"ProxyInfo({self.alamat}, status={self.status})"


# ---------- 2. PARSING FILE PROXY.TXT ----------

def parse_proxy_file(filepath: str = PROXY_FILE_DEFAULT) -> List[ProxyInfo]:
    """
    Membaca file proxy.txt, format yang didukung per baris:
        host:port
    Baris kosong atau diawali '#' akan diabaikan.
    """
    proxies: List[ProxyInfo] = []
    if not os.path.exists(filepath):
        logger.log(f"File proxy tidak ditemukan: {filepath}", "warning")
        return proxies

    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(":")
            if len(parts) != 2:
                continue
            host, port = parts[0].strip(), parts[1].strip()
            if not port.isdigit():
                continue
            proxies.append(ProxyInfo(host, int(port)))

    logger.log(f"{len(proxies)} proxy dimuat dari {os.path.basename(filepath)}.", "info")
    return proxies


# ---------- 3. CEK PROXY (dari PC, tanpa lewat device) ----------

def check_single_proxy(proxy: ProxyInfo, timeout: int = 8) -> ProxyInfo:
    """
    Cek satu proxy: hidup/mati + negara terdeteksi.
    Request dikirim langsung dari PC lewat proxy tsb, tidak menyentuh HP sama sekali.
    """
    proxy_url = f"http://{proxy.host}:{proxy.port}"
    proxies_dict = {"http": proxy_url, "https": proxy_url}

    try:
        r = requests.get("https://ipinfo.io/json", proxies=proxies_dict, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        proxy.status = "OK"
        proxy.ip = data.get("ip")
        proxy.country = data.get("country")
        proxy.error = None
    except Exception as e:  # noqa: BLE001
        proxy.status = "GAGAL"
        proxy.error = str(e)
    return proxy


def check_all_proxies(
    proxies: List[ProxyInfo],
    max_workers: int = 10,
    progress_callback: Optional[Callable[[int, int, ProxyInfo], None]] = None,
) -> List[ProxyInfo]:
    """
    Cek semua proxy secara paralel (thread pool).
    progress_callback(done, total, proxy) dipanggil tiap satu proxy selesai
    dicek, berguna untuk update progress bar di GUI.
    """
    total = len(proxies)
    done = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_proxy = {executor.submit(check_single_proxy, p): p for p in proxies}
        for future in as_completed(future_to_proxy):
            done += 1
            result = future.result()
            status_log = "sukses" if result.status == "OK" else "error"
            logger.log(
                f"Cek proxy {result.alamat} -> {result.status} ({result.country or '-'})",
                status_log,
            )
            if progress_callback:
                progress_callback(done, total, result)

    return proxies


# ---------- 4. AUTO-ASSIGN ROUND-ROBIN KE DEVICE ----------

def assign_proxies_round_robin(
    devices: List[DeviceInfo],
    proxies: List[ProxyInfo],
    hanya_proxy_ok: bool = True,
) -> List[DeviceInfo]:
    """
    Bagi proxy ke device secara berurutan dengan wrap-around.
    Contoh: 15 proxy, 20 device -> device 1-15 dapat proxy 1-15,
    device 16-20 dapat proxy 1-5 lagi (ulang dari awal).

    devices: list DeviceInfo (dari DeviceManager)
    proxies: list ProxyInfo hasil parse_proxy_file / check_all_proxies
    hanya_proxy_ok: kalau True, proxy berstatus 'GAGAL' dilewati (tidak
        dipakai untuk assignment), kecuali semua proxy gagal.

    Return: devices yang sudah punya atribut `assigned_proxy`.
    """
    kandidat = [p for p in proxies if p.status == "OK"] if hanya_proxy_ok else list(proxies)
    if not kandidat:
        kandidat = list(proxies)  # fallback: tetap assign walau belum/tidak lolos cek

    if not kandidat:
        raise ValueError("Daftar proxy kosong, tidak bisa melakukan assignment.")

    jumlah_proxy = len(kandidat)
    for i, device in enumerate(devices):
        proxy = kandidat[i % jumlah_proxy]
        device.assigned_proxy = proxy
        device.proxy_status = "assigned"

    logger.log(
        f"Auto-assign round-robin selesai: {len(devices)} device <- {jumlah_proxy} proxy.",
        "info",
    )
    return devices


def hitung_ringkasan_sharing(devices: List[DeviceInfo]) -> Dict[Tuple[str, int], List[str]]:
    """
    Utilitas tambahan: kelompokkan device mana saja yang berbagi proxy sama.
    Berguna untuk badge 'Shared' di UI.
    Return: dict {(host,port): [list_serial_device]}
    """
    grouping: Dict[Tuple[str, int], List[str]] = {}
    for device in devices:
        proxy = getattr(device, "assigned_proxy", None)
        if not proxy:
            continue
        key = (proxy.host, proxy.port)
        grouping.setdefault(key, []).append(device.serial)
    return grouping


# ---------- 5. TERAPKAN PROXY KE DEVICE VIA ADB ----------

def apply_proxy_to_device(serial: str, host: str, port: int, timeout: int = 10) -> dict:
    """
    Set global http_proxy pada device Android via ADB.
    Cocok untuk trafik WebView/Chrome/app yang mematuhi system proxy setting.
    Memakai jalankan_adb() yang sama dengan modul adb_manager.py lain,
    supaya konsisten dengan cara ADB dipanggil di seluruh project.
    """
    try:
        out, err = jalankan_adb(
            ["shell", "settings", "put", "global", "http_proxy", f"{host}:{port}"],
            serial,
        )
        if not err:
            return {"serial": serial, "status": "OK"}
        return {"serial": serial, "status": "GAGAL", "error": err}
    except Exception as e:  # noqa: BLE001
        return {"serial": serial, "status": "GAGAL", "error": str(e)}


def clear_proxy_device(serial: str, timeout: int = 10) -> dict:
    """Hapus/reset proxy setting pada device (kembali ke koneksi langsung)."""
    try:
        out, err = jalankan_adb(
            ["shell", "settings", "put", "global", "http_proxy", ":0"],
            serial,
        )
        if not err:
            return {"serial": serial, "status": "OK"}
        return {"serial": serial, "status": "GAGAL", "error": err}
    except Exception as e:  # noqa: BLE001
        return {"serial": serial, "status": "GAGAL", "error": str(e)}


def apply_all_assigned_proxies(
    devices: List[DeviceInfo],
    max_workers: int = 10,
    progress_callback: Optional[Callable[[int, int, dict], None]] = None,
) -> List[dict]:
    """
    Terapkan proxy ke semua device sesuai hasil assign_proxies_round_robin,
    dijalankan paralel supaya cepat untuk banyak device.
    """
    total = len(devices)
    done = 0
    hasil: List[dict] = []

    def _apply(device: DeviceInfo) -> dict:
        proxy = getattr(device, "assigned_proxy", None)
        if not proxy:
            return {"serial": device.serial, "status": "GAGAL", "error": "Belum ada proxy di-assign"}
        return apply_proxy_to_device(device.serial, proxy.host, proxy.port)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_device = {executor.submit(_apply, d): d for d in devices}
        for future in as_completed(future_to_device):
            done += 1
            result = future.result()
            hasil.append(result)
            device = future_to_device[future]
            if result["status"] == "OK":
                device.proxy_status = "diterapkan"
                logger.log(f"Proxy diterapkan ke {device.serial}.", "sukses")
            else:
                device.proxy_status = "gagal"
                logger.log(
                    f"Gagal menerapkan proxy ke {device.serial}: {result.get('error')}",
                    "error",
                )
            if progress_callback:
                progress_callback(done, total, result)

    return hasil


def clear_all_proxies(
    devices: List[DeviceInfo],
    max_workers: int = 10,
    progress_callback: Optional[Callable[[int, int, dict], None]] = None,
) -> List[dict]:
    """Reset proxy semua device sekaligus (paralel), dipakai tombol 'Reset Proxy'."""
    total = len(devices)
    done = 0
    hasil: List[dict] = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_device = {executor.submit(clear_proxy_device, d.serial): d for d in devices}
        for future in as_completed(future_to_device):
            done += 1
            result = future.result()
            hasil.append(result)
            device = future_to_device[future]
            device.assigned_proxy = None
            device.proxy_status = "belum di-assign"
            if result["status"] == "OK":
                logger.log(f"Proxy pada {device.serial} berhasil direset.", "sukses")
            else:
                logger.log(f"Gagal reset proxy {device.serial}: {result.get('error')}", "error")
            if progress_callback:
                progress_callback(done, total, result)

    return hasil
