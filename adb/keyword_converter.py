"""
Modul Keyword Converter
=========================
Mengubah link video YouTube menjadi kandidat kata pencarian (keyword)
berdasarkan judul video & nama channel, lalu MENGUJI peringkat video itu pada
hasil pencarian tiap keyword (`ytsearch`, sama seperti script referensi).
SEMUA keyword berperingkat #1 otomatis dipilih sebagai default (bisa lebih dari
satu); pengguna bisa memilih/melepas keyword lain lewat tombol Ganti di Daftar Link.

Hasil konversi disimpan di data/keyword_hasil.json. File daftar link
(listlink.txt) TIDAK pernah diubah oleh modul ini.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Callable, Dict, List, Optional

from adb.adb_manager import ambil_video_id
from adb.paths import DATA_DIR

KEYWORD_FILE = os.path.join(DATA_DIR, "keyword_hasil.json")

# Nilai dari referensi.
JUMLAH_KEYWORD = 6
JUMLAH_HASIL = 30      # berapa hasil pencarian yang diperiksa untuk mencari peringkat
JEDA_PENCARIAN = 1.5   # detik, jeda antar pencarian (seperti referensi)


def bersihkan_teks(teks: str) -> str:
    teks = re.sub(r"\([^)]*\)", " ", teks)
    teks = re.sub(r"\[[^\]]*\]", " ", teks)
    teks = re.sub(r"\s+", " ", teks)
    return teks.strip()


def buat_keyword(judul: str, channel: str, jumlah_maks: int = JUMLAH_KEYWORD) -> List[str]:
    """Kandidat keyword, urutan & aturan sama dengan referensi."""
    hasil: List[str] = []

    judul = bersihkan_teks(judul)
    channel = bersihkan_teks(channel)

    if judul:
        hasil.append(judul)                                   # judul lengkap
    if judul and channel:
        hasil.append(f"{judul} {channel}")                    # judul + channel
        hasil.append(f"{channel} {judul}")                    # channel + judul
    if judul:
        hasil.append(f"{judul} song")                         # judul + song
    if judul and channel:
        hasil.append(f"{judul} {channel} song")               # judul + channel + song
        hasil.append(f"{channel} {judul} song")

    kata = [x for x in judul.split() if len(x) >= 2]
    for i in range(len(kata) - 1):                            # potongan 2 kata
        hasil.append(f"{kata[i]} {kata[i + 1]}")
    for i in range(len(kata) - 2):                            # potongan 3 kata
        hasil.append(f"{kata[i]} {kata[i + 1]} {kata[i + 2]}")

    hasil_bersih: List[str] = []
    sudah_ada = set()
    for keyword in hasil:
        keyword = keyword.strip()
        kunci = keyword.lower()
        if not keyword or kunci in sudah_ada:
            continue
        sudah_ada.add(kunci)
        hasil_bersih.append(keyword)

    return hasil_bersih[:max(1, int(jumlah_maks))]


def ambil_info_video(video_id: str) -> dict:
    """Ambil judul & channel lewat yt_dlp. Melempar Exception dengan pesan
    jelas kalau gagal (dipakai oleh konversi untuk menandai link GAGAL)."""
    try:
        from yt_dlp import YoutubeDL
    except ImportError as e:
        raise RuntimeError(
            "Library yt_dlp belum terpasang. Jalankan: pip install yt-dlp"
        ) from e

    opsi = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
    }
    with YoutubeDL(opsi) as ydl:
        info = ydl.extract_info("https://www.youtube.com/watch?v=" + video_id, download=False)

    if not info:
        raise RuntimeError("Informasi video kosong.")
    return {
        "judul": info.get("title", "") or "",
        "channel": info.get("channel") or info.get("uploader") or "",
    }


def ambil_durasi_video(video_id: str) -> int:
    """Durasi asli konten (detik) lewat yt_dlp. Melempar Exception dengan pesan jelas
    bila gagal atau durasi tidak tersedia (mis. siaran langsung)."""
    try:
        from yt_dlp import YoutubeDL
    except ImportError as e:
        raise RuntimeError(
            "Library yt_dlp belum terpasang. Jalankan: pip install yt-dlp"
        ) from e
    opsi = {"quiet": True, "no_warnings": True, "skip_download": True,
            "noplaylist": True, "socket_timeout": 20}
    with YoutubeDL(opsi) as ydl:
        info = ydl.extract_info("https://www.youtube.com/watch?v=" + video_id, download=False)
    durasi = (info or {}).get("duration")
    if not durasi or float(durasi) <= 0:
        raise RuntimeError("Durasi konten tidak tersedia (mungkin siaran langsung).")
    return int(round(float(durasi)))


def konversi_durasi_satu_link(link: str) -> dict:
    """Deteksi durasi satu link. Tidak pernah melempar exception:
    {link, status: 'OK'|'GAGAL', durasi (detik), error}."""
    hasil = {"link": link, "status": "GAGAL", "durasi": 0, "error": ""}
    try:
        video_id = ambil_video_id(link)
        if not video_id:
            hasil["error"] = "Link YouTube tidak valid."
            return hasil
        hasil["durasi"] = ambil_durasi_video(video_id)
        hasil["status"] = "OK"
    except Exception as e:  # noqa: BLE001 - koneksi gagal, video privat, dll.
        pesan = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        hasil["error"] = pesan[:200]
    return hasil


def cari_posisi(keyword: str, video_id: str, jumlah_hasil: int = JUMLAH_HASIL) -> Optional[int]:
    """Peringkat (1, 2, ...) video `video_id` pada hasil pencarian `keyword`
    di YouTube; None bila tidak ada dalam `jumlah_hasil` hasil pertama.
    Melempar Exception bila pencarian gagal (koneksi, dll.)."""
    from yt_dlp import YoutubeDL

    opsi = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "socket_timeout": 20,
    }
    with YoutubeDL(opsi) as ydl:
        hasil = ydl.extract_info(f"ytsearch{jumlah_hasil}:{keyword}", download=False)
    for posisi, item in enumerate((hasil or {}).get("entries") or [], start=1):
        if item and item.get("id") == video_id:
            return posisi
    return None


def uji_peringkat(keywords: List[str], video_id: str,
                  progres: Optional[Callable[[int, int, str], None]] = None) -> List[Optional[int]]:
    """Uji tiap keyword -> daftar peringkat (sejajar dengan `keywords`).
    Pencarian yang gagal dicatat None (dianggap tidak ditemukan)."""
    hasil: List[Optional[int]] = []
    for i, kw in enumerate(keywords, start=1):
        if progres:
            progres(i, len(keywords), kw)
        try:
            hasil.append(cari_posisi(kw, video_id))
        except Exception:  # noqa: BLE001 - satu pencarian gagal tidak menggagalkan link
            hasil.append(None)
        if i < len(keywords):
            time.sleep(JEDA_PENCARIAN)
    return hasil


def indeks_terbaik(posisi: List[Optional[int]]) -> int:
    """Indeks keyword dengan peringkat terkecil (#1 dulu). Bila beberapa sama
    (mis. banyak yang #1), ambil yang paling awal dalam daftar. Bila tak satu pun
    ditemukan, kembali ke kandidat pertama."""
    ada = [(p, i) for i, p in enumerate(posisi) if isinstance(p, int)]
    return min(ada)[1] if ada else 0


def indeks_default(posisi: List[Optional[int]]) -> List[int]:
    """Keyword yang terpilih otomatis: SEMUA yang berperingkat #1. Bila tidak ada yang
    #1, kembali ke satu keyword terbaik (aturan lama `indeks_terbaik`)."""
    satu = [i for i, p in enumerate(posisi) if p == 1]
    return satu if satu else [indeks_terbaik(posisi)]


def label_posisi(posisi: Optional[int]) -> str:
    return f"#{posisi}" if isinstance(posisi, int) else "—"


def urutkan_kandidat(kandidat: List[str], posisi: Optional[List[Optional[int]]]) -> List[tuple]:
    """[(indeks_asli, keyword, peringkat)] terurut dari peringkat terbaik; yang tidak
    ditemukan / belum diuji di bawah (urutan aslinya dipertahankan)."""
    posisi = list(posisi or [])
    posisi += [None] * (len(kandidat) - len(posisi))
    baris = [(i, k, posisi[i] if isinstance(posisi[i], int) else None)
             for i, k in enumerate(kandidat)]
    return sorted(baris, key=lambda b: (b[2] is None, b[2] if b[2] is not None else 0, b[0]))


def konversi_satu_link(link: str, jumlah_keyword: int = JUMLAH_KEYWORD,
                       uji: bool = True,
                       progres: Optional[Callable[[str], None]] = None) -> dict:
    """Konversi satu link. Tidak pernah melempar exception; hasil berupa dict:
    {link, status: 'OK'|'GAGAL', judul, channel, keywords, posisi, terbaik, error}.
    `posisi` sejajar dengan `keywords` (int peringkat atau None); `terbaik` = indeks
    keyword peringkat terbaik; `terpilih` = daftar indeks keyword default (semua #1)."""
    hasil = {"link": link, "status": "GAGAL", "judul": "", "channel": "",
             "keywords": [], "posisi": [], "terbaik": 0, "terpilih": [0], "error": ""}
    try:
        video_id = ambil_video_id(link)
        if not video_id:
            hasil["error"] = "Link YouTube tidak valid."
            return hasil
        info = ambil_info_video(video_id)
        hasil["judul"], hasil["channel"] = info["judul"], info["channel"]
        keywords = buat_keyword(info["judul"], info["channel"], jumlah_keyword)
        if not keywords:
            hasil["error"] = "Tidak berhasil membuat keyword (judul kosong)."
            return hasil
        hasil["keywords"] = keywords
        hasil["posisi"] = [None] * len(keywords)
        if uji:
            hasil["posisi"] = uji_peringkat(
                keywords, video_id,
                (lambda i, n, kw: progres(f"Menguji peringkat keyword {i}/{n}: {kw}"))
                if progres else None)
        hasil["terbaik"] = indeks_terbaik(hasil["posisi"])
        hasil["terpilih"] = indeks_default(hasil["posisi"])
        hasil["status"] = "OK"
    except Exception as e:  # noqa: BLE001 - koneksi gagal, video privat, dll.
        pesan = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        hasil["error"] = pesan[:200]
    return hasil


# ── Penyimpanan hasil (data/keyword_hasil.json, terpisah dari listlink.txt) ──

def muat_hasil_keyword() -> Dict[str, dict]:
    """{link: {judul, channel, keywords: [...], posisi: [int|None, ...], terpilih: int}}.
    `posisi` bisa tidak ada pada hasil konversi versi lama (belum diuji peringkatnya)."""
    if not os.path.exists(KEYWORD_FILE):
        return {}
    try:
        with open(KEYWORD_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - file rusak: anggap kosong, jangan crash
        return {}


def simpan_hasil_keyword(data: Dict[str, dict]) -> None:
    os.makedirs(os.path.dirname(KEYWORD_FILE), exist_ok=True)
    with open(KEYWORD_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def indeks_terpilih(entri: dict) -> List[int]:
    """Indeks keyword yang dipilih untuk satu link. `terpilih` bisa berupa daftar
    (baru) atau satu angka (hasil konversi versi lama). Default: kandidat pertama."""
    kandidat = entri.get("keywords") or []
    if not kandidat:
        return []
    mentah = entri.get("terpilih", 0)
    mentah = mentah if isinstance(mentah, list) else [mentah]
    hasil: List[int] = []
    for i in mentah:
        if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(kandidat) and i not in hasil:
            hasil.append(i)
    return hasil or [0]


def keywords_terpilih(entri: dict) -> List[str]:
    """Semua keyword yang dipilih untuk satu link."""
    kandidat = entri.get("keywords") or []
    return [kandidat[i] for i in indeks_terpilih(entri)]


def keyword_terpilih(entri: dict) -> Optional[str]:
    """Keyword pertama yang dipilih untuk satu link (None bila belum dikonversi)."""
    daftar = keywords_terpilih(entri)
    return daftar[0] if daftar else None


def siapkan_keyword_untuk_link(links: List[str]) -> tuple[List[str], List[str]]:
    """Untuk daftar link, kembalikan (daftar_keyword_terpilih, link_tanpa_keyword).
    Dipakai saat Mulai di mode Keyword."""
    data = muat_hasil_keyword()
    keywords, belum = [], []
    for link in links:
        kw = keyword_terpilih(data.get(link, {}))
        if kw:
            keywords.append(kw)
        else:
            belum.append(link)
    return keywords, belum
