# OPF - Otomasi Perangkat ADB (Versi GUI)

Aplikasi desktop automation multi-device Android berbasis **PySide6**, dengan
tema **Dark Mode Modern Flat Design**. Backend ADB dan algoritma automation
dipertahankan dari program CLI asli — hanya direfactor menjadi struktur
modular profesional dan dihubungkan ke GUI.

## Struktur Project

```
project/
├── main.py                    # Entry point aplikasi
├── requirements.txt
├── gui/
│   ├── main_window.py         # Window utama: toolbar, sidebar, stacked pages, dock log, status bar
│   ├── dashboard.py           # Halaman Dashboard
│   ├── device_page.py         # Halaman Perangkat
│   ├── automation_page.py     # Halaman Otomasi (progress global, tabel, queue & thread monitor)
│   ├── link_page.py           # Halaman Daftar Link
│   ├── statistics_page.py     # Halaman Statistik
│   ├── settings_page.py       # Halaman Pengaturan
│   ├── log_page.py            # Panel Log Aktivitas realtime
│   └── widgets.py             # Widget reusable (StatCard, StatusBadge, dll)
├── adb/
│   ├── adb_manager.py         # Fungsi inti ADB (dipertahankan dari CLI asli)
│   ├── device_manager.py      # AntrianDevice + pengelolaan device dikecualikan
│   ├── automation.py          # Statistik, tugas_device, AutomationEngine
│   ├── logger.py              # Logging file + signal realtime ke GUI
│   └── thread_manager.py      # QThread untuk refresh device & thread monitor
├── config/
│   └── config.json            # Konfigurasi tersimpan (durasi, putaran, dll)
├── data/
│   ├── listlink.txt           # Daftar link
│   └── log.txt                # File log aktivitas
└── assets/
    ├── icon/
    └── theme/
        └── dark_theme.qss     # Stylesheet dark mode
```

## Instalasi

1. Pastikan Python 3.10+ terpasang.
2. Pastikan `adb` (Android Debug Bridge) sudah terpasang dan ada di PATH sistem.
3. Install dependency:

```bash
pip install -r requirements.txt
```

## Menjalankan Aplikasi

```bash
python main.py
```

## Fitur

- Deteksi & refresh device ADB (background thread, tidak membekukan GUI)
- Jalankan automation multi-device paralel dengan anti-double link per device
- Mulai / Pause / Resume / Stop automation langsung dari toolbar
- Pengecualian device lewat checkbox pada tabel Perangkat
- Kelola link (tambah, edit, hapus, import txt, cari) — tanpa edit file manual
- Progress global & progress per device (real-time)
- Queue Monitor & Thread Monitor
- Statistik lengkap (total visit, sukses, gagal, per device, visit/menit)
- Log aktivitas realtime dengan filter (Semua/Info/Warning/Error/Success)
- Semua pengaturan (durasi, putaran, delay, auto refresh) tersimpan di `config.json`
- Restart ADB server & bersihkan log langsung dari toolbar
- Tema Dark Mode modern & flat, seluruh teks GUI berbahasa Indonesia

## Pembaruan Terbaru

- **Perangkat**: kolom No, Android, Baterai, Status, Dikecualikan dibuat ramping agar kolom lain lebih lega.
- **Metode pembukaan per perangkat**: tiap HP bisa memakai YouTube langsung / Chrome langsung / Kata pencarian.
  Ada tombol *Terapkan ke Semua*, lalu tiap HP tetap bisa diganti manual lewat kolom *Metode Pembukaan*.
- **Otomasi**: kolom Progress menampilkan metode yang dipakai tiap HP di atas bar progres.
- **Pengaturan → Urutan Kunjungan Link**: *Acak* (anti-double, seperti sebelumnya) atau *Berurutan* (sesuai Daftar Link;
  semua HP mulai dari link/kata kunci nomor 1).
- **Daftar Link**: ada kotak *Kata Kunci yang Dicari* di samping URL. Bisa diketik manual (Enter untuk simpan),
  boleh juga menambah baris tanpa URL (hanya kata kunci). *Convert* dan *Ganti ▼* otomatis mengisi/mengubah kotak itu.
  Perangkat bermetode Kata pencarian memakai kata kunci; perangkat bermetode YouTube/Chrome memakai URL.

- **Pilih video otomatis (lewati iklan)**: pada metode Kata pencarian, setelah Enter program membaca layar HP
  (`uiautomator dump`), membuang iklan (Sponsored/Ad/tombol Install dsb.) dan rak Shorts, lalu mengetuk video yang
  judulnya paling cocok dengan kata pencarian. Opsi di Pengaturan: *Cara Memilih Video* (Otomatis / Koordinat tetap),
  *Percobaan Baca Layar*, *Periksa setelah mengetuk* (Back & coba video lain bila yang terbuka salah). Bila pembacaan
  layar gagal, program memakai koordinat tetap sebagai cadangan (jika diaktifkan). Tombol *Tes Baca Layar* di Pengaturan
  menampilkan mana yang terdeteksi iklan/video di HP; XML layar disimpan di `data/ui_dump_<serial>.xml` untuk diagnosis.

- **Lanjut ke tontonan berikutnya** (Pengaturan): *Tunggu semua HP selesai* (serempak, seperti sebelumnya) atau
  *Lanjut langsung* (tiap HP berjalan sendiri tanpa menunggu HP lain).
- **Jeda sebelum tontonan berikutnya** (Pengaturan, detik; 0 = tanpa jeda): dijalankan tiap HP setelah selesai menonton
  & aplikasi ditutup. Tampil di tabel Otomasi sebagai tahap *Jeda* dengan hitung mundur. Tidak ada jeda setelah
  tontonan paling terakhir.

Format `data/listlink.txt` (file lama tetap kompatibel):

```
https://youtu.be/abc                 -> hanya URL
https://youtu.be/abc | kata kunci    -> URL + kata kunci
| kata kunci                         -> hanya kata kunci
```

## Catatan

Seluruh logika ADB (jalankan_adb, get_daftar_device, buka_url_di_device,
get_model_device, get_baterai_device, AntrianDevice, Statistik, tugas_device)
dipindahkan **apa adanya** dari program CLI asli tanpa mengubah algoritma.
Perubahan hanya pada struktur modul dan penambahan lapisan GUI/Signal agar
bisa dikendalikan secara interaktif dari aplikasi desktop.


## Pembaruan Terbaru

- **Statistik permanen** — disimpan di `data/statistik.json`, tidak ikut ter-reset saat program dibuka
  lagi. Halaman Statistik menampilkan periode data (tanggal mulai → sekarang, jumlah hari) dan tombol
  **Reset Statistik** (tidak bisa dipakai saat automation berjalan).
- **Force Stop (metode YouTube langsung & Chrome langsung)** — Pengaturan → pilih "Force Stop setelah
  selesai menonton" atau "Tanpa Force Stop".
- **Proxy** — pilihan proxy per device hanya berisi proxy yang sudah dicek aktif.
- **Durasi per link** — sisa waktu & persen di tabel Otomasi hanya berjalan sejak aksi menonton.
- **Progress bar** di tabel Otomasi diperkecil.
- **Koordinat kolom pencarian** — dua profil: *YouTube Beranda* (x 670, y 81) dan *YouTube Shorts*
  (x 584, y 86), nilainya bisa diubah di Pengaturan. Halaman Perangkat: pilih profil per HP, atau
  "Terapkan ke Semua" lalu ubah manual per HP bila perlu.


## Pembaruan: Peringkat Keyword, Jeda Otomatis, Format Durasi

- **Peringkat keyword `#N` (Daftar Link)** — saat *Convert Link ke Keyword*, tiap kandidat keyword diuji di
  pencarian YouTube (`ytsearch`, 30 hasil pertama, seperti script referensi) untuk melihat video itu muncul di
  urutan berapa. Tabel hasil punya kolom **Peringkat** (`#1`, `#2`, ...; `—` = tidak ditemukan; `?` = hasil
  konversi lama yang belum diuji; `-` = kata kunci manual). Keyword **#1 otomatis dipilih**; bila ada beberapa
  yang #1, yang paling awal dipakai. Tombol **Ganti ▼** menampilkan semua keyword terurut dari #1 dengan
  tanda ✔ pada yang sedang dipakai. Convert jadi lebih lama (±1–2 detik per keyword); hasil lama perlu
  di-Convert ulang agar punya peringkat.
- **Jeda Setelah Buka YouTube & Jeda Setelah Enter (Pengaturan → Kata Pencarian)** — masing-masing 2 pilihan:
  *Otomatis* (membaca layar HP lewat `uiautomator`; begitu ikon cari YouTube tampil / hasil video non-iklan
  tampil, langsung lanjut) atau *Manual* (jeda detik seperti sebelumnya). Isian detik hanya muncul bila
  Manual. Bila layar tidak terdeteksi, alur tetap lanjut setelah `batas_tunggu_otomatis` (default 30 detik,
  bisa diubah di `config.json`). Bawaan: Manual (perilaku lama tidak berubah).
- **Durasi per link berformat `menit,detik`** — `0,30` = 30 detik, `0,40` = 40 detik, `1,15` = 1 menit 15
  detik, `3` = 3 menit (sebelumnya dibaca desimal sehingga `0,30` menjadi 18 detik). Keterangan "= 30 detik"
  tampil langsung di samping isian, di Pengaturan maupun dialog Mulai. `config.json` tetap menyimpan
  `durasi_menit` (desimal) sehingga file lama tetap terbaca.
- **Tombol Ganti** di Daftar Link tidak lagi terpotong (tinggi baris & lebar kolom disesuaikan).
