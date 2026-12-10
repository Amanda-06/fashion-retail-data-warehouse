"""Load: clean -> dwh (dimensi lalu fakta), dengan rekonsiliasi.

Jalankan:  python -m src.load [batch_id]      (setelah python -m src.transform berhasil)
Aman dijalankan ulang (idempotent): dimensi memakai pembanding row_hash / ON CONFLICT,
fakta memakai ON CONFLICT pada kunci alami. Semua dalam satu transaksi: gagal = tidak ada yang berubah.
"""
import sys
import time
from datetime import date

from src.db import connect, finish_batch, log_etl
from src.logger import get_logger
from src.quality import QualityHold, record_check

log = get_logger("load")

REF_DATE = date(2025, 3, 18)        # tanggal acuan: usia, kurs biaya pemasok
FIRST_VALID_FROM = date(2023, 1, 1)  # awal periode data: versi pertama SCD2 berlaku sejak sini

CUST_HASH = "md5(concat_ws('|', COALESCE({a}.gender,''), COALESCE({a}.birth_date::text,''), " \
            "COALESCE({a}.age_group,''), COALESCE({a}.city,''), COALESCE({a}.country,'')))"
PROD_HASH = "md5(concat_ws('|', COALESCE({a}.category,''), COALESCE({a}.sub_category,''), " \
            "COALESCE({a}.description_en,''), COALESCE({a}.color,''), COALESCE({a}.size_options,''), " \
            "COALESCE({a}.production_cost_usd::text,'')))"


def _x(cur, sql, params=None):
    cur.execute(sql, params or {})
    return cur.rowcount


def _step(batch_id, name, fn, *args):
    t = time.time()
    log_etl(batch_id, f"load_{name}", "STARTED")
    n = fn(*args)
    secs = round(time.time() - t, 2)
    log_etl(batch_id, f"load_{name}", "SUCCESS", rows_out=n, duration_seconds=secs)
    log.info("%-22s %12s baris  %6.1f detik", name, f"{n:,}" if n is not None else "-", secs)


# ------------------------------------------------------------------ dimensi
def scd2(conn, b, table, key, src, hash_expr, cols):
    """SCD tipe 2: versi lama ditutup bila atribut berubah, lalu versi baru ditambahkan."""
    eff = date.today()
    col_list = ", ".join(cols)
    sel_cols = ", ".join(f"s.{c}" for c in cols)
    with conn.cursor() as cur:
        closed = _x(cur, f"""
            UPDATE {table} d SET valid_to = %(eff)s - 1, is_current = false
            FROM {src} s
            WHERE d.{key} = s.{key} AND d.is_current AND d.row_hash <> {hash_expr.format(a='s')}""",
                    {"eff": eff})
        new = _x(cur, f"""
            INSERT INTO {table} ({key}, {col_list}, valid_from, row_hash, batch_id)
            SELECT s.{key}, {sel_cols},
                   CASE WHEN EXISTS (SELECT 1 FROM {table} o WHERE o.{key} = s.{key}) THEN %(eff)s
                        ELSE %(first)s END,
                   {hash_expr.format(a='s')}, %(b)s
            FROM {src} s
            WHERE NOT EXISTS (SELECT 1 FROM {table} d WHERE d.{key} = s.{key} AND d.is_current)""",
                 {"eff": eff, "first": FIRST_VALID_FROM, "b": b})
    log.info("  %s: %s versi baru (%s versi lama ditutup)", table, f"{new:,}", f"{closed:,}")
    return new


def load_dim_customer(conn, b):
    return scd2(conn, b, "dwh.dim_customer", "customer_id", "clean.customers", CUST_HASH,
                ["gender", "birth_date", "age_at_ref", "age_group", "city", "country"])


def load_dim_product(conn, b):
    return scd2(conn, b, "dwh.dim_product", "product_id", "clean.products", PROD_HASH,
                ["category", "sub_category", "description_en", "color", "size_options", "production_cost_usd"])


def load_dim_promotion(conn, b):
    with conn.cursor() as cur:
        return _x(cur, """
            INSERT INTO dwh.dim_promotion (promo_name, discount_rate, start_date, end_date, category,
                                           sub_category, applies_to_all)
            SELECT DISTINCT ON (start_date, end_date, COALESCE(category,''), COALESCE(sub_category,''))
                   description, discount_rate, start_date, end_date, category, sub_category, category IS NULL
            FROM clean.discounts
            ORDER BY start_date, end_date, COALESCE(category,''), COALESCE(sub_category,''), discount_rate DESC
            ON CONFLICT (start_date, end_date, COALESCE(category, ''), COALESCE(sub_category, ''))
            DO UPDATE SET promo_name = EXCLUDED.promo_name, discount_rate = EXCLUDED.discount_rate,
                          applies_to_all = EXCLUDED.applies_to_all""")


def load_dim_supplier(conn, b):
    with conn.cursor() as cur:
        n = _x(cur, """INSERT INTO dwh.dim_supplier (factory_id)
                       SELECT DISTINCT factory_id FROM clean.vendor_production_costs
                       ON CONFLICT (factory_id) DO NOTHING""")
        n += _x(cur, """
            INSERT INTO dwh.dim_supplier_product (vendor_product_id, product_name, gender_group,
                                                  selling_price_usd, weight_kg)
            SELECT vendor_product_id, product_name, gender, selling_price_usd, weight_kg
            FROM clean.vendor_products
            ON CONFLICT (vendor_product_id) DO UPDATE SET product_name = EXCLUDED.product_name,
                gender_group = EXCLUDED.gender_group, selling_price_usd = EXCLUDED.selling_price_usd,
                weight_kg = EXCLUDED.weight_kg""")
        n += _x(cur, """
            INSERT INTO dwh.bridge_supplier_product_category (vendor_product_id, category, sub_category,
                                                              match_confidence)
            SELECT m.vendor_product_id, m.category, m.sub_category, m.match_confidence
            FROM ref.vendor_product_map m
            JOIN dwh.dim_supplier_product sp ON sp.vendor_product_id = m.vendor_product_id
            ON CONFLICT (vendor_product_id, category, sub_category)
            DO UPDATE SET match_confidence = EXCLUDED.match_confidence""")
    return n


# ------------------------------------------------------------------ fakta
def load_fact_exchange_rate(conn, b):
    with conn.cursor() as cur:
        return _x(cur, """
            INSERT INTO dwh.fact_exchange_rate (date_key, currency_key, rate_to_idr, is_carried_forward,
                                                source_rate_date, batch_id)
            SELECT d.date_key, cu.currency_key, f.rate_to_idr, f.is_carried_forward, f.source_rate_date, %(b)s
            FROM clean.fx_rates_daily f
            JOIN dwh.dim_date d ON d.full_date = f.rate_date
            JOIN dwh.dim_currency cu ON cu.currency_code = f.currency
            ON CONFLICT (date_key, currency_key) DO UPDATE SET rate_to_idr = EXCLUDED.rate_to_idr,
                is_carried_forward = EXCLUDED.is_carried_forward, source_rate_date = EXCLUDED.source_rate_date,
                batch_id = EXCLUDED.batch_id""", {"b": b})


def load_fact_supplier_cost(conn, b):
    with conn.cursor() as cur:
        cur.execute("SELECT rate_to_idr FROM clean.fx_rates_daily WHERE currency = 'USD' AND rate_date = %s",
                    (REF_DATE,))
        row = cur.fetchone()
        if not row:
            raise QualityHold(f"Kurs USD pada tanggal acuan {REF_DATE} tidak ada")
        return _x(cur, """
            INSERT INTO dwh.fact_supplier_cost (date_key, supplier_key, supplier_product_key, currency_key,
                   cost_local, fx_rate_to_idr, cost_idr, selling_price_local, selling_price_idr, batch_id)
            SELECT to_char(%(ref)s::date, 'YYYYMMDD')::int, s.supplier_key, sp.supplier_product_key, cu.currency_key,
                   c.cost_usd, %(fx)s, round(c.cost_usd * %(fx)s, 2), sp.selling_price_usd,
                   round(sp.selling_price_usd * %(fx)s, 2), %(b)s
            FROM clean.vendor_production_costs c
            JOIN dwh.dim_supplier s ON s.factory_id = c.factory_id
            JOIN dwh.dim_supplier_product sp ON sp.vendor_product_id = c.vendor_product_id
            JOIN dwh.dim_currency cu ON cu.currency_code = 'USD'
            ON CONFLICT (date_key, supplier_key, supplier_product_key) DO UPDATE SET
                cost_local = EXCLUDED.cost_local, fx_rate_to_idr = EXCLUDED.fx_rate_to_idr,
                cost_idr = EXCLUDED.cost_idr, selling_price_local = EXCLUDED.selling_price_local,
                selling_price_idr = EXCLUDED.selling_price_idr, batch_id = EXCLUDED.batch_id""",
                  {"ref": REF_DATE, "fx": row[0], "b": b})


def load_fact_sales(conn, b):
    with conn.cursor() as cur:
        # muat ulang batch yang sama = ganti isinya (hasil transform bisa berubah antar-run)
        _x(cur, "DELETE FROM dwh.fact_sales WHERE batch_id = %(b)s", {"b": b})
        # kunci dimensi SCD2 dicari berdasarkan tanggal transaksi (versi yang berlaku saat itu)
        return _x(cur, """
            INSERT INTO dwh.fact_sales (date_key, invoice_id, line_no, product_id, customer_key, product_key,
                   promotion_key, currency_key, store_id, txn_time, is_return, payment_method, quantity_signed,
                   unit_price, discount_reported, discount_effective, line_total, fx_rate_to_idr, gross_idr,
                   line_total_idr, cost_idr, margin_idr, batch_id)
            SELECT t.date_key, t.invoice_id, t.line_no, t.product_id, dc.customer_key, dp.product_key,
                   pr.promotion_key, cu.currency_key, t.store_id, t.txn_time, t.is_return, t.payment_method,
                   t.quantity_signed, t.unit_price, t.discount_reported, t.discount_effective, t.line_total,
                   t.fx_rate_to_idr, t.gross_idr, t.line_total_idr, t.cost_idr, t.margin_idr, %(b)s
            FROM clean.transactions t
            JOIN dwh.dim_customer dc ON dc.customer_id = t.customer_id
                 AND t.txn_ts::date BETWEEN dc.valid_from AND dc.valid_to
            JOIN dwh.dim_product dp ON dp.product_id = t.product_id
                 AND t.txn_ts::date BETWEEN dp.valid_from AND dp.valid_to
            JOIN dwh.dim_currency cu ON cu.currency_code = t.currency
            LEFT JOIN dwh.dim_promotion pr ON pr.start_date = t.promo_start AND pr.end_date = t.promo_end
                 AND COALESCE(pr.category, '') = COALESCE(t.promo_category, '')
                 AND COALESCE(pr.sub_category, '') = COALESCE(t.promo_sub_category, '')
            WHERE t._batch_id = %(b)s
            ON CONFLICT (invoice_id, line_no, product_id, date_key) DO UPDATE SET
                customer_key = EXCLUDED.customer_key, product_key = EXCLUDED.product_key,
                promotion_key = EXCLUDED.promotion_key, currency_key = EXCLUDED.currency_key,
                store_id = EXCLUDED.store_id, txn_time = EXCLUDED.txn_time, is_return = EXCLUDED.is_return,
                payment_method = EXCLUDED.payment_method, quantity_signed = EXCLUDED.quantity_signed,
                unit_price = EXCLUDED.unit_price, discount_reported = EXCLUDED.discount_reported,
                discount_effective = EXCLUDED.discount_effective, line_total = EXCLUDED.line_total,
                fx_rate_to_idr = EXCLUDED.fx_rate_to_idr, gross_idr = EXCLUDED.gross_idr,
                line_total_idr = EXCLUDED.line_total_idr, cost_idr = EXCLUDED.cost_idr,
                margin_idr = EXCLUDED.margin_idr, batch_id = EXCLUDED.batch_id, loaded_at = now()""", {"b": b})


# ------------------------------------------------------------------ rekonsiliasi
def reconcile(conn, b):
    with conn.cursor() as cur:
        cur.execute("""SELECT count(*), COALESCE(sum(line_total_idr),0), COALESCE(sum(margin_idr),0),
                              COALESCE(sum(quantity_signed),0) FROM clean.transactions WHERE _batch_id = %s""", (b,))
        c = cur.fetchone()
        cur.execute("""SELECT count(*), COALESCE(sum(line_total_idr),0), COALESCE(sum(margin_idr),0),
                              COALESCE(sum(quantity_signed),0) FROM dwh.fact_sales WHERE batch_id = %s""", (b,))
        d = cur.fetchone()
    record_check(conn, b, "dwh.fact_sales", "LD-01", "jumlah baris clean = dwh", c[0], abs(c[0] - d[0]))
    record_check(conn, b, "dwh.fact_sales", "LD-02", "total line_total_idr clean = dwh", c[0], int(c[1] != d[1]))
    record_check(conn, b, "dwh.fact_sales", "LD-03", "total margin_idr clean = dwh", c[0], int(c[2] != d[2]))
    record_check(conn, b, "dwh.fact_sales", "LD-04", "total quantity_signed clean = dwh", c[0], int(c[3] != d[3]))
    log.info("Rekonsiliasi OK: %s baris, net Rp %s", f"{d[0]:,}", f"{d[1]:,.0f}")


DIM_STEPS = [("dim_promotion", load_dim_promotion), ("dim_customer", load_dim_customer),
             ("dim_product", load_dim_product), ("dim_supplier", load_dim_supplier)]
FACT_STEPS = [("fact_exchange_rate", load_fact_exchange_rate), ("fact_supplier_cost", load_fact_supplier_cost),
              ("fact_sales", load_fact_sales)]


def run(batch_id: str = None, phase: str = "all", allow_empty: bool = False):
    """phase: 'dims' (dimensi saja), 'facts' (fakta + rekonsiliasi), atau 'all' (keduanya, satu transaksi).
    allow_empty: izinkan batch tanpa baris transaksi (mis. hanya kurs atau katalog yang berubah); dipakai Airflow."""
    if phase not in ("all", "dims", "facts"):
        raise ValueError("phase harus all, dims, atau facts")
    if batch_id is None:
        c = connect(autocommit=True)
        with c.cursor() as cur:
            cur.execute("SELECT batch_id FROM ops.file_registry WHERE source_name='transactions' "
                        "ORDER BY ingested_at DESC LIMIT 1")
            row = cur.fetchone()
        c.close()
        if not row:
            raise RuntimeError("Belum ada file transaksi yang dimuat.")
        batch_id = row[0]
    log.info("Load batch %s", batch_id)
    conn = connect()
    t0 = time.time()
    try:
        with conn.cursor() as cur:
            cur.execute("SET max_parallel_workers_per_gather = 0")
            cur.execute("SELECT status FROM ops.batch_control WHERE batch_id = %s", (batch_id,))
            st = cur.fetchone()
            if st and st[0] == "HELD":
                raise RuntimeError("Batch ini DITAHAN quality gate: perbaiki penyebabnya lalu jalankan ulang transform")
            cur.execute("SELECT count(*) FROM clean.transactions WHERE _batch_id = %s", (batch_id,))
            if cur.fetchone()[0] == 0:
                if not allow_empty:
                    raise RuntimeError("clean.transactions kosong untuk batch ini. Jalankan: python -m src.transform")
                log.info("Batch %s tidak memuat transaksi baru: hanya dimensi, kurs, dan biaya pemasok yang diperbarui", batch_id)
        steps = (DIM_STEPS if phase in ("all", "dims") else []) + (FACT_STEPS if phase in ("all", "facts") else [])
        for name, fn in steps:
            _step(batch_id, name, fn, conn, batch_id)
        if phase in ("all", "facts"):
            reconcile(conn, batch_id)
        conn.commit()
    except QualityHold as exc:
        conn.rollback()
        log_etl(batch_id, "load_gate", "FAILED", message=str(exc)[:500])
        finish_batch(batch_id, "HELD", str(exc)[:500])
        log.error("LOAD DIBATALKAN (tidak ada perubahan di dwh): %s", exc)
        raise
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        log_etl(batch_id, "load", "FAILED", message=str(exc)[:500])
        raise
    finally:
        conn.close()
    # statistik untuk perencana query (di luar transaksi)
    c = connect(autocommit=True)
    with c.cursor() as cur:
        for t in ("dwh.fact_sales", "dwh.dim_customer", "dwh.dim_product"):
            cur.execute(f"ANALYZE {t}")
    c.close()
    log.info("Load selesai dalam %.1f detik", time.time() - t0)
    return batch_id


if __name__ == "__main__":
    # python -m src.load [batch_id] [--phase=dims|facts|all]
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    ph = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--phase=")), "all")
    run(args[0] if args else None, phase=ph)
