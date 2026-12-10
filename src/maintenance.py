"""Pemeliharaan database: backup, verifikasi, retensi, uji pemulihan (DR), dan pembersihan staging.

Dipanggil oleh Airflow, tetapi bisa juga dijalankan manual:
  python -m src.maintenance backup           pg_dump skema dwh, mart, ops, ref -> backups/*.dump (lalu diverifikasi)
  python -m src.maintenance verify [file]    pg_restore --list pada backup terbaru (atau file tertentu)
  python -m src.maintenance prune            hapus backup yang lebih tua dari BACKUP_RETENTION_DAYS (default 30)
  python -m src.maintenance restore-test     pulihkan backup terbaru ke database sementara, bandingkan jumlah baris, hapus
  python -m src.maintenance cleanup-staging  kosongkan raw, staging, clean (hanya bila ETL_TRUNCATE_STAGING=true
                                             dan ada backup terverifikasi yang masih baru)

Skema raw, staging, dan clean tidak ikut dibackup karena dapat dibentuk ulang dari file sumber di data/source.
"""
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import psycopg2

from src import config
from src.db import connect, log_etl
from src.logger import get_logger

log = get_logger("maintenance")

BACKUP_DIR = Path(os.getenv("BACKUP_DIR", config.PROJECT_ROOT / "backups"))
RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "30"))
SCHEMAS = [s.strip() for s in os.getenv("BACKUP_SCHEMAS", "dwh,mart,ops,ref").split(",") if s.strip()]
MAX_BACKUP_AGE_HOURS = 24
CHECK_TABLES = ["dwh.fact_sales", "dwh.dim_customer", "dwh.dim_product", "dwh.fact_exchange_rate",
                "dwh.fact_supplier_cost", "mart.sales_daily", "ops.etl_log"]


CONTAINER = os.getenv("DWH_CONTAINER", "dwh-postgres")


def _env():
    return {**os.environ, "PGPASSWORD": config.DB["password"]}


def _use_docker() -> bool:
    """Bila pg_dump/pg_restore tidak terpasang di komputer (umum di Windows), jalankan lewat container Postgres."""
    return shutil.which("pg_dump") is None and shutil.which("docker") is not None


def _pg(tool, args, dbname=None, stdin_path=None, stdout_path=None):
    """Jalankan pg_dump/pg_restore, langsung atau lewat `docker exec` di container database."""
    conn = ["-U", config.DB["user"], "-d", dbname or config.DB["dbname"]]
    if _use_docker():
        cmd = ["docker", "exec", *(["-i"] if stdin_path else []), "-e", f"PGPASSWORD={config.DB['password']}",
               CONTAINER, tool, *conn, *args]
    else:
        if shutil.which(tool) is None:
            raise RuntimeError(f"{tool} tidak ditemukan. Pasang PostgreSQL client atau jalankan container {CONTAINER} "
                               "dan pastikan perintah docker tersedia.")
        cmd = [tool, "-h", config.DB["host"], "-p", str(config.DB["port"]), *conn, *args]
    fin = open(stdin_path, "rb") if stdin_path else None
    fout = open(stdout_path, "wb") if stdout_path else None
    try:
        res = subprocess.run(cmd, env=_env(), stdin=fin, stdout=fout if fout else subprocess.PIPE,
                             stderr=subprocess.PIPE)
    finally:
        for f in (fin, fout):
            if f:
                f.close()
    if res.returncode != 0:
        raise RuntimeError(f"{tool} gagal (kode {res.returncode}): {(res.stderr or b'').decode('utf-8', 'replace').strip()[:600]}")
    return (res.stdout or b"").decode("utf-8", "replace")


def latest_backup() -> Path | None:
    files = sorted(BACKUP_DIR.glob("fashion_dwh_*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def backup(batch_id: str = None) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    name = f"fashion_dwh_{datetime.now():%Y%m%d_%H%M%S}.dump"
    tmp, final = BACKUP_DIR / (name + ".part"), BACKUP_DIR / name
    log_etl(batch_id, "backup", "STARTED", message=f"skema: {', '.join(SCHEMAS)}")
    try:
        _pg("pg_dump", ["-Fc", *sum([["-n", s] for s in SCHEMAS], [])], stdout_path=tmp)
        tmp.rename(final)
        n_obj = verify(final)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        log_etl(batch_id, "backup", "FAILED", message=str(exc)[:500])
        raise
    secs = round(time.time() - t0, 2)
    mb = final.stat().st_size / 1e6
    log_etl(batch_id, "backup", "SUCCESS", duration_seconds=secs, message=f"{final.name} ({mb:,.1f} MB, {n_obj} objek)")
    log.info("Backup selesai: %s (%.1f MB, %d objek, %.1f detik)", final.name, mb, n_obj, secs)
    return final


def verify(path: Path = None) -> int:
    """Pastikan file backup terbaca utuh oleh pg_restore. Mengembalikan jumlah objek di dalamnya."""
    path = Path(path) if path else latest_backup()
    if not path or not path.exists():
        raise FileNotFoundError("Belum ada file backup")
    if _use_docker():
        out = _pg("pg_restore", ["--list"], stdin_path=path)
    else:
        out = _pg("pg_restore", ["--list", str(path)])
    n = sum(1 for ln in out.splitlines() if ln and not ln.startswith(";"))
    if n == 0:
        raise RuntimeError(f"Backup {path.name} tidak berisi objek apa pun")
    log.info("Verifikasi %s: %d objek terbaca", path.name, n)
    return n


def prune(batch_id: str = None) -> int:
    cutoff = datetime.now() - timedelta(days=RETENTION_DAYS)
    removed = 0
    for f in BACKUP_DIR.glob("fashion_dwh_*.dump"):
        if datetime.fromtimestamp(f.stat().st_mtime) < cutoff:
            f.unlink()
            removed += 1
    log_etl(batch_id, "backup_prune", "SUCCESS", rows_out=removed, message=f"retensi {RETENTION_DAYS} hari")
    log.info("Retensi %d hari: %d backup lama dihapus", RETENTION_DAYS, removed)
    return removed


def _counts(dbname):
    conn = psycopg2.connect(connect_timeout=30, **{**config.DB, "dbname": dbname})
    try:
        out = {}
        with conn.cursor() as cur:
            for t in CHECK_TABLES:
                cur.execute(f"SELECT count(*) FROM {t}")
                out[t] = cur.fetchone()[0]
        return out
    finally:
        conn.close()


def restore_test(batch_id: str = None) -> dict:
    """Latihan pemulihan bencana: pulihkan backup terbaru ke database sementara lalu bandingkan jumlah baris."""
    path = latest_backup()
    if not path:
        raise FileNotFoundError("Belum ada file backup untuk diuji")
    test_db = f"{config.DB['dbname']}_restore_test"
    t0 = time.time()
    admin = connect(autocommit=True)
    try:
        with admin.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{test_db}"')
            cur.execute(f'CREATE DATABASE "{test_db}"')
        flags = ["--no-owner", "--no-privileges", "--exit-on-error"]
        if _use_docker():
            _pg("pg_restore", flags, dbname=test_db, stdin_path=path)
        else:
            _pg("pg_restore", [*flags, str(path)], dbname=test_db)
        asli, pulih = _counts(config.DB["dbname"]), _counts(test_db)
    finally:
        with admin.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{test_db}"')
        admin.close()
    beda = {t: (asli[t], pulih[t]) for t in CHECK_TABLES if asli[t] != pulih[t]}
    # etl_log terus bertambah setelah backup dibuat, jadi hanya tabel data yang harus sama persis
    beda.pop("ops.etl_log", None)
    secs = round(time.time() - t0, 1)
    if beda:
        msg = f"uji pemulihan GAGAL, jumlah baris berbeda: {beda}"
        log_etl(batch_id, "restore_test", "FAILED", message=msg[:500])
        raise RuntimeError(msg)
    log_etl(batch_id, "restore_test", "SUCCESS", duration_seconds=secs, message=f"{path.name}: {pulih}"[:500])
    log.info("Uji pemulihan OK dalam %.1f detik (RTO terukur). Jumlah baris: %s", secs, pulih)
    return pulih


def cleanup_staging(batch_id: str = None) -> list:
    """Kosongkan raw, staging, dan clean setelah load dan backup sukses (hemat penyimpanan)."""
    if os.getenv("ETL_TRUNCATE_STAGING", "false").lower() != "true":
        msg = "dilewati: ETL_TRUNCATE_STAGING bukan 'true'"
        log_etl(batch_id, "cleanup_staging", "SKIPPED", message=msg)
        log.info("Pembersihan staging %s", msg)
        return []
    bk = latest_backup()
    if not bk or datetime.now() - datetime.fromtimestamp(bk.stat().st_mtime) > timedelta(hours=MAX_BACKUP_AGE_HOURS):
        raise RuntimeError("Pembersihan dibatalkan: tidak ada backup yang lebih baru dari "
                           f"{MAX_BACKUP_AGE_HOURS} jam")
    verify(bk)
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT schemaname || '.' || tablename FROM pg_tables "
                        "WHERE schemaname IN ('raw', 'staging', 'clean') ORDER BY 1")
            tables = [r[0] for r in cur.fetchall()]
            if tables:
                cur.execute("TRUNCATE " + ", ".join(tables))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        log_etl(batch_id, "cleanup_staging", "FAILED", message=str(exc)[:500])
        raise
    finally:
        conn.close()
    log_etl(batch_id, "cleanup_staging", "SUCCESS", rows_out=len(tables), message=f"{len(tables)} tabel dikosongkan")
    log.info("Staging dibersihkan: %d tabel dikosongkan (backup %s)", len(tables), bk.name)
    return tables


COMMANDS = {"backup": backup, "prune": prune, "restore-test": restore_test, "cleanup-staging": cleanup_staging}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "verify":
        verify(Path(sys.argv[2]) if len(sys.argv) > 2 else None)
    elif cmd in COMMANDS:
        COMMANDS[cmd]()
    else:
        sys.exit(__doc__)
