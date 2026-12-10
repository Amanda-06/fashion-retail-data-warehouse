"""Transform: raw -> staging (bertipe) -> clean (tervalidasi + diperkaya), dengan quality gate.

Jalankan:  python -m src.transform [batch_id]
Tanpa batch_id = batch ingestion terbaru yang berstatus SUCCESS.
Kode aturan (TC/TV/TS/TI/TE/TR) mengikuti katalog aturan transformasi.
Dimensi (customers, products, dst.) dibangun dari seluruh raw (versi terbaru per kunci);
transaksi hanya dari baris raw milik batch ini.
"""
import sys
import time
from datetime import date
from pathlib import Path

from src import config
from src.db import connect, finish_batch, log_etl
from src.logger import get_logger
from src.reference import load_city_map
from src.quality import QualityHold, apply_rule, record, record_check

log = get_logger("transform")

REF_DATE = date(2025, 3, 18)          # tanggal acuan (akhir data): usia, RFM, kurs biaya pemasok
CURRENCIES = ("USD", "EUR", "CNY", "GBP")


def _exec(cur, sql, params=None):
    cur.execute(sql, params or {})
    return cur.rowcount


# --------------------------------------------------------------------------- dimensi / referensi
def build_fx(conn, b):
    with conn.cursor() as cur:
        _exec(cur, "TRUNCATE staging.fx_rates")
        _exec(cur, """
            INSERT INTO staging.fx_rates (rate_date, base_currency, quote_currency, rate, _batch_id, _source_file)
            SELECT DISTINCT ON (ops.try_date(rate_date), upper(btrim(base_currency)))
                   ops.try_date(rate_date), upper(btrim(base_currency)), upper(btrim(quote_currency)),
                   ops.try_numeric(rate, 1e10), _batch_id, _source_file
            FROM raw.fx_rates
            WHERE ops.try_date(rate_date) IS NOT NULL AND btrim(base_currency) <> ''
            ORDER BY ops.try_date(rate_date), upper(btrim(base_currency)), _loaded_at DESC""")
        cur.execute("SELECT count(*) FROM raw.fx_rates")
        n_raw = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM staging.fx_rates")
        record_check(conn, b, "staging.fx_rates", "TV-12a", "baris kurs punya tanggal & mata uang valid, unik",
                     n_raw, n_raw - cur.fetchone()[0])
    apply_rule(conn, b, "staging.fx_rates", "TV-12b",
               "rate > 0, quote = IDR, base salah satu dari USD/EUR/CNY/GBP",
               "t.rate IS NULL OR t.rate <= 0 OR t.quote_currency <> 'IDR' "
               "OR t.base_currency NOT IN ('USD','EUR','CNY','GBP')", hold_always=True)
    with conn.cursor() as cur:
        # jarak antar tanggal kurs tidak boleh > 5 hari (kalau lebih, kurs "terbawa" terlalu jauh)
        cur.execute("""SELECT count(*) FROM (
                         SELECT base_currency, rate_date - lag(rate_date) OVER (PARTITION BY base_currency
                                ORDER BY rate_date) AS gap FROM staging.fx_rates) g WHERE gap > 5""")
        gaps = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM staging.fx_rates")
        record_check(conn, b, "staging.fx_rates", "TV-12c", "jarak antar tanggal kurs <= 5 hari",
                     cur.fetchone()[0], gaps)
        _exec(cur, "TRUNCATE clean.fx_rates_daily")
        _exec(cur, """
            INSERT INTO clean.fx_rates_daily (rate_date, currency, rate_to_idr, is_carried_forward,
                                              source_rate_date, _batch_id)
            SELECT d::date, c.base_currency, r.rate, r.rate_date <> d::date, r.rate_date, %(b)s
            FROM (SELECT base_currency, min(rate_date) mn, max(rate_date) mx
                  FROM staging.fx_rates GROUP BY 1) c
            CROSS JOIN LATERAL generate_series(c.mn, c.mx, interval '1 day') d
            CROSS JOIN LATERAL (SELECT rate, rate_date FROM staging.fx_rates s
                                WHERE s.base_currency = c.base_currency AND s.rate_date <= d::date
                                ORDER BY s.rate_date DESC LIMIT 1) r""", {"b": b})


def build_customers(conn, b):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM raw.customers")
        n_raw = cur.fetchone()[0]
        _exec(cur, "TRUNCATE staging.customers")
        _exec(cur, """
            INSERT INTO staging.customers (customer_id, gender, birth_date, city, country, _batch_id, _source_file)
            SELECT DISTINCT ON (ops.try_int(customer_id, 1, 9000000000000000000))
                   ops.try_int(customer_id, 1, 9000000000000000000),
                   CASE WHEN length(btrim(gender)) = 1 THEN upper(btrim(gender)) END,
                   ops.try_date(date_of_birth), btrim(city), btrim(country), _batch_id, _source_file
            FROM raw.customers
            WHERE ops.try_int(customer_id, 1, 9000000000000000000) IS NOT NULL
            ORDER BY ops.try_int(customer_id, 1, 9000000000000000000), _loaded_at DESC""")
        cur.execute("SELECT count(*) FROM staging.customers")
        record_check(conn, b, "staging.customers", "TV-08a", "customer_id valid dan unik",
                     n_raw, n_raw - cur.fetchone()[0], hold_always=False, info=True)
    ref = REF_DATE.isoformat()
    apply_rule(conn, b, "staging.customers", "TV-08b", "gender M/F/D",
               "t.gender IS NULL OR t.gender NOT IN ('M','F','D')")
    apply_rule(conn, b, "staging.customers", "TV-08c", "tanggal lahir valid, usia 18-90 pada tanggal acuan",
               f"t.birth_date IS NULL OR date_part('year', age(DATE '{ref}', t.birth_date)) NOT BETWEEN 18 AND 90")
    apply_rule(conn, b, "staging.customers", "TV-08d", "negara termasuk pemetaan ref.country_map",
               "t.country IS NULL OR NOT EXISTS (SELECT 1 FROM ref.country_map m WHERE m.source_country = t.country)")
    with conn.cursor() as cur:
        _exec(cur, "TRUNCATE clean.customers")
        _exec(cur, f"""
            INSERT INTO clean.customers (customer_id, gender, birth_date, age_at_ref, age_group, city,
                                         city_original, country, _batch_id, _source_file)
            SELECT s.customer_id, s.gender, s.birth_date, a.age::smallint,
                   CASE WHEN a.age < 25 THEN '18-24' WHEN a.age < 35 THEN '25-34' WHEN a.age < 45 THEN '35-44'
                        WHEN a.age < 55 THEN '45-54' WHEN a.age < 65 THEN '55-64' ELSE '65+' END,
                   COALESCE(cm.city_en, s.city), s.city, m.country_en, s._batch_id, s._source_file
            FROM staging.customers s
            JOIN ref.country_map m ON m.source_country = s.country
            LEFT JOIN ref.city_map cm ON cm.source_country = s.country AND cm.source_city = s.city
            CROSS JOIN LATERAL (SELECT date_part('year', age(DATE '{ref}', s.birth_date))::int AS age) a""")
        # TS-03 informasi: kota non-Latin yang belum ada di ref.city_map
        cur.execute("SELECT count(*) FROM clean.customers WHERE city_original = city AND city ~ '[^\\x01-\\x7F]'")
        unmapped = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM clean.customers")
        n_clean = cur.fetchone()[0]
    record(b, "clean.customers", "TS-03", "INFO: kota non-Latin belum ada di ref.city_map", n_clean, unmapped, "PASS")


def build_products(conn, b):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM raw.products")
        n_raw = cur.fetchone()[0]
        _exec(cur, "TRUNCATE staging.products")
        _exec(cur, """
            INSERT INTO staging.products (product_id, category, sub_category, description_en, color,
                                          size_options, production_cost_usd, _batch_id, _source_file)
            SELECT DISTINCT ON (ops.try_int(product_id))
                   ops.try_int(product_id), btrim(category), btrim(sub_category), btrim(description_en),
                   COALESCE(NULLIF(btrim(color), ''), 'Tidak diketahui'), NULLIF(btrim(sizes), ''),
                   ops.try_numeric(production_cost, 1e8), _batch_id, _source_file
            FROM raw.products WHERE ops.try_int(product_id) IS NOT NULL
            ORDER BY ops.try_int(product_id), _loaded_at DESC""")
        cur.execute("SELECT count(*) FROM staging.products")
        record_check(conn, b, "staging.products", "TV-09a", "product_id valid dan unik",
                     n_raw, n_raw - cur.fetchone()[0], hold_always=False, info=True)
    apply_rule(conn, b, "staging.products", "TV-09b", "kategori Feminine/Masculine/Children, production_cost > 0",
               "t.category NOT IN ('Feminine','Masculine','Children') OR t.category IS NULL "
               "OR t.production_cost_usd IS NULL OR t.production_cost_usd <= 0")
    with conn.cursor() as cur:
        _exec(cur, "TRUNCATE clean.products")
        _exec(cur, "INSERT INTO clean.products SELECT * FROM staging.products")


def build_discounts(conn, b):
    with conn.cursor() as cur:
        _exec(cur, "TRUNCATE staging.discounts")
        _exec(cur, """
            INSERT INTO staging.discounts (start_date, end_date, discount_rate, description, category,
                                           sub_category, _batch_id, _source_file)
            SELECT ops.try_date(start_date), ops.try_date(end_date), ops.try_numeric(discount, 100),
                   btrim(description), NULLIF(btrim(category), ''), NULLIF(btrim(sub_category), ''),
                   _batch_id, _source_file
            FROM raw.discounts""")
    apply_rule(conn, b, "staging.discounts", "TV-10a", "tanggal valid, start <= end, diskon 0-1",
               "t.start_date IS NULL OR t.end_date IS NULL OR t.start_date > t.end_date "
               "OR t.discount_rate IS NULL OR t.discount_rate < 0 OR t.discount_rate > 1")
    apply_rule(conn, b, "staging.discounts", "TV-10b", "pasangan kategori-subkategori ada di katalog produk",
               "t.category IS NOT NULL AND NOT EXISTS (SELECT 1 FROM clean.products p "
               "WHERE p.category = t.category AND p.sub_category = t.sub_category)")
    with conn.cursor() as cur:
        _exec(cur, "TRUNCATE clean.discounts")
        _exec(cur, "INSERT INTO clean.discounts SELECT * FROM staging.discounts")


def build_vendor(conn, b):
    with conn.cursor() as cur:
        _exec(cur, "TRUNCATE staging.vendor_products")
        _exec(cur, """
            INSERT INTO staging.vendor_products (vendor_product_id, product_name, gender, selling_price_usd,
                                                 weight_kg, _batch_id, _source_file)
            SELECT DISTINCT ON (btrim(product_id)) btrim(product_id), btrim(name),
                   CASE upper(btrim(gender)) WHEN 'M' THEN 'Masculine' WHEN 'F' THEN 'Feminine'
                        WHEN 'U' THEN 'Unisex' END,
                   ops.try_numeric(selling_price, 1e7), ops.try_numeric(weight_kg, 1e3), _batch_id, _source_file
            FROM raw.vendor_products WHERE btrim(product_id) <> ''
            ORDER BY btrim(product_id), _loaded_at DESC""")
        _exec(cur, "TRUNCATE staging.vendor_production_costs")
        _exec(cur, """
            INSERT INTO staging.vendor_production_costs (factory_id, vendor_product_id, cost_usd, _batch_id, _source_file)
            SELECT btrim(factory_id), btrim(product_id), ops.try_numeric(manufac_cost, 1e6), _batch_id, _source_file
            FROM raw.vendor_production_costs WHERE btrim(factory_id) <> '' AND btrim(product_id) <> ''""")
    apply_rule(conn, b, "staging.vendor_products", "TV-11a", "harga jual pemasok > 0, gender M/F/U",
               "t.selling_price_usd IS NULL OR t.selling_price_usd <= 0 OR t.gender IS NULL")
    apply_rule(conn, b, "staging.vendor_production_costs", "TV-11b",
               "biaya pabrik angka valid > 0 (TS-08: tolak format titik ganda), produk ada di katalog "
               "pemasok, biaya < harga jual",
               "t.cost_usd IS NULL OR t.cost_usd <= 0 OR NOT EXISTS (SELECT 1 FROM staging.vendor_products v "
               "WHERE v.vendor_product_id = t.vendor_product_id AND t.cost_usd < v.selling_price_usd)")
    with conn.cursor() as cur:
        _exec(cur, "TRUNCATE clean.vendor_products")
        _exec(cur, "INSERT INTO clean.vendor_products SELECT * FROM staging.vendor_products")
        _exec(cur, "TRUNCATE clean.vendor_production_costs")
        _exec(cur, "INSERT INTO clean.vendor_production_costs SELECT * FROM staging.vendor_production_costs")


# --------------------------------------------------------------------------- transaksi
def build_transactions(conn, b):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM raw.transactions WHERE _batch_id = %s", (b,))
        n_raw = cur.fetchone()[0]
        if n_raw == 0:
            log.info("Tidak ada baris transaksi baru pada batch %s: lewati", b)
            log_etl(b, "transform_transactions", "SKIPPED", message="tidak ada baris raw baru")
            return
        _exec(cur, "TRUNCATE staging.transactions")
        # TC-01: baris duplikat persis dibuang lewat GROUP BY semua kolom sumber.
        # TC-02/04: teks dirapikan, Color/Size kosong -> 'Tidak diketahui'.
        # TC-03: kolom yang tidak dipakai (employee, symbol, sku, invoice_total) tidak dibawa ke staging.
        _exec(cur, """
            INSERT INTO staging.transactions (invoice_id, line_no, customer_id, product_id, size, color,
                   unit_price, quantity, txn_ts, discount_reported, line_total, store_id, currency,
                   transaction_type, payment_method, _batch_id, _source_file)
            SELECT btrim(invoice_id), ops.try_int(line, -32768, 32767), ops.try_int(customer_id, 1, 9000000000000000000),
                   ops.try_int(product_id), COALESCE(NULLIF(btrim(size), ''), 'Tidak diketahui'),
                   COALESCE(NULLIF(btrim(color), ''), 'Tidak diketahui'),
                   ops.try_numeric(unit_price, 1e8), ops.try_int(quantity, -32768, 32767), ops.try_ts(txn_date),
                   ops.try_numeric(discount, 100), ops.try_numeric(line_total, 1e10),
                   ops.try_int(store_id, -32768, 32767), upper(btrim(currency)), btrim(transaction_type),
                   btrim(payment_method), %(b)s, min(_source_file)
            FROM raw.transactions
            WHERE _batch_id = %(b)s AND btrim(invoice_id) <> ''
            GROUP BY invoice_id, line, customer_id, product_id, size, color, unit_price, quantity, txn_date,
                     discount, line_total, store_id, employee_id, currency, currency_symbol, sku,
                     transaction_type, payment_method, invoice_total""", {"b": b})
        cur.execute("SELECT count(*) FROM staging.transactions")
        n_stage = cur.fetchone()[0]
        record_check(conn, b, "staging.transactions", "TC-01", "baris duplikat persis dibuang (raw vs staging)",
                     n_raw, n_raw - n_stage, hold_always=False, info=True)

    R = "staging.transactions"
    apply_rule(conn, b, R, "TV-01", "tanggal valid dan tidak di masa depan",
               "t.txn_ts IS NULL OR t.txn_ts > now()")
    apply_rule(conn, b, R, "TV-02", "kunci baris, quantity > 0, unit_price > 0, line_total angka valid",
               "t.line_no IS NULL OR t.customer_id IS NULL OR t.product_id IS NULL OR t.quantity IS NULL "
               "OR t.quantity <= 0 OR t.unit_price IS NULL OR t.unit_price <= 0 OR t.line_total IS NULL")
    apply_rule(conn, b, R, "TV-06", "currency, payment_method, transaction_type, store_id (1-35) valid",
               "t.currency NOT IN ('USD','EUR','CNY','GBP') OR t.payment_method NOT IN ('Cash','Credit Card') "
               "OR t.transaction_type NOT IN ('Sale','Return') OR t.store_id IS NULL OR t.store_id NOT BETWEEN 1 AND 35")
    apply_rule(conn, b, R, "TV-07", "tanda angka dan awalan invoice (Sale: INV- & positif, Return: RET- & negatif)",
               "(t.transaction_type = 'Sale' AND (t.line_total <= 0 OR left(t.invoice_id, 4) <> 'INV-')) "
               "OR (t.transaction_type = 'Return' AND (t.line_total >= 0 OR left(t.invoice_id, 4) <> 'RET-'))")
    apply_rule(conn, b, R, "TV-05a", "diskon bernilai 0-1",
               "t.discount_reported IS NULL OR t.discount_reported < 0 OR t.discount_reported > 1")
    apply_rule(conn, b, R, "TV-03", "Sale: line_total = harga x jumlah x (1 - diskon) +-0,01; "
               "Return: |line_total| <= harga x jumlah",
               "(t.transaction_type = 'Sale' AND abs(t.line_total - t.unit_price * t.quantity * (1 - t.discount_reported)) > 0.011) "
               "OR (t.transaction_type = 'Return' AND abs(t.line_total) > t.unit_price * t.quantity + 0.01)")
    apply_rule(conn, b, R, "TV-04a", "customer_id ada di customers",
               "NOT EXISTS (SELECT 1 FROM clean.customers c WHERE c.customer_id = t.customer_id)")
    apply_rule(conn, b, R, "TV-04b", "product_id ada di products",
               "NOT EXISTS (SELECT 1 FROM clean.products p WHERE p.product_id = t.product_id)")
    apply_rule(conn, b, R, "TC-05", "kunci invoice+line+produk unik (simpan baris pertama menurut urutan tetap, sisanya karantina)",
               "t.ctid IN (SELECT ctid FROM (SELECT ctid, row_number() OVER (PARTITION BY invoice_id, line_no, "
               "product_id ORDER BY txn_ts, store_id, customer_id, unit_price, quantity, line_total, payment_method, "
               "currency, size, color, discount_reported, transaction_type) rn FROM staging.transactions) x WHERE rn > 1)")

    usd = "USD"
    with conn.cursor() as cur:
        _exec(cur, "DELETE FROM clean.transactions WHERE _batch_id = %s", (b,))
        # TI-01/02 gabung pelanggan & produk, TI-03 promo (hanya Sale), TI-04 kurs pada/sebelum tanggal,
        # TE-04/05 rupiah, biaya, margin, TR-01/02 aturan Return.
        _exec(cur, """
            INSERT INTO clean.transactions
              (invoice_id, line_no, customer_id, product_id, size, color, unit_price, quantity, quantity_signed,
               txn_ts, date_key, txn_time, store_id, currency, transaction_type, is_return, payment_method,
               discount_reported, discount_effective, line_total, category, sub_category,
               promo_start, promo_end, promo_category, promo_sub_category, promo_discount,
               fx_rate_to_idr, gross_idr, line_total_idr, cost_usd, cost_idr, margin_idr,
               _batch_id, _source_file)
            SELECT s.invoice_id, s.line_no, s.customer_id, s.product_id, s.size, s.color, s.unit_price, s.quantity,
                   CASE WHEN s.transaction_type = 'Return' THEN -s.quantity ELSE s.quantity END,
                   s.txn_ts, to_char(s.txn_ts, 'YYYYMMDD')::int, s.txn_ts::time, s.store_id, s.currency,
                   s.transaction_type, s.transaction_type = 'Return', s.payment_method,
                   s.discount_reported,
                   round(1 - abs(s.line_total) / (s.unit_price * s.quantity), 4),
                   s.line_total, p.category, p.sub_category,
                   pr.start_date, pr.end_date, pr.category, pr.sub_category, pr.discount_rate,
                   f.rate_to_idr,
                   round(s.unit_price * CASE WHEN s.transaction_type = 'Return' THEN -s.quantity ELSE s.quantity END * f.rate_to_idr, 2),
                   round(s.line_total * f.rate_to_idr, 2),
                   round(p.production_cost_usd * CASE WHEN s.transaction_type = 'Return' THEN -s.quantity ELSE s.quantity END, 4),
                   round(p.production_cost_usd * CASE WHEN s.transaction_type = 'Return' THEN -s.quantity ELSE s.quantity END * fu.rate_to_idr, 2),
                   round(s.line_total * f.rate_to_idr
                         - p.production_cost_usd * CASE WHEN s.transaction_type = 'Return' THEN -s.quantity ELSE s.quantity END * fu.rate_to_idr, 2),
                   s._batch_id, s._source_file
            FROM staging.transactions s
            JOIN clean.products p ON p.product_id = s.product_id
            LEFT JOIN LATERAL (
                SELECT d.start_date, d.end_date, d.category, d.sub_category, d.discount_rate
                FROM clean.discounts d
                WHERE s.transaction_type = 'Sale' AND s.txn_ts::date BETWEEN d.start_date AND d.end_date
                  AND (d.category IS NULL OR (d.category = p.category AND d.sub_category = p.sub_category))
                ORDER BY (d.discount_rate = s.discount_reported) DESC, d.discount_rate DESC LIMIT 1) pr ON true
            LEFT JOIN clean.fx_rates_daily f  ON f.currency = s.currency AND f.rate_date = s.txn_ts::date
            LEFT JOIN clean.fx_rates_daily fu ON fu.currency = %(usd)s     AND fu.rate_date = s.txn_ts::date""",
              {"usd": usd})
        cur.execute("SELECT count(*) FROM clean.transactions WHERE _batch_id = %s", (b,))
        n_clean = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM ops.quarantine WHERE batch_id = %s AND table_name = 'staging.transactions'", (b,))
        n_quar = cur.fetchone()[0]
        record_check(conn, b, "clean.transactions", "RC-01",
                     "rekonsiliasi: staging = clean + karantina", n_stage, n_stage - n_clean - n_quar)

    C = "clean.transactions"
    apply_rule(conn, b, C, "TV-12d", "setiap transaksi punya kurs mata uang & kurs USD pada/sebelum tanggalnya",
               "t.fx_rate_to_idr IS NULL OR t.cost_idr IS NULL", hold_always=True)
    apply_rule(conn, b, C, "TV-05b", "Sale berdiskon harus cocok dengan promo di tabel discounts",
               "t.transaction_type = 'Sale' AND t.discount_reported > 0 "
               "AND t.promo_discount IS DISTINCT FROM t.discount_reported")
    with conn.cursor() as cur:
        # TR-04: informasi apakah jam Return selalu 00:00 (menentukan boleh/tidaknya analisis per jam)
        cur.execute("""SELECT count(*) FILTER (WHERE txn_time <> '00:00'), count(*) FROM clean.transactions
                       WHERE is_return AND _batch_id = %s""", (b,))
        nz, nret = cur.fetchone()
        record(b, C, "TR-04", "INFO: Return dengan jam bukan 00:00 (0 = jam Return tidak bisa dipercaya)",
               nret, nz, "PASS")


# --------------------------------------------------------------------------- orkestrasi
def _done_steps(batch_id):
    c = connect(autocommit=True)
    with c.cursor() as cur:
        cur.execute("SELECT task_name FROM ops.etl_log WHERE batch_id=%s AND status='SUCCESS' "
                    "AND task_name LIKE 'transform_%%'", (batch_id,))
        names = {r[0][len('transform_'):] for r in cur.fetchall()}
    c.close()
    return names


def run(batch_id: str = None, resume: bool = False, only=None):
    if batch_id is None:
        # batch yang memuat file transaksi terakhir (bukan sekadar batch terbaru: menjalankan ingest ulang
        # menghasilkan batch baru yang semua file-nya dilewati, dan tidak membawa baris transaksi baru)
        c = connect(autocommit=True)
        with c.cursor() as cur:
            cur.execute("SELECT batch_id FROM ops.file_registry WHERE source_name='transactions' "
                        "ORDER BY ingested_at DESC LIMIT 1")
            row = cur.fetchone()
        c.close()
        if not row:
            raise RuntimeError("Belum ada file transaksi yang dimuat. Jalankan: python -m src.ingest")
        batch_id = row[0]
    log.info("Transform batch %s", batch_id)

    conn = connect()
    t0 = time.time()
    try:
        with conn.cursor() as cur:
            # query paralel memakai shared memory; di Docker jatahnya kecil (64 MB) -> matikan paralel
            cur.execute("SET max_parallel_workers_per_gather = 0")
            cur.execute((Path(__file__).resolve().parent.parent / "sql" / "transform" / "00_functions.sql").read_text(encoding="utf-8"))
        load_city_map(conn)
        if not resume and not only:
            with conn.cursor() as cur:   # proses ulang batch yang sama: karantina lama diganti
                cur.execute("DELETE FROM ops.quarantine WHERE batch_id = %s", (batch_id,))
        steps = [("fx", build_fx), ("customers", build_customers), ("products", build_products),
                 ("discounts", build_discounts), ("vendor", build_vendor), ("transactions", build_transactions)]
        conn.commit()   # fungsi bantu + peta kota + karantina lama tersimpan
        done = _done_steps(batch_id) if resume else set()
        for name, fn in steps:
            if only and name not in only:
                continue
            if name in done and not only:
                log.info("Tahap %s sudah selesai pada run sebelumnya: dilewati (--resume)", name)
                continue
            s = time.time()
            log_etl(batch_id, f"transform_{name}", "STARTED")
            fn(conn, batch_id)
            conn.commit()   # tiap tahap disimpan sendiri; kegagalan di tahap berikutnya tidak mengulang dari awal
            log_etl(batch_id, f"transform_{name}", "SUCCESS", duration_seconds=round(time.time() - s, 2))
    except QualityHold as exc:
        conn.rollback()
        log_etl(batch_id, "quality_gate", "FAILED", message=str(exc)[:500])
        finish_batch(batch_id, "HELD", str(exc)[:500])
        log.error("BATCH DITAHAN: %s", exc)
        raise
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        log_etl(batch_id, "transform", "FAILED", message=str(exc)[:500])
        raise
    finally:
        conn.close()
    finish_batch(batch_id, "SUCCESS")     # batch yang sempat ditahan dibuka lagi setelah transform sukses
    log.info("Transform selesai dalam %.1f detik", time.time() - t0)
    return batch_id


if __name__ == "__main__":
    # --resume : lewati tahap yang sudah selesai | --only=customers,fx : jalankan tahap tertentu saja
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    only = next((a.split("=", 1)[1].split(",") for a in sys.argv[1:] if a.startswith("--only=")), None)
    run(args[0] if args else None, resume="--resume" in sys.argv, only=only)
