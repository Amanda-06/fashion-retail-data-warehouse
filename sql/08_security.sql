-- 08: peran (role) akses. Pengguna login dibuat terpisah (scripts/create_users) agar tidak ada password di repo.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='etl_writer') THEN CREATE ROLE etl_writer NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='bi_reader')  THEN CREATE ROLE bi_reader  NOLOGIN; END IF;
END $$;

GRANT USAGE ON SCHEMA raw, staging, clean, dwh, mart, ops, ref TO etl_writer;
GRANT CREATE ON SCHEMA staging, clean TO etl_writer;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA raw, staging, clean, dwh, mart, ops, ref TO etl_writer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA raw, staging, clean, dwh, mart, ops, ref TO etl_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA raw, staging, clean, dwh, mart, ops, ref
  GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLES TO etl_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA raw, staging, clean, dwh, mart, ops, ref
  GRANT USAGE, SELECT ON SEQUENCES TO etl_writer;

-- BI hanya boleh baca dwh dan mart
GRANT USAGE ON SCHEMA dwh, mart TO bi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA dwh, mart TO bi_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA dwh, mart GRANT SELECT ON TABLES TO bi_reader;

-- Dashboard hanya membaca skema mart. Status pipeline (ops) tidak ditampilkan di dashboard.
-- Bila database lama sudah memberi akses ops ke bi_reader, cabut dengan:
--   REVOKE SELECT ON ALL TABLES IN SCHEMA ops FROM bi_reader;
--   REVOKE USAGE ON SCHEMA ops FROM bi_reader;
