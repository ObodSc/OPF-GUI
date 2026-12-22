from __future__ import annotations

import copy
import json
import os
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Dict, List

from PySide6.QtCore import QObject, Signal

from adb.adb_manager import (
    CHROME_PACKAGE, DEFAULT_PENGATURAN_KEYWORD, PLAYSTORE_PACKAGE,
    buka_aplikasi_paket, buka_aplikasi_youtube, buka_url_di_device,
    force_stop_paket, force_stop_youtube, get_daftar_device, hapus_youtube_dari_recent_apps,
    ketik_teks_adb,
    kunci_potret, tekan_kembali,
    normalisasi_metode_pembukaan, paket_untuk_link, tap_koordinat, tekan_enter,
    youtube_masih_berjalan, YOUTUBE_PACKAGE,
)
from adb.device_manager import AntrianDevice, DeviceManager
from adb.link_store import EntriLink
from adb.durasi import DURASI_MIN_DETIK, format_terbaca, menit_ke_detik
from adb.konten_store import peta_item
from adb.ui_hasil import (
    ambil_layar_xml, analisis_layar, hasil_pencarian_siap, pilih_hasil, simpan_dump_debug,
    status_setelah_ketuk, youtube_siap_cari,
)
from adb.logger import logger, tulis_log
from adb.paths import DATA_DIR

STATISTIK_FILE = os.path.join(DATA_DIR, "statistik.json")


class Statistik:
    """Statistik KUMULATIF yang disimpan ke data/statistik.json.

    Data TIDAK direset saat program dibuka lagi atau automation dijalankan
    lagi; hanya direset lewat tombol "Reset Statistik" (method reset()).
    `tanggal_mulai` = kapan pencatatan data ini dimulai (pertama kali program
    dipakai, atau saat terakhir di-reset), dipakai untuk keterangan
    "data dari ... sampai ... (N hari)" di halaman Statistik."""

    def __init__(self, path: str = STATISTIK_FILE) -> None:
        # RLock: _simpan() dipanggil dari dalam blok `with self.lock`.
        self.lock = threading.RLock()
        self._path = path
        self.total_sukses = 0
        self.total_gagal = 0
        self.total_putaran = 0
        self.per_device: Dict[str, Dict[str, int]] = defaultdict(lambda: {"sukses": 0, "gagal": 0})
        # per_link: kunci = KONTEN (kunci_konten) atau, pada data lama, URL / kata kunci.
        self.per_link: Dict[str, dict] = defaultdict(self._rec_link_kosong)
        # {item yang dijalankan (URL / kata kunci): info konten}; diisi AutomationEngine.mulai()
        self.peta_item: Dict[str, dict] = {}
        self.tanggal_mulai = datetime.now()
        # Lama berjalan = total waktu automation benar-benar aktif (semua sesi
        # dijumlahkan), supaya "Visit per Menit" tetap wajar.
        self._detik_aktif_lalu = 0.0
        self._mulai_jalan: float | None = None
        # Statistik harian: {"YYYY-MM-DD": {"sukses","gagal","putaran","detik",
        #   "alasan": {alasan: n}, "devices": {nama: {"sukses","gagal","alasan": {..}}}}}
        self.harian: Dict[str, dict] = {}
        self._detik_terakhir_dicatat: float | None = None
        self._muat()

    @staticmethod
    def _rec_link_kosong() -> dict:
        return {"sukses": 0, "gagal": 0, "detik": 0.0, "n_detik": 0}

    @staticmethod
    def _baca_rec_link(v: dict) -> dict:
        """Rapikan satu catatan konten dari file (data lama hanya punya sukses & gagal)."""
        hasil = Statistik._rec_link_kosong()
        hasil["sukses"] = int(v.get("sukses", 0))
        hasil["gagal"] = int(v.get("gagal", 0))
        hasil["detik"] = float(v.get("detik", 0.0))
        hasil["n_detik"] = int(v.get("n_detik", 0))
        for kolom in ("id", "channel"):
            if v.get(kolom):
                hasil[kolom] = str(v[kolom])
        return hasil

    # ── Penyimpanan ──
    def _muat(self) -> None:
        """Baca statistik tersimpan. File belum ada/rusak -> mulai dari nol
        (tanggal mulai = sekarang) lalu langsung dibuat filenya."""
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.total_sukses = int(d.get("total_sukses", 0))
            self.total_gagal = int(d.get("total_gagal", 0))
            self.total_putaran = int(d.get("total_putaran", 0))
            self._detik_aktif_lalu = float(d.get("detik_aktif", 0.0))
            for nama, v in (d.get("per_device") or {}).items():
                self.per_device[nama] = {"sukses": int(v.get("sukses", 0)), "gagal": int(v.get("gagal", 0))}
            for link, v in (d.get("per_link") or {}).items():
                self.per_link[link] = self._baca_rec_link(v)
            self.tanggal_mulai = datetime.fromisoformat(d["tanggal_mulai"])
            for tgl, v in (d.get("harian") or {}).items():
                self.harian[tgl] = self._baca_hari(v)
        except FileNotFoundError:
            self._simpan()
        except Exception:  # noqa: BLE001 - file rusak: jangan crash, mulai baru
            self.total_sukses = self.total_gagal = self.total_putaran = 0
            self._detik_aktif_lalu = 0.0
            self.per_device.clear()
            self.per_link.clear()
            self.harian.clear()
            self.tanggal_mulai = datetime.now()
            self._simpan()

    @staticmethod
    def _hari_kosong() -> dict:
        return {"sukses": 0, "gagal": 0, "putaran": 0, "detik": 0.0, "alasan": {}, "devices": {},
                "links": {}}

    @staticmethod
    def _baca_hari(v: dict) -> dict:
        """Rapikan data satu hari dari file (file versi lama belum punya
        'alasan' & 'devices')."""
        hasil = Statistik._hari_kosong()
        hasil["sukses"] = int(v.get("sukses", 0))
        hasil["gagal"] = int(v.get("gagal", 0))
        hasil["putaran"] = int(v.get("putaran", 0))
        hasil["detik"] = float(v.get("detik", 0.0))
        hasil["alasan"] = {str(k): int(n) for k, n in (v.get("alasan") or {}).items()}
        for nama, dv in (v.get("devices") or {}).items():
            hasil["devices"][nama] = {
                "sukses": int(dv.get("sukses", 0)), "gagal": int(dv.get("gagal", 0)),
                "alasan": {str(k): int(n) for k, n in (dv.get("alasan") or {}).items()},
                # Total waktu (detik) & jumlah visit yang durasinya tercatat, untuk
                # rata-rata durasi per visit (data lama belum punya -> 0).
                "detik": float(dv.get("detik", 0.0)), "n_detik": int(dv.get("n_detik", 0)),
            }
        for link, lv in (v.get("links") or {}).items():
            hasil["links"][str(link)] = Statistik._baca_rec_link(lv)
        return hasil

    def _simpan(self) -> None:
        """Tulis ke file lewat file sementara + os.replace supaya file tidak
        rusak kalau program mati di tengah penulisan."""
        with self.lock:
            berjalan = (time.time() - self._mulai_jalan) if self._mulai_jalan is not None else 0.0
            data = {
                "tanggal_mulai": self.tanggal_mulai.isoformat(timespec="seconds"),
                "total_sukses": self.total_sukses,
                "total_gagal": self.total_gagal,
                "total_putaran": self.total_putaran,
                "detik_aktif": round(self._detik_aktif_lalu + berjalan, 1),
                "per_device": dict(self.per_device),
                "per_link": dict(self.per_link),
                "harian": copy.deepcopy(self.harian),
            }
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            sementara = self._path + ".tmp"
            with open(sementara, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(sementara, self._path)
        except Exception as e:  # noqa: BLE001
            tulis_log(f"Gagal menyimpan statistik: {e}", "ERROR")

    def reset(self) -> None:
        """Kosongkan semua data & mulai pencatatan baru dari sekarang."""
        with self.lock:
            self.total_sukses = self.total_gagal = self.total_putaran = 0
            self.per_device.clear()
            self.per_link.clear()
            self.harian.clear()
            self._detik_aktif_lalu = 0.0
            self._mulai_jalan = None
            self._detik_terakhir_dicatat = None
            self.tanggal_mulai = datetime.now()
            self._simpan()
        tulis_log("Statistik di-reset oleh pengguna.", "INFO")

    def jumlah_hari(self) -> int:
        """Lama data statistik dalam hari kalender, hari pertama dihitung 1
        (data mulai 1 Okt, sekarang 13 Okt -> 13 hari)."""
        return max(1, (datetime.now().date() - self.tanggal_mulai.date()).days + 1)

    # ── Waktu aktif ──
    def _hari(self, tgl: str) -> dict:
        return self.harian.setdefault(tgl, self._hari_kosong())

    def _catat_detik_harian(self) -> None:
        """Tambahkan waktu aktif sejak pencatatan terakhir ke tanggal hari ini."""
        sekarang = time.time()
        if self._detik_terakhir_dicatat is not None:
            selisih = sekarang - self._detik_terakhir_dicatat
            if selisih > 0:
                self._hari(datetime.now().strftime("%Y-%m-%d"))["detik"] += selisih
        self._detik_terakhir_dicatat = sekarang if self._mulai_jalan is not None else None

    def mulai_jalan(self) -> None:
        with self.lock:
            if self._mulai_jalan is None:
                self._mulai_jalan = time.time()
                self._detik_terakhir_dicatat = self._mulai_jalan

    def selesai_jalan(self) -> None:
        with self.lock:
            if self._mulai_jalan is not None:
                self._catat_detik_harian()
                self._detik_aktif_lalu += time.time() - self._mulai_jalan
                self._mulai_jalan = None
                self._detik_terakhir_dicatat = None
            self._simpan()

    def detik_berjalan(self) -> float:
        """Total detik automation benar-benar aktif (semua sesi dijumlahkan)."""
        with self.lock:
            berjalan = (time.time() - self._mulai_jalan) if self._mulai_jalan is not None else 0.0
            return self._detik_aktif_lalu + berjalan

    # ── Pencatatan ──
    def catat(self, device_nama: str, link: str, sukses: bool, alasan: str = "",
              durasi_detik: float | None = None) -> None:
        with self.lock:
            self._catat_detik_harian()
            hari = self._hari(datetime.now().strftime("%Y-%m-%d"))
            hari["sukses" if sukses else "gagal"] += 1
            dv = hari["devices"].setdefault(
                device_nama, {"sukses": 0, "gagal": 0, "alasan": {}, "detik": 0.0, "n_detik": 0})
            dv["sukses" if sukses else "gagal"] += 1
            if durasi_detik is not None and durasi_detik >= 0:
                dv["detik"] = dv.get("detik", 0.0) + durasi_detik
                dv["n_detik"] = dv.get("n_detik", 0) + 1
            # Kunjungan dicatat per KONTEN: keyword berbeda dari konten yang sama masuk ke
            # konten (ID) yang sama. Item tak dikenal dicatat dengan teksnya sendiri.
            info = self.peta_item.get(link) or {}
            kunci = info.get("kunci") or link
            lv = hari.setdefault("links", {}).setdefault(kunci, self._rec_link_kosong())
            self._isi_rec_link(lv, sukses, durasi_detik, info)
            if not sukses:
                alasan = alasan or "Tidak diketahui"
                hari["alasan"][alasan] = hari["alasan"].get(alasan, 0) + 1
                dv["alasan"][alasan] = dv["alasan"].get(alasan, 0) + 1
            self._isi_rec_link(self.per_link[kunci], sukses, durasi_detik, info)
            if sukses:
                self.total_sukses += 1
                self.per_device[device_nama]["sukses"] += 1
            else:
                self.total_gagal += 1
                self.per_device[device_nama]["gagal"] += 1
            self._simpan()

    @staticmethod
    def _isi_rec_link(rec: dict, sukses: bool, durasi_detik, info: dict) -> None:
        rec["sukses" if sukses else "gagal"] += 1
        if durasi_detik is not None and durasi_detik >= 0:
            rec["detik"] = rec.get("detik", 0.0) + durasi_detik
            rec["n_detik"] = rec.get("n_detik", 0) + 1
        # ID & channel saat dicatat, cadangan bila konten nanti dihapus dari Daftar Link
        for kolom in ("id", "channel"):
            if info.get(kolom):
                rec[kolom] = info[kolom]

    def catat_putaran(self) -> None:
        """Putaran = berapa kali tombol Mulai diklik (dipanggil dari mulai())."""
        with self.lock:
            self.total_putaran += 1
            self._hari(datetime.now().strftime("%Y-%m-%d"))["putaran"] += 1
            self._simpan()

    # ── Data per tanggal (filter, grafik, ekspor, hapus) ──
    def snapshot_harian(self) -> Dict[str, dict]:
        """Salinan data harian, waktu aktif hari ini sudah diperbarui sampai
        detik ini (supaya tampilan 'Lama Aktif' bergerak saat otomasi jalan)."""
        with self.lock:
            self._catat_detik_harian()
            return copy.deepcopy(self.harian)

    @staticmethod
    def kunci_tanggal(tgl: date) -> str:
        return tgl.strftime("%Y-%m-%d")

    def ringkasan_rentang(self, dari: date, sampai: date) -> dict:
        """Gabungan data harian dari `dari` s/d `sampai` (inklusif):
        total, daftar per hari (tanpa celah), dan sukses/gagal per device."""
        snap = self.snapshot_harian()
        hasil = {"sukses": 0, "gagal": 0, "putaran": 0, "detik": 0.0,
                 "alasan": {}, "per_device": {}, "per_link": {}, "hari": []}
        tgl = dari
        while tgl <= sampai:
            v = snap.get(self.kunci_tanggal(tgl)) or self._hari_kosong()
            hasil["hari"].append({
                "tanggal": tgl,
                **{k: v[k] for k in ("sukses", "gagal", "putaran", "detik", "alasan")},
                # Total waktu & jumlah visit yang durasinya tercatat -> rata-rata durasi / visit
                "detik_visit": sum(dv.get("detik", 0.0) for dv in v["devices"].values()),
                "n_visit": sum(dv.get("n_detik", 0) for dv in v["devices"].values()),
            })
            hasil["sukses"] += v["sukses"]
            hasil["gagal"] += v["gagal"]
            hasil["putaran"] += v["putaran"]
            hasil["detik"] += v["detik"]
            for a, n in v["alasan"].items():
                hasil["alasan"][a] = hasil["alasan"].get(a, 0) + n
            for nama, dv in v["devices"].items():
                tujuan = hasil["per_device"].setdefault(
                    nama, {"sukses": 0, "gagal": 0, "alasan": {}, "detik": 0.0, "n_detik": 0})
                tujuan["sukses"] += dv["sukses"]
                tujuan["gagal"] += dv["gagal"]
                tujuan["detik"] += dv.get("detik", 0.0)
                tujuan["n_detik"] += dv.get("n_detik", 0)
                for a, n in dv["alasan"].items():
                    tujuan["alasan"][a] = tujuan["alasan"].get(a, 0) + n
            for link, lv in v.get("links", {}).items():
                tl = hasil["per_link"].setdefault(link, self._rec_link_kosong())
                tl["sukses"] += lv["sukses"]
                tl["gagal"] += lv["gagal"]
                tl["detik"] += lv.get("detik", 0.0)
                tl["n_detik"] += lv.get("n_detik", 0)
                for kolom in ("id", "channel"):
                    if lv.get(kolom):
                        tl[kolom] = lv[kolom]
            tgl += timedelta(days=1)
        return hasil

    def pratinjau_hapus(self, dari: date, sampai: date) -> dict:
        """Berapa data yang akan terhapus bila rentang ini dihapus."""
        with self.lock:
            hari = sukses = gagal = putaran = 0
            for k, v in self.harian.items():
                if dari <= date.fromisoformat(k) <= sampai:
                    hari += 1
                    sukses += v["sukses"]
                    gagal += v["gagal"]
                    putaran += v["putaran"]
            return {"hari": hari, "sukses": sukses, "gagal": gagal,
                    "visit": sukses + gagal, "putaran": putaran}

    def hapus_rentang(self, dari: date, sampai: date) -> dict:
        """Hapus data harian `dari`..`sampai` dan kurangi totalnya. Data hanya bisa
        dikurangi sejauh tercatat per tanggal (data sebelum fitur harian ada tidak
        punya rincian tanggal, jadi tidak ikut terhapus)."""
        with self.lock:
            ringkas = self.pratinjau_hapus(dari, sampai)
            for k in [k for k in self.harian if dari <= date.fromisoformat(k) <= sampai]:
                v = self.harian.pop(k)
                self.total_sukses = max(0, self.total_sukses - v["sukses"])
                self.total_gagal = max(0, self.total_gagal - v["gagal"])
                self.total_putaran = max(0, self.total_putaran - v["putaran"])
                self._detik_aktif_lalu = max(0.0, self._detik_aktif_lalu - v["detik"])
                for nama, dv in v["devices"].items():
                    if nama in self.per_device:
                        self.per_device[nama]["sukses"] = max(0, self.per_device[nama]["sukses"] - dv["sukses"])
                        self.per_device[nama]["gagal"] = max(0, self.per_device[nama]["gagal"] - dv["gagal"])
                        if not (self.per_device[nama]["sukses"] or self.per_device[nama]["gagal"]):
                            del self.per_device[nama]
                for link, lv in v.get("links", {}).items():
                    if link in self.per_link:
                        self.per_link[link]["sukses"] = max(0, self.per_link[link]["sukses"] - lv["sukses"])
                        self.per_link[link]["gagal"] = max(0, self.per_link[link]["gagal"] - lv["gagal"])
                        self.per_link[link]["detik"] = max(0.0, self.per_link[link].get("detik", 0.0) - lv.get("detik", 0.0))
                        self.per_link[link]["n_detik"] = max(0, self.per_link[link].get("n_detik", 0) - lv.get("n_detik", 0))
                        if not (self.per_link[link]["sukses"] or self.per_link[link]["gagal"]):
                            del self.per_link[link]
            # Periode data ikut menyesuaikan bila bagian paling awal yang dihapus.
            if dari <= self.tanggal_mulai.date() <= sampai:
                tersisa = sorted(date.fromisoformat(k) for k in self.harian)
                if tersisa:
                    self.tanggal_mulai = datetime.combine(tersisa[0], datetime.min.time())
                else:
                    self.tanggal_mulai = datetime.now()
            self._simpan()
        tulis_log(f"Data statistik {dari} s/d {sampai} dihapus ({ringkas['visit']} visit).", "INFO")
        return ringkas

    def ringkasan_teks(self) -> str:
        """Versi teks dari tampilkan_ringkasan() asli, dipakai untuk ditulis
        ke log GUI (bukan dicetak ke terminal)."""
        total_detik = int(self.detik_berjalan())
        jam = total_detik // 3600
        menit = (total_detik % 3600) // 60
        detik = total_detik % 60
        baris = [
            "===== RINGKASAN STATISTIK =====",
            f"Total sukses : {self.total_sukses}",
            f"Total gagal  : {self.total_gagal}",
            f"Durasi       : {jam:02d}:{menit:02d}:{detik:02d}",
        ]
        for nama, data in self.per_device.items():
            baris.append(f"  {nama} -> sukses:{data['sukses']} gagal:{data['gagal']}")
        return "\n".join(baris)

    def tampilkan_ringkasan_log(self) -> None:
        """Menulis ringkasan ke file log, menggantikan print() ke terminal
        pada versi CLI (tulis_log tetap dipanggil persis seperti asli)."""
        total_detik = int(self.detik_berjalan())
        jam = total_detik // 3600
        menit = (total_detik % 3600) // 60
        detik = total_detik % 60

        tulis_log("=" * 50, "STAT")
        tulis_log(
            f"RINGKASAN — Sukses: {self.total_sukses} | Gagal: {self.total_gagal} | "
            f"Durasi: {jam:02d}:{menit:02d}:{detik:02d}", "STAT"
        )
        for nama, data in self.per_device.items():
            tulis_log(f"  {nama} -> sukses:{data['sukses']} gagal:{data['gagal']}", "STAT")
        for link, data in self.per_link.items():
            tulis_log(f"  {link} -> sukses:{data['sukses']} gagal:{data['gagal']}", "STAT")
        tulis_log("=" * 50, "STAT")


def siapkan_pengaturan_keyword(config: dict | None) -> dict:
    """Ambil pengaturan mode Keyword dari config; nilai yang hilang/rusak
    diganti nilai awal supaya alur tidak crash karena config.json salah isi."""
    hasil = dict(DEFAULT_PENGATURAN_KEYWORD)
    for kunci, awal in DEFAULT_PENGATURAN_KEYWORD.items():
        if config and kunci in config:
            try:
                if isinstance(awal, bool):
                    hasil[kunci] = bool(config[kunci])
                elif isinstance(awal, (int, float)):
                    hasil[kunci] = type(awal)(config[kunci])
                else:
                    hasil[kunci] = str(config[kunci])
            except (TypeError, ValueError):
                pass
    # "link" = nama lama "youtube"; nilai asing -> "youtube".
    hasil["mode_pembukaan"] = normalisasi_metode_pembukaan(hasil.get("mode_pembukaan"))
    hasil["cara_pilih_hasil"] = normalisasi_cara_pilih_hasil(hasil.get("cara_pilih_hasil"))
    hasil["percobaan_baca_layar"] = max(1, min(10, int(hasil["percobaan_baca_layar"])))
    hasil["mode_lanjut"] = normalisasi_mode_lanjut(hasil.get("mode_lanjut"))
    hasil["jeda_antar_tontonan"] = max(0.0, min(3600.0, float(hasil["jeda_antar_tontonan"])))
    hasil["jeda_buka_mode"] = normalisasi_mode_jeda(hasil.get("jeda_buka_mode"))
    hasil["jeda_enter_mode"] = normalisasi_mode_jeda(hasil.get("jeda_enter_mode"))
    if hasil.get("hasil_tunggu_mode") not in ("selamanya", "batas"):
        hasil["hasil_tunggu_mode"] = "selamanya"
    try:
        hasil["hasil_batas_detik"] = max(5.0, min(600.0, float(hasil["hasil_batas_detik"])))
    except (TypeError, ValueError):
        hasil["hasil_batas_detik"] = 60.0
    hasil["coba_ulang_maks"] = max(0, min(3, int(hasil["coba_ulang_maks"])))
    hasil["coba_ulang_jeda"] = max(0.0, min(300.0, float(hasil["coba_ulang_jeda"])))
    selaraskan_pilihan_terkait(hasil)
    return hasil


def selaraskan_pilihan_terkait(p: dict) -> None:
    """Pilihan yang saling terkait dibuat konsisten (satu sumber kebenaran):
      - Cara memilih video OTOMATIS  -> setelah Enter program menunggu hasil tampil sendiri
        (tanpa batas waktu), jadi "Jeda Setelah Enter" tidak dipakai.
      - Cara memilih video KOORDINAT TETAP -> jeda setelah Enter berupa detik (manual) dan
        koordinat hasil pencarian selalu diketuk."""
    if p.get("cara_pilih_hasil") == "otomatis":
        p["jeda_enter_mode"] = "otomatis"
    else:
        p["jeda_enter_mode"] = "manual"
        p["ketuk_koordinat_kedua"] = True


MODE_JEDA_VALID = ("otomatis", "manual")


def normalisasi_mode_jeda(nilai) -> str:
    nilai = str(nilai or "").strip().lower()
    return nilai if nilai in MODE_JEDA_VALID else "manual"


MODE_LANJUT_VALID = ("tunggu_semua", "langsung")


def normalisasi_mode_lanjut(nilai) -> str:
    nilai = str(nilai or "").strip().lower()
    return nilai if nilai in MODE_LANJUT_VALID else "tunggu_semua"


CARA_PILIH_HASIL = ("otomatis", "koordinat")


def normalisasi_cara_pilih_hasil(nilai) -> str:
    nilai = str(nilai or "").strip().lower()
    return nilai if nilai in CARA_PILIH_HASIL else "otomatis"


CARA_KOORDINAT = ("otomatis", "manual")
NAMA_CARA_KOORDINAT = {
    "otomatis": "Otomatis (program mencari ikon pencarian sendiri)",
    "manual": "Manual (isi koordinat x, y)",
}


def opsi_koordinat_bawaan() -> list:
    """Opsi yang tersedia pertama kali (bisa diubah/dihapus pengguna)."""
    return [{"id": "otomatis", "nama": "Otomatis", "cara": "otomatis", "x": 0, "y": 0}]


def opsi_koordinat_semua(config: dict | None) -> list:
    """Daftar opsi koordinat pencarian tersimpan: [{"id","nama","cara","x","y"}].
    Kunci belum ada di config -> opsi bawaan; daftar kosong yang disimpan pengguna tetap kosong."""
    config = config or {}
    mentah = config.get("opsi_koordinat")
    if mentah is None:
        return opsi_koordinat_bawaan()
    hasil, dipakai = [], set()
    for o in mentah if isinstance(mentah, list) else []:
        if not isinstance(o, dict):
            continue
        oid, nama = str(o.get("id", "")).strip(), str(o.get("nama", "")).strip()
        if not oid or not nama or oid in dipakai:
            continue
        cara = str(o.get("cara", "")).strip().lower()
        if cara not in CARA_KOORDINAT:
            continue
        try:
            x, y = int(o.get("x", 0)), int(o.get("y", 0))
        except (TypeError, ValueError):
            if cara == "manual":
                continue
            x = y = 0
        dipakai.add(oid)
        hasil.append({"id": oid, "nama": nama, "cara": cara, "x": x, "y": y})
    return hasil


def _rencana_dari_entri(v, config: dict, x: int, y: int, lingkup: str) -> dict | None:
    """Ubah satu entri pilihan koordinat (milik HP atau 'semua perangkat') menjadi rencana
    ketuk; None bila entrinya kosong/tidak valid atau opsinya sudah dihapus."""
    try:
        if isinstance(v, dict) and "opsi" in v:
            opsi = next((o for o in opsi_koordinat_semua(config) if o["id"] == v["opsi"]), None)
            if opsi is None:
                return None
            if opsi["cara"] == "otomatis":
                return {"cara": "otomatis", "x": x, "y": y,
                        "sumber": f"opsi '{opsi['nama']}' (otomatis, {lingkup})"}
            return {"cara": "manual", "x": opsi["x"], "y": opsi["y"],
                    "sumber": f"opsi '{opsi['nama']}' ({lingkup})"}
        if isinstance(v, dict):
            return {"cara": "manual", "x": int(v["x"]), "y": int(v["y"]),
                    "sumber": f"koordinat {lingkup}"}
        if str(v).lower() == "shorts" and "koordinat_shorts_x" in config:
            return {"cara": "manual", "x": int(config["koordinat_shorts_x"]),
                    "y": int(config["koordinat_shorts_y"]), "sumber": "koordinat Shorts"}
    except (KeyError, TypeError, ValueError):
        pass
    return None


def rencana_pencarian_semua(config: dict | None) -> dict | None:
    """Pilihan koordinat pencarian yang diterapkan ke SEMUA perangkat (halaman Perangkat,
    config["koordinat_semua"]); None = semua HP mengikuti Pengaturan."""
    config = config or {}
    umum = siapkan_pengaturan_keyword(config)
    x, y = int(umum["koordinat_pencarian_x"]), int(umum["koordinat_pencarian_y"])
    return _rencana_dari_entri(config.get("koordinat_semua"), config, x, y, "semua perangkat")


def rencana_pencarian_device(config: dict | None, device_id: str) -> dict:
    """Cara mengetuk kolom pencarian untuk HP ini:
    {"cara": "manual"|"otomatis", "x", "y", "sumber": teks untuk Log}.

    Urutan: (1) pilihan khusus HP ini di halaman Perangkat (opsi koordinat atau koordinat
    sendiri {"x","y"}), (2) pilihan "Terapkan ke Semua" di halaman Perangkat, (3) koordinat
    umum dari Pengaturan. Pada cara "otomatis", x/y adalah koordinat umum yang dipakai sebagai
    cadangan bila ikon pencarian tidak ketemu di layar.

    Config lama menyimpan nama profil ("beranda"/"shorts") di sini: "shorts"
    diubah ke koordinat Shorts lama bila masih tersimpan, "beranda" = koordinat umum."""
    config = config or {}
    umum = siapkan_pengaturan_keyword(config)
    x, y = int(umum["koordinat_pencarian_x"]), int(umum["koordinat_pencarian_y"])
    per_device = config.get("koordinat_per_device")
    if isinstance(per_device, dict) and device_id in per_device:
        r = _rencana_dari_entri(per_device[device_id], config, x, y, "khusus HP ini")
        if r is not None:
            return r
    r = rencana_pencarian_semua(config)
    if r is not None:
        return r
    return {"cara": "manual", "x": x, "y": y, "sumber": "koordinat umum (Pengaturan)"}


def _pilihan_video_valid(v) -> dict | None:
    """{"cara": "otomatis"} | {"cara": "koordinat", "x", "y"} -> dict bersih, atau None."""
    if not isinstance(v, dict):
        return None
    cara = str(v.get("cara", "")).strip().lower()
    if cara == "otomatis":
        return {"cara": "otomatis"}
    if cara == "koordinat":
        try:
            return {"cara": "koordinat", "x": int(v["x"]), "y": int(v["y"])}
        except (KeyError, TypeError, ValueError):
            return None
    return None


def rencana_pilih_video(config: dict | None, device_id: str) -> dict:
    """Cara memilih video dari hasil pencarian untuk HP ini. Urutan: pilihan khusus HP ini
    (config["pilih_video_per_device"]), pilihan 'Terapkan ke Semua' (config["pilih_video_semua"]),
    lalu Pengaturan. Mengembalikan nilai untuk kunci cara_pilih_hasil, ketuk_koordinat_kedua,
    koordinat_kedua_x/y, ditambah "sumber" (Pengaturan / semua perangkat / khusus HP ini)."""
    config = config or {}
    umum = siapkan_pengaturan_keyword(config)
    hasil = {"cara_pilih_hasil": umum["cara_pilih_hasil"],
             "ketuk_koordinat_kedua": umum["ketuk_koordinat_kedua"],
             "koordinat_kedua_x": umum["koordinat_kedua_x"],
             "koordinat_kedua_y": umum["koordinat_kedua_y"],
             "sumber": "Pengaturan"}
    pilihan, sumber = None, ""
    per_device = config.get("pilih_video_per_device")
    if isinstance(per_device, dict) and device_id in per_device:
        pilihan, sumber = _pilihan_video_valid(per_device[device_id]), "khusus HP ini"
    if pilihan is None:
        pilihan, sumber = _pilihan_video_valid(config.get("pilih_video_semua")), "semua perangkat"
    if pilihan is None:
        return hasil
    hasil["sumber"] = sumber
    if pilihan["cara"] == "otomatis":
        hasil["cara_pilih_hasil"] = "otomatis"     # cadangan koordinat tetap mengikuti Pengaturan
    else:
        hasil.update(cara_pilih_hasil="koordinat", ketuk_koordinat_kedua=True,
                     koordinat_kedua_x=pilihan["x"], koordinat_kedua_y=pilihan["y"])
    return hasil


def pengaturan_keyword_device(config: dict | None, device_id: str) -> dict:
    """Pengaturan mode Keyword untuk HP ini: Pengaturan umum + cara memilih video milik HP itu."""
    p = siapkan_pengaturan_keyword(config)
    r = rencana_pilih_video(config, device_id)
    for kunci in ("cara_pilih_hasil", "ketuk_koordinat_kedua",
                  "koordinat_kedua_x", "koordinat_kedua_y"):
        p[kunci] = r[kunci]
    selaraskan_pilihan_terkait(p)
    return p


def koordinat_pencarian_device(config: dict | None, device_id: str) -> tuple:
    """(x, y) kolom pencarian untuk HP ini (pada opsi Otomatis: koordinat cadangannya)."""
    r = rencana_pencarian_device(config, device_id)
    return r["x"], r["y"]


# ── Metode pembukaan per perangkat & urutan kunjungan ──
NAMA_METODE = {
    "youtube": "YouTube langsung",
    "chrome": "Chrome langsung",
    "keyword": "Kata pencarian",
}
URUTAN_VALID = ("acak", "urut")
NAMA_URUTAN = {"acak": "Acak", "urut": "Berurutan"}


def normalisasi_urutan(nilai) -> str:
    nilai = str(nilai or "").strip().lower()
    return nilai if nilai in URUTAN_VALID else "acak"


def metode_device(config: dict | None, device_id: str) -> str:
    """Metode pembukaan yang dipakai HP ini: pilihan manual HP itu
    (config["metode_per_device"]) kalau ada, kalau tidak pakai metode default
    (config["mode_pembukaan"])."""
    config = config or {}
    per_device = config.get("metode_per_device")
    if isinstance(per_device, dict) and device_id in per_device:
        return normalisasi_metode_pembukaan(per_device[device_id])
    return normalisasi_metode_pembukaan(config.get("mode_pembukaan"))


def metode_yang_dipakai(config: dict | None) -> set:
    """Semua metode yang sedang dipakai (default + override per HP). Dipakai
    halaman Pengaturan untuk menampilkan panel pengaturan yang relevan."""
    config = config or {}
    hasil = {normalisasi_metode_pembukaan(config.get("mode_pembukaan"))}
    per_device = config.get("metode_per_device")
    if isinstance(per_device, dict):
        hasil.update(normalisasi_metode_pembukaan(v) for v in per_device.values())
    return hasil


def teks_metode(mode: str, config: dict | None, device_id: str) -> str:
    """Teks metode untuk kolom Progress di tabel Otomasi."""
    return NAMA_METODE.get(mode, NAMA_METODE["youtube"])


def konten_tanpa_durasi(rencana: Dict[str, dict]) -> tuple:
    """Periksa Durasi Konten untuk konten (unik) yang akan dijalankan.
    Mengembalikan (daftar konten tanpa durasi, jumlah seluruh konten). Dipakai saat mode
    'Sesuai durasi konten': tanpa durasi, program tidak boleh dimulai."""
    semua: set = set()
    hilang: Dict[str, dict] = {}
    for r in rencana.values():
        peta = r.get("peta") or {}
        for item in r.get("items") or []:
            info = peta.get(item) or {}
            kunci = info.get("kunci") or item
            semua.add(kunci)
            if not info.get("durasi"):
                hilang.setdefault(kunci, {"id": info.get("id") or item,
                                          "channel": info.get("channel") or "", "item": item})
    return list(hilang.values()), len(semua)


def susun_rencana_device(entri: List[EntriLink], device_ids: List[str],
                         config: dict | None) -> tuple[Dict[str, dict], dict]:
    """Susun apa yang akan dikerjakan tiap HP.

    HP bermetode 'Kata pencarian' memakai kata kunci tiap entri; HP bermetode
    'YouTube/Chrome langsung' memakai URL tiap entri. Entri yang tidak punya
    bahan untuk metode itu dilewati.

    Mengembalikan (rencana, info):
      rencana = {device_id: {"mode": str, "items": [str, ...]}}
      info    = {"tanpa_kata": jumlah entri dilewati di HP bermetode keyword,
                 "tanpa_url": jumlah entri dilewati di HP bermetode langsung,
                 "device_kosong": [device_id yang tidak punya bahan sama sekali]}
    """
    rencana: Dict[str, dict] = {}
    info = {"tanpa_kata": 0, "tanpa_url": 0, "device_kosong": []}
    peta = peta_item(entri)   # item -> ID konten, channel, durasi (untuk statistik & durasi tonton)
    for dev in device_ids:
        mode = metode_device(config, dev)
        if mode == "keyword":
            # Satu link boleh punya beberapa kata kunci: tiap kata kunci = satu tontonan.
            items = [k for e in entri for k in e.daftar_kata]
            info["tanpa_kata"] = max(info["tanpa_kata"], sum(1 for e in entri if not e.daftar_kata))
        else:
            items = [e.url for e in entri if e.url]
            info["tanpa_url"] = max(info["tanpa_url"], len(entri) - len(items))
        rencana[dev] = {"mode": mode, "items": items, "peta": peta}
        if not items:
            info["device_kosong"].append(dev)
    return rencana, info


# Perkiraan lama (detik) perintah ADB yang tidak punya jeda tetap. Hanya
# dipakai untuk menampilkan hitung mundur di tabel Otomasi (bukan untuk
# mengatur alur) — alur asli tetap memakai jeda dari Pengaturan.
PERKIRAAN_TUTUP_FORCE_STOP = 2.0
PERKIRAAN_TUTUP_RECENT_APPS = 4.0


class PelacakAksi:
    """Mencatat AKSI yang sedang dikerjakan satu device beserta sisa waktunya,
    supaya tabel Otomasi bisa menampilkan: aksi saat ini, aksi berikutnya,
    dan hitung mundur menuju aksi berikutnya.

    `rencana` = daftar (kunci, teks_aksi, detik_tunggu). `detik_tunggu` adalah
    waktu yang ditunggu SETELAH aksi itu dijalankan, sebelum pindah ke aksi
    berikutnya. Total sisa sesi = sisa aksi sekarang + semua tahap sesudahnya,
    jadi jeda persiapan (buka YouTube, klik, ketik, enter) ikut terhitung dan
    tidak hanya durasi tonton."""

    def __init__(self, rencana: List[tuple]):
        self._lock = threading.Lock()
        self._rencana = list(rencana)
        self._indeks = -1
        self._mulai_tunggu: float | None = None
        self._total = sum(detik for _, _, detik in self._rencana)
        self._dihentikan = False
        # Durasi per link HANYA dihitung sejak aksi "tonton" dimulai. Aksi lain
        # (buka, klik, ketik, enter, tutup) punya hitung mundur sendiri tetapi
        # tidak mengurangi sisa durasi link & tidak menaikkan persen.
        self._indeks_tonton = next(
            (i for i, (k, _, _) in enumerate(self._rencana) if k == "tonton"), None)

    def mulai(self, kunci: str) -> None:
        """Tandai aksi `kunci` mulai dikerjakan (hitung mundur belum jalan
        sampai mulai_tunggu() dipanggil, karena perintah ADB-nya sendiri
        butuh waktu)."""
        with self._lock:
            for i, (k, _, _) in enumerate(self._rencana):
                if k == kunci and i >= self._indeks:
                    self._indeks = i
                    self._mulai_tunggu = None
                    return

    def mulai_tunggu(self) -> None:
        """Perintah ADB aksi ini sudah selesai -> hitung mundur dimulai."""
        with self._lock:
            self._mulai_tunggu = time.time()

    def tandai_dihentikan(self) -> None:
        with self._lock:
            self._dihentikan = True

    def snapshot(self) -> dict:
        with self._lock:
            if not self._rencana:
                return {"aksi": "-", "aksi_berikut": "", "aksi_sisa": 0.0,
                        "sisa_total": 0.0, "persen": 0, "kunci": "", "menunggu": False,
                        "nomor": 0, "jumlah": 0, "aksi_total": 0.0}
            i = max(0, self._indeks)
            kunci, teks, detik = self._rencana[i]
            berlalu = (time.time() - self._mulai_tunggu) if self._mulai_tunggu else 0.0
            sisa_aksi = max(0.0, detik - berlalu)
            berikut = self._rencana[i + 1][1] if i + 1 < len(self._rencana) else "Sesi selesai"
            it = self._indeks_tonton
            if it is None:  # tidak ada aksi tonton (tidak terjadi di alur normal)
                sisa_total = sisa_aksi + sum(d for _, _, d in self._rencana[i + 1:])
                total = self._total
            else:
                total = self._rencana[it][2]
                if i < it:        # masih persiapan -> durasi link belum jalan
                    sisa_total = total
                elif i == it:     # sedang menonton -> hitung mundur durasi link
                    sisa_total = sisa_aksi
                else:             # sudah selesai menonton (fase tutup)
                    sisa_total = 0.0
            persen = int(((total - sisa_total) / total) * 100) if total else 0
            return {
                "aksi": teks, "aksi_berikut": berikut, "aksi_sisa": sisa_aksi,
                "sisa_total": sisa_total, "persen": max(0, min(100, persen)),
                # Tambahan agar tabel Otomasi bisa menampilkan tahap dengan jelas:
                "kunci": kunci,                           # jenis tahap (untuk warna)
                "menunggu": self._mulai_tunggu is not None,  # hitung mundur sudah jalan?
                "nomor": i + 1, "jumlah": len(self._rencana),
                "aksi_total": detik,                      # durasi penuh tahap ini
            }


def buat_rencana_keyword(durasi_detik: float, p: dict, jeda_detik: float = 0.0) -> List[tuple]:
    """Daftar tahap mode Keyword, urutannya sama dengan alur_youtube_keyword()."""
    buka_oto = p.get("jeda_buka_mode") == "otomatis"
    enter_oto = p.get("cara_pilih_hasil") == "otomatis"
    # Mode otomatis: lama tunggu tidak tetap (0 = tanpa hitung mundur; GUI menampilkan
    # "Menunggu otomatis"), tahap berpindah begitu layar terdeteksi siap.
    rencana = [
        ("buka", "Membuka YouTube, menunggu siap (otomatis)" if buka_oto
         else "Membuka aplikasi YouTube", 0.0 if buka_oto else p["jeda_setelah_buka"]),
        ("klik_cari", "Mengetuk kolom pencarian", p["jeda_setelah_klik_pencarian"]),
        ("ketik", "Mengetik kata pencarian", p["jeda_setelah_ketik"]),
        ("enter", "Menekan Enter, menunggu hasil tampil (otomatis)" if enter_oto
         else "Menekan Enter untuk mencari", 0.0 if enter_oto else p["jeda_setelah_enter"]),
    ]
    # "Menonton" baru tampil setelah video benar-benar dipilih & diketuk (bukan saat hasil
    # pencarian masih dimuat), jadi memilih video punya tahap sendiri.
    if p.get("cara_pilih_hasil") == "otomatis":
        rencana.append(("pilih", "Memilih video (lewati iklan)", 0.0))
    elif p["ketuk_koordinat_kedua"]:
        rencana.append(("pilih", "Mengetuk hasil pencarian", 0.0))
    rencana.append(("tonton", "Menonton video", durasi_detik))

    metode = p["metode_keluar_youtube"]
    if metode == "playstore_chrome":
        rencana.append(("tutup", "Menutup YouTube (pindah ke Play Store lalu Chrome)",
                        2 * p["jeda_pindah_aplikasi"]))
    elif metode == "recent_apps":
        rencana.append(("tutup", "Menutup YouTube (hapus dari Recent Apps)",
                        PERKIRAAN_TUTUP_RECENT_APPS))
    else:
        rencana.append(("tutup", "Menutup YouTube (Force Stop)", PERKIRAAN_TUTUP_FORCE_STOP))
    _tambah_tahap_jeda(rencana, jeda_detik)
    return rencana


def _tambah_tahap_jeda(rencana: List[tuple], jeda_detik: float) -> None:
    """Tahap terakhir sesi: jeda sebelum HP lanjut ke tontonan berikutnya."""
    if jeda_detik and jeda_detik > 0:
        rencana.append(("jeda", "Jeda sebelum tontonan berikutnya", float(jeda_detik)))


def buat_rencana_link(durasi_detik: float, metode: str = "youtube",
                      force_stop: bool = False, link: str = "",
                      jeda_detik: float = 0.0) -> List[tuple]:
    teks_buka = "Membuka link di Chrome" if metode == "chrome" else "Membuka link di YouTube"
    teks_tonton = "Menunggu halaman terbuka" if metode == "chrome" else "Menonton video"
    rencana = [
        ("buka", teks_buka, 0.0),
        ("tonton", teks_tonton, durasi_detik),
    ]
    if force_stop:
        nama_app = "YouTube" if paket_untuk_link(link, metode) == YOUTUBE_PACKAGE else "Chrome"
        rencana.append(("tutup", f"Menutup {nama_app} (Force Stop)", PERKIRAAN_TUTUP_FORCE_STOP))
    _tambah_tahap_jeda(rencana, jeda_detik)
    return rencana


def _tutup_youtube(device_id: str, nama: str, metode: str,
                   jeda_pindah: float = 2.0, tidur=None) -> None:
    """Menutup YouTube sesuai metode pilihan pengguna."""
    try:
        if metode == "playstore_chrome":
            # YouTube dipindah ke background dengan membuka Play Store lalu
            # Chrome lewat perintah ADB (tanpa ketuk koordinat). YouTube TIDAK
            # dimatikan; keyword berikutnya membukanya lagi lewat monkey.
            gagal = []
            for paket, label in ((PLAYSTORE_PACKAGE, "Play Store"), (CHROME_PACKAGE, "Chrome")):
                if not buka_aplikasi_paket(device_id, paket):
                    gagal.append(label)
                if tidur is not None:
                    tidur(jeda_pindah)
            if gagal:
                logger.log(f"{nama} -> gagal membuka: {', '.join(gagal)}.", "warning")
            else:
                logger.log(f"{nama} -> pindah ke Play Store lalu Chrome (YouTube di background).", "info")
        elif metode == "recent_apps":
            ok = hapus_youtube_dari_recent_apps(device_id)
            if not ok:
                logger.log(f"{nama} -> gagal menjalankan perintah recent apps.", "warning")
            elif youtube_masih_berjalan(device_id):
                logger.log(
                    f"{nama} -> YouTube dihapus dari recent apps, tetapi prosesnya "
                    f"masih berjalan di background (ini perilaku Android).", "warning"
                )
            else:
                logger.log(f"{nama} -> YouTube ditutup lewat recent apps.", "info")
        else:
            if force_stop_youtube(device_id):
                logger.log(f"{nama} -> YouTube di-force stop.", "info")
            else:
                logger.log(f"{nama} -> gagal force stop YouTube.", "warning")
    except Exception as e:  # noqa: BLE001
        logger.log(f"{nama} -> error saat menutup YouTube: {e}", "error")


# Alasan gagal bila hasil pencarian tidak tampil sampai batas waktu. Kegagalan ini langsung
# final: YouTube di-force stop lalu lanjut ke video berikutnya (tidak dicoba ulang).
ALASAN_HASIL_TIDAK_MUNCUL = "Hasil pencarian tidak muncul"


def ringkas_teks_layar(xml: str, maks_teks: int = 14, maks_panjang: int = 320) -> str:
    """Teks yang sedang tampil di layar HP (dari uiautomator) untuk penjelasan gagal di Log,
    mis. 'Tidak ada koneksi internet', 'Coba lagi'. Dipotong supaya Log tetap ringkas."""
    try:
        info = analisis_layar(xml)
        teks = [t.strip() for t in (info.semua_teks or []) if t and t.strip()]
    except Exception:  # noqa: BLE001
        teks = []
    unik: list = []
    for t in teks:
        t = " ".join(t.split())
        if t and t not in unik:
            unik.append(t[:60])
    if not unik:
        return "(tidak ada teks terbaca di layar)"
    hasil = " | ".join(f"\u201c{t}\u201d" for t in unik[:maks_teks])
    return hasil if len(hasil) <= maks_panjang else hasil[:maks_panjang - 1] + "\u2026"


def tunggu_layar_siap(device_id: str, nama: str, label: str, cek, batas: float | None,
                      tidur, stabil: float = 0.5) -> tuple:
    """Jeda OTOMATIS: baca layar HP berulang (uiautomator) sampai `cek(InfoLayar)`
    benar, tanpa menunggu waktu tetap. Selama layar belum siap (mis. masih loading karena
    jaringan lag) program TETAP menunggu dan tidak lanjut ke tahap berikutnya.
    `batas` = None -> tanpa batas waktu (dipakai mode otomatis); angka -> menyerah setelah
    sekian detik (status "habis"). Mengembalikan (status, xml):
      "siap"       -> kondisi terpenuhi (xml = layar saat siap)
      "habis"      -> melewati `batas` detik (hanya bila `batas` diisi)
      "dihentikan" -> tombol Stop ditekan."""
    mulai = time.time()
    xml = ""
    terakhir_lapor = mulai
    while True:
        xml = ambil_layar_xml(device_id)
        if cek(analisis_layar(xml)):
            if stabil > 0 and tidur(stabil):  # beri waktu tampilan selesai bergeser
                return "dihentikan", ""
            logger.log(f"{nama} -> {label} setelah {time.time() - mulai:.1f} dtk (otomatis).", "info")
            return "siap", xml
        sekarang = time.time()
        if batas is not None and sekarang - mulai >= batas:
            logger.log(f"{nama} -> {label} belum terdeteksi dalam {batas:g} dtk; "
                       "lanjut sebagai cadangan.", "warning")
            return "habis", xml
        if sekarang - terakhir_lapor >= 30:
            terakhir_lapor = sekarang
            logger.log(f"{nama} -> masih menunggu: {label} ({sekarang - mulai:.0f} dtk, "
                       "mungkin jaringan lambat).", "info")
        if tidur(0.5):
            return "dihentikan", ""


def pilih_dan_buka_hasil(device_id: str, nama: str, kata_pencarian: str,
                         p: dict, tidur, xml_awal: str = "",
                         alasan_out: dict | None = None) -> str:
    """Baca layar hasil pencarian, lewati iklan, ketuk video yang judulnya paling
    cocok. Mengembalikan "ok" | "gagal" | "dihentikan".

    - Layar dibaca ulang (maks `percobaan_baca_layar` kali, jeda 1,5 dtk) sampai
      ada hasil video, karena hasil pencarian bisa belum tampil saat pertama dibaca.
    - Bila `verifikasi_setelah_ketuk` aktif: sesudah mengetuk, layar diperiksa; jika
      yang terbuka bukan halaman YouTube (mis. iklan) atau daftar masih tampil ->
      tekan Back lalu coba hasil lain (maks 3 ketukan)."""
    percobaan = int(p.get("percobaan_baca_layar", 3))
    verifikasi = bool(p.get("verifikasi_setelah_ketuk", False))
    maks_ketukan = 3 if verifikasi else 1
    dikecualikan: set = set()

    for ketukan_ke in range(1, maks_ketukan + 1):
        pilihan, info, xml = None, None, ""
        for baca_ke in range(1, percobaan + 1):
            # Bacaan pertama memakai layar yang baru dipakai untuk mendeteksi hasil siap
            # (jeda otomatis), supaya tidak membaca ulang.
            xml = xml_awal if (xml_awal and ketukan_ke == 1 and baca_ke == 1) else ambil_layar_xml(device_id)
            info = analisis_layar(xml)
            pilihan = pilih_hasil(info.kandidat, kata_pencarian, dikecualikan) if info.valid else None
            if pilihan is not None:
                break
            logger.log(
                f"{nama} -> hasil video belum terbaca (percobaan {baca_ke}/{percobaan}"
                f"{'' if info.valid else ', layar tidak bisa dibaca'}).", "warning")
            if baca_ke < percobaan and tidur(1.5):
                return "dihentikan"

        if pilihan is None:
            path = simpan_dump_debug(device_id, xml)
            logger.log(f"{nama} -> TIDAK menemukan hasil video di layar."
                       + (f" XML layar disimpan: {path}" if path else ""), "error")
            if alasan_out is not None:
                alasan_out["alasan"] = ("Video tidak ditemukan di hasil pencarian" if info.valid
                                        else "Layar HP tidak bisa dibaca")
            return "gagal"

        jumlah_iklan = sum(1 for k in info.kandidat if k.iklan)
        if jumlah_iklan:
            logger.log(f"{nama} -> {jumlah_iklan} iklan dilewati.", "info")
        if pilihan.skor < 0.5:
            logger.log(f"{nama} -> peringatan: judul kurang cocok dengan kata pencarian "
                       f"(skor {pilihan.skor:.0%}); memakai video non-iklan terbaik.", "warning")
        logger.log(f"{nama} -> ketuk video (skor {pilihan.skor:.0%}): {pilihan.ringkas()}", "proses")
        tap_koordinat(device_id, pilihan.x, pilihan.y)

        if not verifikasi:
            return "ok"
        if tidur(float(p.get("jeda_verifikasi", 3.0))):
            return "dihentikan"
        ok, alasan = status_setelah_ketuk(analisis_layar(ambil_layar_xml(device_id)),
                                          pilihan.teks)
        if ok:
            logger.log(f"{nama} -> verifikasi: {alasan}.", "info")
            return "ok"
        logger.log(f"{nama} -> verifikasi GAGAL: {alasan}. Kembali & coba hasil lain.", "warning")
        dikecualikan.add(pilihan.teks)
        tekan_kembali(device_id)
        if tidur(1.5):
            return "dihentikan"
    if alasan_out is not None:
        alasan_out["alasan"] = "Video yang terbuka salah (verifikasi gagal)"
    return "gagal"


def ketuk_ikon_pencarian_otomatis(device_id: str, nama: str, p: dict, xml_awal: str = "") -> str:
    """Opsi koordinat "Otomatis": cari ikon pencarian YouTube di layar HP ini lalu ketuk
    tepat di tengahnya. Bila tidak ketemu, ketuk koordinat cadangan (koordinat umum) dan
    simpan XML layar ke data/ untuk diagnosis. Mengembalikan "otomatis" | "cadangan"."""
    xml = xml_awal or ambil_layar_xml(device_id)
    info = analisis_layar(xml)
    titik = info.titik_tombol_cari if info.valid else None
    if titik is None and xml_awal:
        xml = ambil_layar_xml(device_id)       # layar mungkin sudah berganti; baca ulang sekali
        info = analisis_layar(xml)
        titik = info.titik_tombol_cari if info.valid else None
    if titik is not None:
        logger.log(f"{nama} -> ikon pencarian ditemukan otomatis di ({titik[0]}, {titik[1]}).", "info")
        tap_koordinat(device_id, titik[0], titik[1])
        return "otomatis"
    path = simpan_dump_debug(device_id, xml)
    logger.log(f"{nama} -> ikon pencarian TIDAK ditemukan di layar, memakai koordinat cadangan "
               f"({p['koordinat_pencarian_x']}, {p['koordinat_pencarian_y']})."
               + (f" XML layar disimpan: {path}" if path else ""), "warning")
    tap_koordinat(device_id, p["koordinat_pencarian_x"], p["koordinat_pencarian_y"])
    return "cadangan"


def alur_youtube_keyword(device_id: str, nama: str, keyword: str, durasi_detik: float,
                         pengaturan: dict, tidur, lacak: "PelacakAksi | None" = None,
                         alasan_out: dict | None = None) -> str:
    """Alur aplikasi YouTube Android: buka -> ketuk kolom cari -> ketik keyword
    -> Enter -> (opsional) ketuk koordinat kedua -> tunggu durasi per link ->
    tutup YouTube. Semua jeda & koordinat diambil dari `pengaturan`.

    `tidur(detik)` adalah tidur_bisa_dihentikan() dari tugas_device
    (True = dihentikan oleh tombol Stop). Mengembalikan "ok" | "gagal" |
    "dihentikan". YouTube selalu ditutup di akhir jika sempat dibuka."""
    p = pengaturan
    youtube_dibuka = False
    paksa_force_stop = False   # True bila gagal karena hasil tidak muncul: tutup dengan Force Stop

    def mulai(kunci: str) -> None:
        if lacak is not None:
            lacak.mulai(kunci)

    def mulai_tunggu() -> None:
        if lacak is not None:
            lacak.mulai_tunggu()

    try:
        mulai("buka")
        kunci_potret(device_id)
        if not buka_aplikasi_youtube(device_id):
            logger.log(f"{nama} -> GAGAL membuka aplikasi YouTube.", "error")
            if alasan_out is not None:
                alasan_out["alasan"] = "Gagal membuka aplikasi YouTube"
            return "gagal"
        youtube_dibuka = True
        logger.log(f"{nama} -> YouTube dibuka, keyword: {keyword}", "proses")

        mulai_tunggu()
        batas = None   # mode otomatis: tanpa batas waktu, mengikuti kondisi layar sebenarnya
        xml_buka = ""
        if p.get("jeda_buka_mode") == "otomatis":
            # Langsung ketuk kolom pencarian begitu YouTube terbuka & ikon cari tampil.
            status, xml_buka = tunggu_layar_siap(device_id, nama, "YouTube siap",
                                                 youtube_siap_cari, batas, tidur)
            if status == "dihentikan":
                return "dihentikan"
            if status != "siap":
                xml_buka = ""
        elif tidur(p["jeda_setelah_buka"]):
            return "dihentikan"
        mulai("klik_cari")
        if p.get("cari_otomatis"):
            ketuk_ikon_pencarian_otomatis(device_id, nama, p, xml_buka)
        else:
            tap_koordinat(device_id, p["koordinat_pencarian_x"], p["koordinat_pencarian_y"])

        mulai_tunggu()
        if tidur(p["jeda_setelah_klik_pencarian"]):
            return "dihentikan"
        mulai("ketik")
        if not ketik_teks_adb(device_id, keyword):
            logger.log(f"{nama} -> GAGAL mengetik keyword (kosong/gagal): {keyword}", "error")
            if alasan_out is not None:
                alasan_out["alasan"] = "Gagal mengetik kata pencarian"
            return "gagal"

        mulai_tunggu()
        if tidur(p["jeda_setelah_ketik"]):
            return "dihentikan"
        mulai("enter")
        tekan_enter(device_id)

        mulai_tunggu()
        xml_siap = ""
        if p.get("jeda_enter_mode") == "otomatis":
            # Langsung lanjut begitu hasil pencarian tampil (iklan tidak dihitung).
            # Pilihan di Pengaturan: tunggu selamanya, atau ada batas waktu.
            batas_hasil = (float(p.get("hasil_batas_detik", 60.0))
                           if p.get("hasil_tunggu_mode") == "batas" else None)
            status, xml_siap = tunggu_layar_siap(
                device_id, nama, "Hasil pencarian tampil",
                lambda info: hasil_pencarian_siap(info, keyword), batas_hasil, tidur, stabil=0.3)
            if status == "dihentikan":
                return "dihentikan"
            if status == "habis":
                # Hasil tidak muncul sampai batas -> GAGAL. Penjelasan di Log memuat teks yang
                # sedang tampil di layar; alasan untuk Statistik dibuat singkat & tetap.
                singkat = f"{ALASAN_HASIL_TIDAK_MUNCUL} dalam {batas_hasil:g} dtk setelah Enter"
                logger.log(f"{nama} -> GAGAL: {singkat}. Teks di layar: {ringkas_teks_layar(xml_siap)}",
                           "error")
                if alasan_out is not None:
                    alasan_out["alasan"] = singkat
                paksa_force_stop = True
                return "gagal"
            if status != "siap":
                xml_siap = ""
        elif tidur(p["jeda_setelah_enter"]):
            return "dihentikan"
        # Tahap "pilih": memilih & mengetuk video. Status "Menonton" (dan hitung mundur
        # durasi) baru dimulai SETELAH video diketuk, bukan saat hasil masih dimuat.
        mulai("pilih")
        if p.get("cara_pilih_hasil") == "otomatis":
            hasil_pilih = pilih_dan_buka_hasil(device_id, nama, keyword, p, tidur, xml_siap,
                                               alasan_out)
            if hasil_pilih == "dihentikan":
                return "dihentikan"
            if hasil_pilih == "gagal":
                if not p["ketuk_koordinat_kedua"]:
                    return "gagal"
                logger.log(f"{nama} -> pembacaan layar gagal, memakai koordinat tetap "
                           f"({p['koordinat_kedua_x']}, {p['koordinat_kedua_y']}).", "warning")
                tap_koordinat(device_id, p["koordinat_kedua_x"], p["koordinat_kedua_y"])
        elif p["ketuk_koordinat_kedua"]:
            tap_koordinat(device_id, p["koordinat_kedua_x"], p["koordinat_kedua_y"])

        mulai("tonton")
        mulai_tunggu()
        if tidur(durasi_detik):
            return "dihentikan"
        return "ok"
    except Exception as e:  # noqa: BLE001
        logger.log(f"{nama} -> ERROR alur YouTube: {e}", "error")
        if alasan_out is not None:
            alasan_out["alasan"] = f"Error program ({type(e).__name__})"
        return "gagal"
    finally:
        if youtube_dibuka:
            # Fase penutupan: begitu durasi tonton selesai, langsung pindah ke
            # aksi "tutup" dengan hitung mundurnya sendiri.
            mulai("tutup")
            mulai_tunggu()
            _tutup_youtube(device_id, nama,
                           "force_stop" if paksa_force_stop else p["metode_keluar_youtube"],
                           p["jeda_pindah_aplikasi"], tidur)


def tugas_device(antrian: AntrianDevice, link: str, durasi_detik: float,
                  hasil_dict: dict, statistik: Statistik, putaran: int, sesi: int,
                  stop_event: threading.Event | None = None,
                  mode: str = "youtube", pengaturan: dict | None = None,
                  lacak: "PelacakAksi | None" = None, jeda_detik: float = 0.0) -> None:
    """Satu tontonan + (opsional) jeda sebelum tontonan berikutnya.

    Jeda dijalankan di thread device ini sesudah tontonan selesai & aplikasi
    ditutup. Dilewati bila program dihentikan. Tampil di tabel Otomasi sebagai
    tahap 'Jeda' dengan hitung mundur (lihat buat_rencana_*)."""
    _tugas_device_inti(antrian, link, durasi_detik, hasil_dict, statistik, putaran, sesi,
                       stop_event, mode, pengaturan, lacak)
    if jeda_detik and jeda_detik > 0 and lacak is not None \
            and not (stop_event is not None and stop_event.is_set()):
        lacak.mulai("jeda")
        lacak.mulai_tunggu()
        logger.log(f"{antrian.nama} -> jeda {jeda_detik:g} detik sebelum tontonan berikutnya.", "info")
        sisa = float(jeda_detik)
        while sisa > 0:
            if stop_event is not None and stop_event.is_set():
                return
            langkah = min(0.2, sisa)
            time.sleep(langkah)
            sisa -= langkah


def _alasan_akhir(device_id: str, alasan: str) -> str:
    """Bila HP sudah tidak terhubung saat gagal, itulah penyebab sebenarnya."""
    try:
        if device_id not in get_daftar_device():
            return "HP terputus (offline)"
    except Exception:  # noqa: BLE001
        pass
    return alasan or "Tidak diketahui"


def _tugas_device_inti(antrian: AntrianDevice, link: str, durasi_detik: float,
                       hasil_dict: dict, statistik: Statistik, putaran: int, sesi: int,
                       stop_event: threading.Event | None = None,
                       mode: str = "youtube", pengaturan: dict | None = None,
                       lacak: "PelacakAksi | None" = None) -> None:
    """Satu tontonan, dengan coba ulang otomatis bila gagal (Pengaturan → Coba
    Ulang Otomatis; 0 = mati). Yang masuk Statistik hanya HASIL AKHIR (sukses
    atau gagal beserta alasannya); tiap percobaan ulang tercatat di log."""
    nama = antrian.nama
    kw = siapkan_pengaturan_keyword(pengaturan)
    maks_ulang = int(kw["coba_ulang_maks"])
    jeda_ulang = float(kw["coba_ulang_jeda"])
    percobaan = 0
    while True:
        percobaan += 1
        # Durasi visit: dari mulai membuka YouTube/Chrome sampai proses akhir
        # (termasuk force stop di blok finally _satu_percobaan). Yang dicatat
        # percobaan terakhir; jeda coba ulang & jeda antar tontonan tidak ikut.
        mulai_visit = time.monotonic()
        status, alasan = _satu_percobaan(antrian, link, durasi_detik, putaran, sesi,
                                         stop_event, mode, pengaturan, lacak)
        durasi_visit = time.monotonic() - mulai_visit
        if status == "dihentikan":
            hasil_dict[antrian.device_id] = False
            tulis_log(f"DIHENTIKAN | {nama} | {link}", "WARNING")
            return
        if status == "ok":
            hasil_dict[antrian.device_id] = True
            statistik.catat(nama, link, True, durasi_detik=durasi_visit)
            tulis_log(f"DONE  | {nama} | {link}", "SUKSES")
            return
        alasan = _alasan_akhir(antrian.device_id, alasan)
        dihentikan = stop_event is not None and stop_event.is_set()
        # Hasil pencarian tidak muncul sampai batas waktu: langsung ke video berikutnya
        # (YouTube sudah di-force stop), tidak dicoba ulang.
        final = alasan.startswith(ALASAN_HASIL_TIDAK_MUNCUL)
        if percobaan <= maks_ulang and not dihentikan and not final:
            logger.log(f"{nama} -> gagal ({alasan}). Coba ulang {percobaan}/{maks_ulang} "
                       f"dalam {jeda_ulang:g} detik...", "warning")
            tulis_log(f"ULANG | {nama} | {link} | {alasan} | {percobaan}/{maks_ulang}", "WARNING")
            sisa = jeda_ulang
            while sisa > 0 and not (stop_event is not None and stop_event.is_set()):
                time.sleep(min(0.2, sisa))
                sisa -= 0.2
            if stop_event is not None and stop_event.is_set():
                hasil_dict[antrian.device_id] = False
                tulis_log(f"DIHENTIKAN | {nama} | {link}", "WARNING")
                return
            if lacak is not None:
                lacak.mulai("buka")
            continue
        hasil_dict[antrian.device_id] = False
        statistik.catat(nama, link, False, alasan, durasi_detik=durasi_visit)
        # Tampil di panel Log (teks merah) lengkap dengan alasannya; logger.log
        # sekaligus menulis ke file log.txt seperti tulis_log sebelumnya.
        logger.log(f"GAGAL | {nama} | {link} | Alasan: {alasan}", "error")
        return


def _satu_percobaan(antrian: AntrianDevice, link: str, durasi_detik: float,
                    putaran: int, sesi: int,
                    stop_event: threading.Event | None = None,
                    mode: str = "youtube", pengaturan: dict | None = None,
                    lacak: "PelacakAksi | None" = None) -> tuple:
    """Satu kali percobaan menonton. Mengembalikan (status, alasan) dengan status
    "ok" | "gagal" | "dihentikan". Tidak mencatat statistik (itu tugas pemanggil).

    Logika asli dipertahankan dari program CLI. Perbedaan dari versi asli: delay
    durasi_detik ditunggu dalam potongan kecil sambil memeriksa stop_event, supaya
    tombol Stop bisa langsung menghentikan proses yang sedang berjalan."""
    nama = antrian.nama
    LANGKAH_CEK = 0.2  # detik, granularitas pengecekan stop_event
    paket_dibuka: str | None = None  # diisi setelah link berhasil dibuka (mode YouTube/Chrome)

    def tidur_bisa_dihentikan(total_detik: float) -> bool:
        """Tidur selama total_detik, dicicil per LANGKAH_CEK.
        Mengembalikan True jika sempat dihentikan oleh stop_event."""
        sisa = total_detik
        while sisa > 0:
            if stop_event is not None and stop_event.is_set():
                return True
            waktu_tidur = min(LANGKAH_CEK, sisa)
            time.sleep(waktu_tidur)
            sisa -= waktu_tidur
        return False

    try:
        tulis_log(f"MULAI | {nama} | Putaran:{putaran} Sesi:{sesi} | {link}", "PROSES")

        if mode == "keyword":
            # Mode Keyword: `link` di sini berisi KATA PENCARIAN. Mode lain
            # (Link/Chrome) tetap memakai alur asli di bawah, tidak berubah.
            p_kw = pengaturan_keyword_device(pengaturan, antrian.device_id)
            pilih_video = rencana_pilih_video(pengaturan, antrian.device_id)
            if pilih_video["sumber"] != "Pengaturan":
                if p_kw["cara_pilih_hasil"] == "otomatis":
                    teks_video = "otomatis (baca layar, lewati iklan)"
                else:
                    teks_video = (f"ketuk koordinat ({p_kw['koordinat_kedua_x']}, "
                                  f"{p_kw['koordinat_kedua_y']})")
                logger.log(f"{nama} -> pemilihan video: {teks_video} - {pilih_video['sumber']}", "info")
            # Cara mengetuk kolom pencarian: sesuai pilihan HP ini di halaman Perangkat
            # (opsi koordinat / koordinat sendiri), kalau tidak yang umum.
            rencana_cari = rencana_pencarian_device(pengaturan, antrian.device_id)
            p_kw["koordinat_pencarian_x"], p_kw["koordinat_pencarian_y"] = \
                rencana_cari["x"], rencana_cari["y"]
            p_kw["cari_otomatis"] = rencana_cari["cara"] == "otomatis"
            if p_kw["cari_otomatis"]:
                logger.log(f"{nama} -> kolom pencarian: {rencana_cari['sumber']}; koordinat cadangan "
                           f"({p_kw['koordinat_pencarian_x']}, {p_kw['koordinat_pencarian_y']})", "info")
            else:
                logger.log(
                    f"{nama} -> koordinat kolom pencarian "
                    f"({p_kw['koordinat_pencarian_x']}, {p_kw['koordinat_pencarian_y']})"
                    f" - {rencana_cari['sumber']}", "info")
            info: dict = {}
            status_alur = alur_youtube_keyword(
                antrian.device_id, nama, link, durasi_detik,
                p_kw, tidur_bisa_dihentikan, lacak, info,
            )
            return status_alur, info.get("alasan", "")

        if lacak is not None:
            lacak.mulai("buka")
        kunci_potret(antrian.device_id)
        sukses = buka_url_di_device(antrian.device_id, link,
                                    "chrome" if mode == "chrome" else "youtube")
        if not sukses:
            logger.log(f"{nama} -> GAGAL buka: {link}", "error")
            return "gagal", "Gagal membuka link"

        paket_dibuka = paket_untuk_link(link, mode)
        logger.log(f"{nama} -> {link}", "sukses")
        tulis_log(f"BUKA  | {nama} | {link}", "SUKSES")

        if lacak is not None:
            lacak.mulai("tonton")
            lacak.mulai_tunggu()
        if tidur_bisa_dihentikan(durasi_detik):
            return "dihentikan", ""
        return "ok", ""

    except Exception as e:  # noqa: BLE001 - dipertahankan seperti aslinya
        logger.log(f"{nama} -> ERROR: {e}", "error")
        tulis_log(f"ERROR | {nama} | {link} | {e}", "ERROR")
        return "gagal", f"Error program ({type(e).__name__})"

    finally:
        # Mode YouTube/Chrome langsung: force stop setelah durasi tonton selesai
        # (juga bila dihentikan/error), kalau diaktifkan di Pengaturan.
        if paket_dibuka and siapkan_pengaturan_keyword(pengaturan)["force_stop_mode_langsung"]:
            try:
                if lacak is not None:
                    lacak.mulai("tutup")
                    lacak.mulai_tunggu()
                if force_stop_paket(antrian.device_id, paket_dibuka):
                    logger.log(f"{nama} -> {paket_dibuka} di-force stop.", "info")
                else:
                    logger.log(f"{nama} -> gagal force stop {paket_dibuka}.", "warning")
            except Exception as e:  # noqa: BLE001
                logger.log(f"{nama} -> error saat force stop: {e}", "error")


class DeviceProgress:
    """Data progres satu device untuk ditampilkan di tabel halaman Otomasi."""

    def __init__(self, device_id: str, nama: str):
        self.device_id = device_id
        self.nama = nama
        self.status = "Waiting"
        self.metode = ""             # metode pembukaan HP ini (tampil di atas progress)
        self.link_saat_ini = "-"
        self.progress_persen = 0
        self.putaran = 0
        self.visit = 0               # visit device ini SELAMA automation berjalan (direset saat berhenti)
        self.visit_sukses = 0
        self.visit_gagal = 0
        self.durasi_detik = 0
        self.sisa_detik = 0          # sisa durasi link (hanya dihitung sejak aksi menonton)
        self.sisa_antrian = 0
        self.aksi = "-"              # aksi yang sedang dikerjakan
        self.aksi_berikut = ""       # aksi sesudahnya
        self.aksi_sisa_detik = 0     # hitung mundur menuju aksi berikutnya
        self.aksi_kunci = ""         # jenis tahap: buka/klik_cari/ketik/enter/tonton/tutup/selesai/dihentikan
        self.aksi_menunggu = False   # True = hitung mundur sudah berjalan
        self.aksi_nomor = 0          # tahap ke-berapa ...
        self.aksi_jumlah = 0         # ... dari berapa tahap
        self.aksi_durasi_detik = 0   # durasi penuh tahap ini


class AutomationEngine(QObject):
    """Adaptasi alur jalankan_program() versi CLI agar bisa dikontrol GUI.

    Alur inti TIDAK berubah:
      - Buat AntrianDevice untuk tiap device aktif (anti-double per device)
      - Loop per PUTARAN -> loop per SESI -> jalankan tugas_device() paralel
        (satu thread per device) -> tunggu semua device selesai -> lanjut sesi
      - Statistik dicatat lewat class Statistik yang sama

    Tambahan untuk GUI: pause (Event), stop (Event), dan signal progres.
    """

    progres_global = Signal(int, int)              # sesi_selesai, total_sesi (per putaran)
    progres_device = Signal(str, dict)              # device_id, data progres (untuk tabel)
    putaran_selesai = Signal(int)
    automation_selesai = Signal()
    status_berubah = Signal(str)                    # "berjalan" | "pause" | "berhenti"

    def __init__(self, device_manager: DeviceManager):
        super().__init__()
        self.device_manager = device_manager
        self.statistik = Statistik()
        self._thread: threading.Thread | None = None
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = tidak dipause (berjalan)
        self._stop_event = threading.Event()
        # Berhenti HALUS: tontonan yang sedang berjalan diselesaikan dulu, lalu
        # berhenti (dipakai jadwal otomatis saat jam berhenti tiba).
        self._stop_halus = threading.Event()
        self.dimulai_jadwal = False   # True bila run ini dimulai oleh jadwal otomatis
        self._devices_progress: Dict[str, DeviceProgress] = {}
        self.sedang_berjalan = False
        self._rencana: Dict[str, dict] = {}   # device_id -> {"mode", "items", "peta"}
        self._peta_item: Dict[str, dict] = {}  # item -> {"kunci", "id", "channel", "durasi"}
        self._pengaturan: dict | None = None
        self._visit_awal: Dict[str, tuple] = {}   # nama device -> (sukses, gagal) saat run dimulai

    # ── Kontrol dari GUI (tombol toolbar) ──
    def mulai(self, rencana: Dict[str, dict], durasi_menit: float, jumlah_putaran: int,
              pengaturan: dict | None = None) -> bool:
        """`rencana` = {device_id: {"mode": "youtube"|"chrome"|"keyword",
        "items": [link atau kata pencarian]}} (lihat susun_rencana_device)."""
        if self.sedang_berjalan:
            return False
        rencana = {d: r for d, r in (rencana or {}).items() if r.get("items")}
        if not rencana:
            return False

        self._stop_event.clear()
        self._stop_halus.clear()
        self._pause_event.set()
        # Statistik TIDAK dibuat ulang: totalnya kumulatif antar-run & antar-sesi
        # program (tersimpan di data/statistik.json, hanya direset lewat tombol
        # Reset Statistik). Yang direset tiap run hanya visit per device di tabel Otomasi.
        self.statistik.catat_putaran()   # +1 setiap tombol Mulai diklik
        self.statistik.mulai_jalan()
        self._devices_progress = {}
        self.sedang_berjalan = True
        self._rencana = rencana
        self._pengaturan = pengaturan
        self._peta_item = {}
        for r in rencana.values():
            self._peta_item.update(r.get("peta") or {})
        self.statistik.peta_item = self._peta_item

        self._thread = threading.Thread(
            target=self._loop_utama,
            args=(list(rencana.keys()), menit_ke_detik(durasi_menit), jumlah_putaran),
            daemon=True,
        )
        self._thread.start()
        self.status_berubah.emit("berjalan")
        return True

    def pause(self) -> None:
        self._pause_event.clear()
        self.status_berubah.emit("pause")
        logger.log("Automation dijeda (pause).", "warning")

    def resume(self) -> None:
        self._pause_event.set()
        self.status_berubah.emit("berjalan")
        logger.log("Automation dilanjutkan (resume).", "sukses")

    def berhenti_halus(self) -> None:
        """Berhenti setelah tontonan yang sedang berjalan selesai (tidak memotong)."""
        if not self.sedang_berjalan or self._stop_halus.is_set():
            return
        self._stop_halus.set()
        self._pause_event.set()  # bila sedang pause, lanjutkan agar bisa berhenti
        logger.log("Berhenti setelah tontonan yang sedang berjalan selesai...", "warning")

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()  # bangunkan jika sedang pause agar bisa berhenti
        logger.log("Automation dihentikan oleh pengguna.", "warning")

    def _durasi_untuk(self, item: str, durasi_manual: float) -> float:
        """Lama tonton untuk satu item. Mode 'konten' (Pengaturan > Durasi Menonton):
        sesuai Durasi Konten di Daftar Link; konten tanpa durasi memakai durasi manual."""
        if str((self._pengaturan or {}).get("mode_durasi", "manual")) != "konten":
            return durasi_manual
        try:
            d = float((self._peta_item.get(item) or {}).get("durasi") or 0)
            tambahan = max(0.0, float((self._pengaturan or {}).get("durasi_tambahan_detik") or 0))
        except (TypeError, ValueError):
            return durasi_manual
        # Lama tonton = durasi konten + durasi tambahan (diisi saat klik Mulai; kosong = 0)
        return max(float(DURASI_MIN_DETIK), d + tambahan) if d > 0 else durasi_manual

    # ── Loop inti (struktur sama dengan jalankan_program() versi CLI) ──
    def _loop_utama(self, devices_aktif: List[str],
                     durasi_detik: float, jumlah_putaran: int) -> None:
        tak_terbatas = jumlah_putaran == 0
        urutan = normalisasi_urutan((self._pengaturan or {}).get("urutan_kunjungan"))

        antrian_devices = []
        for i, dev in enumerate(devices_aktif, 1):
            ant = AntrianDevice(dev, i, self._rencana[dev]["items"], acak=(urutan == "acak"))
            antrian_devices.append(ant)
            prog_awal = DeviceProgress(dev, ant.nama)
            prog_awal.metode = teks_metode(self._rencana[dev]["mode"], self._pengaturan, dev)
            self._devices_progress[dev] = prog_awal
            with self.statistik.lock:
                d = self.statistik.per_device.get(ant.nama)
                self._visit_awal[ant.nama] = (d["sukses"], d["gagal"]) if d else (0, 0)

        tulis_log("=" * 60, "INFO")
        tulis_log(f"SESI DIMULAI — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", "INFO")
        jumlah_item = max(len(r["items"]) for r in self._rencana.values())
        p_lanjut = siapkan_pengaturan_keyword(self._pengaturan)
        mandiri = p_lanjut["mode_lanjut"] == "langsung"
        jeda = p_lanjut["jeda_antar_tontonan"]
        tambah = float((self._pengaturan or {}).get("durasi_tambahan_detik") or 0)
        teks_durasi = (("sesuai durasi konten" + (f" + {format_terbaca(tambah)}" if tambah > 0 else ""))
                       if str((self._pengaturan or {}).get("mode_durasi", "manual")) == "konten"
                       else format_terbaca(durasi_detik))
        tulis_log(
            f"Device aktif: {len(devices_aktif)} | Link/kata: {jumlah_item} | "
            f"Urutan: {NAMA_URUTAN[urutan]} | Durasi: {teks_durasi} | "
            f"Setelah menonton: {'lanjut langsung per HP' if mandiri else 'tunggu semua HP'} | "
            f"Jeda: {jeda:g} dtk", "INFO"
        )
        for dev in devices_aktif:
            tulis_log(f"Metode {self._devices_progress[dev].nama}: "
                      f"{self._devices_progress[dev].metode}", "INFO")
        tulis_log("=" * 60, "INFO")
        logger.log(f"Automation dimulai dengan {len(devices_aktif)} device.", "sukses")

        putaran = 0
        try:
            if mandiri:
                self._jalankan_mandiri(antrian_devices, jumlah_item, durasi_detik,
                                       jumlah_putaran, jeda)
                if self._stop_event.is_set():
                    self._tandai_dihentikan(antrian_devices)
            while (not mandiri) and (tak_terbatas or putaran < jumlah_putaran) \
                    and not self._stop_event.is_set() and not self._stop_halus.is_set():
                putaran += 1
                tulis_log(f"PUTARAN {putaran} DIMULAI", "INFO")
                jumlah_sesi = jumlah_item

                for sesi in range(jumlah_sesi):
                    if self._stop_event.is_set() or self._stop_halus.is_set():
                        break

                    # Tunggu jika sedang di-pause
                    self._pause_event.wait()
                    if self._stop_event.is_set() or self._stop_halus.is_set():
                        break

                    penugasan = {}
                    for antrian in antrian_devices:
                        penugasan[antrian.device_id] = antrian.ambil_link_berikutnya()
                    # Jeda sebelum tontonan berikutnya; tidak perlu setelah tontonan paling terakhir.
                    terakhir = (not tak_terbatas) and putaran == jumlah_putaran \
                        and sesi == jumlah_sesi - 1
                    jeda_sesi = 0.0 if terakhir else jeda

                    hasil_dict: Dict[str, bool] = {}
                    threads = []
                    pelacak_device: Dict[str, PelacakAksi] = {}

                    for antrian in antrian_devices:
                        link = penugasan[antrian.device_id]
                        durasi_link = self._durasi_untuk(link, durasi_detik)
                        prog = self._devices_progress[antrian.device_id]
                        prog.status = "Running"
                        prog.link_saat_ini = link
                        prog.putaran = putaran
                        prog.durasi_detik = durasi_link
                        prog.sisa_antrian = antrian.sisa_antrian()
                        prog.progress_persen = 0

                        mode_hp = self._rencana[antrian.device_id]["mode"]
                        if mode_hp == "keyword":
                            rencana = buat_rencana_keyword(
                                durasi_link,
                                pengaturan_keyword_device(self._pengaturan, antrian.device_id),
                                jeda_sesi)
                        else:
                            rencana = buat_rencana_link(
                                durasi_link, mode_hp,
                                siapkan_pengaturan_keyword(self._pengaturan)["force_stop_mode_langsung"],
                                link, jeda_sesi)
                        lacak = PelacakAksi(rencana)
                        pelacak_device[antrian.device_id] = lacak
                        lacak.mulai("buka")
                        self._terapkan_snapshot(prog, lacak.snapshot())
                        self.device_manager.tandai_status_runtime(antrian.device_id, "Running")
                        self.progres_device.emit(antrian.device_id, vars(prog))

                        t = threading.Thread(
                            target=tugas_device,
                            args=(antrian, link, durasi_link, hasil_dict,
                                  self.statistik, putaran, sesi + 1, self._stop_event,
                                  mode_hp, self._pengaturan, lacak, jeda_sesi),
                            daemon=True,
                        )
                        threads.append(t)

                    logger.log(f"Membuka {len(devices_aktif)} HP secara serentak...", "proses")
                    for t in threads:
                        t.start()

                    while any(t.is_alive() for t in threads):
                        for antrian in antrian_devices:
                            prog = self._devices_progress[antrian.device_id]
                            self._terapkan_snapshot(prog, pelacak_device[antrian.device_id].snapshot())
                            self._perbarui_visit(prog)
                            self.progres_device.emit(antrian.device_id, vars(prog))
                        # Polling singkat (bukan 1 detik penuh) supaya saat stop_event
                        # diset, loop ini juga langsung keluar begitu semua thread
                        # tugas_device selesai (yang sekarang berhenti dalam <=0.2 detik).
                        time.sleep(0.2 if self._stop_event.is_set() else 1)

                    for t in threads:
                        t.join()

                    if self._stop_event.is_set():
                        self._tandai_dihentikan(antrian_devices)
                        break

                    for antrian in antrian_devices:
                        prog = self._devices_progress[antrian.device_id]
                        prog.status = "Waiting"
                        prog.progress_persen = 100
                        prog.sisa_detik = 0
                        self._perbarui_visit(prog)
                        prog.aksi = "Sesi selesai, menunggu sesi berikutnya"
                        prog.aksi_kunci = "selesai"
                        prog.aksi_menunggu = False
                        prog.aksi_nomor = 0
                        prog.aksi_berikut = ""
                        prog.aksi_sisa_detik = 0
                        self.device_manager.tandai_status_runtime(antrian.device_id, "Waiting")
                        self.progres_device.emit(antrian.device_id, vars(prog))

                    sukses_sesi = sum(1 for v in hasil_dict.values() if v)
                    logger.log(
                        f"Sesi {sesi+1}: {sukses_sesi}/{len(devices_aktif)} HP sukses "
                        f"| Total: sukses={self.statistik.total_sukses} gagal={self.statistik.total_gagal}",
                        "stat"
                    )
                    self.progres_global.emit(sesi + 1, jumlah_sesi)

                tulis_log(f"PUTARAN {putaran} SELESAI", "INFO")
                logger.log(f"Putaran {putaran} selesai.", "sukses")
                self.putaran_selesai.emit(putaran)

        finally:
            self.statistik.selesai_jalan()
            self.statistik.tampilkan_ringkasan_log()
            # Visit per device hanya berlaku selama program berjalan: begitu
            # berhenti, hitungan di tabel Otomasi direset (total tetap ada di Statistik).
            for dev_id, prog in self._devices_progress.items():
                prog.visit = prog.visit_sukses = prog.visit_gagal = 0
                if prog.aksi_kunci != "dihentikan":
                    prog.aksi = "Selesai"
                    prog.aksi_kunci = "selesai"
                    prog.aksi_berikut = ""
                    prog.aksi_sisa_detik = 0
                    prog.aksi_menunggu = False
                    prog.aksi_nomor = 0
                self.progres_device.emit(dev_id, vars(prog))
            tulis_log("SESI BERAKHIR", "INFO")
            self.sedang_berjalan = False
            self.status_berubah.emit("berhenti")
            self.automation_selesai.emit()

    def _tandai_dihentikan(self, antrian_devices: List[AntrianDevice]) -> None:
        for antrian in antrian_devices:
            prog = self._devices_progress[antrian.device_id]
            prog.status = "Stopped"
            self._perbarui_visit(prog)
            prog.aksi = "Dihentikan"
            prog.aksi_kunci = "dihentikan"
            prog.aksi_menunggu = False
            prog.aksi_nomor = 0
            prog.aksi_berikut = ""
            prog.aksi_sisa_detik = 0
            prog.sisa_detik = 0
            self.device_manager.tandai_status_runtime(antrian.device_id, "Offline")
            self.progres_device.emit(antrian.device_id, vars(prog))

    def _jalankan_mandiri(self, antrian_devices: List[AntrianDevice], jumlah_sesi: int,
                          durasi_detik: float, jumlah_putaran: int, jeda: float) -> None:
        """Mode 'Lanjut langsung': tiap HP berjalan sendiri (tontonan -> jeda ->
        tontonan berikutnya) tanpa menunggu HP lain. Thread ini hanya memantau
        & memancarkan progres sampai semua HP selesai."""
        tak_terbatas = jumlah_putaran == 0
        pelacak: Dict[str, PelacakAksi] = {}
        kunci = threading.Lock()
        sesi_selesai = {a.device_id: 0 for a in antrian_devices}      # kumulatif tontonan selesai
        putaran_selesai_dev = {a.device_id: 0 for a in antrian_devices}
        dilaporkan = {"putaran": 0}

        def lapor_kemajuan(dev_id: str, nama: str, sukses: bool, sesi_ke: int) -> None:
            with kunci:
                sesi_selesai[dev_id] += 1
                logger.log(
                    f"{nama}: tontonan ke-{sesi_ke}/{jumlah_sesi} {'sukses' if sukses else 'gagal'} "
                    f"| Total: sukses={self.statistik.total_sukses} gagal={self.statistik.total_gagal}",
                    "stat")
                # Progres global = HP yang paling lambat, posisinya dalam putaran berjalan
                terlambat = min(sesi_selesai.values())
                posisi = ((terlambat - 1) % jumlah_sesi) + 1 if terlambat > 0 else 0
                self.progres_global.emit(posisi, jumlah_sesi)

        def lapor_putaran(dev_id: str, putaran_ke: int) -> None:
            with kunci:
                putaran_selesai_dev[dev_id] = putaran_ke
                terkecil = min(putaran_selesai_dev.values())
                while dilaporkan["putaran"] < terkecil:
                    dilaporkan["putaran"] += 1
                    n = dilaporkan["putaran"]
                    tulis_log(f"PUTARAN {n} SELESAI", "INFO")
                    logger.log(f"Putaran {n} selesai (semua HP).", "sukses")
                    self.putaran_selesai.emit(n)

        def kerja(antrian: AntrianDevice) -> None:
            dev = antrian.device_id
            prog = self._devices_progress[dev]
            mode_hp = self._rencana[dev]["mode"]
            putaran = 0
            while (tak_terbatas or putaran < jumlah_putaran) and not self._stop_event.is_set() \
                    and not self._stop_halus.is_set():
                putaran += 1
                for sesi in range(jumlah_sesi):
                    self._pause_event.wait()
                    if self._stop_event.is_set() or self._stop_halus.is_set():
                        return
                    link = antrian.ambil_link_berikutnya()
                    durasi_link = self._durasi_untuk(link, durasi_detik)
                    terakhir = (not tak_terbatas) and putaran == jumlah_putaran \
                        and sesi == jumlah_sesi - 1
                    jeda_sesi = 0.0 if terakhir else jeda
                    p = siapkan_pengaturan_keyword(self._pengaturan)
                    if mode_hp == "keyword":
                        rencana = buat_rencana_keyword(
                            durasi_link,
                            pengaturan_keyword_device(self._pengaturan, antrian.device_id),
                            jeda_sesi)
                    else:
                        rencana = buat_rencana_link(durasi_link, mode_hp,
                                                    p["force_stop_mode_langsung"], link, jeda_sesi)
                    lacak = PelacakAksi(rencana)
                    lacak.mulai("buka")
                    prog.status = "Running"
                    prog.link_saat_ini = link
                    prog.putaran = putaran
                    prog.durasi_detik = durasi_link
                    prog.sisa_antrian = antrian.sisa_antrian()
                    prog.progress_persen = 0
                    pelacak[dev] = lacak
                    self.device_manager.tandai_status_runtime(dev, "Running")
                    hasil: Dict[str, bool] = {}
                    tugas_device(antrian, link, durasi_link, hasil, self.statistik,
                                 putaran, sesi + 1, self._stop_event, mode_hp,
                                 self._pengaturan, lacak, jeda_sesi)
                    if self._stop_event.is_set():
                        return
                    lapor_kemajuan(dev, antrian.nama, hasil.get(dev, False), sesi + 1)
                lapor_putaran(dev, putaran)

        logger.log(f"Menjalankan {len(antrian_devices)} HP secara mandiri (tanpa saling menunggu)...", "proses")
        pekerja = [threading.Thread(target=kerja, args=(a,), daemon=True) for a in antrian_devices]
        for t in pekerja:
            t.start()

        while any(t.is_alive() for t in pekerja):
            for antrian in antrian_devices:
                prog = self._devices_progress[antrian.device_id]
                lacak = pelacak.get(antrian.device_id)
                if lacak is not None:
                    self._terapkan_snapshot(prog, lacak.snapshot())
                self._perbarui_visit(prog)
                self.progres_device.emit(antrian.device_id, vars(prog))
            time.sleep(0.2 if self._stop_event.is_set() else 1)
        for t in pekerja:
            t.join()
        for antrian in antrian_devices:  # tampilan akhir tiap HP
            prog = self._devices_progress[antrian.device_id]
            self._perbarui_visit(prog)
            if not self._stop_event.is_set():
                prog.status = "Waiting"
                prog.progress_persen = 100
                self.device_manager.tandai_status_runtime(antrian.device_id, "Waiting")
            self.progres_device.emit(antrian.device_id, vars(prog))

    @staticmethod
    def _terapkan_snapshot(prog: "DeviceProgress", snap: dict) -> None:
        prog.aksi = snap["aksi"]
        prog.aksi_berikut = snap["aksi_berikut"]
        prog.aksi_sisa_detik = snap["aksi_sisa"]
        prog.sisa_detik = snap["sisa_total"]
        prog.progress_persen = snap["persen"]
        prog.aksi_kunci = snap["kunci"]
        prog.aksi_menunggu = snap["menunggu"]
        prog.aksi_nomor = snap["nomor"]
        prog.aksi_jumlah = snap["jumlah"]
        prog.aksi_durasi_detik = snap["aksi_total"]

    def _perbarui_visit(self, prog: "DeviceProgress") -> None:
        """Visit device ini di run sekarang = selisih catatan Statistik
        sekarang dengan catatan saat run dimulai (sumbernya sama dengan
        Statistik, jadi angkanya selalu konsisten)."""
        with self.statistik.lock:
            d = self.statistik.per_device.get(prog.nama)
            sukses, gagal = (d["sukses"], d["gagal"]) if d else (0, 0)
        awal_s, awal_g = self._visit_awal.get(prog.nama, (0, 0))
        prog.visit_sukses = max(0, sukses - awal_s)
        prog.visit_gagal = max(0, gagal - awal_g)
        prog.visit = prog.visit_sukses + prog.visit_gagal

    def get_progress_semua_device(self) -> Dict[str, DeviceProgress]:
        return dict(self._devices_progress)