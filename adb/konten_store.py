"""
Modul Data Konten
===================
Menyimpan info tiap KONTEN (satu video) di data/konten_meta.json:

    {kunci: {"id": "47KXM-Armada Asal", "judul": ..., "channel": ...,
             "durasi": detik atau None, "durasi_manual": bool}}

`kunci` = identitas konten yang stabil: ID video YouTube ("yt:abc123") sehingga dua
link berbeda ke video yang sama tetap satu konten; link non-YouTube memakai URL-nya
("url:..."); entri tanpa link memakai kata kuncinya ("kata:...").

ID Konten = 2 angka + 3 huruf (mis. "47KXM"). Setelah link dikonversi ke keyword,
ditambah "-" dan 2 kata dari judul konten ("47KXM-Armada Asal"). Pengguna boleh
mengubah ID kapan saja. Statistik mencatat kunjungan per konten (bukan per
keyword), jadi keyword berbeda dari konten yang sama masuk ke ID yang sama.
"""

from __future__ import annotations

import json
import os
import random
import re
from typing import Dict, List, Optional

from adb.adb_manager import ambil_video_id
from adb.link_store import LINK_FILE, EntriLink, baca_entri
from adb.paths import DATA_DIR

KONTEN_FILE = os.path.join(DATA_DIR, "konten_meta.json")
KEYWORD_FILE = os.path.join(DATA_DIR, "keyword_hasil.json")

_POLA_KODE = re.compile(r"^\d{2}[A-Z]{3}$")
_HURUF_KODE = "ABCDEFGHJKLMNPQRSTUVWXYZ"      # tanpa I dan O (mirip 1 dan 0)
_POLA_KATA = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
PANJANG_ID_MAKS = 60


# ── Identitas konten ──
def kunci_konten(url: str = "", kata: str = "") -> str:
    url = (url or "").strip()
    if url:
        vid = ambil_video_id(url)
        return f"yt:{vid}" if vid else f"url:{url}"
    pertama = next((k for k in str(kata or "").split("\n") if k.strip()), "")
    return "kata:" + " ".join(pertama.split()).lower()


def kunci_entri(e: EntriLink) -> str:
    return kunci_konten(e.url, e.kata)


# ── File ──
def muat_meta() -> Dict[str, dict]:
    try:
        with open(KONTEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - tidak ada / rusak: anggap kosong
        return {}


def simpan_meta(meta: Dict[str, dict]) -> None:
    os.makedirs(os.path.dirname(KONTEN_FILE), exist_ok=True)
    sementara = KONTEN_FILE + ".tmp"
    with open(sementara, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    os.replace(sementara, KONTEN_FILE)


def _muat_hasil_keyword() -> dict:
    try:
        with open(KEYWORD_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


# ── ID Konten ──
def kode_dari_id(id_konten: str) -> str:
    """5 karakter kode di awal ID ('' bila ID tidak berawalan kode)."""
    awal = (id_konten or "")[:5]
    return awal if _POLA_KODE.match(awal) else ""


def buat_kode(dipakai: set) -> str:
    """Kode baru 2 angka + 3 huruf yang belum dipakai konten lain."""
    while True:
        kode = f"{random.randint(0, 99):02d}" + "".join(random.choice(_HURUF_KODE) for _ in range(3))
        if kode not in dipakai:
            return kode


def dua_kata(judul: str) -> str:
    """Dua kata pertama dari judul (tanda baca/pemisah seperti '-' dilewati)."""
    teks = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", judul or "")
    return " ".join(_POLA_KATA.findall(teks)[:2])


def _kode_terpakai(meta: dict) -> set:
    return {kode_dari_id(v.get("id", "")) for v in meta.values() if isinstance(v, dict)} - {""}


def pastikan_id(entri: List[EntriLink], meta: Optional[dict] = None) -> Dict[str, dict]:
    """Pastikan tiap entri punya ID Konten (dibuat bila belum ada) dan isi judul/channel
    dari hasil konversi lama bila meta belum punya. Menyimpan file hanya bila berubah."""
    meta = muat_meta() if meta is None else meta
    hasil_kw = _muat_hasil_keyword()
    berubah = False
    dipakai = _kode_terpakai(meta)
    for e in entri:
        k = kunci_entri(e)
        if k == "kata:":
            continue
        rec = meta.get(k)
        if not isinstance(rec, dict):
            rec = meta[k] = {"id": "", "judul": "", "channel": "", "durasi": None, "durasi_manual": False}
            berubah = True
        if not rec.get("id"):
            kode = buat_kode(dipakai)
            dipakai.add(kode)
            rec["id"] = kode
            berubah = True
        kw = hasil_kw.get(e.url) if e.url else None
        if isinstance(kw, dict):
            for kolom in ("judul", "channel"):
                if not rec.get(kolom) and kw.get(kolom):
                    rec[kolom] = kw[kolom]
                    berubah = True
                    # Link yang sudah pernah dikonversi: ID ikut dapat 2 kata judul
                    if kolom == "judul" and _POLA_KODE.match(rec["id"]) and dua_kata(kw[kolom]):
                        rec["id"] = f"{rec['id']}-{dua_kata(kw[kolom])}"
    if berubah:
        simpan_meta(meta)
    return meta


def info_konten(meta: dict, kunci: str) -> dict:
    rec = meta.get(kunci) if isinstance(meta.get(kunci), dict) else {}
    durasi = rec.get("durasi")
    return {
        "kunci": kunci,
        "id": rec.get("id", "") or "",
        "judul": rec.get("judul", "") or "",
        "channel": rec.get("channel", "") or "",
        "durasi": int(durasi) if isinstance(durasi, (int, float)) and durasi > 0 else None,
        "durasi_manual": bool(rec.get("durasi_manual")),
    }


def ubah_id(kunci: str, id_baru: str) -> tuple:
    """Ubah ID Konten. Mengembalikan (berhasil, id_tersimpan_atau_pesan_error)."""
    id_baru = " ".join(str(id_baru or "").split())[:PANJANG_ID_MAKS]
    if not id_baru:
        return False, "ID Konten tidak boleh kosong."
    meta = muat_meta()
    for k, v in meta.items():
        if k != kunci and isinstance(v, dict) and str(v.get("id", "")).lower() == id_baru.lower():
            return False, f"ID '{id_baru}' sudah dipakai konten lain."
    rec = meta.setdefault(kunci, {"id": "", "judul": "", "channel": "", "durasi": None, "durasi_manual": False})
    if rec.get("id") != id_baru:
        rec["id"] = id_baru
        simpan_meta(meta)
    return True, id_baru


def catat_konversi(url: str, judul: str, channel: str) -> None:
    """Dipanggil setelah link berhasil dikonversi ke keyword: simpan judul & channel,
    dan tambahkan 2 kata judul di belakang ID bila ID-nya masih berupa kode saja."""
    k = kunci_konten(url)
    meta = muat_meta()
    rec = meta.setdefault(k, {"id": "", "judul": "", "channel": "", "durasi": None, "durasi_manual": False})
    rec["judul"], rec["channel"] = judul or rec.get("judul", ""), channel or rec.get("channel", "")
    if not rec.get("id"):
        rec["id"] = buat_kode(_kode_terpakai(meta))
    if _POLA_KODE.match(rec["id"]):
        kata = dua_kata(judul)
        if kata:
            rec["id"] = f"{rec['id']}-{kata}"
    simpan_meta(meta)


def pindah_kunci(lama: str, baru: str) -> None:
    """Pindahkan data konten ke kunci baru (mis. kata kunci entri tanpa link diubah),
    supaya ID & datanya ikut. Tidak menimpa data kunci baru yang sudah ada."""
    if not lama or lama == baru:
        return
    meta = muat_meta()
    if lama in meta and baru not in meta:
        meta[baru] = meta.pop(lama)
        simpan_meta(meta)


def set_durasi(kunci: str, detik: Optional[int], manual: bool) -> None:
    meta = muat_meta()
    rec = meta.setdefault(kunci, {"id": "", "judul": "", "channel": "", "durasi": None, "durasi_manual": False})
    rec["durasi"] = int(detik) if detik else None
    rec["durasi_manual"] = bool(manual and detik)
    if not rec.get("id"):
        rec["id"] = buat_kode(_kode_terpakai(meta))
    simpan_meta(meta)


def ada_durasi(entri: List[EntriLink], meta: Optional[dict] = None) -> bool:
    meta = muat_meta() if meta is None else meta
    return any(info_konten(meta, kunci_entri(e))["durasi"] for e in entri)


# ── Untuk automation & statistik ──
def peta_item(entri: List[EntriLink]) -> Dict[str, dict]:
    """{item yang dijalankan (URL atau kata kunci): {kunci, id, channel, durasi}}.
    Dipakai automation: mencatat statistik per konten & menentukan durasi tonton."""
    meta = pastikan_id(entri)
    peta: Dict[str, dict] = {}
    for e in entri:
        info = info_konten(meta, kunci_entri(e))
        if e.url:
            peta.setdefault(e.url, info)
        for kata in e.daftar_kata:
            peta.setdefault(kata, info)
    return peta


class ResolverKonten:
    """Mengubah kunci pada data statistik (kunci konten, atau URL / kata kunci dari
    data lama) menjadi info konten terkini. Hanya membaca ulang file bila berubah."""

    def __init__(self) -> None:
        self._cap = None
        self._meta: dict = {}
        self._url: Dict[str, str] = {}
        self._kata: Dict[str, str] = {}
        self.segarkan()

    @staticmethod
    def _cap_file() -> tuple:
        hasil = []
        for p in (LINK_FILE, KONTEN_FILE, KEYWORD_FILE):
            try:
                hasil.append(os.path.getmtime(p))
            except OSError:
                hasil.append(0.0)
        return tuple(hasil)

    def segarkan(self) -> None:
        cap = self._cap_file()
        if cap == self._cap:
            return
        self._cap = cap
        entri = baca_entri()
        meta = muat_meta()
        hasil_kw = _muat_hasil_keyword()
        self._meta, self._url, self._kata = meta, {}, {}
        for e in entri:
            k = kunci_entri(e)
            if e.url:
                self._url[e.url] = k
            for kata in e.daftar_kata:
                self._kata.setdefault(kata.lower(), k)
        # judul/channel hasil konversi lama yang belum tersalin ke meta
        for e in entri:
            kw = hasil_kw.get(e.url) if e.url else None
            rec = meta.get(kunci_entri(e))
            if isinstance(kw, dict) and isinstance(rec, dict):
                rec.setdefault("channel", kw.get("channel", ""))

    def cari(self, kunci_stat: str) -> Optional[dict]:
        """Info konten untuk satu kunci statistik, atau None bila tidak dikenali."""
        k = kunci_stat
        if k not in self._meta:
            if k.startswith(("http://", "https://")):
                k = self._url.get(k) or kunci_konten(k)
            else:
                k = self._kata.get(k.lower(), "")
        if k in self._meta and isinstance(self._meta[k], dict) and self._meta[k].get("id"):
            return info_konten(self._meta, k)
        return None
