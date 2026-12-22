"""
Jadwal Otomatis
=================
Logika murni (tanpa Qt) untuk jadwal: kapan jendela waktu aktif.

Jadwal disimpan di config.json pada kunci "jadwal":
    {"aktif": bool, "mulai": "HH:MM", "berhenti": "HH:MM",
     "hari": [0..6]  (0 = Senin ... 6 = Minggu),
     "tunggu_selesai": bool}   # saat jam berhenti: selesaikan tontonan yang sedang jalan

Jendela yang melewati tengah malam didukung (mis. 22:00 -> 06:00); hari yang
dicentang adalah hari saat jendela itu DIMULAI.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

NAMA_HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]

DEFAULT_JADWAL = {
    "aktif": False,
    "mulai": "08:00",
    "berhenti": "22:00",
    "hari": [0, 1, 2, 3, 4, 5, 6],
    "tunggu_selesai": True,
}


def parse_jam(teks, cadangan: str) -> time:
    try:
        jam, menit = str(teks).strip().split(":")
        return time(int(jam), int(menit))
    except (ValueError, TypeError):
        jam, menit = cadangan.split(":")
        return time(int(jam), int(menit))


def normalisasi_jadwal(data) -> dict:
    """Isi yang hilang/rusak diganti nilai awal supaya config.json salah isi tidak crash."""
    hasil = dict(DEFAULT_JADWAL)
    if isinstance(data, dict):
        hasil["aktif"] = bool(data.get("aktif", False))
        hasil["tunggu_selesai"] = bool(data.get("tunggu_selesai", True))
        hasil["mulai"] = parse_jam(data.get("mulai"), DEFAULT_JADWAL["mulai"]).strftime("%H:%M")
        hasil["berhenti"] = parse_jam(data.get("berhenti"), DEFAULT_JADWAL["berhenti"]).strftime("%H:%M")
        hari = data.get("hari")
        if isinstance(hari, list):
            hasil["hari"] = sorted({int(h) for h in hari if str(h).isdigit() and 0 <= int(h) <= 6})
    return hasil


def jendela_aktif(jadwal: dict, sekarang: datetime) -> tuple[bool, date | None]:
    """(sedang di dalam jendela?, tanggal saat jendela itu dimulai)."""
    j = normalisasi_jadwal(jadwal)
    if not j["aktif"]:
        return False, None
    mulai = parse_jam(j["mulai"], "08:00")
    berhenti = parse_jam(j["berhenti"], "22:00")
    t = sekarang.time().replace(second=0, microsecond=0)
    if mulai == berhenti:
        return False, None
    if mulai < berhenti:
        di_dalam = mulai <= t < berhenti
        awal = sekarang.date()
    else:  # melewati tengah malam
        if t >= mulai:
            di_dalam, awal = True, sekarang.date()
        elif t < berhenti:
            di_dalam, awal = True, sekarang.date() - timedelta(days=1)
        else:
            di_dalam, awal = False, None
    if not di_dalam or awal.weekday() not in j["hari"]:
        return False, None
    return True, awal


def ringkas_jadwal(jadwal: dict) -> str:
    j = normalisasi_jadwal(jadwal)
    if not j["aktif"]:
        return "Jadwal mati"
    hari = "setiap hari" if len(j["hari"]) == 7 else ", ".join(NAMA_HARI[h] for h in j["hari"]) or "tidak ada hari dipilih"
    return f"{j['mulai']} – {j['berhenti']} ({hari})"
