# Metadata dan Lineage

Dokumen ini menjelaskan apa isi tiap tabel, dari mana asalnya, dan bagaimana angka akhir di dashboard dihitung. Metadata teknis juga tersimpan di database: komentar tabel (`COMMENT ON TABLE`), `ops.file_registry` (checksum dan jumlah baris tiap file), `ops.etl_log` (jejak tiap tugas), `ops.quality_result` dan `ops.quarantine` (hasil validasi).

## 1. Alur data antar lapisan

| Sumber | Raw | Staging | Clean | DWH | Mart |
|---|---|---|---|---|---|
| `transactions.csv` | `raw.transactions` | `staging.transactions` | `clean.transactions` | `dwh.fact_sales` | `mart.sales_daily`, `sales_category_daily`, `customer_rfm`, `product_performance`, `promo_effect` |
| `customers.csv` | `raw.customers` | `staging.customers` | `clean.customers` | `dwh.dim_customer` | `mart.customer_rfm`, `customer_segment_summary` |
| `products.csv` | `raw.products` | `staging.products` | `clean.products` | `dwh.dim_product` | `mart.product_performance` |
| `discounts.csv` | `raw.discounts` | `staging.discounts` | `clean.discounts` | `dwh.dim_promotion` | `mart.promo_effect`, fitur promo model |
| `Products Vendor.csv` | `raw.vendor_products` | `staging.vendor_products` | `clean.vendor_products` | `dwh.dim_supplier_product` | `mart.supplier_comparison` |
| `Production Costs.csv` | `raw.vendor_production_costs` | `staging.vendor_production_costs` | `clean.vendor_production_costs` | `dwh.dim_supplier`, `dwh.fact_supplier_cost` | `mart.supplier_comparison` |
| API Frankfurter (`fx_rates_idr.csv`) | `raw.fx_rates` | `staging.fx_rates` | `clean.fx_rates_daily` | `dwh.dim_currency`, `dwh.fact_exchange_rate` | kolom kurs di `mart.sales_daily` |
| `data/reference/city_map.csv`, `sql/07` | - | - | - | - | `ref.city_map`, `ref.country_map`, `ref.vendor_product_map` dipakai saat transform |

Setiap baris raw, staging, dan clean membawa `_batch_id` dan `_source_file`; fakta DWH membawa `batch_id`. Dari satu baris fakta dapat ditelusuri file sumber, batch, dan log tugas yang membuatnya.

Kode yang mengerjakan tiap perpindahan: `src/ingest.py` (sumber → raw), `src/transform.py` dan `src/quality.py` (raw → staging → clean), `src/load.py` (clean → dwh), `src/mart.py` (dwh → mart), `src/ml/train.py` (mart → hasil model).

## 2. Lineage kolom penting

| Kolom akhir | Rumus / aturan | Sumber |
|---|---|---|
| `fact_sales.quantity_signed` | jumlah; negatif bila `transaction_type = 'Return'` | `transactions.quantity`, `transaction_type` |
| `fact_sales.gross_idr` | harga satuan × quantity_signed × kurs ke IDR pada tanggal transaksi | `unit_price`, `quantity`, kurs |
| `fact_sales.line_total_idr` | `line_total` × kurs mata uang transaksi ke IDR (kurs pada atau sebelum tanggal transaksi) | `line_total`, `fx_rates` |
| `fact_sales.discount_effective` | 1 − \|line_total\| / (harga × jumlah) | `line_total`, `unit_price`, `quantity` |
| `fact_sales.cost_idr` | biaya produksi USD × quantity_signed × kurs USD ke IDR | `products.production_cost`, kurs USD |
| `fact_sales.margin_idr` | `line_total_idr` − `cost_idr` | dua kolom di atas |
| `dim_customer.age_at_ref`, `age_group` | usia pada tanggal acuan 18 Mar 2025; kelompok 18-24, 25-34, 35-44, 45-54, 55-64, 65+ | `customers.date_of_birth` |
| `dim_customer` (SCD2) | versi baru dibuat bila `row_hash` atribut berubah; `valid_from/valid_to/is_current` | `customers.csv` |
| `mart.sales_daily.revenue_idr` | jumlah `line_total_idr` per hari (target model) | `fact_sales` |
| `mart.customer_rfm` | Recency (hari sejak pembelian terakhir), Frequency (jumlah invoice), Monetary (jumlah belanja IDR); skor 1-5 dari peringkat persentil; segmen Champions, Loyal, Potensial, Berisiko, Hilang | `fact_sales` |
| `mart.promo_effect` | rata-rata omzet harian per sub-kategori pada hari promo vs bukan hari promo | `sales_category_daily`, `dim_promotion` |
| `mart.forecast_result.predicted_idr` | prediksi XGBoost omzet 1 hari ke depan | `sales_daily` + fitur turunan |

## 3. Aturan kualitas data (quality gate)

Aturan dijalankan berurutan dan hasilnya dicatat di `ops.quality_result` (kode aturan, total baris, baris gagal, persen, hasil). Baris yang gagal dihapus dari tabel setelah tiap aturan, jadi jumlah per aturan tidak saling tumpang tindih.

| Hasil | Kondisi | Tindakan |
|---|---|---|
| PASS | tidak ada baris gagal (atau pemeriksaan informasi) | lanjut |
| QUARANTINE | gagal ≤ 5% | baris disalin ke `ops.quarantine` (isi baris dalam JSON) lalu dihapus dari tabel; proses lanjut |
| HOLD | gagal > 5%, atau aturan wajib (mis. kurs) gagal satu baris pun | batch ditahan, tidak dimuat ke DWH |

Kelompok aturan: `TV-01` sampai `TV-12` (validitas nilai, format, kunci, relasi, kurs), `TC-01` (duplikat persis dibuang), `TC-05` (kunci invoice+baris+produk unik), `RC-01` (rekonsiliasi jumlah baris antar lapisan). Nama tabel aturan: `staging.*` atau `clean.*`.

## 4. Metadata operasional

| Tabel | Fungsi |
|---|---|
| `ops.batch_control` | satu baris per batch: tanggal, status (RUNNING, SUCCESS, FAILED, HELD), waktu mulai dan selesai |
| `ops.file_registry` | lineage file sumber: nama, SHA-256, ukuran, jumlah baris, batch; kunci unik (sumber, checksum) mencegah file yang sama dimuat dua kali |
| `ops.etl_log` | satu baris per tugas per percobaan: status, baris masuk dan keluar, durasi, pesan |
| `ops.quality_result` | hasil tiap aturan quality gate |
| `ops.quarantine` | baris yang ditolak beserta aturan dan alasan |

## 5. Kamus data tabel inti

**`dwh.fact_sales`** (grain: satu baris per produk pada satu invoice; partisi bulanan menurut `date_key`)

| Kolom | Arti |
|---|---|
| `date_key`, `customer_key`, `product_key`, `promotion_key`, `currency_key` | kunci ke dimensi |
| `invoice_id`, `line_no`, `product_id` | kunci bisnis (bersama `date_key` membentuk primary key) |
| `store_id`, `txn_time`, `payment_method`, `is_return` | atribut transaksi |
| `quantity_signed`, `unit_price`, `discount_reported`, `discount_effective`, `line_total` | nilai asli dalam mata uang transaksi |
| `fx_rate_to_idr`, `gross_idr`, `line_total_idr`, `cost_idr`, `margin_idr` | nilai dalam rupiah |
| `batch_id`, `loaded_at` | lineage |

**`dwh.dim_customer`** (SCD Tipe 2): `customer_key` (kunci pengganti), `customer_id` (kunci alami), `gender`, `birth_date`, `age_at_ref`, `age_group`, `city`, `country`, `valid_from`, `valid_to`, `is_current`, `row_hash`.

**`dwh.dim_product`** (SCD Tipe 2): `product_key`, `product_id`, `category`, `sub_category`, `description_en`, `color`, `size_options`, `production_cost_usd`, dan kolom masa berlaku.

**`dwh.dim_date`**: `date_key` (YYYYMMDD), `full_date`, `year`, `quarter`, `month`, `month_name`, `year_month`, `day_of_month`, `day_of_week`, `day_name`, `week_of_year`, `is_weekend`.

**`dwh.dim_promotion`**: periode promo, tarif diskon, cakupan (`applies_to_all`, kategori, sub-kategori).

**`dwh.fact_exchange_rate`**: satu baris per mata uang per tanggal kalender (`rate_to_idr`); akhir pekan dan libur memakai kurs terakhir (`is_carried_forward`, `source_rate_date`).

Diagram hubungan antar tabel: `docs/erd_dwh.png`.

## 6. Dari tabel ke dashboard

| Halaman dashboard | Tabel yang dibaca |
|---|---|
| Ringkasan | `mart.sales_daily`, `sales_category_daily`, `product_performance` |
| Promo | `mart.sales_daily`, `promo_effect` |
| Pelanggan | `mart.customer_segment_summary` |
| Pemasok | `mart.supplier_comparison` |
| Kurs | kolom kurs di `mart.sales_daily` |
