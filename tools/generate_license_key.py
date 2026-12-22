"""
Generator License Key
========================
Script BUKAN untuk end-user, ini alat bantu Anda (admin) untuk membuat
license key baru yang kemudian ditempel manual sebagai baris baru di
Google Sheet lisensi.

Format key: 20 karakter (huruf besar + angka), tanpa karakter yang
gampang ketuker (0/O, 1/I/L dibuang dari kumpulan karakter), ditampilkan
berkelompok 5-5-5-5 dengan tanda hubung supaya gampang dibaca/ditulis.

Jalankan:
    python tools/generate_license_key.py
    python tools/generate_license_key.py 5      # generate 5 key sekaligus
"""

from __future__ import annotations

import secrets
import sys

# Karakter aman: tanpa 0, O, 1, I, L supaya tidak ambigu saat dibaca/ditulis manual
KARAKTER_AMAN = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
PANJANG_KEY = 20


def generate_key() -> str:
    """Menghasilkan 1 license key 20 karakter acak (huruf besar + angka)."""
    return "".join(secrets.choice(KARAKTER_AMAN) for _ in range(PANJANG_KEY))


def format_key(key: str) -> str:
    """Format tampilan: XXXXX-XXXXX-XXXXX-XXXXX (hanya untuk dibaca manusia)."""
    return "-".join(key[i:i + 5] for i in range(0, len(key), 5))


if __name__ == "__main__":
    jumlah = int(sys.argv[1]) if len(sys.argv) > 1 else 1

    print(f"Membuat {jumlah} license key baru:\n")
    for _ in range(jumlah):
        key = generate_key()
        print(f"  Key polos     : {key}")
        print(f"  Key berformat : {format_key(key)}")
        print("  " + "-" * 40)

    print(
        "\nSalin salah satu 'Key polos' di atas, tempel sebagai baris baru\n"
        "di kolom 'license_key' pada Google Sheet lisensi Anda, lalu isi\n"
        "kolom nama_device, tanggal_expired (YYYY-MM-DD), dan status='aktif'."
    )
