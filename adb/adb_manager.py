from __future__ import annotations

import subprocess
import sys
from typing import List, Tuple
from urllib.parse import urlparse, parse_qs

from adb.paths import get_adb_exe_path

# Bug A fix: tanpa ini, tiap kali adb.exe dipanggil dari aplikasi windowed
# (.exe hasil build dengan console=False), Windows sempat menampilkan
# jendela cmd hitam sekilas (flash) untuk proses child tersebut. Karena
# Dashboard me-refresh device tiap 1 detik (memanggil adb terus-menerus),
# tanpa flag ini jendela cmd akan berkedip berulang selama app dibuka.
# CREATE_NO_WINDOW cuma ada di Windows, jadi dibuat 0 di OS lain (no-op).
_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def jalankan_adb(perintah: List[str], device_id: str | None = None) -> Tuple[str, str]:
    """Menjalankan perintah ADB. Memakai adb.exe yang di-bundle di dalam
    .exe kalau tersedia (lihat adb/paths.py get_adb_exe_path()), supaya
    aplikasi hasil build tidak bergantung pada adb yang terinstall di
    sistem/PATH pengguna."""
    base = [get_adb_exe_path()]
    if device_id:
        base += ["-s", device_id]
    hasil = subprocess.run(
        base + perintah, capture_output=True, text=True,
        creationflags=_CREATE_NO_WINDOW,
    )
    return hasil.stdout.strip(), hasil.stderr.strip()


def jalankan_adb_utf8(perintah: List[str], device_id: str | None = None,
                      timeout: float = 25) -> Tuple[str, str]:
    """Seperti jalankan_adb, tetapi keluaran dibaca sebagai UTF-8. Dipakai untuk
    membaca isi layar (judul video bisa memuat huruf non-Latin; decoding bawaan
    Windows bisa gagal pada karakter itu). Tidak pernah melempar error: bila
    timeout/gagal mengembalikan ("", pesan)."""
    base = [get_adb_exe_path()]
    if device_id:
        base += ["-s", device_id]
    try:
        hasil = subprocess.run(
            base + perintah, capture_output=True, timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return "", f"ERROR: {e}"
    return (hasil.stdout.decode("utf-8", errors="replace").strip(),
            hasil.stderr.decode("utf-8", errors="replace").strip())


def get_daftar_device() -> List[str]:
    """Mengambil daftar device dengan status 'device' (online & authorized).

    Logika asli dipertahankan: hanya baris yang mengandung '\\tdevice'
    yang dianggap device aktif/siap dipakai.
    """
    out, _ = jalankan_adb(["devices"])
    baris = out.splitlines()[1:]
    devices = []
    for b in baris:
        if "\tdevice" in b:
            devices.append(b.split("\t")[0].strip())
    return devices


def get_daftar_device_detail() -> List[Tuple[str, str]]:
    """Tambahan untuk GUI: mengambil SEMUA device beserta status mentahnya
    (device / unauthorized / offline), agar GUI bisa menampilkan notifikasi
    device unauthorized/offline. Tidak mengubah get_daftar_device() asli.
    """
    out, _ = jalankan_adb(["devices"])
    baris = out.splitlines()[1:]
    hasil = []
    for b in baris:
        b = b.strip()
        if not b or "\t" not in b:
            continue
        serial, status = b.split("\t", 1)
        hasil.append((serial.strip(), status.strip()))
    return hasil

def ambil_video_id(url):
    try:
        parsed = urlparse(url)

        if "youtu.be" in parsed.netloc:
            return parsed.path.strip("/")

        if "youtube.com" in parsed.netloc or "m.youtube.com" in parsed.netloc:

            if parsed.path == "/watch":
                return parse_qs(parsed.query).get("v", [None])[0]

            if parsed.path.startswith("/shorts/"):
                return parsed.path.split("/")[2]

            if parsed.path.startswith("/live/"):
                return parsed.path.split("/")[2]

    except Exception:
        pass

    return None

def _kutip_shell(teks: str) -> str:
    """Bungkus teks dengan tanda kutip tunggal agar karakter seperti '&' dan
    '?' pada URL tidak ditafsirkan oleh shell Android."""
    return "'" + teks.replace("'", "'\\''") + "'"


def buka_url_di_device(device_id, url, metode: str = "youtube"):
    """Membuka link di device.

    metode="youtube" : link YouTube dibuka langsung di aplikasi YouTube
                       (vnd.youtube:<id>); link non-YouTube dibuka di Chrome.
    metode="chrome"  : link SELALU dibuka langsung di Chrome.
    """
    if metode == "chrome":
        perintah = [
            "shell", "am", "start",
            "-a", "android.intent.action.VIEW",
            "-d", _kutip_shell(url),
            CHROME_PACKAGE,
        ]
        _, err = jalankan_adb(perintah, device_id)
        return "Error" not in err

    video_id = ambil_video_id(url)

    if video_id:
        tujuan = f"vnd.youtube:{video_id}"

        perintah = [
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.VIEW",
            "-d",
            tujuan
        ]
    else:
        perintah = [
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.VIEW",
            "-d",
            url,
            "com.android.chrome"
        ]

    _, err = jalankan_adb(perintah, device_id)
    return "Error" not in err

def paksa_putar_video(device_id: str) -> None:
    """Logika asli dipertahankan (tap tengah layar)."""
    import time
    jalankan_adb(["shell", "input", "tap", "540", "960"], device_id)
    time.sleep(0.5)


def scroll_halaman(device_id: str) -> None:
    """Logika asli dipertahankan."""
    jalankan_adb(["shell", "input", "swipe", "540", "900", "540", "400", "800"], device_id)


def kembali_ke_home(device_id: str) -> None:
    """Logika asli dipertahankan."""
    jalankan_adb(["shell", "input", "keyevent", "KEYCODE_HOME"], device_id)


def kunci_potret(device_id: str) -> None:
    """Matikan auto-rotate dan paksa layar ke potret (0 derajat) sebelum
    aplikasi dibuka, supaya YouTube tidak berotasi miring (landscape)."""
    jalankan_adb(["shell", "settings", "put", "system", "accelerometer_rotation", "0"], device_id)
    jalankan_adb(["shell", "settings", "put", "system", "user_rotation", "0"], device_id)


def get_model_device(device_id: str) -> str:
    """Logika asli dipertahankan."""
    model, _ = jalankan_adb(["shell", "getprop", "ro.product.model"], device_id)
    return model or "Unknown"


def get_baterai_device(device_id: str) -> str:
    """Logika asli dipertahankan."""
    battery, _ = jalankan_adb(["shell", "dumpsys", "battery"], device_id)
    if battery:
        for baris in battery.splitlines():
            if "level" in baris:
                return baris.split(":")[-1].strip() + "%"
    return "?"


# ── Fungsi tambahan kecil khusus kebutuhan tampilan GUI (bukan bagian
#    logika automation, jadi aman ditambahkan tanpa menyentuh algoritma) ──

def get_android_version(device_id: str) -> str:
    """Mengambil versi Android device, dibutuhkan kolom 'Android' di tabel Perangkat."""
    versi, _ = jalankan_adb(["shell", "getprop", "ro.build.version.release"], device_id)
    return versi or "?"


def restart_adb_server() -> Tuple[str, str]:
    """Restart ADB server (adb kill-server && adb start-server), dibutuhkan
    oleh tombol toolbar 'Restart ADB'."""
    adb_exe = get_adb_exe_path()
    subprocess.run(
        [adb_exe, "kill-server"], capture_output=True, text=True,
        creationflags=_CREATE_NO_WINDOW,
    )
    hasil = subprocess.run(
        [adb_exe, "start-server"], capture_output=True, text=True,
        creationflags=_CREATE_NO_WINDOW,
    )
    return hasil.stdout.strip(), hasil.stderr.strip()


# ══════════════════════════════════════════════════════════════════════
# Fungsi ADB untuk alur "YouTube via kata pencarian (keyword)".
# Hanya dipakai oleh mode Keyword. Mode Link/Chrome TIDAK memakainya.
# ══════════════════════════════════════════════════════════════════════

YOUTUBE_PACKAGE = "com.google.android.youtube"

# Nilai awal pengaturan mode Keyword (dari referensi). Dipakai oleh halaman
# Pengaturan (DEFAULT_CONFIG) dan oleh alur automation sebagai fallback.
DEFAULT_PENGATURAN_KEYWORD = {
    "mode_pembukaan": "youtube",         # "youtube" | "chrome" | "keyword"
    "jumlah_keyword": 6,                 # maks kandidat keyword per link
    # Koordinat kolom pencarian YouTube (satu koordinat untuk semua HP; sebuah HP
    # bisa punya koordinat sendiri lewat halaman Perangkat). Mau ganti tampilan
    # (Beranda/Shorts)? Pakai Preset Pengaturan.
    "koordinat_pencarian_x": 670,
    "koordinat_pencarian_y": 81,
    "koordinat_kedua_x": 348,
    "koordinat_kedua_y": 700,
    "ketuk_koordinat_kedua": True,
    # Jeda setelah buka YouTube & setelah Enter, masing-masing 2 pilihan:
    #   "otomatis" = deteksi layar (uiautomator): begitu YouTube/hasil pencarian
    #                tampil langsung lanjut, tanpa menunggu jeda tetap
    #   "manual"   = tunggu sesuai jeda (detik) di bawah (perilaku lama)
    "jeda_buka_mode": "manual",
    "jeda_enter_mode": "manual",
    "jeda_setelah_buka": 9.0,
    "jeda_setelah_klik_pencarian": 2.0,
    "jeda_setelah_ketik": 0.5,
    "jeda_setelah_enter": 10.0,
    # Cara memilih video OTOMATIS: menunggu hasil pencarian tampil setelah Enter.
    #   "selamanya" = menunggu terus sampai hasil tampil (tanpa batas waktu)
    #   "batas"     = bila hasil tidak tampil dalam `hasil_batas_detik` detik setelah Enter,
    #                 dianggap GAGAL (alasan + teks layar dicatat di Log), YouTube di-force
    #                 stop, lalu lanjut ke video berikutnya.
    "hasil_tunggu_mode": "selamanya",
    "hasil_batas_detik": 60.0,
    "metode_keluar_youtube": "force_stop",  # "force_stop" | "recent_apps" | "playstore_chrome"
    "jeda_pindah_aplikasi": 2.0,         # jeda tiap pindah app (metode playstore_chrome)
    # Metode "YouTube langsung" & "Chrome langsung": force stop aplikasi setelah
    # durasi tonton selesai (True) atau biarkan aplikasi tetap terbuka (False).
    "force_stop_mode_langsung": True,
    # Cara memilih video dari hasil pencarian (mode Kata pencarian):
    #   "otomatis"  = baca layar (UI Automator), lewati iklan, pilih judul paling cocok
    #   "koordinat" = ketuk koordinat tetap (koordinat_kedua_x/y) seperti versi lama
    "cara_pilih_hasil": "otomatis",
    # Otomatis: ulangi baca layar sampai hasil muncul (maks percobaan, jeda 1.5 dtk)
    "percobaan_baca_layar": 3,
    # Otomatis: setelah mengetuk, periksa benar-benar halaman tonton YouTube; bila
    # salah (mis. terbuka iklan) -> Back lalu coba hasil lain.
    "verifikasi_setelah_ketuk": False,
    "jeda_verifikasi": 3.0,
    # Setelah satu tontonan selesai:
    #   "tunggu_semua" = tunggu SEMUA HP selesai dulu, baru semua lanjut serempak
    #   "langsung"     = tiap HP lanjut sendiri begitu selesai (tidak menunggu HP lain)
    "mode_lanjut": "tunggu_semua",
    # Jeda (detik) sebelum HP lanjut ke tontonan berikutnya (0 = tanpa jeda)
    "jeda_antar_tontonan": 0.0,
    # Coba ulang otomatis bila sebuah tontonan GAGAL (0 = mati). Hanya hasil akhir
    # yang masuk statistik; tiap percobaan ulang dicatat di log.
    "coba_ulang_maks": 0,
    "coba_ulang_jeda": 5.0,
}


# Metode pembukaan yang dikenal. "link" adalah nama lama untuk "youtube"
# (config.json versi lama), jadi tetap diterima dan dipetakan.
METODE_PEMBUKAAN_VALID = ("youtube", "chrome", "keyword")


def normalisasi_metode_pembukaan(nilai) -> str:
    nilai = str(nilai or "").strip().lower()
    if nilai == "link":
        return "youtube"
    return nilai if nilai in METODE_PEMBUKAAN_VALID else "youtube"


def buka_aplikasi_youtube(device_id: str) -> bool:
    """Membuka aplikasi YouTube.

    Dibuka lewat `am start` (intent MAIN/LAUNCHER), BUKAN `monkey`: dari log
    diagnosa, auto-rotate selalu berubah menjadi 1 tepat pada langkah buka
    YouTube lewat monkey. Kalau `am start` gagal, dipakai cara lama (monkey)
    sebagai cadangan, lalu rotasi dikunci potret lagi.
    """
    out, err = jalankan_adb(
        ["shell", "am", "start",
         "-a", "android.intent.action.MAIN",
         "-c", "android.intent.category.LAUNCHER",
         "-p", YOUTUBE_PACKAGE],
        device_id,
    )
    gabungan = f"{out}\n{err}"
    if "Error" not in gabungan and "Exception" not in gabungan:
        return True

    # Cadangan: cara lama (monkey -p <package> 1, sama dengan referensi).
    out, err = jalankan_adb(
        ["shell", "monkey", "-p", YOUTUBE_PACKAGE, "1"], device_id
    )
    gabungan = f"{out}\n{err}"
    if "No activities found" in gabungan or "Error" in err:
        return False
    kunci_potret(device_id)
    return True


def tap_koordinat(device_id: str, x: int, y: int) -> None:
    """Ketuk satu koordinat di layar device."""
    jalankan_adb(["shell", "input", "tap", str(int(x)), str(int(y))], device_id)


def _escape_teks_adb(teks: str) -> str:
    """Escape teks untuk `adb shell input text`.

    Berbeda dari referensi pada dua hal (lihat catatan di laporan):
      - backslash di-escape PALING DULU, supaya backslash hasil escape
        karakter lain tidak ikut digandakan.
      - '%' tidak diubah menjadi '%25' (input text hanya mengubah '%s'
        menjadi spasi; '%' lain diketik apa adanya).
    """
    teks = teks.replace("\\", "\\\\")
    for karakter in "&|<>();'\"$`*?~#":
        teks = teks.replace(karakter, "\\" + karakter)
    return teks.replace(" ", "%s")


def ketik_teks_adb(device_id: str, teks: str) -> bool:
    """Mengetik teks lewat ADB. `input text` hanya mendukung karakter ASCII,
    jadi karakter non-ASCII dibuang. Mengembalikan False kalau tidak ada
    karakter yang bisa diketik."""
    ascii_saja = "".join(c for c in teks if ord(c) < 128).strip()
    if not ascii_saja:
        return False
    _, err = jalankan_adb(
        ["shell", "input", "text", _escape_teks_adb(ascii_saja)], device_id
    )
    return "Error" not in err and "Exception" not in err


def tekan_enter(device_id: str) -> None:
    """Tekan Enter / tombol cari (KEYCODE_ENTER = 66, sama dengan referensi)."""
    jalankan_adb(["shell", "input", "keyevent", "66"], device_id)


def tekan_kembali(device_id: str) -> None:
    """Tombol Back (KEYCODE_BACK = 4)."""
    jalankan_adb(["shell", "input", "keyevent", "4"], device_id)


def force_stop_youtube(device_id: str) -> bool:
    """Pilihan 2: force stop YouTube. Tidak menghapus data/akun/riwayat/cache."""
    _, err = jalankan_adb(["shell", "am", "force-stop", YOUTUBE_PACKAGE], device_id)
    return not err


def force_stop_paket(device_id: str, package: str) -> bool:
    """Force stop aplikasi apa pun (dipakai metode YouTube/Chrome langsung).
    Tidak menghapus data/akun/riwayat/cache."""
    _, err = jalankan_adb(["shell", "am", "force-stop", package], device_id)
    return not err


def paket_untuk_link(url: str, metode: str) -> str:
    """Paket aplikasi yang sebenarnya dibuka oleh buka_url_di_device()."""
    if metode == "chrome":
        return CHROME_PACKAGE
    return YOUTUBE_PACKAGE if ambil_video_id(url) else CHROME_PACKAGE


def youtube_masih_berjalan(device_id: str) -> bool:
    """Cek apakah proses YouTube masih ada (`pidof`). Hanya informasi."""
    out, _ = jalankan_adb(["shell", "pidof", YOUTUBE_PACKAGE], device_id)
    return bool(out.strip())


def hapus_youtube_dari_recent_apps(device_id: str) -> bool:
    """Pilihan 1: buka layar recent apps lalu geser kartu YouTube ke atas,
    kemudian kembali ke layar utama.

    KETERBATASAN (tidak bisa dijamin lewat ADB biasa):
      - Tidak ada perintah resmi untuk 'hapus dari recent apps'. Yang
        dilakukan adalah meniru gestur pengguna (APP_SWITCH + swipe).
      - Posisi kartu berbeda tiap merek/versi Android/launcher, jadi
        geseran bisa mengenai kartu lain atau tidak mengenai apa pun.
      - Menghapus dari recent apps TIDAK selalu menghentikan proses
        YouTube; Android bisa tetap menjalankannya di background.
    Fungsi ini hanya mengembalikan False kalau perintah ADB-nya gagal;
    hasil sebenarnya tidak bisa dipastikan dari sini.
    """
    import re
    import time

    out, _ = jalankan_adb(["shell", "wm", "size"], device_id)
    cocok = re.search(r"(\d+)x(\d+)", out or "")
    lebar, tinggi = (int(cocok.group(1)), int(cocok.group(2))) if cocok else (1080, 1920)

    _, err = jalankan_adb(["shell", "input", "keyevent", "KEYCODE_APP_SWITCH"], device_id)
    if err:
        return False
    time.sleep(1.5)
    jalankan_adb(
        ["shell", "input", "swipe",
         str(lebar // 2), str(int(tinggi * 0.55)),
         str(lebar // 2), str(int(tinggi * 0.08)), "250"],
        device_id,
    )
    time.sleep(0.8)
    jalankan_adb(["shell", "input", "keyevent", "KEYCODE_HOME"], device_id)
    return True


PLAYSTORE_PACKAGE = "com.android.vending"
CHROME_PACKAGE = "com.android.chrome"


def buka_aplikasi_paket(device_id: str, package: str) -> bool:
    """Membuka aplikasi apa pun (tanpa ketuk koordinat).

    Dibuka lewat `am start` (intent MAIN/LAUNCHER), bukan `monkey`, karena
    monkey terbukti menyalakan auto-rotate lagi. Kalau `am start` gagal,
    dipakai cara lama (monkey) sebagai cadangan, lalu rotasi dikunci potret.
    """
    out, err = jalankan_adb(
        ["shell", "am", "start",
         "-a", "android.intent.action.MAIN",
         "-c", "android.intent.category.LAUNCHER",
         "-p", package],
        device_id,
    )
    gabungan = f"{out}\n{err}"
    if "Error" not in gabungan and "Exception" not in gabungan:
        return True

    # Cadangan: cara lama (monkey -p <package> 1).
    out, err = jalankan_adb(["shell", "monkey", "-p", package, "1"], device_id)
    if "No activities found" in f"{out}\n{err}" or "Error" in err:
        return False
    kunci_potret(device_id)
    return True