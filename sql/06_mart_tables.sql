-- 06_mart_tables.sql : tabel ringkasan untuk dashboard, fitur ML, dan hasil ML

-- target dan fitur dasar forecasting (satu baris per hari)
CREATE TABLE IF NOT EXISTS mart.sales_daily (
    sale_date              date PRIMARY KEY,
    revenue_idr            numeric(20,2) NOT NULL,   -- omzet bersih (Return mengurangi)
    gross_idr              numeric(20,2),
    margin_idr             numeric(20,2),
    units_net              integer,
    orders                 integer,
    return_lines           integer,
    avg_discount_effective numeric(6,4),
    share_discounted_lines numeric(6,4),
    promo_active           boolean,
    max_promo_discount     numeric(4,2),
    fx_usd_idr             numeric(18,6),
    fx_eur_idr             numeric(18,6),
    fx_cny_idr             numeric(18,6),
    fx_gbp_idr             numeric(18,6),
    day_of_week            smallint,
    is_weekend             boolean,
    month                  smallint,
    quarter                smallint,
    day_of_month           smallint,
    active_stores          smallint,
    return_share           numeric(6,4),
    share_rev_usd          numeric(6,4),
    share_rev_eur          numeric(6,4),
    share_rev_cny          numeric(6,4),
    share_rev_gbp          numeric(6,4),
    share_cat_feminine     numeric(6,4),
    share_cat_masculine    numeric(6,4),
    share_cat_children     numeric(6,4),
    share_new_customers    numeric(6,4),
    refreshed_at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS mart.sales_category_daily (
    sale_date        date NOT NULL,
    category         text NOT NULL,
    sub_category     text NOT NULL,
    revenue_idr      numeric(20,2) NOT NULL,
    margin_idr       numeric(20,2),
    units_net        integer,
    discounted_share numeric(6,4),
    refreshed_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (sale_date, category, sub_category)
);

CREATE TABLE IF NOT EXISTS mart.customer_rfm (
    customer_id   bigint PRIMARY KEY,
    recency_days  integer,
    frequency     integer,
    monetary_idr  numeric(20,2),
    r_score       smallint,
    f_score       smallint,
    m_score       smallint,
    segment       text,
    age_group     text,
    gender        char(1),
    country       text,
    refreshed_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS mart.supplier_comparison (
    factory_id        text NOT NULL,
    vendor_product_id text NOT NULL,
    product_name      text,
    category          text NOT NULL,
    sub_category      text NOT NULL,
    match_confidence  text,
    cost_idr          numeric(18,2),
    cost_rank         smallint,
    is_cheapest       boolean,
    refreshed_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (factory_id, vendor_product_id, category, sub_category)
);

-- hasil machine learning
CREATE TABLE IF NOT EXISTS mart.forecast_result (
    run_id         text NOT NULL,
    model_name     text NOT NULL,                  -- baseline_seasonal_naive | xgboost_no_fx | xgboost_with_fx
    forecast_date  date NOT NULL,
    split          text NOT NULL CHECK (split IN ('train', 'test')),
    actual_idr     numeric(20,2),
    predicted_idr  numeric(20,2),
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, model_name, forecast_date)
);

CREATE TABLE IF NOT EXISTS mart.model_metrics (
    run_id           text NOT NULL,
    model_name       text NOT NULL,
    mae              numeric(20,4),
    rmse             numeric(20,4),
    mape             numeric(10,4),
    r2               numeric(10,6),
    n_train          integer,
    n_test           integer,
    feature_set      text,
    hyperparameters  jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, model_name)
);

COMMENT ON TABLE mart.sales_daily     IS 'Satu baris per hari: omzet bersih (IDR) sebagai target forecasting + fitur kalender, promo, kurs';
COMMENT ON TABLE mart.forecast_result IS 'Aktual vs prediksi per model per tanggal (sumber grafik dashboard)';
COMMENT ON TABLE mart.model_metrics   IS 'MAE, RMSE, MAPE, R2 per model untuk perbandingan baseline dan XGBoost';
