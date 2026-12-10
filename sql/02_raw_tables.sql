-- 02_raw_tables.sql : zona mentah (Bronze). Semua kolom teks agar tidak ada data yang hilang/berubah.
-- Kolom lineage: _batch_id, _source_file, _loaded_at

CREATE TABLE IF NOT EXISTS raw.transactions (
    invoice_id text, line text, customer_id text, product_id text, size text, color text,
    unit_price text, quantity text, txn_date text, discount text, line_total text,
    store_id text, employee_id text, currency text, currency_symbol text, sku text,
    transaction_type text, payment_method text, invoice_total text,
    _batch_id text, _source_file text, _loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.customers (
    customer_id text, name text, email text, telephone text, city text, country text,
    gender text, date_of_birth text, job_title text,
    _batch_id text, _source_file text, _loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.products (
    product_id text, category text, sub_category text,
    description_pt text, description_de text, description_fr text, description_es text,
    description_en text, description_zh text, color text, sizes text, production_cost text,
    _batch_id text, _source_file text, _loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.discounts (
    start_date text, end_date text, discount text, description text, category text, sub_category text,
    _batch_id text, _source_file text, _loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.vendor_products (
    product_id text, name text, gender text, selling_price text, weight_kg text,
    _batch_id text, _source_file text, _loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.vendor_production_costs (
    factory_id text, product_id text, manufac_cost text,
    _batch_id text, _source_file text, _loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.fx_rates (
    rate_date text, base_currency text, quote_currency text, rate text,
    _batch_id text, _source_file text, _loaded_at timestamptz NOT NULL DEFAULT now()
);

-- Index batch: memudahkan hapus/ulang satu batch (pemrosesan ulang dari raw)
CREATE INDEX IF NOT EXISTS ix_raw_transactions_batch ON raw.transactions (_batch_id);
CREATE INDEX IF NOT EXISTS ix_raw_customers_batch    ON raw.customers (_batch_id);
CREATE INDEX IF NOT EXISTS ix_raw_products_batch     ON raw.products (_batch_id);
CREATE INDEX IF NOT EXISTS ix_raw_discounts_batch    ON raw.discounts (_batch_id);
CREATE INDEX IF NOT EXISTS ix_raw_vproducts_batch    ON raw.vendor_products (_batch_id);
CREATE INDEX IF NOT EXISTS ix_raw_vcosts_batch       ON raw.vendor_production_costs (_batch_id);
CREATE INDEX IF NOT EXISTS ix_raw_fx_batch           ON raw.fx_rates (_batch_id);
