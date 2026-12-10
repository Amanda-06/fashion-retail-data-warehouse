"""Mart: tabel ringkasan dari dwh untuk dashboard dan machine learning (isi ulang penuh tiap dijalankan).

Jalankan:  python -m src.mart          (setelah python -m src.load berhasil)
  mart.sales_daily          satu baris per hari: target (omzet bersih) + fitur kalender/promo/kurs/toko/komposisi
  mart.sales_category_daily omzet per hari per kategori
  mart.customer_rfm         Recency-Frequency-Monetary + segmen per pelanggan
  mart.supplier_comparison  biaya pabrik per produk pemasok dan peringkat termurah
  mart.product_performance  omzet, margin, unit per produk (peringkat fashion terlaris, termasuk warna)
  mart.promo_effect         omzet harian rata-rata per kategori saat promo vs tanpa promo
Catatan: nilai di sales_daily adalah nilai hari itu. Pembentukan lag (hari-hari sebelumnya) dilakukan
di tahap ML agar tidak ada kebocoran data.
"""
import time
from datetime import date

from src.db import connect, finish_batch, log_etl, new_batch
from src.logger import get_logger

log = get_logger("mart")
REF_DATE = date(2025, 3, 18)

ADD_COLUMNS = """
ALTER TABLE mart.sales_daily
  ADD COLUMN IF NOT EXISTS active_stores smallint,
  ADD COLUMN IF NOT EXISTS return_share numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_rev_usd numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_rev_eur numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_rev_cny numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_rev_gbp numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_cat_feminine numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_cat_masculine numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_cat_children numeric(6,4),
  ADD COLUMN IF NOT EXISTS share_new_customers numeric(6,4)
"""

SALES_DAILY = """
INSERT INTO mart.sales_daily (sale_date, revenue_idr, gross_idr, margin_idr, units_net, orders, return_lines,
    avg_discount_effective, share_discounted_lines, promo_active, max_promo_discount,
    fx_usd_idr, fx_eur_idr, fx_cny_idr, fx_gbp_idr,
    day_of_week, is_weekend, month, quarter, day_of_month,
    active_stores, return_share, share_rev_usd, share_rev_eur, share_rev_cny, share_rev_gbp,
    share_cat_feminine, share_cat_masculine, share_cat_children, share_new_customers)
WITH span AS (
    SELECT min(date_key) AS d0, max(date_key) AS d1 FROM dwh.fact_sales
), first_buy AS (          -- tanggal pembelian pertama tiap pelanggan (kunci alami, lintas versi SCD2)
    SELECT dc.customer_id, min(f.date_key) AS first_key
    FROM dwh.fact_sales f JOIN dwh.dim_customer dc ON dc.customer_key = f.customer_key
    WHERE NOT f.is_return GROUP BY dc.customer_id
), new_cust AS (
    SELECT first_key AS date_key, count(*) AS n_new FROM first_buy GROUP BY 1
), buyers AS (
    SELECT f.date_key, count(DISTINCT dc.customer_id) AS n_buyers
    FROM dwh.fact_sales f JOIN dwh.dim_customer dc ON dc.customer_key = f.customer_key
    WHERE NOT f.is_return GROUP BY 1
), agg AS (
    SELECT f.date_key,
           sum(f.line_total_idr) AS revenue, sum(f.gross_idr) AS gross, sum(f.margin_idr) AS margin,
           sum(f.quantity_signed) AS units,
           count(DISTINCT f.invoice_id) FILTER (WHERE NOT f.is_return) AS orders,
           count(*) FILTER (WHERE f.is_return) AS return_lines, count(*) AS all_lines,
           avg(f.discount_effective) FILTER (WHERE NOT f.is_return) AS avg_disc,
           avg((f.discount_reported > 0)::int) FILTER (WHERE NOT f.is_return) AS share_disc,
           count(DISTINCT f.store_id) AS stores,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return) AS sales_only,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return AND cu.currency_code = 'USD') AS rev_usd,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return AND cu.currency_code = 'EUR') AS rev_eur,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return AND cu.currency_code = 'CNY') AS rev_cny,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return AND cu.currency_code = 'GBP') AS rev_gbp,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return AND p.category = 'Feminine') AS cat_f,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return AND p.category = 'Masculine') AS cat_m,
           sum(f.line_total_idr) FILTER (WHERE NOT f.is_return AND p.category = 'Children') AS cat_c
    FROM dwh.fact_sales f
    JOIN dwh.dim_currency cu ON cu.currency_key = f.currency_key
    JOIN dwh.dim_product p ON p.product_key = f.product_key
    GROUP BY f.date_key
), fx AS (
    SELECT r.date_key,
           max(r.rate_to_idr) FILTER (WHERE c.currency_code = 'USD') AS usd,
           max(r.rate_to_idr) FILTER (WHERE c.currency_code = 'EUR') AS eur,
           max(r.rate_to_idr) FILTER (WHERE c.currency_code = 'CNY') AS cny,
           max(r.rate_to_idr) FILTER (WHERE c.currency_code = 'GBP') AS gbp
    FROM dwh.fact_exchange_rate r JOIN dwh.dim_currency c ON c.currency_key = r.currency_key GROUP BY 1
)
SELECT d.full_date, COALESCE(a.revenue, 0), a.gross, a.margin, COALESCE(a.units, 0), COALESCE(a.orders, 0),
       COALESCE(a.return_lines, 0), round(a.avg_disc, 4), round(a.share_disc, 4),
       EXISTS (SELECT 1 FROM dwh.dim_promotion pr WHERE d.full_date BETWEEN pr.start_date AND pr.end_date),
       COALESCE((SELECT max(pr.discount_rate) FROM dwh.dim_promotion pr
                 WHERE d.full_date BETWEEN pr.start_date AND pr.end_date), 0),
       fx.usd, fx.eur, fx.cny, fx.gbp,
       d.day_of_week, d.is_weekend, d.month, d.quarter, d.day_of_month,
       COALESCE(a.stores, 0), round(a.return_lines::numeric / NULLIF(a.all_lines, 0), 4),
       round(COALESCE(a.rev_usd, 0) / NULLIF(a.sales_only, 0), 4), round(COALESCE(a.rev_eur, 0) / NULLIF(a.sales_only, 0), 4),
       round(COALESCE(a.rev_cny, 0) / NULLIF(a.sales_only, 0), 4), round(COALESCE(a.rev_gbp, 0) / NULLIF(a.sales_only, 0), 4),
       round(COALESCE(a.cat_f, 0) / NULLIF(a.sales_only, 0), 4), round(COALESCE(a.cat_m, 0) / NULLIF(a.sales_only, 0), 4),
       round(COALESCE(a.cat_c, 0) / NULLIF(a.sales_only, 0), 4),
       round(nc.n_new::numeric / NULLIF(b.n_buyers, 0), 4)
FROM span s
JOIN dwh.dim_date d ON d.date_key BETWEEN s.d0 AND s.d1
LEFT JOIN agg a ON a.date_key = d.date_key
LEFT JOIN fx ON fx.date_key = d.date_key
LEFT JOIN new_cust nc ON nc.date_key = d.date_key
LEFT JOIN buyers b ON b.date_key = d.date_key
"""

CATEGORY_DAILY = """
INSERT INTO mart.sales_category_daily (sale_date, category, sub_category, revenue_idr, margin_idr, units_net,
                                       discounted_share)
SELECT d.full_date, p.category, p.sub_category, sum(f.line_total_idr), sum(f.margin_idr), sum(f.quantity_signed),
       round(avg((f.discount_reported > 0)::int) FILTER (WHERE NOT f.is_return), 4)
FROM dwh.fact_sales f
JOIN dwh.dim_date d ON d.date_key = f.date_key
JOIN dwh.dim_product p ON p.product_key = f.product_key
GROUP BY 1, 2, 3
"""

RFM = """
INSERT INTO mart.customer_rfm (customer_id, recency_days, frequency, monetary_idr, r_score, f_score, m_score,
                               segment, age_group, gender, country)
WITH base AS (
    SELECT dc.customer_id,
           (%(ref)s::date - max(d.full_date) FILTER (WHERE NOT f.is_return))::int AS recency_days,
           count(DISTINCT f.invoice_id) FILTER (WHERE NOT f.is_return)::int AS frequency,
           sum(f.line_total_idr) AS monetary_idr
    FROM dwh.fact_sales f
    JOIN dwh.dim_customer dc ON dc.customer_key = f.customer_key
    JOIN dwh.dim_date d ON d.date_key = f.date_key
    GROUP BY dc.customer_id
    HAVING count(*) FILTER (WHERE NOT f.is_return) > 0
), scored AS (
    SELECT b.*,
           ceil(5 * cume_dist() OVER (ORDER BY recency_days DESC))::smallint AS r_score,
           ceil(5 * cume_dist() OVER (ORDER BY frequency))::smallint AS f_score,
           ceil(5 * cume_dist() OVER (ORDER BY monetary_idr))::smallint AS m_score
    FROM base b
)
SELECT s.customer_id, s.recency_days, s.frequency, s.monetary_idr, s.r_score, s.f_score, s.m_score,
       CASE WHEN s.r_score >= 4 AND s.f_score >= 4 THEN 'Champions'
            WHEN s.r_score <= 2 AND s.f_score >= 3 THEN 'Berisiko'
            WHEN s.f_score >= 3 THEN 'Loyal'
            WHEN s.r_score >= 3 THEN 'Potensial'
            ELSE 'Hilang' END,
       c.age_group, c.gender, c.country
FROM scored s
JOIN dwh.dim_customer c ON c.customer_id = s.customer_id AND c.is_current
"""

SUPPLIER = """
INSERT INTO mart.supplier_comparison (factory_id, vendor_product_id, product_name, category, sub_category,
                                      match_confidence, cost_idr, cost_rank, is_cheapest)
SELECT s.factory_id, sp.vendor_product_id, sp.product_name, b.category, b.sub_category, b.match_confidence,
       fc.cost_idr,
       rank() OVER (PARTITION BY sp.vendor_product_id, b.category, b.sub_category ORDER BY fc.cost_idr)::smallint,
       rank() OVER (PARTITION BY sp.vendor_product_id, b.category, b.sub_category ORDER BY fc.cost_idr) = 1
FROM dwh.fact_supplier_cost fc
JOIN dwh.dim_supplier s ON s.supplier_key = fc.supplier_key
JOIN dwh.dim_supplier_product sp ON sp.supplier_product_key = fc.supplier_product_key
JOIN dwh.bridge_supplier_product_category b ON b.vendor_product_id = sp.vendor_product_id
"""

EXTRA_DDL = """
CREATE TABLE IF NOT EXISTS mart.product_performance (
    product_id     integer PRIMARY KEY,
    description_en text,
    category       text,
    sub_category   text,
    color          text,
    revenue_idr    numeric(20,2),
    margin_idr     numeric(20,2),
    units_net      integer,
    orders         integer,
    refreshed_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mart.promo_effect (
    category              text NOT NULL,
    sub_category          text NOT NULL,
    promo                 boolean NOT NULL,          -- true = ada promo berlaku untuk kategori itu pada hari tersebut
    days                  integer,
    revenue_idr           numeric(20,2),
    avg_daily_revenue_idr numeric(20,2),
    avg_daily_units       numeric(12,2),
    margin_idr            numeric(20,2),
    refreshed_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (category, sub_category, promo)
);
-- ringkasan kecil dari customer_rfm agar dashboard tidak perlu membaca 1,2 juta baris pelanggan
CREATE TABLE IF NOT EXISTS mart.customer_segment_summary (
    segment      text,
    age_group    text,
    gender       text,
    country      text,
    customers    integer,
    monetary_idr numeric(22,2),
    refreshed_at timestamptz NOT NULL DEFAULT now()
);
"""

PRODUCT_PERF = """
INSERT INTO mart.product_performance (product_id, description_en, category, sub_category, color,
                                      revenue_idr, margin_idr, units_net, orders)
SELECT p.product_id, max(p.description_en), max(p.category), max(p.sub_category), max(p.color),
       sum(f.line_total_idr), sum(f.margin_idr), sum(f.quantity_signed),
       count(DISTINCT f.invoice_id) FILTER (WHERE NOT f.is_return)
FROM dwh.fact_sales f JOIN dwh.dim_product p ON p.product_key = f.product_key
GROUP BY p.product_id
"""

# Hari sebuah (kategori, sub-kategori) dihitung "hari promo" bila ada promo yang berlaku untuknya pada tanggal itu.
PROMO_EFFECT = """
INSERT INTO mart.promo_effect (category, sub_category, promo, days, revenue_idr, avg_daily_revenue_idr,
                               avg_daily_units, margin_idr)
WITH flagged AS (
    SELECT c.category, c.sub_category, c.revenue_idr, c.margin_idr, c.units_net,
           EXISTS (SELECT 1 FROM dwh.dim_promotion p
                   WHERE c.sale_date BETWEEN p.start_date AND p.end_date
                     AND (p.applies_to_all OR (p.category = c.category
                          AND (p.sub_category IS NULL OR p.sub_category = c.sub_category)))) AS promo
    FROM mart.sales_category_daily c
)
SELECT category, sub_category, promo, count(*), sum(revenue_idr), avg(revenue_idr), avg(units_net), sum(margin_idr)
FROM flagged GROUP BY category, sub_category, promo
"""

# Harus dijalankan setelah customer_rfm terisi (urutan TABLES dijaga).
SEGMENT_SUMMARY = """
INSERT INTO mart.customer_segment_summary (segment, age_group, gender, country, customers, monetary_idr)
SELECT segment, age_group, gender, country, count(*), sum(monetary_idr)
FROM mart.customer_rfm GROUP BY segment, age_group, gender, country
"""

TABLES = [("sales_daily", SALES_DAILY), ("sales_category_daily", CATEGORY_DAILY),
          ("customer_rfm", RFM), ("supplier_comparison", SUPPLIER),
          ("product_performance", PRODUCT_PERF), ("promo_effect", PROMO_EFFECT),
          ("customer_segment_summary", SEGMENT_SUMMARY)]


def run():
    batch_id = new_batch(note="mart refresh")
    conn = connect()
    t0 = time.time()
    try:
        with conn.cursor() as cur:
            cur.execute("SET max_parallel_workers_per_gather = 0")
            cur.execute(ADD_COLUMNS)
            cur.execute(EXTRA_DDL)
            for name, sql in TABLES:
                t = time.time()
                log_etl(batch_id, f"mart_{name}", "STARTED")
                cur.execute(f"TRUNCATE mart.{name}")
                cur.execute(sql, {"ref": REF_DATE})
                n = cur.rowcount
                conn.commit()
                secs = round(time.time() - t, 2)
                log_etl(batch_id, f"mart_{name}", "SUCCESS", rows_out=n, duration_seconds=secs)
                log.info("mart.%-22s %10s baris  %6.1f detik", name, f"{n:,}", secs)
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        log_etl(batch_id, "mart", "FAILED", message=str(exc)[:500])
        finish_batch(batch_id, "FAILED", str(exc)[:500])
        raise
    finally:
        conn.close()
    finish_batch(batch_id, "SUCCESS")
    c = connect(autocommit=True)
    with c.cursor() as cur:
        for name, _ in TABLES:
            cur.execute(f"ANALYZE mart.{name}")
    c.close()
    log.info("Mart selesai dalam %.1f detik", time.time() - t0)


if __name__ == "__main__":
    run()
