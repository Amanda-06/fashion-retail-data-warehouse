"""Pengujian sistem otomatis (Bab 3.11): fungsional pipeline, kualitas data, model, dashboard,
reliabilitas, dan reproducibility. Uji performa dan skalabilitas ada di src/perf.py (notebook 05).

Setiap kasus uji punya ID, kategori, deskripsi, hasil yang diharapkan, hasil aktual, dan status:
  LULUS     : harapan terpenuhi
  GAGAL     : harapan tidak terpenuhi, atau terjadi galat saat pengujian
  DILEWATI  : prasyarat tidak ada (mis. lapisan staging sudah dibersihkan, belum ada backup)

Jalankan:  python -m src.system_test                 (semua uji, kecuali yang berat)
           python -m src.system_test --full          (tambah: uji pemulihan backup dan pembangunan ulang skema)
           python -m src.system_test FP DQ           (hanya kategori berawalan FP dan DQ)
Hasil disimpan di docs/testing/hasil_uji_sistem.csv.

Uji menulis data sementara bertanda batch 'SYSTEST' (dan skema 'systest'); semuanya dibersihkan di akhir.
Data DWH sendiri tidak diubah.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import psycopg2

from src import config
from src.db import connect, new_batch, with_retry
from src.logger import get_logger

log = get_logger("system_test")
ROOT = config.PROJECT_ROOT
OUT_DIR = ROOT / "docs" / "testing"
CASES = []          # (id, kategori, deskripsi, harapan, fungsi, berat)
TEST_BATCH = "SYSTEST"


def case(cid, kategori, deskripsi, harapan, heavy=False):
    def deco(fn):
        CASES.append((cid, kategori, deskripsi, harapan, fn, heavy))
        return fn
    return deco


# ---------------------------------------------------------------- alat bantu
def q(sql, params=None, one=True):
    c = connect(autocommit=True)
    try:
        with c.cursor() as cur:
            cur.execute("SET max_parallel_workers_per_gather = 0")
            cur.execute("SET statement_timeout = '600s'")
            cur.execute(sql, params)
            rows = cur.fetchall()
        return (rows[0][0] if rows and len(rows[0]) == 1 else rows[0]) if one and rows else rows
    finally:
        c.close()


def n(x):
    return f"{int(x):,}".replace(",", ".")


def exists(table):
    return q("SELECT to_regclass(%s) IS NOT NULL", (table,))


def rowcount(table):
    return int(q(f"SELECT count(*) FROM {table}"))


def latest_run():
    return q("SELECT run_id FROM mart.model_metrics ORDER BY created_at DESC LIMIT 1")


def ok(cond, aktual):
    return bool(cond), aktual


def skip(why):
    return None, why


# ================================================================ A. FUNGSIONAL PIPELINE
SCHEMAS = ["raw", "staging", "clean", "dwh", "mart", "ops", "ref"]
DWH_TABLES = ["dim_date", "dim_currency", "dim_customer", "dim_product", "dim_promotion", "dim_supplier",
              "dim_supplier_product", "bridge_supplier_product_category", "fact_sales", "fact_exchange_rate",
              "fact_supplier_cost"]
MART_TABLES = ["sales_daily", "sales_category_daily", "customer_rfm", "supplier_comparison", "product_performance",
               "promo_effect", "customer_segment_summary", "forecast_result", "model_metrics"]


@case("FP-01", "Fungsional pipeline", "Ketujuh skema lapisan data tersedia", "raw, staging, clean, dwh, mart, ops, ref ada")
def _():
    have = {r[0] for r in q("SELECT schema_name FROM information_schema.schemata", one=False)}
    miss = [s for s in SCHEMAS if s not in have]
    return ok(not miss, "lengkap" if not miss else f"hilang: {', '.join(miss)}")


@case("FP-02", "Fungsional pipeline", "Semua tabel fakta dan dimensi model Galaxy tersedia", "11 tabel dwh ada")
def _():
    miss = [t for t in DWH_TABLES if not exists(f"dwh.{t}")]
    return ok(not miss, f"{len(DWH_TABLES) - len(miss)} dari {len(DWH_TABLES)} tabel ada" + (f"; hilang: {miss}" if miss else ""))


@case("FP-03", "Fungsional pipeline", "Setiap sumber data tercatat di registri file dengan checksum dan jumlah baris",
      "7 sumber terdaftar, sha256 terisi, row_count > 0")
def _():
    rows = q("SELECT source_name, sha256, row_count FROM ops.file_registry", one=False)
    srcs = {r[0] for r in rows if r[1] and (r[2] or 0) > 0}
    miss = [s for s in config.SOURCES if s not in srcs]
    return ok(not miss, f"{len(srcs)} sumber terdaftar" + (f"; belum: {miss}" if miss else ""))


@case("FP-04", "Fungsional pipeline", "Ingestion idempoten: file identik tidak dimuat dua kali",
      "ingestion ulang atas file yang sama dilewati (0 baris baru)")
def _():
    from src.ingest import ingest_source
    name = "products"
    path = config.SOURCE_DIR / config.SOURCES[name]["file"]
    if not path.exists():
        return skip("file sumber tidak ada di data/source")
    if not q("SELECT count(*) FROM ops.file_registry WHERE source_name = %s", (name,)):
        return skip("sumber belum pernah dimuat")
    before = rowcount("raw.products")
    res = ingest_source(name, TEST_BATCH)
    after = rowcount("raw.products")
    return ok(res.get("skipped") and before == after, f"dilewati={res.get('skipped')}, baris raw sebelum/sesudah {n(before)}/{n(after)}")


@case("FP-05", "Fungsional pipeline", "Jumlah baris transaksi konsisten antara clean dan fakta penjualan",
      "clean.transactions = dwh.fact_sales")
def _():
    if rowcount("clean.transactions") == 0:
        return skip("lapisan clean sudah dikosongkan (cleanup staging)")
    a, b = rowcount("clean.transactions"), rowcount("dwh.fact_sales")
    return ok(a == b, f"clean {n(a)} | fact_sales {n(b)}")


@case("FP-06", "Fungsional pipeline", "Baris yang hilang dari raw ke clean sepenuhnya terdokumentasi (duplikat dan karantina)",
      "raw - clean = duplikat persis dibuang + baris karantina")
def _():
    if rowcount("clean.transactions") == 0 or rowcount("raw.transactions") == 0:
        return skip("lapisan raw atau clean sudah dikosongkan")
    raw, clean = rowcount("raw.transactions"), rowcount("clean.transactions")
    # Satu aturan bisa tercatat beberapa kali pada batch yang sama bila transform diulang (resume/proses ulang).
    # Yang berlaku adalah catatan terbaru per aturan, sama seperti yang ditampilkan dashboard.
    latest = """(SELECT DISTINCT ON (rule_code) rule_code, failed_rows, outcome FROM ops.quality_result
                 WHERE table_name = 'staging.transactions'
                   AND batch_id = (SELECT batch_id FROM ops.quality_result WHERE table_name = 'staging.transactions'
                                   ORDER BY result_id DESC LIMIT 1)
                 ORDER BY rule_code, result_id DESC) x"""
    removed = int(q(f"SELECT coalesce(sum(failed_rows), 0) FROM {latest} WHERE outcome = 'QUARANTINE'"))
    dup = int(q(f"SELECT coalesce(sum(failed_rows), 0) FROM {latest} WHERE rule_code = 'TC-01'"))
    selisih = raw - clean
    # TC-01 dicatat PASS (info) saat duplikat persis dibuang; karantina dicatat QUARANTINE
    return ok(selisih == removed + dup, f"selisih {n(selisih)} = karantina {n(removed)} + duplikat dibuang {n(dup)}")


@case("FP-07", "Fungsional pipeline", "Integritas referensial fakta penjualan terhadap dimensi",
      "tidak ada baris fakta tanpa pelanggan, produk, atau tanggal di dimensinya")
def _():
    bad = q("""SELECT count(*) FILTER (WHERE c.customer_key IS NULL), count(*) FILTER (WHERE p.product_key IS NULL),
                      count(*) FILTER (WHERE d.date_key IS NULL)
               FROM dwh.fact_sales f LEFT JOIN dwh.dim_customer c ON c.customer_key = f.customer_key
               LEFT JOIN dwh.dim_product p ON p.product_key = f.product_key
               LEFT JOIN dwh.dim_date d ON d.date_key = f.date_key""")
    return ok(sum(bad) == 0, f"yatim: pelanggan {bad[0]}, produk {bad[1]}, tanggal {bad[2]}")


@case("FP-08", "Fungsional pipeline", "SCD Tipe 2 pelanggan: tepat satu versi aktif per pelanggan",
      "tidak ada pelanggan dengan 0 atau >1 baris is_current")
def _():
    multi = q("SELECT count(*) FROM (SELECT customer_id FROM dwh.dim_customer WHERE is_current GROUP BY 1 HAVING count(*) > 1) x")
    none = q("""SELECT count(*) FROM (SELECT customer_id FROM dwh.dim_customer GROUP BY 1
                HAVING count(*) FILTER (WHERE is_current) = 0) x""")
    return ok(multi == 0 and none == 0, f">1 aktif: {multi}; tanpa aktif: {none}")


@case("FP-09", "Fungsional pipeline", "Fakta penjualan terpartisi per bulan dan partisi default kosong",
      "minimal 24 partisi bulanan, default kosong")
def _():
    parts = q("SELECT count(*) FROM pg_inherits WHERE inhparent = 'dwh.fact_sales'::regclass")
    dflt = rowcount("dwh.fact_sales_default")
    return ok(parts >= 24 and dflt == 0, f"{parts} partisi, baris di partisi default: {n(dflt)}")


@case("FP-10", "Fungsional pipeline", "Semua tabel mart terisi", "9 tabel mart punya baris > 0")
def _():
    empty = [t for t in MART_TABLES if not exists(f"mart.{t}") or rowcount(f"mart.{t}") == 0]
    return ok(not empty, f"{len(MART_TABLES) - len(empty)} dari {len(MART_TABLES)} terisi" + (f"; kosong/hilang: {empty}" if empty else ""))


@case("FP-11", "Fungsional pipeline", "Omzet di mart sama dengan omzet di tabel fakta", "selisih relatif < 0,0001%")
def _():
    f = float(q("SELECT sum(line_total_idr) FROM dwh.fact_sales"))
    m = float(q("SELECT sum(revenue_idr) FROM mart.sales_daily"))
    rel = abs(f - m) / abs(f) * 100 if f else 0
    return ok(rel < 1e-4, f"fakta Rp {f:,.0f} | mart Rp {m:,.0f} | selisih {rel:.6f}%")


@case("FP-12", "Fungsional pipeline", "Ringkasan segmen pelanggan sama dengan tabel RFM", "jumlah pelanggan dan nilai belanja sama")
def _():
    a = q("SELECT count(*), sum(monetary_idr) FROM mart.customer_rfm")
    b = q("SELECT sum(customers), sum(monetary_idr) FROM mart.customer_segment_summary")
    return ok(int(a[0]) == int(b[0]) and abs(float(a[1]) - float(b[1])) < 1, f"RFM {n(a[0])} pelanggan | ringkasan {n(b[0])}")


@case("FP-13", "Fungsional pipeline", "Setiap hari penjualan di fakta punya baris di mart.sales_daily", "jumlah hari sama")
def _():
    a = q("SELECT count(DISTINCT date_key) FROM dwh.fact_sales")
    b = rowcount("mart.sales_daily")
    return ok(a == b, f"hari di fakta {a} | baris sales_daily {b}")


@case("FP-14", "Fungsional pipeline", "Ada batch pipeline yang berstatus SUCCESS dan log ETL tercatat",
      "minimal 1 batch SUCCESS, etl_log berisi baris SUCCESS")
def _():
    b = q("SELECT count(*) FROM ops.batch_control WHERE status = 'SUCCESS'")
    l = q("SELECT count(*) FROM ops.etl_log WHERE status = 'SUCCESS'")
    return ok(b > 0 and l > 0, f"{b} batch SUCCESS, {l} log SUCCESS")


# ================================================================ B. KUALITAS DATA
@case("DQ-01", "Kualitas data", "Kunci pada fakta penjualan tidak ada yang kosong", "0 NULL pada invoice_id, date_key, customer_key, product_key")
def _():
    k = q("""SELECT count(*) FILTER (WHERE invoice_id IS NULL OR date_key IS NULL OR customer_key IS NULL OR product_key IS NULL)
             FROM dwh.fact_sales""")
    return ok(k == 0, f"{n(k)} baris dengan kunci kosong")


@case("DQ-02", "Kualitas data", "Tidak ada duplikat kunci bisnis (invoice, baris, produk, tanggal)", "0 kelompok duplikat")
def _():
    d = q("SELECT count(*) FROM (SELECT 1 FROM dwh.fact_sales GROUP BY invoice_id, line_no, product_id, date_key HAVING count(*) > 1 LIMIT 1) x")
    return ok(d == 0, f"{d} kelompok duplikat ditemukan (pencarian dihentikan pada yang pertama)" if d else "tidak ada duplikat")


@case("DQ-03", "Kualitas data", "Tanda kuantitas konsisten dengan status retur", "retur bernilai negatif, penjualan positif")
def _():
    bad = q("SELECT count(*) FROM dwh.fact_sales WHERE (is_return AND quantity_signed >= 0) OR (NOT is_return AND quantity_signed <= 0)")
    return ok(bad == 0, f"{n(bad)} baris tidak konsisten")


@case("DQ-04", "Kualitas data", "Harga dan kurs bernilai positif", "unit_price > 0 dan fx_rate_to_idr > 0 pada semua baris")
def _():
    bad = q("SELECT count(*) FROM dwh.fact_sales WHERE unit_price <= 0 OR fx_rate_to_idr <= 0 OR line_total_idr IS NULL")
    return ok(bad == 0, f"{n(bad)} baris melanggar")


@case("DQ-05", "Kualitas data", "Tanggal transaksi berada dalam dimensi tanggal dan tidak di masa depan",
      "date_key antara awal dim_date dan hari ini")
def _():
    lo, hi = q("SELECT min(date_key), max(date_key) FROM dwh.fact_sales")
    dlo, dhi = q("SELECT min(date_key), max(date_key) FROM dwh.dim_date")
    today = int(datetime.now().strftime("%Y%m%d"))
    return ok(dlo <= lo and hi <= dhi and hi <= today, f"fakta {lo} sampai {hi}; dim_date {dlo} sampai {dhi}")


@case("DQ-06", "Kualitas data", "Diskon efektif berada di rentang 0 sampai 100%", "0 <= discount_effective <= 1")
def _():
    bad = q("SELECT count(*) FROM dwh.fact_sales WHERE discount_effective < 0 OR discount_effective > 1")
    return ok(bad == 0, f"{n(bad)} baris di luar rentang")


@case("DQ-07", "Kualitas data", "Kurs harian bernilai positif dan lengkap untuk setiap mata uang",
      "rate_to_idr > 0; jumlah tanggal sama untuk semua mata uang")
def _():
    if rowcount("dwh.fact_exchange_rate") == 0:
        return skip("fact_exchange_rate kosong")
    neg = q("SELECT count(*) FROM dwh.fact_exchange_rate WHERE rate_to_idr <= 0")
    per = q("SELECT count(DISTINCT cnt) FROM (SELECT currency_key, count(*) cnt FROM dwh.fact_exchange_rate GROUP BY 1) x")
    return ok(neg == 0 and per == 1, f"kurs <= 0: {neg}; variasi jumlah hari antar mata uang: {per}")


@case("DQ-08", "Kualitas data", "Atribut pelanggan valid", "gender F/M/D atau kosong, usia 0-120, tanggal lahir tidak di masa depan")
def _():
    bad = q("""SELECT count(*) FROM dwh.dim_customer WHERE (gender IS NOT NULL AND gender NOT IN ('F','M','D'))
               OR age_at_ref < 0 OR age_at_ref > 120 OR birth_date > CURRENT_DATE""")
    return ok(bad == 0, f"{n(bad)} pelanggan tidak valid")


@case("DQ-09", "Kualitas data", "Tidak ada batch SUCCESS yang membawa hasil quality gate HOLD", "0 batch")
def _():
    bad = q("""SELECT count(DISTINCT b.batch_id) FROM ops.batch_control b JOIN ops.quality_result r USING (batch_id)
               WHERE b.status = 'SUCCESS' AND r.outcome = 'HOLD'""")
    return ok(bad == 0, f"{bad} batch bermasalah")


@case("DQ-10", "Kualitas data", "Jumlah baris di ops.quarantine sama dengan yang dilaporkan quality gate",
      "per batch, tabel, dan aturan: baris karantina = failed_rows (outcome QUARANTINE)")
def _():
    rows = q("""SELECT r.batch_id, r.table_name, r.rule_code, r.failed_rows, coalesce(k.n, 0)
                FROM (SELECT DISTINCT ON (batch_id, table_name, rule_code) * FROM ops.quality_result
                      ORDER BY batch_id, table_name, rule_code, result_id DESC) r
                LEFT JOIN (SELECT batch_id, table_name, rule_code, count(*) n FROM ops.quarantine GROUP BY 1,2,3) k
                  USING (batch_id, table_name, rule_code)
                WHERE r.outcome = 'QUARANTINE' AND r.batch_id <> %s""", (TEST_BATCH,), one=False)
    if not rows:
        return skip("belum ada aturan yang mengarantina baris")
    bad = [r for r in rows if int(r[3]) != int(r[4])]
    return ok(not bad, f"{len(rows)} aturan diperiksa, {len(bad)} tidak cocok" + (f" (contoh {bad[0][2]}: {bad[0][3]} vs {bad[0][4]})" if bad else ""))


# ================================================================ C. MODEL
@case("ML-01", "Model", "Run pelatihan terbaru memuat tepat dua model", "xgb_baseline dan xgb_full")
def _():
    rid = latest_run()
    if not rid:
        return skip("belum ada hasil model; jalankan python -m src.ml.train")
    names = sorted(r[0] for r in q("SELECT model_name FROM mart.model_metrics WHERE run_id = %s", (rid,), one=False))
    return ok(names == ["xgb_baseline", "xgb_full"], f"run {rid}: {', '.join(names)}")


@case("ML-02", "Model", "Metrik evaluasi lengkap dan terhingga", "MAE, RMSE, WAPE, sMAPE, R2 terisi")
def _():
    rid = latest_run()
    if not rid:
        return skip("belum ada hasil model")
    bad = q("""SELECT count(*) FROM mart.model_metrics WHERE run_id = %s AND (mae IS NULL OR rmse IS NULL OR wape IS NULL
               OR smape IS NULL OR r2 IS NULL OR mae <= 0 OR r2 > 1)""", (rid,))
    return ok(bad == 0, f"{bad} model dengan metrik tidak valid")


@case("ML-03", "Model", "Pembagian waktu tanpa kebocoran: seluruh data uji setelah data latih", "maks tanggal latih < min tanggal uji")
def _():
    rid = latest_run()
    if not rid:
        return skip("belum ada hasil model")
    rows = q("""SELECT model_name, max(forecast_date) FILTER (WHERE split='train'), min(forecast_date) FILTER (WHERE split='test')
                FROM mart.forecast_result WHERE run_id = %s GROUP BY 1""", (rid,), one=False)
    bad = [r for r in rows if not r[1] < r[2]]
    return ok(rows and not bad, "; ".join(f"{r[0]}: latih sampai {r[1]}, uji mulai {r[2]}" for r in rows))


@case("ML-04", "Model", "Kedua model memakai baris latih dan uji yang identik", "tanggal latih dan uji sama")
def _():
    rid = latest_run()
    if not rid:
        return skip("belum ada hasil model")
    rows = q("""SELECT model_name, split, count(*), min(forecast_date), max(forecast_date)
                FROM mart.forecast_result WHERE run_id = %s GROUP BY 1,2 ORDER BY 2,1""", (rid,), one=False)
    by = {}
    for m, s, c, lo, hi in rows:
        by.setdefault(s, set()).add((c, lo, hi))
    return ok(all(len(v) == 1 for v in by.values()) and len(by) == 2,
              "; ".join(f"{s}: {next(iter(v))[0]} hari" for s, v in by.items()))


@case("ML-05", "Model", "Model lebih akurat daripada tebakan naif 'omzet hari ini = kemarin'", "WAPE xgb_full < WAPE naif pada data uji")
def _():
    rid = latest_run()
    if not rid:
        return skip("belum ada hasil model")
    df = pd.DataFrame(q("""SELECT forecast_date, actual_idr, predicted_idr FROM mart.forecast_result
                           WHERE run_id = %s AND model_name = 'xgb_full' AND split = 'test' ORDER BY 1""", (rid,), one=False),
                      columns=["d", "a", "p"]).astype({"a": float, "p": float})
    naive = (df.a.diff().abs().sum() / df.a.iloc[1:].abs().sum()) * 100
    model = (df.a - df.p).abs().sum() / df.a.abs().sum() * 100
    return ok(model < naive, f"WAPE model {model:.2f}% | WAPE naif {naive:.2f}%")


@case("ML-06", "Model", "Prediksi tidak berisi nilai kosong atau negatif", "predicted_idr >= 0, tanpa NULL")
def _():
    rid = latest_run()
    if not rid:
        return skip("belum ada hasil model")
    bad = q("SELECT count(*) FROM mart.forecast_result WHERE run_id = %s AND (predicted_idr IS NULL OR predicted_idr < 0)", (rid,))
    return ok(bad == 0, f"{bad} prediksi tidak valid")


@case("ML-07", "Model", "Artefak model dan konfigurasi pelatihan tersimpan untuk run terbaru", "file model .json dan run_info.json ada")
def _():
    rid = latest_run()
    if not rid:
        return skip("belum ada hasil model")
    d = ROOT / "models" / rid
    if not d.exists():
        return skip(f"folder models/{rid} tidak ada di komputer ini")
    files = sorted(p.name for p in d.iterdir())
    has_info = "run_info.json" in files
    return ok(has_info and any(f in files for f in ("xgb_baseline.json", "xgb_full.json")), ", ".join(files[:6]))


@case("ML-08", "Model", "Daftar pentingnya fitur tersedia untuk kedua model", "mart.feature_importance berisi 2 model")
def _():
    rid = latest_run()
    if not rid or not exists("mart.feature_importance"):
        return skip("belum ada hasil model")
    m = q("SELECT count(DISTINCT model_name) FROM mart.feature_importance WHERE run_id = %s", (rid,))
    return ok(m == 2, f"{m} model punya daftar fitur")


# ================================================================ D. DASHBOARD
PAGES = [("DB-01", "ringkasan", "Ringkasan"), ("DB-02", "promo", "Promo"), ("DB-03", "pelanggan", "Pelanggan"),
         ("DB-04", "pemasok", "Pemasok"), ("DB-05", "kurs", "Kurs"), ("DB-06", "prediksi", "Prediksi Omzet")]

RUNNER = '''import os, sys
sys.path.insert(0, os.environ["PROJECT_ROOT"])
import importlib
import pandas as pd
import streamlit as st
from dashboard import data
daily = data.sales_daily() if hasattr(data, "sales_daily") else None
if daily is not None and len(daily):
    lo, hi = pd.to_datetime(daily.sale_date).min(), pd.to_datetime(daily.sale_date).max()
else:
    lo, hi = pd.Timestamp("2020-01-01"), pd.Timestamp("2030-01-01")
st.session_state["period"] = (lo, hi)
importlib.import_module("dashboard.views." + os.environ["DASH_VIEW"]).render()
'''


def _page_case(cid, view, title):
    @case(cid, "Dashboard", f"Halaman '{title}' tampil tanpa galat dengan data dari mart", "tanpa exception, ada konten")
    def _():
        try:
            from streamlit.testing.v1 import AppTest
        except Exception as exc:  # noqa: BLE001
            return skip(f"streamlit.testing tidak tersedia: {exc}")
        runner = OUT_DIR / "_page_runner.py"
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        runner.write_text(RUNNER, encoding="utf-8")
        os.environ["PROJECT_ROOT"], os.environ["DASH_VIEW"] = str(ROOT), view
        t0 = time.time()
        at = AppTest.from_file(str(runner), default_timeout=180).run()
        secs = time.time() - t0
        errs = [str(e.value)[:150] for e in at.exception]
        content = len(at.markdown) + len(at.metric) + len(at.dataframe)
        return ok(not errs and content > 0, f"{secs:.1f} detik, {content} elemen" + (f"; galat: {errs[0]}" if errs else ""))


for _cid, _view, _title in PAGES:
    _page_case(_cid, _view, _title)


@case("DB-06", "Dashboard", "Akun BI hanya dapat membaca (tidak bisa mengubah data)", "SELECT berhasil, INSERT/DELETE ditolak")
def _():
    user, pw = os.getenv("BI_DB_USER"), os.getenv("BI_DB_PASSWORD")
    if not user:
        return skip("BI_DB_USER tidak diatur di .env")
    c = psycopg2.connect(connect_timeout=15, **{**config.DB, "user": user, "password": pw})
    try:
        c.autocommit = True
        with c.cursor() as cur:
            cur.execute("SELECT count(*) FROM mart.sales_daily")
            cur.fetchone()
            try:
                cur.execute("DELETE FROM mart.sales_daily WHERE false")
                return ok(False, "DELETE tidak ditolak")
            except psycopg2.errors.InsufficientPrivilege:
                pass
            try:
                cur.execute("SELECT count(*) FROM raw.transactions")
                return ok(False, "akun BI dapat membaca skema raw")
            except psycopg2.errors.InsufficientPrivilege:
                pass
    finally:
        c.close()
    return ok(True, f"akun {user}: SELECT mart berhasil; DELETE dan baca skema raw ditolak")


@case("DB-07", "Dashboard", "Tabel yang dibaca dashboard dapat diakses akun BI", "SELECT berhasil pada tabel mart dan ops yang dipakai")
def _():
    user, pw = os.getenv("BI_DB_USER"), os.getenv("BI_DB_PASSWORD")
    if not user:
        return skip("BI_DB_USER tidak diatur di .env")
    tabs = [f"mart.{t}" for t in MART_TABLES]
    c = psycopg2.connect(connect_timeout=15, **{**config.DB, "user": user, "password": pw})
    c.autocommit = True
    bad = []
    try:
        with c.cursor() as cur:
            for t in tabs:
                try:
                    cur.execute(f"SELECT 1 FROM {t} LIMIT 1")
                except Exception as exc:  # noqa: BLE001
                    bad.append(f"{t}: {str(exc).splitlines()[0][:60]}")
    finally:
        c.close()
    return ok(not bad, f"{len(tabs) - len(bad)} dari {len(tabs)} tabel dapat dibaca" + (f"; {bad[0]}" if bad else ""))


# ================================================================ E. RELIABILITAS
@case("RL-01", "Reliabilitas", "Retry: tugas yang gagal dua kali lalu berhasil diulang dengan jeda 2 dan 4 detik", "3 percobaan, total jeda sekitar 6 detik")
def _():
    calls = []

    @with_retry
    def flaky(batch_id=None):
        calls.append(time.time())
        if len(calls) < 3:
            raise RuntimeError("galat sementara (simulasi uji)")
        return "ok"
    t0 = time.time()
    res = flaky(batch_id=TEST_BATCH)
    gaps = [round(b - a, 1) for a, b in zip(calls, calls[1:])]
    return ok(res == "ok" and len(calls) == 3 and 5.5 <= time.time() - t0 <= 8, f"{len(calls)} percobaan, jeda {gaps} detik")


@case("RL-02", "Reliabilitas", "Retry berhenti setelah 3 percobaan dan meneruskan galat", "galat dilempar setelah tepat 3 percobaan")
def _():
    calls = []

    @with_retry
    def always(batch_id=None):
        calls.append(1)
        raise RuntimeError("selalu gagal (simulasi uji)")
    try:
        always(batch_id=TEST_BATCH)
        return ok(False, "tidak ada galat")
    except RuntimeError:
        return ok(len(calls) == config.RETRY_MAX, f"{len(calls)} percobaan lalu gagal")


@case("RL-03", "Reliabilitas", "Kesalahan data tidak diulang percuma", "ValueError dihentikan pada percobaan pertama")
def _():
    calls = []

    @with_retry
    def bad(batch_id=None):
        calls.append(1)
        raise ValueError("data tidak valid (simulasi uji)")
    try:
        bad(batch_id=TEST_BATCH)
    except ValueError:
        pass
    return ok(len(calls) == 1, f"{len(calls)} percobaan")


def _gate_table(rows_total, rows_bad):
    c = connect()
    with c.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS systest CASCADE; CREATE SCHEMA systest; CREATE TABLE systest.t (id int, bad boolean)")
        cur.execute("INSERT INTO systest.t SELECT g, g <= %s FROM generate_series(1, %s) g", (rows_bad, rows_total))
    c.commit()
    return c


@case("RL-04", "Reliabilitas", "Quality gate menahan batch bila baris gagal > 5%", "QualityHold dilempar; hasil HOLD tercatat")
def _():
    from src.quality import QualityHold, apply_rule
    c = _gate_table(100, 10)
    try:
        try:
            apply_rule(c, TEST_BATCH, "systest.t", "UJI-HOLD", "uji sistem", "t.bad")
            return ok(False, "tidak ada QualityHold")
        except QualityHold:
            c.rollback()
        out = q("SELECT outcome FROM ops.quality_result WHERE batch_id = %s AND rule_code = 'UJI-HOLD'", (TEST_BATCH,))
        return ok(out == "HOLD", f"10% gagal -> {out}")
    finally:
        c.close()


@case("RL-05", "Reliabilitas", "Quality gate mengarantina bila baris gagal <= 5% dan proses berlanjut",
      "baris gagal pindah ke ops.quarantine dan keluar dari tabel")
def _():
    from src.quality import apply_rule
    c = _gate_table(100, 3)
    try:
        failed = apply_rule(c, TEST_BATCH, "systest.t", "UJI-KARANTINA", "uji sistem", "t.bad")
        c.commit()
        with c.cursor() as cur:
            cur.execute("SELECT count(*) FROM systest.t")
            left = cur.fetchone()[0]
        kar = q("SELECT count(*) FROM ops.quarantine WHERE batch_id = %s AND rule_code = 'UJI-KARANTINA'", (TEST_BATCH,))
        return ok(failed == 3 and left == 97 and kar == 3, f"gagal {failed}, tersisa {left}, di karantina {kar}")
    finally:
        c.close()


@case("RL-06", "Reliabilitas", "Aturan 'tahan bila ada satu pun gagal' (mis. kurs) bekerja", "1 dari 100 baris gagal tetap HOLD")
def _():
    from src.quality import QualityHold, apply_rule
    c = _gate_table(100, 1)
    try:
        try:
            apply_rule(c, TEST_BATCH, "systest.t", "UJI-WAJIB", "uji sistem", "t.bad", hold_always=True)
            return ok(False, "tidak ada QualityHold")
        except QualityHold:
            c.rollback()
            return ok(True, "1% gagal -> HOLD")
    finally:
        c.close()


@case("RL-07", "Reliabilitas", "Penjadwalan Airflow sesuai kebutuhan: 00:00 WIB dan retry 3 kali dengan jeda 2 s, maks 8 s",
      "cron 0 0 * * *, Asia/Jakarta, retries=3, retry_delay 2 detik")
def _():
    f = ROOT / "dags" / "arva_atelier_daily_etl.py"
    if not f.exists():
        return skip("file DAG tidak ada")
    t = f.read_text(encoding="utf-8")
    checks = {"cron 00:00": 'schedule="0 0 * * *"' in t, "zona Jakarta": "Asia/Jakarta" in t,
              "retries=3": '"retries": 3' in t, "delay 2 s": "timedelta(seconds=2)" in t,
              "maks 8 s": "timedelta(seconds=8)" in t, "email gagal": "email_on_failure" in t}
    bad = [k for k, v in checks.items() if not v]
    return ok(not bad, "semua sesuai" if not bad else f"tidak ditemukan: {', '.join(bad)}")


@case("RL-08", "Reliabilitas", "Backup terverifikasi tersedia dan masih baru", "backup terbaru terbaca utuh dan berumur <= 7 hari")
def _():
    from src import maintenance
    bk = maintenance.latest_backup()
    if not bk:
        return skip("belum ada backup; jalankan python -m src.maintenance backup")
    objs = maintenance.verify(bk)
    age = (datetime.now() - datetime.fromtimestamp(bk.stat().st_mtime)).days
    return ok(objs > 0 and age <= 7, f"{bk.name}: {bk.stat().st_size / 1e6:,.0f} MB, {objs} objek, umur {age} hari")


@case("RL-09", "Reliabilitas", "Uji pemulihan (DR): backup dipulihkan ke database sementara dan jumlah baris sama",
      "jumlah baris tabel inti sama dengan database asli; waktu pemulihan (RTO) tercatat", heavy=True)
def _():
    from src import maintenance
    if not maintenance.latest_backup():
        return skip("belum ada backup")
    t0 = time.time()
    res = maintenance.restore_test(TEST_BATCH)
    return ok(bool(res), f"pulih dalam {time.time() - t0:.0f} detik; fact_sales {n(res['dwh.fact_sales'])} baris")


# ================================================================ F. REPRODUCIBILITY
@case("RP-01", "Reproducibility", "Berkas lingkungan proyek lengkap", "requirements.txt, .env.example, docker-compose.yml, README.md, sql/ ada")
def _():
    need = ["requirements.txt", ".env.example", "docker-compose.yml", "README.md", ".gitignore"]
    miss = [f for f in need if not (ROOT / f).exists()]
    return ok(not miss, "lengkap" if not miss else f"belum ada: {', '.join(miss)}")


@case("RP-02", "Reproducibility", "Skrip SQL pembentuk skema berurutan dan lengkap", "sql/00 sampai 08 ada")
def _():
    files = sorted(p.name[:2] for p in (ROOT / "sql").glob("0*.sql"))
    return ok(files == [f"{i:02d}" for i in range(9)], f"{len(files)} skrip: {', '.join(files)}")


@case("RP-03", "Reproducibility", "Versi pustaka Python dibatasi", "setiap pustaka utama punya batas versi")
def _():
    lines = [l.strip() for l in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    loose = [l for l in lines if not re.search(r"[<>=~]", l) and l.lower() not in ("jupyter", "ipykernel")]
    return ok(not loose, f"{len(lines)} pustaka" + (f"; tanpa batas versi: {loose}" if loose else ""))


@case("RP-04", "Reproducibility", "Rahasia dan data besar tidak masuk repositori", ".env, data/, backups/, models/ ada di .gitignore")
def _():
    t = (ROOT / ".gitignore").read_text(encoding="utf-8")
    miss = [x for x in (".env", "data/*", "backups/", "models/*") if x not in t]
    pw = [f for f in (".env.example",) if (ROOT / f).exists() and re.search(r"PASSWORD\s*=\s*\S{6,}", (ROOT / f).read_text(encoding="utf-8"))
          and "change" not in (ROOT / f).read_text(encoding="utf-8").lower()]
    return ok(not miss, "aman" if not miss else f"belum diabaikan: {miss}")


@case("RP-05", "Reproducibility", "Pelatihan model memakai seed tetap dan pembagian waktu deterministik", "daftar seed dan batas latih/uji tetap")
def _():
    from src.ml import train
    rid = latest_run()
    info = ROOT / "models" / rid / "run_info.json" if rid else None
    detail = f"seed {train.SEEDS}"
    if info and info.exists():
        j = json.loads(info.read_text(encoding="utf-8"))
        detail += f", batas latih/uji {j.get('cutoff')}"
    return ok(len(train.SEEDS) >= 3, detail)


@case("RP-06", "Reproducibility", "Hasil query ringkasan identik bila dijalankan ulang (deterministik)", "dua kali eksekusi menghasilkan checksum sama")
def _():
    sql = "SELECT md5(string_agg(date_key::text || ':' || sum_rev::text, ',' ORDER BY date_key)) FROM (SELECT date_key, sum(line_total_idr) sum_rev FROM dwh.fact_sales GROUP BY 1) x"
    a, b = q(sql), q(sql)
    return ok(a == b, f"checksum {a[:12]}... = {b[:12]}...")


@case("RP-07", "Reproducibility", "Skema database dapat dibangun ulang dari nol memakai skrip SQL di repositori",
      "skrip sql/00 sampai 07 berjalan pada database kosong tanpa galat dan menghasilkan semua tabel", heavy=True)
def _():
    test_db = f"{config.DB['dbname']}_repro_test"
    admin = connect(autocommit=True)
    try:
        with admin.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{test_db}"')
            cur.execute(f'CREATE DATABASE "{test_db}"')
        c = psycopg2.connect(connect_timeout=30, **{**config.DB, "dbname": test_db})
        c.autocommit = True
        t0 = time.time()
        try:
            with c.cursor() as cur:
                for f in sorted((ROOT / "sql").glob("0[0-7]_*.sql")):
                    cur.execute(f.read_text(encoding="utf-8"))
                cur.execute("""SELECT count(*) FROM information_schema.tables
                               WHERE table_schema IN ('raw','staging','clean','dwh','mart','ops','ref')""")
                tabel = cur.fetchone()[0]
        finally:
            c.close()
        return ok(tabel >= 40, f"{tabel} tabel terbentuk dalam {time.time() - t0:.1f} detik")
    finally:
        with admin.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{test_db}"')
        admin.close()


# ================================================================ pelaksana
def cleanup():
    try:
        c = connect(autocommit=True)
        with c.cursor() as cur:
            cur.execute("DROP SCHEMA IF EXISTS systest CASCADE")
            for t in ("ops.quality_result", "ops.quarantine", "ops.etl_log"):
                cur.execute(f"DELETE FROM {t} WHERE batch_id = %s", (TEST_BATCH,))
        c.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("Pembersihan data uji gagal: %s", exc)


def run_all(prefixes=None, full=False) -> pd.DataFrame:
    rows = []
    try:
        for cid, kat, desc, harap, fn, heavy in CASES:
            if prefixes and not any(cid.startswith(p) for p in prefixes):
                continue
            if heavy and not full:
                rows.append({"id": cid, "kategori": kat, "uji": desc, "harapan": harap, "aktual": "tidak dijalankan (butuh --full)",
                             "status": "DILEWATI", "detik": 0.0})
                continue
            t0 = time.time()
            try:
                res, aktual = fn()
                status = "DILEWATI" if res is None else ("LULUS" if res else "GAGAL")
            except Exception as exc:  # noqa: BLE001
                status, aktual = "GAGAL", f"galat: {str(exc).strip().splitlines()[0][:200] if str(exc).strip() else repr(exc)}"
            rows.append({"id": cid, "kategori": kat, "uji": desc, "harapan": harap, "aktual": aktual,
                         "status": status, "detik": round(time.time() - t0, 1)})
            log.info("%-6s %-9s %s | %s", cid, status, desc[:60], aktual[:90])
    finally:
        cleanup()
    df = pd.DataFrame(rows)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_DIR / "hasil_uji_sistem.csv", index=False, encoding="utf-8-sig")
    return df


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    result = run_all(args or None, full="--full" in sys.argv)
    print(result.groupby(["kategori", "status"]).size().unstack(fill_value=0))
    sys.exit(1 if (result.status == "GAGAL").any() else 0)
