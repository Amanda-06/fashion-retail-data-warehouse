# Backup dan Pemulihan Bencana (Disaster Recovery)

## 1. Ruang lingkup

| Komponen | Dibackup? | Cara pulih |
|---|---|---|
| Skema `dwh`, `mart`, `ops`, `ref` | ya, `pg_dump -Fc` | `pg_restore` dari berkas backup |
| Skema `raw`, `staging`, `clean` | tidak | dibentuk ulang dari berkas sumber di `data/source` (`ingest`, `transform`) |
| Kode, DAG, skrip SQL, dokumen | git | clone repositori |
| Model terlatih | folder `models/` | latih ulang (`python -m src.ml.train`, seed tetap) atau salin folder |
| Metadata Airflow | volume `airflow-meta` | dapat dibuat ulang; riwayat run ada juga di `ops.batch_control` dan `ops.etl_log` |
| Berkas sumber | di luar sistem ini | simpan salinan terpisah |

Alasan tidak membackup raw, staging, dan clean: ketiganya berisi salinan data yang bisa dibentuk ulang, ukurannya sekitar 5 GB (jauh lebih besar dari DWH), dan raw memuat data pribadi.

## 2. Kebijakan backup

| Hal | Nilai |
|---|---|
| Frekuensi | setiap hari, tugas `backup_database` di DAG harian (setelah mart diperbarui), atau manual |
| Perintah | `python -m src.maintenance backup` |
| Format | `backups/fashion_dwh_YYYYMMDD_HHMMSS.dump` (custom format, terkompresi) |
| Verifikasi | otomatis sesudah dump: `pg_restore --list` harus membaca objek di dalamnya; file yang gagal dihapus |
| Retensi | 30 hari (`BACKUP_RETENTION_DAYS`), backup lebih lama dihapus oleh `python -m src.maintenance prune` |
| Pengaman | pembersihan staging hanya berjalan bila ada backup terverifikasi berumur kurang dari 24 jam |
| Lokasi | folder `backups/` (volume yang dipetakan ke container Airflow); salinan harus juga disimpan di media lain |

Untuk lingkungan nyata, salin `backups/` secara berkala ke penyimpanan terpisah (disk eksternal atau penyimpanan cloud) supaya satu kerusakan disk tidak menghilangkan database dan backup sekaligus (prinsip 3-2-1).

## 3. Target pemulihan

| Ukuran | Nilai | Dasar |
|---|---|---|
| RPO (data maksimum yang boleh hilang) | maksimal 24 jam | backup harian; data setelah backup dimuat ulang dari sumber |
| RTO (waktu sampai sistem pulih) | diukur oleh `restore-test` dan dicatat di `ops.etl_log` (tugas `restore_test`); isi angka hasil pengukuran pada tabel hasil di bawah | uji pemulihan berkala |

## 4. Uji pemulihan

```powershell
python -m src.maintenance restore-test
```

Langkah otomatisnya: buat database sementara `<nama_db>_restore_test`, pulihkan backup terbaru, bandingkan jumlah baris tabel inti (`fact_sales`, `dim_customer`, `dim_product`, `fact_exchange_rate`, `fact_supplier_cost`, `sales_daily`) dengan database asli, lalu hapus database sementara. Selisih pada tabel data menyebabkan uji gagal dan tercatat `FAILED`. DAG mingguan menjalankan uji ini setiap Minggu 03:00, dan kasus uji `RL-09` di `python -m src.system_test --full` memeriksa hal yang sama.

Hasil uji (isi dari log, bagian pengujian sistem):

| Tanggal uji | Berkas backup | Ukuran | Waktu pulih (RTO terukur) | Hasil |
|---|---|---|---|---|
| ... | ... | ... | ... | ... |

## 5. Prosedur pemulihan

**A. Database rusak atau hilang, container masih ada**

1. Pastikan container berjalan: `docker compose up -d postgres`.
2. Buat ulang database kosong dan skema dasar: hapus volume bila perlu (`docker compose down -v` menghapus data, hati-hati), lalu `docker compose up -d postgres` agar skrip `sql/` terjalankan.
3. Pulihkan dari backup terbaru (lewat container):
   ```powershell
   docker cp backups\fashion_dwh_YYYYMMDD_HHMMSS.dump dwh-postgres:/tmp/restore.dump
   docker exec dwh-postgres pg_restore -U <DWH_USER> -d <DWH_DB> --clean --if-exists --no-owner /tmp/restore.dump
   ```
4. Jalankan `python scripts/create_db_users.py` agar akun `etl_writer` dan `bi_reader` terhubung ke role, lalu jalankan GRANT pada `sql/08_security.sql` bila dashboard menolak membaca.
5. Verifikasi: `python -m src.system_test FP DQ` dan buka dashboard.

**B. Mesin hilang total**

1. Pasang Docker dan Python, clone repositori, salin `.env` dari penyimpanan aman.
2. `docker compose up -d postgres` (skema terbentuk dari `sql/`).
3. Salin file backup terbaru dari penyimpanan terpisah ke `backups/` dan jalankan langkah A.3 sampai A.5.
4. Bila tidak ada backup: letakkan berkas sumber di `data/source/` lalu jalankan pipeline dari awal (`ingest`, `transform`, `load`, `mart`, `ml.train`). Waktu penuh pada data saat ini sekitar 15 menit untuk pipeline, ditambah pelatihan model.

**C. Backup gagal atau rusak**

Verifikasi otomatis menandai kegagalan di `ops.etl_log` (tugas `backup`, status `FAILED`) dan mengirim email kegagalan bila SMTP diisi. Jalankan ulang `python -m src.maintenance backup`; selama tidak ada backup baru, pembersihan staging otomatis dibatalkan sehingga data sumber di database tetap ada.

## 6. Pemeriksaan berkala

| Pemeriksaan | Frekuensi | Cara |
|---|---|---|
| Backup terbaru sehat dan baru | harian | kasus uji sistem `RL-08` dan `python -m src.maintenance verify` |
| Uji pemulihan | mingguan (otomatis) | DAG mingguan; kasus `RL-09` |
| Salinan di media lain | mingguan | salin folder `backups/` |
| Latihan pemulihan penuh dari mesin kosong | per semester | prosedur B |
