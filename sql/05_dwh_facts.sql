-- 05_dwh_facts.sql : tiga tabel fakta (Galaxy Schema)

-- ---------- fact_sales : satu baris per baris item invoice ----------
CREATE TABLE IF NOT EXISTS dwh.fact_sales (
    date_key           integer  NOT NULL REFERENCES dwh.dim_date (date_key),
    invoice_id         text     NOT NULL,               -- degenerate dimension
    line_no            smallint NOT NULL,
    product_id         integer  NOT NULL,               -- kunci alami (untuk muat ulang tanpa duplikat)
    customer_key       bigint   NOT NULL REFERENCES dwh.dim_customer (customer_key),
    product_key        bigint   NOT NULL REFERENCES dwh.dim_product (product_key),
    promotion_key      integer  REFERENCES dwh.dim_promotion (promotion_key),   -- kosong = tanpa promo
    currency_key       smallint NOT NULL REFERENCES dwh.dim_currency (currency_key),
    store_id           smallint NOT NULL,               -- degenerate dimension
    txn_time           time,
    is_return          boolean  NOT NULL,
    payment_method     text,
    quantity_signed    integer  NOT NULL,               -- Return bernilai negatif
    unit_price         numeric(10,2) NOT NULL,          -- mata uang transaksi
    discount_reported  numeric(4,2),
    discount_effective numeric(5,4),
    line_total         numeric(12,2) NOT NULL,          -- mata uang transaksi
    fx_rate_to_idr     numeric(18,6) NOT NULL,
    gross_idr          numeric(18,2) NOT NULL,
    line_total_idr     numeric(18,2) NOT NULL,
    cost_idr           numeric(18,2),
    margin_idr         numeric(18,2),
    batch_id           text,
    loaded_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (invoice_id, line_no, product_id, date_key)
) PARTITION BY RANGE (date_key);

-- partisi bulanan 2023-01 .. 2025-12, ditambah partisi cadangan
DO $$
DECLARE
    m date;
    nm text;
BEGIN
    FOR m IN SELECT generate_series(date '2023-01-01', date '2025-12-01', interval '1 month')::date LOOP
        nm := format('fact_sales_%s', to_char(m, 'YYYY_MM'));
        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS dwh.%I PARTITION OF dwh.fact_sales FOR VALUES FROM (%s) TO (%s)',
            nm, to_char(m, 'YYYYMMDD'), to_char((m + interval '1 month')::date, 'YYYYMMDD'));
    END LOOP;
END $$;
CREATE TABLE IF NOT EXISTS dwh.fact_sales_default PARTITION OF dwh.fact_sales DEFAULT;

CREATE INDEX IF NOT EXISTS ix_fact_sales_date     ON dwh.fact_sales (date_key);
CREATE INDEX IF NOT EXISTS ix_fact_sales_customer ON dwh.fact_sales (customer_key);
CREATE INDEX IF NOT EXISTS ix_fact_sales_product  ON dwh.fact_sales (product_key);
CREATE INDEX IF NOT EXISTS ix_fact_sales_store    ON dwh.fact_sales (store_id, date_key);

-- ---------- fact_exchange_rate : satu baris per mata uang per tanggal kalender ----------
CREATE TABLE IF NOT EXISTS dwh.fact_exchange_rate (
    date_key           integer  NOT NULL REFERENCES dwh.dim_date (date_key),
    currency_key       smallint NOT NULL REFERENCES dwh.dim_currency (currency_key),   -- mata uang asal
    rate_to_idr        numeric(18,6) NOT NULL,
    is_carried_forward boolean  NOT NULL,        -- true = akhir pekan/libur, memakai kurs terakhir
    source_rate_date   date     NOT NULL,
    batch_id           text,
    PRIMARY KEY (date_key, currency_key)
);

-- ---------- fact_supplier_cost : satu baris per pabrik per produk pemasok (pada tanggal acuan) ----------
CREATE TABLE IF NOT EXISTS dwh.fact_supplier_cost (
    date_key             integer  NOT NULL REFERENCES dwh.dim_date (date_key),      -- tanggal acuan
    supplier_key         bigint   NOT NULL REFERENCES dwh.dim_supplier (supplier_key),
    supplier_product_key bigint   NOT NULL REFERENCES dwh.dim_supplier_product (supplier_product_key),
    currency_key         smallint NOT NULL REFERENCES dwh.dim_currency (currency_key),
    cost_local           numeric(14,8) NOT NULL,   -- mata uang biaya (USD)
    fx_rate_to_idr       numeric(18,6) NOT NULL,
    cost_idr             numeric(18,2) NOT NULL,
    selling_price_local  numeric(10,2),
    selling_price_idr    numeric(18,2),
    batch_id             text,
    PRIMARY KEY (date_key, supplier_key, supplier_product_key)
);

COMMENT ON TABLE dwh.fact_sales         IS 'Grain: satu baris per baris item invoice. Dipartisi bulanan menurut date_key';
COMMENT ON TABLE dwh.fact_exchange_rate IS 'Grain: satu baris per mata uang per tanggal kalender';
COMMENT ON TABLE dwh.fact_supplier_cost IS 'Grain: satu baris per pabrik per produk pemasok pada satu tanggal acuan';
