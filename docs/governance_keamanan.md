# Governance dan Keamanan Data

## 1. Peran dan tanggung jawab

| Peran | Tanggung jawab |
|---|---|
| Pemilik data (Data Owner) | menentukan siapa boleh melihat data penjualan dan pelanggan, menyetujui perubahan definisi metrik |
| Data Steward | menjaga definisi data dan aturan kualitas (`docs/metadata_lineage.md`, aturan `TV-`/`TC-`), meninjau baris di `ops.quarantine` |
| Data Engineer | menjalankan dan memelihara pipeline, backup, dan pemulihan; menerima email kegagalan ETL |
| Analis BI | membaca mart lewat dashboard; tidak mengubah data |

## 2. Akses (prinsip hak akses minimum)

| Akun / role | Boleh | Tidak boleh |
|---|---|---|
| `bi_reader` (dipakai dashboard) | baca skema `dwh` dan `mart` saja | menulis apa pun; membaca `raw`, `staging`, `clean`, `ref`, `ops` |
| `etl_writer` | baca dan tulis semua skema pipeline | mengelola role atau database |
| Pemilik database (`DWH_USER`) | membuat skema dan tabel, backup, pemulihan | dipakai untuk akses harian BI |
| Airflow | akun admin UI sendiri; metadata disimpan di database terpisah (`airflow-db`) | - |

Role dan hak aksesnya didefinisikan di `sql/08_security.sql`. Akun login dibuat oleh `scripts/create_db_users.py` dari `.env`, sehingga tidak ada password di repositori. Dashboard membuka koneksi dengan sesi hanya-baca. Kasus uji `DB-06` dan `DB-07` memeriksa bahwa akun BI bisa membaca tabel yang dibutuhkan dan ditolak saat menghapus data atau membaca `raw`.

Keterbatasan yang diketahui: skrip pipeline (`src/*`) saat ini terhubung memakai akun pemilik database (`DWH_USER`), bukan `etl_writer`. Role `etl_writer` sudah siap dan dapat dipakai dengan mengganti `DWH_USER` pada sesi ETL, tetapi DDL dan backup tetap membutuhkan akun pemilik. Memisahkannya sepenuhnya adalah langkah penguatan berikutnya.

## 3. Rahasia dan konfigurasi

- Semua password dan kunci ada di `.env`, yang diabaikan git (`.gitignore`). `.env.example` hanya berisi contoh bernilai `ganti_...`.
- `scripts/create_db_users.py` menolak password yang masih berawalan `ganti_`.
- Folder `data/`, `backups/`, `models/`, dan `logs/` tidak masuk repositori.
- Akses Airflow memakai akun admin dari `.env` dan kunci rahasia webserver tersendiri.

## 4. Data pribadi

`raw.customers` memuat data pribadi (nama, email, telepon, tanggal lahir, jabatan). Perlindungannya:

| Langkah | Efek |
|---|---|
| Minimisasi di staging | hanya `customer_id`, gender, tanggal lahir, kota, negara yang dibawa ke staging; nama, email, telepon, jabatan berhenti di raw |
| DWH tidak menyimpan identitas langsung | `dim_customer` memuat usia dan kelompok usia, bukan nama atau kontak |
| Dashboard hanya menampilkan agregat | kelompok usia, gender, segmen, negara; tidak ada daftar pelanggan |
| Akses raw dibatasi | `bi_reader` tidak punya hak pada skema `raw` |
| Retensi raw | `ETL_TRUNCATE_STAGING=true` mengosongkan raw, staging, dan clean setelah backup terverifikasi; backup sengaja tidak memuat skema ini |

Backup berisi `dwh`, `mart`, `ops`, `ref`. Isinya tanpa identitas langsung, tetapi tetap perlu disimpan di lokasi dengan akses terbatas.

## 5. Tata kelola kualitas dan perubahan

- **Quality gate** menahan batch bila lebih dari 5% baris gagal; di bawah itu baris dikarantina dan dapat ditinjau. Setiap hasil tercatat (`ops.quality_result`) dan dipantau oleh tim data lewat notebook uji dan log, bukan lewat dashboard.
- **Jejak audit:** `ops.etl_log` mencatat setiap percobaan tugas (status, jumlah baris, durasi, pesan); `ops.file_registry` mencatat checksum file sumber.
- **Perubahan skema** hanya lewat skrip `sql/` berurutan di repositori git; perubahan definisi metrik dicatat di `docs/metadata_lineage.md`.
- **Reproducibility:** versi pustaka dibatasi di `requirements.txt`, seed model tetap, dan skema dapat dibangun ulang dari nol (kasus uji `RP-07`).

## 6. Kepatuhan terhadap pemakaian data

Data dipakai hanya untuk analisis penjualan dan prediksi omzet toko. Data kurs berasal dari sumber publik (Frankfurter). Bila sistem dipakai pada data pelanggan nyata, ketentuan pelindungan data pribadi yang berlaku (di Indonesia: UU Pelindungan Data Pribadi No. 27 Tahun 2022) menjadi dasar kebijakan lanjutan: dasar pemrosesan, hak subjek data, dan batas retensi.
