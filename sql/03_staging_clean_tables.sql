-- 03_staging_clean_tables.sql : staging (bertipe, kolom terpilih) dan clean (tervalidasi + diperkaya)
-- Kedua schema dikosongkan setelah batch sukses dan backup selesai.

-- ===================== STAGING =====================
CREATE TABLE IF NOT EXISTS staging.transactions (
    invoice_id text NOT NULL, line_no smallint, customer_id bigint, product_id integer,
    size text, color text, unit_price numeric(10,2), quantity smallint, txn_ts timestamp,
    discount_reported numeric(4,2), line_total numeric(12,2), store_id smallint,
    currency char(3), transaction_type text, payment_method text,
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.customers (
    customer_id bigint NOT NULL, gender char(1), birth_date date, city text, country text,
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.products (
    product_id integer NOT NULL, category text, sub_category text, description_en text,
    color text, size_options text, production_cost_usd numeric(12,4),
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.discounts (
    start_date date, end_date date, discount_rate numeric(4,2), description text,
    category text, sub_category text,
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.vendor_products (
    vendor_product_id text NOT NULL, product_name text, gender text,
    selling_price_usd numeric(10,2), weight_kg numeric(6,3),
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.vendor_production_costs (
    factory_id text NOT NULL, vendor_product_id text NOT NULL, cost_usd numeric(14,8),
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.fx_rates (
    rate_date date NOT NULL, base_currency char(3) NOT NULL, quote_currency char(3) NOT NULL,
    rate numeric(18,6),
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

-- ===================== CLEAN =====================
CREATE TABLE IF NOT EXISTS clean.transactions (
    invoice_id text NOT NULL, line_no smallint NOT NULL, customer_id bigint NOT NULL, product_id integer NOT NULL,
    size text, color text, unit_price numeric(10,2), quantity smallint, quantity_signed integer,
    txn_ts timestamp, date_key integer NOT NULL, txn_time time, store_id smallint,
    currency char(3), transaction_type text, is_return boolean, payment_method text,
    discount_reported numeric(4,2), discount_effective numeric(5,4), line_total numeric(12,2),
    category text, sub_category text,
    promo_start date, promo_end date, promo_category text, promo_sub_category text, promo_discount numeric(4,2),
    fx_rate_to_idr numeric(18,6), gross_idr numeric(18,2), line_total_idr numeric(18,2),
    cost_usd numeric(14,4), cost_idr numeric(18,2), margin_idr numeric(18,2),
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now(),
    PRIMARY KEY (invoice_id, line_no, product_id)
);

CREATE TABLE IF NOT EXISTS clean.customers (
    customer_id bigint PRIMARY KEY, gender char(1), birth_date date,
    age_at_ref smallint, age_group text, city text, city_original text, country text,
    _batch_id text, _source_file text, _loaded_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS clean.products (LIKE staging.products INCLUDING DEFAULTS);
CREATE TABLE IF NOT EXISTS clean.discounts (LIKE staging.discounts INCLUDING DEFAULTS);
CREATE TABLE IF NOT EXISTS clean.vendor_products (LIKE staging.vendor_products INCLUDING DEFAULTS);
CREATE TABLE IF NOT EXISTS clean.vendor_production_costs (LIKE staging.vendor_production_costs INCLUDING DEFAULTS);

-- kurs harian penuh (hari tanpa kurs diisi kurs terakhir yang tersedia)
CREATE TABLE IF NOT EXISTS clean.fx_rates_daily (
    rate_date date NOT NULL, currency char(3) NOT NULL, rate_to_idr numeric(18,6) NOT NULL,
    is_carried_forward boolean NOT NULL, source_rate_date date NOT NULL,
    _batch_id text, _loaded_at timestamptz DEFAULT now(),
    PRIMARY KEY (rate_date, currency)
);
