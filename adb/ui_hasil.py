"""
Pemilih Hasil Pencarian YouTube (lewati iklan)
=================================================
Setelah kata pencarian diketik & Enter, posisi video di layar tidak pasti:
kadang ada iklan di paling atas, kadang tidak. Modul ini membaca isi layar
lewat `uiautomator dump`, membuang baris iklan, lalu memilih video yang
judulnya paling cocok dengan kata pencarian dan mengembalikan titik ketuknya.

Bagian parsing (`analisis_layar`) murni teks/XML sehingga bisa diuji tanpa HP.
Bagian ADB (`ambil_layar_xml`) hanya mengambil XML dari HP.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Optional, Set

from adb.adb_manager import YOUTUBE_PACKAGE, jalankan_adb_utf8

FILE_DUMP_HP = "/sdcard/opf_ui.xml"

# ── Pola pengenal ────────────────────────────────────────────────────────
# Penanda durasi / jumlah tayangan = tanda sebuah baris adalah hasil video.
_POLA_DURASI = re.compile(
    r"\b\d{1,2}:\d{2}(?::\d{2})?\b"
    r"|\b\d+\s*(?:hours?|minutes?|seconds?|jam|menit|detik)\b",
    re.IGNORECASE,
)
_POLA_TAYANGAN = re.compile(
    r"\b(?:views?|tayangan|ditonton|penonton|watching)\b", re.IGNORECASE
)

# Kata penanda iklan (di mana pun dalam teks satu baris hasil).
_POLA_IKLAN_KATA = re.compile(
    r"\b(?:sponsored|sponsor|bersponsor|disponsori|iklan|advertiser|pengiklan|promoted)\b",
    re.IGNORECASE,
)
# "Ad" / "Ads" berdiri sendiri, hanya dicek pada teks PENDEK (lencana "Ad · 4.5★")
# supaya judul video yang kebetulan memuat kata "ad" tidak ikut terbuang.
_POLA_IKLAN_LENCANA = re.compile(
    r"(?:^|[\s·•|\-–—(\[])(?:ad|ads|iklan)(?:$|[\s·•|\-–—:)\]])", re.IGNORECASE
)
# Teks tombol yang hanya muncul pada iklan (dicocokkan PERSIS, bukan sebagian).
_TOMBOL_IKLAN = {
    "install", "instal", "pasang", "visit site", "visit advertiser",
    "kunjungi situs", "learn more", "pelajari lebih lanjut", "shop now",
    "belanja sekarang", "book now", "pesan sekarang", "sign up", "apply now",
    "get started", "download", "unduh", "get offer", "dapatkan penawaran",
}
# Resource-id yang menandakan iklan.
_POLA_RID_IKLAN = re.compile(
    r"promoted|sponsor|(?<![a-z])ads?_(?:badge|cta|headline|text|attribution|choices)"
    r"|(?<![a-z])ad_",
    re.IGNORECASE,
)
# Tombol/ikon pencarian di bilah atas aplikasi YouTube (content-desc / text).
_TEKS_CARI = {"search", "telusuri", "cari", "pencarian", "search youtube", "cari di youtube"}
_POLA_RID_CARI = re.compile(r"search", re.IGNORECASE)
# Id elemen yang lazim dipakai ikon pencarian YouTube (cadangan bila label tidak terbaca).
_POLA_RID_IKON_CARI = re.compile(
    r"(?:menu_item_search|action_search|search_button|search_icon|search_bar_icon|menu_search)",
    re.IGNORECASE)
# Ikon pencarian suara bukan yang dicari.
_POLA_SUARA = re.compile(r"voice|suara", re.IGNORECASE)
_POLA_RID_SHORTS = re.compile(r"shorts|reel", re.IGNORECASE)
_POLA_RID_PEMUTAR = re.compile(r"watch_player|player_view|player_layout|watch_while|"
                               r"watch_panel|player_control", re.IGNORECASE)
_POLA_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


# ── Struktur data ────────────────────────────────────────────────────────
@dataclass
class _Node:
    atribut: dict
    bounds: Optional[tuple]
    anak: List["_Node"] = field(default_factory=list)
    teks_sendiri: List[str] = field(default_factory=list)
    teks_semua: List[str] = field(default_factory=list)  # termasuk turunan

    @property
    def rid(self) -> str:
        return self.atribut.get("resource-id", "") or ""

    @property
    def kelas(self) -> str:
        return self.atribut.get("class", "") or ""

    @property
    def lebar(self) -> int:
        return (self.bounds[2] - self.bounds[0]) if self.bounds else 0

    @property
    def tinggi(self) -> int:
        return (self.bounds[3] - self.bounds[1]) if self.bounds else 0

    def pusat(self) -> tuple:
        b = self.bounds
        return (b[0] + b[2]) // 2, (b[1] + b[3]) // 2


@dataclass
class KandidatHasil:
    """Satu baris hasil pencarian yang terbaca di layar."""
    teks: str                    # gabungan semua teks/deskripsi baris itu
    x: int                       # titik ketuk
    y: int
    atas: int                    # posisi y atas baris (urutan di layar)
    iklan: bool = False
    alasan_iklan: str = ""
    shorts: bool = False
    skor: float = 0.0            # kecocokan judul 0..1 (diisi pilih_hasil)

    def ringkas(self, maks: int = 90) -> str:
        t = " ".join(self.teks.split())
        return t if len(t) <= maks else t[: maks - 1] + "…"


@dataclass
class InfoLayar:
    paket: str = ""
    lebar: int = 0
    tinggi: int = 0
    kandidat: List[KandidatHasil] = field(default_factory=list)
    ada_pemutar: bool = False    # halaman tonton (pemutar video) terlihat
    valid: bool = False          # XML berhasil dibaca
    ada_tombol_cari: bool = False  # ikon/kolom pencarian YouTube terlihat
    # Titik tengah ikon pencarian (x, y) di layar HP ini; None bila tidak ketemu. Dipakai opsi
    # koordinat "Otomatis" supaya tidak bergantung pada koordinat tetap.
    titik_tombol_cari: Optional[tuple] = None
    semua_teks: List[str] = field(default_factory=list)  # teks tiap elemen (untuk cek kata pencarian)


# ── Parsing ──────────────────────────────────────────────────────────────
def _baca_bounds(teks: str) -> Optional[tuple]:
    m = _POLA_BOUNDS.match(teks or "")
    return tuple(int(g) for g in m.groups()) if m else None


def _bangun(el: ET.Element) -> _Node:
    node = _Node(atribut=dict(el.attrib), bounds=_baca_bounds(el.get("bounds", "")))
    for kunci in ("text", "content-desc"):
        nilai = (el.get(kunci) or "").strip()
        if nilai:
            node.teks_sendiri.append(nilai)
    node.teks_semua = list(node.teks_sendiri)
    for anak in el:
        if anak.tag != "node":
            continue
        n = _bangun(anak)
        node.anak.append(n)
        node.teks_semua.extend(n.teks_semua)
    return node


def _semua_node(node: _Node):
    yield node
    for a in node.anak:
        yield from _semua_node(a)


def _potong_xml(xml: str) -> str:
    """Buang sisa keluaran selain XML (mis. pesan 'UI hierchary dumped to')."""
    awal = xml.find("<?xml")
    if awal < 0:
        awal = xml.find("<hierarchy")
    akhir = xml.rfind("</hierarchy>")
    if awal < 0 or akhir < 0:
        return ""
    return xml[awal: akhir + len("</hierarchy>")]


def _tanda_iklan(baris: _Node) -> str:
    """Alasan baris ini iklan, atau '' bila bukan iklan."""
    gabungan = " ".join(baris.teks_semua)
    m = _POLA_IKLAN_KATA.search(gabungan)
    if m:
        return f"kata '{m.group(0)}'"
    for n in _semua_node(baris):
        if n.rid and _POLA_RID_IKLAN.search(n.rid):
            return f"id '{n.rid.split('/')[-1]}'"
        for t in n.teks_sendiri:
            tl = t.strip().lower()
            if tl in _TOMBOL_IKLAN:
                return f"tombol '{t.strip()}'"
            if len(t) <= 40 and _POLA_IKLAN_LENCANA.search(t):
                return f"lencana '{t.strip()}'"
    return ""


def _cari_ikon_pencarian(akar: _Node, tinggi_layar: int) -> Optional[tuple]:
    """Titik tengah ikon pencarian di bilah atas YouTube, atau None.

    Dikenali dari label (content-desc/teks: "Search", "Telusuri", dst.) atau id elemen yang
    lazim; hanya di bagian atas layar, mengabaikan ikon pencarian suara. Yang dapat diketuk
    didahulukan, lalu yang labelnya cocok, lalu yang paling kecil (ikon, bukan wadah)."""
    batas_atas = max(int(tinggi_layar * 0.22), 200) if tinggi_layar else 400
    kandidat = []
    for n in _semua_node(akar):
        if not n.bounds or n.lebar <= 0 or n.tinggi <= 0:
            continue
        cx, cy = n.pusat()
        if cy > batas_atas:
            continue
        if any(_POLA_SUARA.search(t) for t in n.teks_sendiri) or _POLA_SUARA.search(n.rid):
            continue
        cocok_label = any(t.strip().lower() in _TEKS_CARI for t in n.teks_sendiri)
        cocok_id = bool(n.rid and _POLA_RID_IKON_CARI.search(n.rid))
        if not (cocok_label or cocok_id):
            continue
        dapat_diketuk = n.atribut.get("clickable") == "true"
        kandidat.append((0 if dapat_diketuk else 1, 0 if cocok_label else 1,
                         n.lebar * n.tinggi, (cx, cy)))
    if not kandidat:
        return None
    kandidat.sort(key=lambda k: k[:3])
    return kandidat[0][3]


def _titik_ketuk(baris: _Node) -> tuple:
    """Titik paling aman untuk membuka video: thumbnail kalau ada, kalau tidak
    bagian atas-tengah baris (menghindari ikon menu ⋮ di kanan & avatar kanal)."""
    for n in _semua_node(baris):
        if n.bounds and "thumbnail" in n.rid.lower() and n.lebar > 40 and n.tinggi > 40:
            return n.pusat()
    b = baris.bounds
    return (b[0] + b[2]) // 2, b[1] + max(20, int(baris.tinggi * 0.35))


def _punya_penanda_video(baris: _Node) -> bool:
    gabungan = " ".join(baris.teks_semua)
    return bool(_POLA_DURASI.search(gabungan) or _POLA_TAYANGAN.search(gabungan))


def _bukan_video_biasa(baris: _Node) -> bool:
    """Rak Shorts dan sejenisnya."""
    for n in _semua_node(baris):
        if n.rid and _POLA_RID_SHORTS.search(n.rid):
            return True
        if any(t.strip().lower() == "shorts" for t in n.teks_sendiri):
            return True
    return False


def _cari_daftar(akar: _Node, lebar: int) -> Optional[_Node]:
    """Daftar hasil = elemen scrollable yang baris-barisnya paling banyak memuat video/iklan."""
    terbaik, skor_terbaik = None, 0
    for n in _semua_node(akar):
        daftar_scroll = (n.atribut.get("scrollable") == "true"
                         or n.kelas.endswith(("RecyclerView", "ListView")))
        if not daftar_scroll or not n.anak:
            continue
        skor = sum(
            1 for a in n.anak
            if a.bounds and a.lebar >= 0.4 * lebar and a.tinggi >= 60
            and (_punya_penanda_video(a) or _tanda_iklan(a))
        )
        if skor > skor_terbaik:
            terbaik, skor_terbaik = n, skor
    return terbaik


def _baris_cadangan(akar: _Node, lebar: int, tinggi: int) -> List[_Node]:
    """Dipakai bila tidak ada elemen daftar: ambil node terluar yang tampak seperti
    satu hasil (cukup lebar, tidak setinggi layar, memuat penanda video/iklan)."""
    hasil: List[_Node] = []

    def layak(n: _Node) -> bool:
        return (n.bounds is not None and n.lebar >= 0.4 * lebar
                and 90 <= n.tinggi <= 0.7 * tinggi
                and (_punya_penanda_video(n) or bool(_tanda_iklan(n))))

    def jelajah(n: _Node) -> None:
        if layak(n):
            hasil.append(n)
            return
        for a in n.anak:
            jelajah(a)

    jelajah(akar)
    return hasil


def analisis_layar(xml: str) -> InfoLayar:
    """Parse XML hasil uiautomator dump -> InfoLayar (baris hasil + status halaman)."""
    info = InfoLayar()
    bersih = _potong_xml(xml or "")
    if not bersih:
        return info
    try:
        akar_el = ET.fromstring(bersih)
    except ET.ParseError:
        return info
    node_akar = [a for a in akar_el if a.tag == "node"]
    if not node_akar:
        return info
    akar = _bangun(node_akar[0]) if len(node_akar) == 1 else None
    if akar is None:  # beberapa display: gabungkan jadi satu akar semu
        akar = _Node(atribut={}, bounds=None, anak=[_bangun(a) for a in node_akar])
        for a in akar.anak:
            akar.teks_semua.extend(a.teks_semua)

    info.valid = True
    info.paket = akar.atribut.get("package", "") or (
        akar.anak[0].atribut.get("package", "") if akar.anak else "")
    info.lebar = akar.lebar or max((a.lebar for a in akar.anak), default=0)
    info.tinggi = akar.tinggi or max((a.tinggi for a in akar.anak), default=0)
    info.ada_pemutar = any(n.rid and _POLA_RID_PEMUTAR.search(n.rid) for n in _semua_node(akar))
    for n in _semua_node(akar):
        info.semua_teks.extend(n.teks_sendiri)
        if not info.ada_tombol_cari:
            info.ada_tombol_cari = (
                any(t.strip().lower() in _TEKS_CARI for t in n.teks_sendiri)
                or bool(n.rid and _POLA_RID_CARI.search(n.rid)))

    info.titik_tombol_cari = _cari_ikon_pencarian(akar, info.tinggi)

    daftar = _cari_daftar(akar, info.lebar)
    baris_list = ([a for a in daftar.anak if a.bounds and a.lebar >= 0.4 * info.lebar
                   and a.tinggi >= 60] if daftar is not None
                  else _baris_cadangan(akar, info.lebar, info.tinggi))

    for baris in baris_list:
        iklan = _tanda_iklan(baris)
        if not iklan and not _punya_penanda_video(baris):
            continue  # bukan hasil video (header, saran penelusuran, dsb.)
        x, y = _titik_ketuk(baris)
        info.kandidat.append(KandidatHasil(
            teks=" ".join(baris.teks_semua), x=x, y=y, atas=baris.bounds[1],
            iklan=bool(iklan), alasan_iklan=iklan, shorts=_bukan_video_biasa(baris),
        ))
    info.kandidat.sort(key=lambda k: k.atas)
    return info


# ── Pemilihan ────────────────────────────────────────────────────────────
def _token(teks: str) -> Set[str]:
    return set(re.findall(r"\w+", (teks or "").lower()))


def hitung_skor(kata_pencarian: str, teks_baris: str) -> float:
    """Kecocokan 0..1: porsi kata pada kata pencarian yang ada di teks baris."""
    kata = _token(kata_pencarian)
    if not kata:
        return 0.0
    return len(kata & _token(teks_baris)) / len(kata)


def pilih_hasil(kandidat: List[KandidatHasil], kata_pencarian: str,
                kecualikan: Optional[Set[str]] = None) -> Optional[KandidatHasil]:
    """Pilih video (BUKAN iklan, bukan rak Shorts) dengan judul paling cocok;
    bila skor sama, yang paling atas di layar. None bila tidak ada."""
    kecualikan = kecualikan or set()
    layak = [k for k in kandidat
             if not k.iklan and not k.shorts and k.teks not in kecualikan]
    if not layak:
        return None
    for k in layak:
        k.skor = hitung_skor(kata_pencarian, k.teks)
    return max(layak, key=lambda k: (round(k.skor, 3), -k.atas))


# ── Deteksi "sudah siap" (untuk jeda OTOMATIS) ───────────────────────────
def _ascii(teks: str) -> str:
    """Kata pencarian yang benar-benar diketik ke HP (karakter non-ASCII dibuang)."""
    return "".join(c for c in (teks or "") if ord(c) < 128).strip()


def youtube_siap_cari(info: InfoLayar) -> bool:
    """Aplikasi YouTube sudah terbuka & ikon pencarian sudah tampil (layar splash
    / belum termuat tidak punya ikon itu), jadi aman untuk mengetuk kolom pencarian."""
    return info.valid and info.paket == YOUTUBE_PACKAGE and info.ada_tombol_cari


def hasil_pencarian_siap(info: InfoLayar, kata_pencarian: str) -> bool:
    """Hasil pencarian sudah tampil: ada minimal satu video BUKAN iklan & bukan
    rak Shorts (cara yang sama dengan pemilihan video, jadi iklan di paling atas
    tidak dianggap hasil). Agar tidak salah mengira beranda/saran penelusuran
    sebagai hasil, kata pencarian harus tampil di bilah atas ATAU judul video
    pertama memuat sebagian kata pencarian."""
    if not (info.valid and info.paket == YOUTUBE_PACKAGE):
        return False
    layak = [k for k in info.kandidat if not k.iklan and not k.shorts]
    if not layak:
        return False
    kata = _ascii(kata_pencarian) or kata_pencarian
    token_kata = _token(kata)
    if not token_kata:
        return True
    if any(_token(t) == token_kata for t in info.semua_teks):
        return True  # kata pencarian tampil di bilah pencarian -> ini halaman hasil
    return max(hitung_skor(kata, k.teks) for k in layak) >= 0.5


def status_setelah_ketuk(info: InfoLayar, teks_dipilih: str) -> tuple:
    """Periksa layar SETELAH mengetuk sebuah hasil. Mengembalikan (ok, alasan).

    Salah (ok=False) hanya bila jelas salah: pindah ke aplikasi/situs lain
    (mis. iklan membuka halaman pengiklan) atau daftar hasil masih tampil
    (ketukan tidak membuka apa-apa). Bila layar tidak terbaca, dianggap ok agar
    tidak menekan Back secara keliru."""
    if not info.valid:
        return True, "layar tidak terbaca, dianggap berhasil"
    if info.paket and info.paket != YOUTUBE_PACKAGE:
        return False, f"terbuka aplikasi lain ({info.paket})"
    if info.ada_pemutar:
        return True, "halaman tonton terbuka"
    if any(k.teks == teks_dipilih for k in info.kandidat):
        return False, "daftar hasil masih tampil (video belum terbuka)"
    return True, "daftar hasil sudah tidak tampil"


# ── ADB ──────────────────────────────────────────────────────────────────
def ambil_layar_xml(device_id: str) -> str:
    """Ambil hierarki layar HP (XML). String kosong bila gagal (mis. 'could not
    get idle state' saat layar sedang animasi)."""
    out, err = jalankan_adb_utf8(["shell", "uiautomator", "dump", FILE_DUMP_HP], device_id)
    if "ERROR" in (out + err).upper() and "dumped" not in (out + err).lower():
        return ""
    xml, _ = jalankan_adb_utf8(["shell", "cat", FILE_DUMP_HP], device_id)
    return xml


def simpan_dump_debug(device_id: str, xml: str) -> str:
    """Simpan XML layar ke data/ untuk diagnosis. Mengembalikan path file."""
    import os
    from adb.paths import DATA_DIR
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, f"ui_dump_{device_id[-6:]}.xml")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(xml or "")
    except OSError:
        return ""
    return path
