-- 00_schemas.sql : lapisan penyimpanan Data Warehouse (aman dijalankan berulang)
CREATE SCHEMA IF NOT EXISTS raw;      -- Bronze : salinan data asli (teks) + kolom lineage
CREATE SCHEMA IF NOT EXISTS staging;  -- Silver : data bertipe, kolom terpilih, per batch (sementara)
CREATE SCHEMA IF NOT EXISTS clean;    -- Silver : lolos validasi, terintegrasi, diperkaya (per batch)
CREATE SCHEMA IF NOT EXISTS dwh;      -- Gold   : model dimensional (Galaxy Schema)
CREATE SCHEMA IF NOT EXISTS mart;     -- Gold   : ringkasan untuk dashboard dan ML
CREATE SCHEMA IF NOT EXISTS ops;      -- log ETL, quality gate, karantina, registri file
CREATE SCHEMA IF NOT EXISTS ref;      -- tabel referensi / pemetaan

COMMENT ON SCHEMA raw     IS 'Bronze: data mentah apa adanya (semua kolom teks) + _batch_id, _source_file, _loaded_at';
COMMENT ON SCHEMA staging IS 'Silver: data bertipe dan terstandar, kolom terpilih; dikosongkan setelah batch sukses';
COMMENT ON SCHEMA clean   IS 'Silver: baris lolos quality gate, sudah di-join dan diperkaya; siap dimuat ke dwh';
COMMENT ON SCHEMA dwh     IS 'Gold: fakta dan dimensi (Galaxy Schema)';
COMMENT ON SCHEMA mart    IS 'Gold: tabel ringkasan untuk dashboard dan fitur/hasil machine learning';
COMMENT ON SCHEMA ops     IS 'Operasional: etl_log, quality_result, quarantine, file_registry, batch_control';
COMMENT ON SCHEMA ref     IS 'Referensi: pemetaan negara, kota, dan produk pemasok ke kategori internal';
