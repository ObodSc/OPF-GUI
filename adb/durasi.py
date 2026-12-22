"""
Format Durasi "Menit,Detik"
=============================
Pengguna mengetik durasi seperti jam: "0,30" = 0 menit 30 detik, "2,15" = 2 menit
15 detik, "3" = 3 menit. (Versi lama memakai desimal menit sehingga "0,30" terbaca
0,3 menit = 18 detik.) Nilai disimpan di config.json tetap sebagai `durasi_menit`
(desimal) supaya config lama tetap kompatibel.
"""

from __future__ import annotations

import re
from typing import Optional

DURASI_MIN_DETIK = 6          # sama dengan batas lama 0,1 menit
DURASI_MAKS_DETIK = 999 * 60  # sama dengan batas lama 999 menit

_POLA = re.compile(r"^\s*(\d{1,3})\s*(?:[,.:]\s*(\d{1,2}))?\s*$")


def parse_durasi(teks: str) -> Optional[int]:
    """'M,SS' / 'M.SS' / 'M:SS' / 'M' -> total detik. None bila format salah,
    detik >= 60, atau di luar batas."""
    m = _POLA.match(teks or "")
    if not m:
        return None
    menit = int(m.group(1))
    detik = int(m.group(2)) if m.group(2) is not None else 0
    if detik >= 60:
        return None
    total = menit * 60 + detik
    if not DURASI_MIN_DETIK <= total <= DURASI_MAKS_DETIK:
        return None
    return total


def parse_durasi_konten(teks: str) -> Optional[int]:
    """Durasi KONTEN video ('M,SS' / 'M:SS' / 'M') -> detik. Batas bawah 1 detik
    (video pendek seperti Shorts boleh kurang dari 6 detik). None bila format salah."""
    m = _POLA.match(teks or "")
    if not m:
        return None
    menit = int(m.group(1))
    detik = int(m.group(2)) if m.group(2) is not None else 0
    if detik >= 60:
        return None
    total = menit * 60 + detik
    return total if 1 <= total <= DURASI_MAKS_DETIK else None


def format_input(total_detik: float) -> str:
    """Total detik -> teks isian 'M,SS' (mis. 30 -> '0,30', 125 -> '2,05')."""
    total = int(round(total_detik))
    menit, detik = divmod(total, 60)
    return f"{menit},{detik:02d}"


def format_terbaca(total_detik: float) -> str:
    """Total detik -> '2 menit 5 detik' / '30 detik' / '3 menit'."""
    total = int(round(total_detik))
    menit, detik = divmod(total, 60)
    if menit and detik:
        return f"{menit} menit {detik} detik"
    if menit:
        return f"{menit} menit"
    return f"{detik} detik"


def detik_ke_menit(total_detik: int) -> float:
    """Untuk disimpan sebagai `durasi_menit` di config (dibulatkan agar
    40 dtk tidak menjadi 39,99999 saat dikali 60 lagi)."""
    return round(total_detik / 60.0, 6)


def menit_ke_detik(menit: float) -> float:
    """Kebalikannya: `durasi_menit` -> detik, bebas galat pembulatan."""
    return round(float(menit) * 60.0, 3)
