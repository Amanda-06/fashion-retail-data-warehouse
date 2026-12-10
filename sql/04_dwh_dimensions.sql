-- 04_dwh_dimensions.sql : tabel dimensi (Galaxy Schema)
-- SCD Type 2: dim_customer, dim_product. Lainnya SCD Type 1.

-- ---------- dim_date (dibuat dengan skrip, bukan dari file CSV) ----------
CREATE TABLE IF NOT EXISTS dwh.dim_date (
    date_key     integer PRIMARY KEY,          -- format yyyymmdd
    full_date    date    NOT NULL UNIQUE,
    year         smallint NOT NULL,
    quarter      smallint NOT NULL,
    month        smallint NOT NULL,
    month_name   text    NOT NULL,
    year_month   text    NOT NULL,             -- mis. 2024-03
    day_of_month smallint NOT NULL,
    day_of_week  smallint NOT NULL,            -- 1 = Senin ... 7 = Minggu
    day_name     text    NOT NULL,
    week_of_year smallint NOT NULL,
    is_weekend   boolean NOT NULL
);

INSERT INTO dwh.dim_date
SELECT to_char(d, 'YYYYMMDD')::integer, d::date,
       extract(year FROM d)::smallint, extract(quarter FROM d)::smallint, extract(month FROM d)::smallint,
       trim(to_char(d, 'Month')), to_char(d, 'YYYY-MM'),
       extract(day FROM d)::smallint, extract(isodow FROM d)::smallint, trim(to_char(d, 'Day')),
       extract(week FROM d)::smallint, extract(isodow FROM d) IN (6, 7)
FROM generate_series(date '2023-01-01', date '2025-12-31', interval '1 day') AS d
ON CONFLICT (date_key) DO NOTHING;

-- ---------- dim_currency ----------
CREATE TABLE IF NOT EXISTS dwh.dim_currency (
    currency_key  smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    currency_code char(3) NOT NULL UNIQUE,
    currency_name text    NOT NULL
);
INSERT INTO dwh.dim_currency (currency_code, currency_name) VALUES
    ('USD', 'US Dollar'), ('EUR', 'Euro'), ('CNY', 'Chinese Yuan'),
    ('GBP', 'Pound Sterling'), ('IDR', 'Indonesian Rupiah')
ON CONFLICT (currency_code) DO NOTHING;

-- ---------- dim_customer (SCD Type 2) ----------
CREATE TABLE IF NOT EXISTS dwh.dim_customer (
    customer_key bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id  bigint NOT NULL,              -- kunci alami dari sumber
    gender       char(1),
    birth_date   date,
    age_at_ref   smallint,                     -- usia pada tanggal acuan (18 Mar 2025)
    age_group    text,
    city         text,
    country      text,
    valid_from   date    NOT NULL,
    valid_to     date    NOT NULL DEFAULT DATE '9999-12-31',
    is_current   boolean NOT NULL DEFAULT true,
    row_hash     text,
    batch_id     text,
    UNIQUE (customer_id, valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_dim_customer_current ON dwh.dim_customer (customer_id) WHERE is_current;

-- ---------- dim_product (SCD Type 2) ----------
CREATE TABLE IF NOT EXISTS dwh.dim_product (
    product_key         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id          integer NOT NULL,
    category            text,
    sub_category        text,
    description_en      text,
    color               text,
    size_options        text,
    production_cost_usd numeric(12,4),
    valid_from          date    NOT NULL,
    valid_to            date    NOT NULL DEFAULT DATE '9999-12-31',
    is_current          boolean NOT NULL DEFAULT true,
    row_hash            text,
    batch_id            text,
    UNIQUE (product_id, valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_dim_product_current ON dwh.dim_product (product_id) WHERE is_current;
CREATE INDEX IF NOT EXISTS ix_dim_product_cat ON dwh.dim_product (category, sub_category);

-- ---------- dim_promotion (SCD Type 1) ----------
CREATE TABLE IF NOT EXISTS dwh.dim_promotion (
    promotion_key   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    promo_name      text,
    discount_rate   numeric(4,2) NOT NULL,
    start_date      date NOT NULL,
    end_date        date NOT NULL,
    category        text,                      -- kosong = berlaku untuk semua produk
    sub_category    text,
    applies_to_all  boolean NOT NULL DEFAULT false,
    CHECK (start_date <= end_date)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_dim_promotion_nk
    ON dwh.dim_promotion (start_date, end_date, COALESCE(category, ''), COALESCE(sub_category, ''));

-- ---------- dim_supplier dan dim_supplier_product (SCD Type 1) ----------
CREATE TABLE IF NOT EXISTS dwh.dim_supplier (
    supplier_key bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    factory_id   text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS dwh.dim_supplier_product (
    supplier_product_key bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    vendor_product_id    text NOT NULL UNIQUE,
    product_name         text,
    gender_group         text,                 -- Masculine / Feminine / Unisex
    selling_price_usd    numeric(10,2),
    weight_kg            numeric(6,3)
);

-- jembatan: produk pemasok -> kategori internal (pemetaan perkiraan, lihat ref.vendor_product_map)
CREATE TABLE IF NOT EXISTS dwh.bridge_supplier_product_category (
    vendor_product_id text NOT NULL REFERENCES dwh.dim_supplier_product (vendor_product_id),
    category          text NOT NULL,
    sub_category      text NOT NULL,
    match_confidence  text NOT NULL CHECK (match_confidence IN ('high', 'approx')),
    PRIMARY KEY (vendor_product_id, category, sub_category)
);

COMMENT ON TABLE dwh.dim_date     IS 'Dimensi tanggal conformed: dipakai fact_sales, fact_exchange_rate, fact_supplier_cost';
COMMENT ON TABLE dwh.dim_currency IS 'Dimensi mata uang conformed: dipakai ketiga tabel fakta';
COMMENT ON TABLE dwh.dim_customer IS 'SCD Type 2; kunci alami customer_id; versi aktif ditandai is_current';
COMMENT ON TABLE dwh.dim_product  IS 'SCD Type 2; kunci alami product_id; versi aktif ditandai is_current';
