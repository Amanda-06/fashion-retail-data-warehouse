"""Uji skalabilitas dan performa pipeline data sampai data warehouse.

Yang diukur
  1. Ukuran data        : jumlah baris dan ukuran penyimpanan tiap lapisan (raw, staging, clean, dwh, mart)
  2. Durasi ETL         : waktu dan throughput tiap tahap dari run sebenarnya (ops.etl_log)
  3. Skalabilitas ingestion : memuat 10%, 25%, 50%, 100% baris pertama file transaksi asli ke tabel sementara
  4. Skalabilitas query : query yang sama pada 10% sampai 100% data fakta (dipotong menurut tanggal)
  5. Latensi query      : query dashboard (mart) dibandingkan dengan ekuivalennya di tabel fakta, plus pola operasional
  6. Pemangkasan partisi: bukti berapa partisi yang dibaca (EXPLAIN ANALYZE)
  7. Throughput konkuren: 1, 2, 4, 8 klien serentak, beserta pemakaian CPU dan memori

Tidak ada data yang digandakan atau dibuat: skala data diperoleh dengan mengambil bagian dari data nyata.
Satu-satunya tulisan ke database adalah skema sementara perf_scratch (dibuang di akhir) untuk uji ingestion.

Jalankan:  python -m src.perf            (semua uji, hasil ke docs/performance/*.csv)
           python -m src.perf --quick    (tanpa titik 100% pada uji ingestion dan waktu uji konkuren lebih singkat)
"""
import io
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import psutil

from src import config
from src.db import connect
from src.logger import get_logger

log = get_logger("perf")
RESULT_DIR = config.PROJECT_ROOT / "docs" / "performance"
FRACTIONS = [0.10, 0.25, 0.50, 1.00]
CONTAINER = os.getenv("DWH_CONTAINER", "dwh-postgres")


# ------------------------------------------------------------------ alat bantu
def _conn(serial: bool = True):
    c = connect(autocommit=True)
    with c.cursor() as cur:
        cur.execute("SET statement_timeout = '900s'")
        if serial:
            cur.execute("SET max_parallel_workers_per_gather = 0")
    return c


def run_query(cur, sql, params=None):
    t0 = time.perf_counter()
    cur.execute(sql, params)
    rows = cur.fetchall() if cur.description else []
    return (time.perf_counter() - t0) * 1000, len(rows)


def bench(sql, params=None, runs=5, warmup=1, serial=True):
    """Kembalikan (daftar ms, jumlah baris hasil). Satu koneksi, jadi pemanasan cache ikut terhitung."""
    c = _conn(serial)
    try:
        with c.cursor() as cur:
            n = 0
            for _ in range(warmup):
                _, n = run_query(cur, sql, params)
            times = []
            for _ in range(runs):
                ms, n = run_query(cur, sql, params)
                times.append(ms)
        return times, n
    finally:
        c.close()


def scalar(sql, params=None):
    c = _conn()
    try:
        with c.cursor() as cur:
            cur.execute(sql, params)
            r = cur.fetchone()
            return r[0] if r else None
    finally:
        c.close()


def df_query(sql, params=None) -> pd.DataFrame:
    c = _conn()
    try:
        with c.cursor() as cur:
            cur.execute(sql, params)
            cols = [d[0] for d in cur.description]
            df = pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        c.close()
    for col in df.columns:
        s = df[col].dropna()
        if len(s) and s.iloc[0].__class__.__name__ == "Decimal":
            df[col] = df[col].astype(float)
    return df


class Sampler:
    """Catat pemakaian CPU dan memori selama sebuah uji berlangsung (host, proses Python, dan container Postgres bila docker ada)."""

    def __init__(self, every=1.0):
        self.every, self.rows, self._stop = every, [], threading.Event()
        self.docker = shutil.which("docker") is not None
        self.proc = psutil.Process()

    def _docker_stats(self):
        try:
            out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}", CONTAINER],
                                 capture_output=True, text=True, timeout=8)
            if out.returncode != 0 or not out.stdout.strip():
                return None, None
            d = json.loads(out.stdout.strip().splitlines()[0])
            cpu = float(d["CPUPerc"].strip("%"))
            used = d["MemUsage"].split("/")[0].strip()
            num = float("".join(ch for ch in used if ch.isdigit() or ch == "."))
            mem = num * (1024 if "GiB" in used else 1 if "MiB" in used else 1 / 1024)
            return cpu, mem
        except Exception:  # noqa: BLE001
            return None, None

    def _loop(self):
        psutil.cpu_percent(None)
        n = 0
        while not self._stop.wait(self.every):
            n += 1
            row = {"t": time.time(), "cpu_host_pct": psutil.cpu_percent(None),
                   "mem_host_pct": psutil.virtual_memory().percent,
                   "rss_python_mb": self.proc.memory_info().rss / 1e6}
            if self.docker and n % 2 == 0:       # docker stats lambat (~1-2 detik), jadi tiap 2 siklus
                row["cpu_postgres_pct"], row["mem_postgres_mb"] = self._docker_stats()
            self.rows.append(row)

    def __enter__(self):
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._t.join(timeout=10)

    def summary(self) -> dict:
        df = pd.DataFrame(self.rows)
        if df.empty:
            return {}
        out = {"cpu_host_avg_pct": df.cpu_host_pct.mean(), "cpu_host_max_pct": df.cpu_host_pct.max(),
               "mem_host_max_pct": df.mem_host_pct.max(), "rss_python_max_mb": df.rss_python_mb.max()}
        for c in ("cpu_postgres_pct", "mem_postgres_mb"):
            if c in df and df[c].notna().any():
                out[c.replace("_pct", "_max_pct").replace("_mb", "_max_mb")] = df[c].max()
        return out


# ------------------------------------------------------------------ 0. lingkungan uji
def env_info() -> pd.DataFrame:
    def show(p):
        try:
            return scalar(f"SHOW {p}")
        except Exception:  # noqa: BLE001
            return "?"
    vm = psutil.virtual_memory()
    rows = [
        ("Sistem operasi", f"{platform.system()} {platform.release()}"),
        ("Python", platform.python_version()),
        ("CPU (inti logis / fisik)", f"{psutil.cpu_count()} / {psutil.cpu_count(logical=False)}"),
        ("RAM host", f"{vm.total / 1e9:.1f} GB"),
        ("PostgreSQL", scalar("SELECT version()").split(",")[0]),
        ("shared_buffers", show("shared_buffers")),
        ("work_mem", show("work_mem")),
        ("effective_cache_size", show("effective_cache_size")),
        ("max_parallel_workers_per_gather", show("max_parallel_workers_per_gather")),
        ("Waktu uji", time.strftime("%Y-%m-%d %H:%M:%S")),
    ]
    return pd.DataFrame(rows, columns=["Parameter", "Nilai"])


# ------------------------------------------------------------------ 1. ukuran data
TABLES = [("raw", "raw.transactions"), ("staging", "staging.transactions"), ("clean", "clean.transactions"),
          ("dwh", "dwh.fact_sales"), ("raw", "raw.customers"), ("clean", "clean.customers"),
          ("dwh", "dwh.dim_customer"), ("dwh", "dwh.dim_product"), ("dwh", "dwh.fact_exchange_rate"),
          ("dwh", "dwh.fact_supplier_cost"), ("mart", "mart.sales_daily"), ("mart", "mart.sales_category_daily"),
          ("mart", "mart.customer_rfm"), ("mart", "mart.supplier_comparison"), ("mart", "mart.product_performance"),
          ("mart", "mart.forecast_result"), ("ops", "ops.etl_log"), ("ops", "ops.quality_result")]


def _size_bytes(table: str) -> int:
    kind = scalar("SELECT relkind FROM pg_class WHERE oid = %s::regclass", (table,))
    if kind == "p":
        return int(scalar("""SELECT coalesce(sum(pg_total_relation_size(c.oid)), 0) FROM pg_inherits i
                             JOIN pg_class c ON c.oid = i.inhrelid WHERE i.inhparent = %s::regclass""", (table,)))
    return int(scalar("SELECT pg_total_relation_size(%s::regclass)", (table,)))


def data_size() -> pd.DataFrame:
    rows = []
    for layer, t in TABLES:
        try:
            n = int(scalar(f"SELECT count(*) FROM {t}"))
            b = _size_bytes(t)
        except Exception:  # noqa: BLE001
            continue
        rows.append({"lapisan": layer, "tabel": t, "baris": n, "ukuran_mb": b / 1e6, "byte_per_baris": b / n if n else None})
    return pd.DataFrame(rows)


def source_files() -> pd.DataFrame:
    rows = [{"file": p.relative_to(config.SOURCE_DIR).as_posix(), "ukuran_mb": p.stat().st_size / 1e6}
            for p in sorted(config.SOURCE_DIR.rglob("*")) if p.is_file()]
    return pd.DataFrame(rows)


def db_size_mb() -> float:
    return float(scalar("SELECT pg_database_size(current_database())")) / 1e6


# ------------------------------------------------------------------ 2. durasi ETL
def etl_durations() -> pd.DataFrame:
    df = df_query("""SELECT DISTINCT ON (task_name) task_name, batch_id, rows_in, rows_out, rows_rejected, duration_seconds, logged_at
                     FROM ops.etl_log WHERE status = 'SUCCESS' AND duration_seconds IS NOT NULL
                     ORDER BY task_name, logged_at DESC""")
    df["tahap"] = df.task_name.str.split("_").str[0]
    base = df.rows_out.fillna(df.rows_in)
    df["baris_per_detik"] = np.where((df.duration_seconds > 0) & base.notna(), base / df.duration_seconds, np.nan)
    tot = df.duration_seconds.sum()
    df["porsi_waktu_pct"] = df.duration_seconds / tot * 100 if tot else np.nan
    return df.sort_values("duration_seconds", ascending=False).reset_index(drop=True)


# ------------------------------------------------------------------ 3. skalabilitas ingestion
def _count_lines(path: Path) -> int:
    n = 0
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            n += block.count(b"\n")
    return max(n - 1, 0)


def ingestion_scaling(fractions=FRACTIONS) -> pd.DataFrame:
    """Muat bagian awal transactions.csv ke tabel UNLOGGED sementara dengan jalur kode yang sama seperti ingest.py."""
    from src.ingest import detect_sep

    spec = config.SOURCES["transactions"]
    path = config.SOURCE_DIR / spec["file"]
    total = _count_lines(path)
    cols, sep = spec["columns"], detect_sep(path)
    size_mb = path.stat().st_size / 1e6
    c = connect()
    rows = []
    try:
        with c.cursor() as cur:
            cur.execute("DROP SCHEMA IF EXISTS perf_scratch CASCADE")
            cur.execute("CREATE SCHEMA perf_scratch")
            defs = ", ".join(f"{x} text" for x in cols)
            for f in fractions:
                n = int(total * f)
                cur.execute(f"DROP TABLE IF EXISTS perf_scratch.raw_transactions; "
                            f"CREATE UNLOGGED TABLE perf_scratch.raw_transactions ({defs}, _batch_id text, _source_file text)")
                c.commit()
                proc = psutil.Process()
                cpu0 = sum(proc.cpu_times()[:2])
                with Sampler(0.25) as s:
                    t0 = time.perf_counter()
                    done = 0
                    for chunk in pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False, na_filter=False,
                                             encoding="utf-8-sig", chunksize=config.CHUNK_ROWS, nrows=n):
                        chunk.columns = cols
                        chunk["_batch_id"], chunk["_source_file"] = "perf", path.name
                        buf = io.StringIO()
                        chunk.to_csv(buf, index=False, header=False)
                        buf.seek(0)
                        cur.copy_expert(f"COPY perf_scratch.raw_transactions ({', '.join(cols + ['_batch_id', '_source_file'])}) "
                                        "FROM STDIN WITH (FORMAT csv)", buf)
                        done += len(chunk)
                    c.commit()
                    secs = time.perf_counter() - t0
                cpu = sum(proc.cpu_times()[:2]) - cpu0
                sm = s.summary()
                rows.append({"porsi_data": f, "baris": done, "ukuran_file_mb": size_mb * f, "detik": secs,
                             "baris_per_detik": done / secs, "mb_per_detik": size_mb * f / secs,
                             "puncak_memori_python_mb": sm.get("rss_python_max_mb"),
                             "cpu_python_pct_rata2": cpu / secs * 100})
                log.info("Ingestion %3d%%: %s baris, %.1f detik (%s baris/detik)", f * 100, f"{done:,}", secs, f"{done / secs:,.0f}")
    finally:
        try:
            c.rollback()
            with c.cursor() as cur:
                cur.execute("DROP SCHEMA IF EXISTS perf_scratch CASCADE")
            c.commit()
        finally:
            c.close()
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 4. skalabilitas query terhadap ukuran data
SCALE_QUERIES = {
    "Agregasi harian (setara pembentukan mart.sales_daily)":
        "SELECT date_key, sum(line_total_idr), sum(margin_idr), count(DISTINCT invoice_id), sum(quantity_signed) "
        "FROM dwh.fact_sales WHERE date_key <= %(cut)s GROUP BY date_key",
    "Join produk (omzet per kategori dan sub-kategori)":
        "SELECT p.category, p.sub_category, sum(f.line_total_idr) FROM dwh.fact_sales f "
        "JOIN dwh.dim_product p ON p.product_key = f.product_key WHERE f.date_key <= %(cut)s GROUP BY 1, 2",
    "Join pelanggan dan tanggal (omzet per bulan dan kelompok usia)":
        "SELECT d.year_month, c.age_group, sum(f.line_total_idr) FROM dwh.fact_sales f "
        "JOIN dwh.dim_customer c ON c.customer_key = f.customer_key JOIN dwh.dim_date d ON d.date_key = f.date_key "
        "WHERE f.date_key <= %(cut)s GROUP BY 1, 2",
    "Agregasi per pelanggan (setara dasar RFM)":
        "SELECT customer_key, count(DISTINCT invoice_id), sum(line_total_idr), max(date_key) FROM dwh.fact_sales "
        "WHERE date_key <= %(cut)s GROUP BY customer_key",
}


def _cutoffs(fractions):
    per_day = df_query("SELECT date_key, count(*) AS n FROM dwh.fact_sales GROUP BY date_key ORDER BY date_key")
    per_day["cum"] = per_day.n.cumsum()
    total = per_day.cum.iloc[-1]
    out = []
    for f in fractions:
        row = per_day[per_day.cum >= f * total].iloc[0]
        out.append((f, int(row.date_key), int(row.cum)))
    return out


def query_scaling(fractions=FRACTIONS, runs=3) -> pd.DataFrame:
    rows = []
    for f, cut, n in _cutoffs(fractions):
        for name, sql in SCALE_QUERIES.items():
            times, nres = bench(sql, {"cut": cut}, runs=runs, warmup=1)
            rows.append({"porsi_data": f, "baris_fakta": n, "sampai_tanggal": cut, "query": name,
                         "median_ms": statistics.median(times), "min_ms": min(times), "maks_ms": max(times), "baris_hasil": nres})
            log.info("Skala %3d%% (%s baris) | %s: %.0f ms", f * 100, f"{n:,}", name[:30], statistics.median(times))
    return pd.DataFrame(rows)


def parallel_effect(workers=(0, 2, 4), runs=3) -> pd.DataFrame:
    """Pengaruh paralelisme pada query agregasi terberat (data penuh). Gagal dilewati bila memori bersama (shm) Docker kecil."""
    sql = SCALE_QUERIES["Agregasi harian (setara pembentukan mart.sales_daily)"]
    cut = int(scalar("SELECT max(date_key) FROM dwh.fact_sales"))
    rows = []
    for w in workers:
        try:
            c = _conn(serial=False)
            with c.cursor() as cur:
                cur.execute(f"SET max_parallel_workers_per_gather = {w}")
                run_query(cur, sql, {"cut": cut})
                times = [run_query(cur, sql, {"cut": cut})[0] for _ in range(runs)]
            c.close()
            rows.append({"pekerja_paralel": w, "median_ms": statistics.median(times), "catatan": ""})
        except Exception as exc:  # noqa: BLE001
            rows.append({"pekerja_paralel": w, "median_ms": np.nan, "catatan": str(exc).strip().splitlines()[0][:120]})
    return pd.DataFrame(rows)


def scaling_exponent(df: pd.DataFrame, col="median_ms") -> pd.DataFrame:
    """Kemiringan log-log waktu terhadap ukuran data: ~1 berarti linear, <1 lebih baik dari linear, >1 memburuk."""
    out = []
    for q, g in df.groupby("query"):
        if len(g) >= 2 and (g[col] > 0).all():
            k = np.polyfit(np.log(g.baris_fakta), np.log(g[col]), 1)[0]
            out.append({"query": q, "eksponen_skala": k})
    return pd.DataFrame(out)


# ------------------------------------------------------------------ 5. latensi query
def _samples():
    d = df_query("SELECT min(date_key) AS lo, max(date_key) AS hi FROM dwh.fact_sales").iloc[0]
    days = df_query("SELECT DISTINCT date_key FROM dwh.fact_sales ORDER BY 1")["date_key"].tolist()
    day = int(days[len(days) // 2])
    month_lo, month_hi = (day // 100) * 100 + 1, (day // 100) * 100 + 31
    r = df_query("SELECT invoice_id, customer_key FROM dwh.fact_sales WHERE date_key = %s LIMIT 1", (day,)).iloc[0]
    return {"day": day, "mlo": month_lo, "mhi": month_hi, "inv": r.invoice_id, "cust": int(r.customer_key)}


def latency_queries(sm):
    return [
        # (kelompok, jenis, nama, sql, params)
        ("Omzet per bulan", "mart", "mart.sales_daily",
         "SELECT date_trunc('month', sale_date) m, sum(revenue_idr) FROM mart.sales_daily GROUP BY 1", None),
        ("Omzet per bulan", "dwh", "fact_sales + dim_date",
         "SELECT d.year_month, sum(f.line_total_idr) FROM dwh.fact_sales f JOIN dwh.dim_date d ON d.date_key = f.date_key GROUP BY 1", None),
        ("Omzet per sub-kategori", "mart", "mart.sales_category_daily",
         "SELECT category, sub_category, sum(revenue_idr) FROM mart.sales_category_daily GROUP BY 1, 2", None),
        ("Omzet per sub-kategori", "dwh", "fact_sales + dim_product",
         "SELECT p.category, p.sub_category, sum(f.line_total_idr) FROM dwh.fact_sales f JOIN dwh.dim_product p ON p.product_key = f.product_key GROUP BY 1, 2", None),
        ("Segmen pelanggan", "mart", "mart.customer_segment_summary",
         "SELECT segment, sum(customers), sum(monetary_idr) FROM mart.customer_segment_summary GROUP BY 1", None),
        ("Segmen pelanggan", "dwh", "agregasi per pelanggan dari fact_sales",
         "SELECT count(*), sum(m) FROM (SELECT customer_key, sum(line_total_idr) m FROM dwh.fact_sales GROUP BY 1) x", None),
        ("15 produk terlaris", "mart", "mart.product_performance",
         "SELECT product_id, revenue_idr FROM mart.product_performance ORDER BY revenue_idr DESC LIMIT 15", None),
        ("15 produk terlaris", "dwh", "fact_sales + dim_product",
         "SELECT p.product_id, sum(f.line_total_idr) r FROM dwh.fact_sales f JOIN dwh.dim_product p ON p.product_key = f.product_key GROUP BY 1 ORDER BY 2 DESC LIMIT 15", None),
        ("Pola operasional", "dwh", "Satu hari (kunci partisi)",
         "SELECT count(*), sum(line_total_idr) FROM dwh.fact_sales WHERE date_key = %(day)s", sm),
        ("Pola operasional", "dwh", "Satu bulan (kunci partisi)",
         "SELECT count(*), sum(line_total_idr) FROM dwh.fact_sales WHERE date_key BETWEEN %(mlo)s AND %(mhi)s", sm),
        ("Pola operasional", "dwh", "Satu invoice (tanpa tanggal)",
         "SELECT * FROM dwh.fact_sales WHERE invoice_id = %(inv)s", sm),
        ("Pola operasional", "dwh", "Riwayat satu pelanggan",
         "SELECT date_key, sum(line_total_idr) FROM dwh.fact_sales WHERE customer_key = %(cust)s GROUP BY 1", sm),
    ]


def query_latency(runs=7) -> pd.DataFrame:
    sm = _samples()
    rows = []
    for grp, kind, name, sql, params in latency_queries(sm):
        try:
            times, n = bench(sql, params, runs=runs, warmup=1)
        except Exception as exc:  # noqa: BLE001
            log.warning("Query %s dilewati: %s", name, str(exc).splitlines()[0])
            continue
        rows.append({"kelompok": grp, "jenis": kind, "query": name, "median_ms": statistics.median(times),
                     "p95_ms": float(np.percentile(times, 95)), "min_ms": min(times), "baris_hasil": n})
    return pd.DataFrame(rows)


def speedup_table(lat: pd.DataFrame) -> pd.DataFrame:
    p = lat[lat.kelompok != "Pola operasional"].pivot(index="kelompok", columns="jenis", values="median_ms")
    if {"mart", "dwh"} <= set(p.columns):
        p["percepatan_x"] = p["dwh"] / p["mart"]
    return p.reset_index()


# ------------------------------------------------------------------ 6. pemangkasan partisi
def _walk(node, found, removed):
    if isinstance(node, dict):
        rel = node.get("Relation Name")
        if rel and rel.startswith("fact_sales_"):
            found.add(rel)
        removed.append(node.get("Subplans Removed", 0))
        for v in node.values():
            _walk(v, found, removed)
    elif isinstance(node, list):
        for v in node:
            _walk(v, found, removed)


def partition_pruning() -> pd.DataFrame:
    sm = _samples()
    total = int(scalar("SELECT count(*) FROM pg_inherits WHERE inhparent = 'dwh.fact_sales'::regclass"))
    cases = [("Satu hari (date_key =)", "SELECT count(*) FROM dwh.fact_sales WHERE date_key = %(day)s"),
             ("Satu bulan (date_key BETWEEN)", "SELECT count(*) FROM dwh.fact_sales WHERE date_key BETWEEN %(mlo)s AND %(mhi)s"),
             ("Satu invoice (tanpa date_key)", "SELECT count(*) FROM dwh.fact_sales WHERE invoice_id = %(inv)s"),
             ("Seluruh data", "SELECT count(*) FROM dwh.fact_sales")]
    rows = []
    c = _conn()
    try:
        with c.cursor() as cur:
            for name, sql in cases:
                cur.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, sm)
                plan = cur.fetchone()[0]
                plan = json.loads(plan) if isinstance(plan, str) else plan
                found, removed = set(), []
                _walk(plan, found, removed)
                rows.append({"query": name, "partisi_dibaca": len(found), "partisi_dibuang_saat_eksekusi": int(sum(removed)),
                             "partisi_total": total, "waktu_eksekusi_ms": plan[0]["Execution Time"]})
    finally:
        c.close()
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 7. throughput konkuren dan sumber daya
def _workloads(sm):
    lat = latency_queries(sm)
    pick = lambda kind, names: [(s, p) for g, k, n, s, p in lat if k == kind and (names is None or n in names)]
    return {
        "Dashboard (query mart)": pick("mart", None),
        "Analitik DWH (hari, bulan, pelanggan)": pick("dwh", {"Satu hari (kunci partisi)", "Satu bulan (kunci partisi)", "Riwayat satu pelanggan"}),
    }


def _worker(queries, deadline, out, errs):
    c = _conn()
    lat, i = [], 0
    try:
        with c.cursor() as cur:
            while time.perf_counter() < deadline:
                sql, params = queries[i % len(queries)]
                i += 1
                try:
                    lat.append(run_query(cur, sql, params)[0])
                except Exception:  # noqa: BLE001
                    errs.append(1)
    finally:
        c.close()
    out.extend(lat)


def concurrency(clients=(1, 2, 4, 8), seconds=15) -> tuple[pd.DataFrame, pd.DataFrame]:
    sm = _samples()
    rows, res = [], []
    for wl, queries in _workloads(sm).items():
        if not queries:
            continue
        for n in clients:
            out, errs, threads = [], [], []
            with Sampler(1.0) as s:
                t0 = time.perf_counter()
                deadline = t0 + seconds
                for _ in range(n):
                    t = threading.Thread(target=_worker, args=(queries, deadline, out, errs))
                    t.start()
                    threads.append(t)
                for t in threads:
                    t.join()
                wall = time.perf_counter() - t0
            rows.append({"beban": wl, "klien": n, "query_selesai": len(out), "galat": len(errs), "query_per_detik": len(out) / wall,
                         "median_ms": statistics.median(out) if out else np.nan,
                         "p95_ms": float(np.percentile(out, 95)) if out else np.nan})
            res.append({"beban": wl, "klien": n, **s.summary()})
            log.info("%s | %d klien: %.1f query/detik, p95 %.0f ms", wl, n, rows[-1]["query_per_detik"], rows[-1]["p95_ms"])
    return pd.DataFrame(rows), pd.DataFrame(res)


# ------------------------------------------------------------------ simpan dan jalankan semua
def save(name: str, df: pd.DataFrame):
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(RESULT_DIR / f"{name}.csv", index=False)


def run_all(quick: bool = False) -> dict:
    fr = FRACTIONS[:-1] if quick else FRACTIONS
    r = {"lingkungan": env_info(), "ukuran_data": data_size(), "file_sumber": source_files(), "durasi_etl": etl_durations()}
    log.info("Uji ingestion..."); r["ingestion"] = ingestion_scaling(fr)
    log.info("Uji skala query..."); r["skala_query"] = query_scaling(FRACTIONS)
    r["paralelisme"] = parallel_effect()
    log.info("Uji latensi..."); r["latensi"] = query_latency()
    r["pruning"] = partition_pruning()
    log.info("Uji konkuren..."); r["konkuren"], r["sumber_daya"] = concurrency(seconds=8 if quick else 15)
    for k, v in r.items():
        save(k, v)
    log.info("Hasil disimpan di %s", RESULT_DIR)
    return r


if __name__ == "__main__":
    run_all(quick="--quick" in sys.argv)
