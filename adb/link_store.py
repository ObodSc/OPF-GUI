"""
Modul Penyimpanan Daftar Link
================================
Satu baris di data/listlink.txt = satu entri. Tiga bentuk baris yang dikenal:

    https://youtu.be/abc123                 -> hanya URL
    https://youtu.be/abc123 | kata kunci    -> URL + kata kunci yang dicari
    | kata kunci                            -> hanya kata kunci (tanpa URL)

Baris diawali '#' dianggap komentar. File lama (hanya URL) tetap terbaca
tanpa perubahan apa pun.

Satu link boleh punya BEBERAPA kata kunci: tiap kata kunci ditulis sebagai baris
tersendiri dengan URL yang sama (URL | kata 1, URL | kata 2, ...). Saat dibaca,
baris-baris itu digabung menjadi satu entri berisi beberapa kata kunci (dipisah
baris baru di `EntriLink.kata`); saat disimpan, dipecah lagi menjadi baris-baris itu.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional

from adb.paths import DATA_DIR

LINK_FILE = os.path.join(DATA_DIR, "listlink.txt")
PEMISAH = " | "


@dataclass
class EntriLink:
    url: str = ""    # boleh kosong (entri khusus kata kunci)
    kata: str = ""   # kata kunci yang dicari; boleh kosong. Beberapa kata kunci dipisah "\n"

    @property
    def daftar_kata(self) -> List[str]:
        """Semua kata kunci entri ini (satu per elemen)."""
        return [k for k in (_bersihkan_kata(x) for x in str(self.kata or "").split("\n")) if k]

    @property
    def tampil(self) -> str:
        """Teks pengenal entri (URL kalau ada, kalau tidak kata kuncinya)."""
        return self.url or " | ".join(self.daftar_kata)


def _bersihkan_kata(kata: str) -> str:
    """Satu kata kunci selalu satu baris."""
    return " ".join(str(kata or "").split())


def normalisasi_kata(teks: str, hapus_ganda: bool = True) -> str:
    """Rapikan isian beberapa kata kunci (satu per baris): tiap baris dibersihkan,
    baris kosong dibuang, dan (opsional) kata kunci kembar dihapus."""
    hasil: List[str] = []
    for baris in str(teks or "").split("\n"):
        k = _bersihkan_kata(baris)
        if k and not (hapus_ganda and k.lower() in {h.lower() for h in hasil}):
            hasil.append(k)
    return "\n".join(hasil)


def parse_baris(baris: str) -> Optional[EntriLink]:
    baris = baris.strip()
    if not baris or baris.startswith("#"):
        return None
    if baris.startswith("|"):
        kata = _bersihkan_kata(baris[1:])
        return EntriLink("", kata) if kata else None
    if PEMISAH in baris:
        url, kata = baris.split(PEMISAH, 1)
        return EntriLink(url.strip(), _bersihkan_kata(kata))
    return EntriLink(baris, "")


def format_baris(entri: EntriLink) -> str:
    """Baris pertama entri ini (untuk entri multi-kata kunci lihat format_baris_semua)."""
    return format_baris_semua(entri)[0]


def format_baris_semua(entri: EntriLink) -> List[str]:
    """Baris file untuk satu entri: satu baris per kata kunci (URL diulang)."""
    url, daftar = entri.url.strip(), entri.daftar_kata
    if url and daftar:
        return [f"{url}{PEMISAH}{k}" for k in daftar]
    if url:
        return [url]
    return [f"| {k}" for k in daftar] or ["| "]


def baca_entri(path: str = LINK_FILE) -> List[EntriLink]:
    if not os.path.exists(path):
        return []
    hasil: List[EntriLink] = []
    urutan_url: dict = {}   # url -> indeks entri berkata kunci (untuk menggabung baris URL yang sama)
    with open(path, "r", encoding="utf-8") as f:
        for baris in f:
            e = parse_baris(baris)
            if e is None:
                continue
            if e.url and e.kata:
                if e.url in urutan_url:
                    sudah = hasil[urutan_url[e.url]]
                    sudah.kata = sudah.kata + "\n" + e.kata
                    continue
                urutan_url[e.url] = len(hasil)
            hasil.append(e)
    return hasil


def simpan_entri(entri: List[EntriLink], path: str = LINK_FILE) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Daftar Link Video Website Anda\n")
        f.write("# Format: URL  |  URL | kata kunci  |  | kata kunci (tanpa URL)\n")
        for e in entri:
            if e.url.strip() or e.daftar_kata:
                for baris in format_baris_semua(e):
                    f.write(baris + "\n")
