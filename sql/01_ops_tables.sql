-- 01_ops_tables.sql : log, kualitas data, karantina, metadata/lineage file

CREATE TABLE IF NOT EXISTS ops.batch_control (
    batch_id     text PRIMARY KEY,
    run_date     date        NOT NULL,
    status       text        NOT NULL CHECK (status IN ('RUNNING','SUCCESS','FAILED','HELD')),
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz,
    note         text
);

CREATE TABLE IF NOT EXISTS ops.file_registry (
    file_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id     text   NOT NULL,
    source_name  text   NOT NULL,            -- mis. transactions, customers, frankfurter
    source_file  text   NOT NULL,            -- nama/lokasi file asli
    sha256       text   NOT NULL,            -- sidik jari isi file (deteksi file sama)
    size_bytes   bigint,
    row_count    bigint,
    ingested_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_name, sha256)
);

CREATE TABLE IF NOT EXISTS ops.etl_log (
    log_id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id          text,
    dag_id            text,
    task_name         text        NOT NULL,
    status            text        NOT NULL CHECK (status IN ('STARTED','SUCCESS','FAILED','RETRY','SKIPPED')),
    rows_in           bigint,
    rows_out          bigint,
    rows_rejected     bigint,
    duration_seconds  numeric(12,2),
    message           text,
    logged_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_etl_log_batch ON ops.etl_log (batch_id, logged_at);

CREATE TABLE IF NOT EXISTS ops.quality_result (
    result_id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id          text        NOT NULL,
    table_name        text        NOT NULL,
    rule_code         text        NOT NULL,   -- mis. TV-04
    rule_description  text,
    total_rows        bigint      NOT NULL,
    failed_rows       bigint      NOT NULL,
    fail_pct          numeric(8,4) GENERATED ALWAYS AS
                      (CASE WHEN total_rows > 0 THEN round(100.0 * failed_rows / total_rows, 4) ELSE 0 END) STORED,
    threshold_pct     numeric(8,4) NOT NULL DEFAULT 5,
    outcome           text        NOT NULL CHECK (outcome IN ('PASS','QUARANTINE','HOLD')),
    checked_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_quality_batch ON ops.quality_result (batch_id, table_name);

CREATE TABLE IF NOT EXISTS ops.quarantine (
    quarantine_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id       text        NOT NULL,
    table_name     text        NOT NULL,
    rule_code      text        NOT NULL,
    reason         text,
    row_data       jsonb       NOT NULL,      -- isi baris yang ditolak
    quarantined_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_quarantine_batch ON ops.quarantine (batch_id, table_name, rule_code);

COMMENT ON TABLE ops.etl_log        IS 'Satu baris per task per percobaan: status, jumlah baris, durasi, pesan';
COMMENT ON TABLE ops.quality_result IS 'Hasil tiap aturan quality gate; HOLD = batch ditahan';
COMMENT ON TABLE ops.quarantine     IS 'Baris yang ditolak aturan validasi, disimpan agar bisa ditinjau dan diproses ulang';
COMMENT ON TABLE ops.file_registry  IS 'Metadata dan lineage file sumber: checksum, ukuran, jumlah baris, batch';
