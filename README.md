# Arva Atelier Data Warehouse

Pipeline Big Data end-to-end untuk toko fashion Arva Atelier: data transaksi, pelanggan, produk, promosi, biaya pemasok, dan kurs mata uang dikumpulkan, dibersihkan, dimodelkan menjadi data warehouse (skema dimensional), diringkas menjadi mart, dipakai untuk prediksi omzet harian, dan ditampilkan di dashboard BI.

Sumber Data Internal : 
- Data Products : [https://www.kaggle.com/datasets/ricgomes/global-fashion-retail-stores-dataset?select=products.csv](url)
- Data Customers : [https://www.kaggle.com/datasets/ricgomes/global-fashion-retail-stores-dataset?select=customers.csv](url)
- Data Discounts : [https://www.kaggle.com/datasets/ricgomes/global-fashion-retail-stores-dataset?select=discounts.csv ](url)
- Data Transactions : [https://www.kaggle.com/datasets/ricgomes/global-fashion-retail-stores-dataset?select=transactions.csv](url)

Sumber Data Eksternal : 
- Data Production Costs : [https://www.kaggle.com/datasets/harshbhatt02/fast-fashion-supply-chain?resource=download&select=Production+Costs.csv](url)
- Data Products Vendor : [https://www.kaggle.com/datasets/harshbhatt02/fast-fashion-supply-chain?resource=download&select=Products.csv](url)
- API Kurs Frankfurter untuk 4 mata uang (USD, EUR, CNY, & GBP ke IDR)
  
Pemilik proyek: Amanda Arva Safaraya (NIM 2410817220022)

## Arsitektur

```
Sumber (CSV, API kurs Frankfurter)
   │  ingestion (COPY, checksum, idempoten)
   ▼
raw ──► staging ──► clean ──► dwh (fakta + dimensi) ──► mart ──► Dashboard Streamlit
 teks     bertipe    lolos      Galaxy Schema, partisi    ringkasan  (akun hanya-baca)
 asli     terpilih   quality    bulanan, SCD Tipe 2       harian     
                     gate                                  │
                       │                                   └──► ML: XGBoost simple feature vs XGBoost full feature (prediksi 1 hari ke depan)
                       └─► ops.quarantine (baris ditolak)
ops: batch_control, etl_log, quality_result, file_registry   |   ref: peta negara, kota, produk pemasok
Orkestrasi: Airflow (00:00 WIB, retry 3x) • Pemeliharaan: backup pg_dump, retensi, uji pemulihan
```

| Lapisan | Skema | Isi |
|---|---|---|
| Raw | `raw` | salinan data asli (semua kolom teks) + `_batch_id`, `_source_file`, `_loaded_at` |
| Staging | `staging` | data bertipe, kolom terpilih; duplikat persis dibuang |
| Clean | `clean` | lolos quality gate, di-join dan diperkaya (kurs, biaya, promo) |
| DWH | `dwh` | `fact_sales` (partisi bulanan), `fact_exchange_rate`, `fact_supplier_cost`, dimensi tanggal, mata uang, pelanggan (SCD2), produk (SCD2), promosi, pemasok |
| Mart | `mart` | `sales_daily`, `sales_category_daily`, `customer_rfm`, `customer_segment_summary`, `product_performance`, `promo_effect`, `supplier_comparison`, `forecast_result`, `model_metrics`, `feature_importance` |
| Operasional | `ops`, `ref` | log ETL, hasil quality gate, karantina, registri file, tabel pemetaan |

## Prasyarat

- Docker Desktop (PostgreSQL 16 dan Airflow berjalan di container)
- Python 3.12
- Berkas data sumber di `data/source/` (tidak ikut repositori karena ukurannya besar): `transactions.csv`, `customers.csv`, `products.csv`, `discounts.csv`, `Products Vendor.csv`, `Production Costs.csv`

## Menjalankan dari nol (PowerShell)

```powershell
# 1. Lingkungan Python
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Konfigurasi: salin lalu isi semua nilai "ganti_..." (jangan commit .env)
Copy-Item .env.example .env

# 3. Database (skema dibuat otomatis dari folder sql/ saat container pertama kali dibuat)
docker compose up -d postgres
python scripts/create_db_users.py          # akun etl_writer dan bi_reader dari .env

# 4. Pipeline (urutan wajib)
python -m src.ingest                       # sumber -> raw (file identik dilewati)
python -m src.transform                    # raw -> staging -> clean (+ quality gate)
python -m src.load                         # clean -> dwh
python -m src.mart                         # dwh -> mart
python -m src.ml.train                     # melatih dua model dan menyimpan hasil ke mart

# 5. Dashboard
streamlit run dashboard/app.py             # http://localhost:8501
```

Data kurs harian diambil dari API Frankfurter lewat `src/fx_api.py` (dipanggil otomatis oleh DAG; file hasilnya `data/source/frankfurter/fx_rates_idr.csv` harus ada untuk menjalankan ingestion pertama).

Menjalankan ulang aman: ingestion melewati file yang checksum-nya sama, `transform --resume` melanjutkan tahap yang belum selesai, dan `mart` mengisi ulang tabel ringkasan sepenuhnya.

## Otomatisasi harian (Airflow)

```powershell
docker compose up -d --build              # Postgres DWH, metadata Airflow, webserver, scheduler
```

Antarmuka Airflow di `http://localhost:8081` (akun dari `.env`). DAG `arva_atelier_daily_etl` berjalan setiap hari 00:00 WIB:
`start_batch → download kurs → extract (7 sumber) → ada_data_baru? → transform → load dimensi → load fakta → refresh mart → backup → bersihkan staging → tutup batch`.
Setiap tugas diulang sampai 3 kali dengan jeda sekitar 2, 4, 8 detik; kegagalan tercatat di `ops.etl_log` dan dikirim lewat email bila `ETL_ALERT_EMAIL` dan SMTP diisi. Batch yang gagal quality gate (HOLD) tidak diulang dan tidak dimuat ke DWH. DAG `arva_atelier_weekly_ml` melatih ulang model dan menguji pemulihan backup setiap Minggu 03:00.

## Machine learning

Dua model XGBoost memprediksi omzet harian 1 hari ke depan dengan pembagian waktu 80/20 (batas 2024-10-08):
`xgb_baseline` (fitur kalender dan riwayat omzet) dan `xgb_full` (ditambah promo, kurs, jumlah toko aktif, komposisi penjualan). Tuning memakai `TimeSeriesSplit` pada data latih, 5 seed berbeda, dan data uji tidak dipakai untuk memilih fitur atau parameter. Hasil: `mart.forecast_result`, `mart.model_metrics` (MAE, RMSE, WAPE, sMAPE, R²), `mart.feature_importance`, dan berkas model di `models/<run_id>/`.

## Pengujian dan performa

| Perintah | Fungsi |
|---|---|
| `python -m src.system_test --full` | 49 kasus uji sistem (fungsional, kualitas data, model, dashboard, reliabilitas, reproducibility) → `docs/testing/hasil_uji_sistem.csv` |
| `pytest tests/test_system.py -v` | kasus uji yang sama lewat pytest |
| `python -m src.perf` | uji skalabilitas dan performa → `docs/performance/*.csv` |
| `python -m src.maintenance backup` | backup skema dwh, mart, ops, ref (lewat Docker bila `pg_dump` tidak terpasang) |
| `python -m src.maintenance restore-test` | pulihkan backup terbaru ke database sementara dan bandingkan jumlah baris |

## Notebook

| Notebook | Isi |
|---|---|
| `02_data_quality_assessment` | penilaian kualitas data sumber (DQA) |
| `03_model_evaluation` | evaluasi model dan perbandingan baseline vs full |
| `04_etl_results_dashboard_prep` | hasil ETL, kondisi data sebelum dan sesudah pembersihan, data siap dashboard |
| `05_performance_test` | skalabilitas dan performa |
| `06_system_testing` | hasil pengujian sistem |

## Struktur folder

```
dags/        DAG Airflow (harian dan mingguan)
dashboard/   aplikasi Streamlit (app.py, halaman di views/)
docker/      Dockerfile Airflow
docs/        ERD, metadata dan lineage, governance dan keamanan, pemulihan bencana, hasil uji, gambar
models/      artefak model per run (tidak masuk git)
notebooks/   notebook analisis dan pengujian
scripts/     pembuatan akun database, ERD
sql/         DDL berurutan 00-08 (+ sql/transform/ fungsi bantu)
src/         ingest, transform, quality, load, mart, ml/, maintenance, fx_api, perf, system_test
tests/       pytest
```

## Dokumentasi

- `docs/metadata_lineage.md` - katalog data dan alur asal-usul data
- `docs/governance_keamanan.md` - kepemilikan, akses, perlindungan data pribadi
- `docs/pemulihan_bencana.md` - backup, RPO, RTO, prosedur pemulihan
- `docs/erd_dwh.png` - diagram model dimensional

## Masalah umum

| Gejala | Penyebab dan solusi |
|---|---|
| `pg_dump` tidak ditemukan | perintah backup otomatis memakai container; pastikan Docker menyala dan nama container `dwh-postgres` (atau set `DWH_CONTAINER`) |
| Galat memori bersama saat ETL | `shm_size` container sudah 1 GB; ETL mematikan query paralel agar stabil di Docker |
| Dashboard: `relation ... does not exist` | jalankan `python -m src.mart` sampai selesai |
| Dashboard menolak membaca tabel | jalankan `sql/08_security.sql` bagian GRANT di DBeaver (skrip init tidak diulang pada database yang sudah ada) |
| Port 8501 sudah dipakai | `streamlit run dashboard/app.py --server.port 8502` |
