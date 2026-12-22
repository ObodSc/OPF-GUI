"""
Ekspor Statistik
==================
Menulis data statistik (rentang tanggal terpilih) ke CSV atau Excel.
Logika murni tanpa Qt; data diambil dari Statistik.snapshot_harian().
"""

from __future__ import annotations

import csv
import os
from datetime import date, timedelta
from typing import Dict, List


def format_durasi(detik: float) -> str:
    detik = int(max(0, detik))
    return f"{detik // 3600:02d}:{(detik % 3600) // 60:02d}:{detik % 60:02d}"


def teks_alasan(alasan: Dict[str, int]) -> str:
    if not alasan:
        return ""
    urut = sorted(alasan.items(), key=lambda kv: -kv[1])
    return "; ".join(f"{a} ×{n}" for a, n in urut)


def _hari_dalam(harian: dict, dari: date, sampai: date) -> List[tuple]:
    hasil, tgl = [], dari
    while tgl <= sampai:
        hasil.append((tgl, harian.get(tgl.strftime("%Y-%m-%d"))))
        tgl += timedelta(days=1)
    return hasil


def baris_harian(harian: dict, dari: date, sampai: date) -> List[list]:
    baris = []
    for tgl, v in _hari_dalam(harian, dari, sampai):
        v = v or {"sukses": 0, "gagal": 0, "putaran": 0, "detik": 0.0, "alasan": {}}
        total = v["sukses"] + v["gagal"]
        vpm = (total / (v["detik"] / 60)) if v["detik"] > 0 else 0.0
        baris.append([tgl.isoformat(), total, v["sukses"], v["gagal"], v["putaran"],
                      format_durasi(v["detik"]), round(vpm, 2), teks_alasan(v["alasan"])])
    return baris


def baris_per_device(harian: dict, dari: date, sampai: date) -> List[list]:
    baris = []
    for tgl, v in _hari_dalam(harian, dari, sampai):
        if not v:
            continue
        for nama in sorted(v["devices"]):
            dv = v["devices"][nama]
            baris.append([tgl.isoformat(), nama, dv["sukses"] + dv["gagal"], dv["sukses"],
                          dv["gagal"], teks_alasan(dv["alasan"])])
    return baris


KOLOM_HARIAN = ["Tanggal", "Total Visit", "Sukses", "Gagal", "Putaran",
                "Lama Aktif", "Visit per Menit", "Alasan Gagal"]
KOLOM_DEVICE = ["Tanggal", "Device", "Total Visit", "Sukses", "Gagal", "Alasan Gagal"]


def tulis_csv(path: str, harian: dict, dari: date, sampai: date) -> List[str]:
    """Tulis 2 file CSV: <path> (per hari) dan <path>_per_device.csv.
    Memakai utf-8-sig supaya karakter Indonesia tampil benar saat dibuka di Excel."""
    dasar, _ = os.path.splitext(path)
    path_harian = dasar + ".csv"
    path_device = dasar + "_per_device.csv"
    with open(path_harian, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(KOLOM_HARIAN)
        w.writerows(baris_harian(harian, dari, sampai))
    with open(path_device, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(KOLOM_DEVICE)
        w.writerows(baris_per_device(harian, dari, sampai))
    return [path_harian, path_device]


def tulis_excel(path: str, harian: dict, dari: date, sampai: date) -> str:
    """Tulis satu file .xlsx berisi sheet Ringkasan, Harian, dan Per Device.
    Butuh library openpyxl (ImportError bila belum terpasang)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    harian_baris = baris_harian(harian, dari, sampai)
    device_baris = baris_per_device(harian, dari, sampai)
    total_sukses = sum(b[2] for b in harian_baris)
    total_gagal = sum(b[3] for b in harian_baris)
    total_putaran = sum(b[4] for b in harian_baris)
    detik = sum(
        (v["detik"] if v else 0.0) for _, v in _hari_dalam(harian, dari, sampai))
    total = total_sukses + total_gagal
    vpm = (total / (detik / 60)) if detik > 0 else 0.0

    wb = Workbook()
    ws = wb.active
    ws.title = "Ringkasan"
    ringkasan = [
        ("Periode", f"{dari.isoformat()} s/d {sampai.isoformat()}"),
        ("Total Visit", total), ("Sukses", total_sukses), ("Gagal", total_gagal),
        ("Putaran", total_putaran), ("Lama Aktif", format_durasi(detik)),
        ("Visit per Menit", round(vpm, 2)),
    ]
    for b in ringkasan:
        ws.append(list(b))
    for sel in ws["A"]:
        sel.font = Font(bold=True)

    def sheet(nama: str, kolom: list, baris: list):
        s = wb.create_sheet(nama)
        s.append(kolom)
        for b in baris:
            s.append(b)
        for sel in s[1]:
            sel.font = Font(bold=True, color="FFFFFF")
            sel.fill = PatternFill("solid", fgColor="0097A7")
            sel.alignment = Alignment(horizontal="center")
        s.freeze_panes = "A2"
        return s

    sheet("Harian", KOLOM_HARIAN, harian_baris)
    sheet("Per Device", KOLOM_DEVICE, device_baris)
    for s in wb.worksheets:
        for i, kolom in enumerate(s.columns, 1):
            lebar = max((len(str(c.value)) for c in kolom if c.value is not None), default=8)
            s.column_dimensions[get_column_letter(i)].width = min(60, lebar + 3)
    wb.save(path)
    return path
