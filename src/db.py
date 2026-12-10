"""Utilitas database: koneksi, retry, pencatatan ke ops.etl_log, dan batch."""
import functools
import time
from contextlib import contextmanager
from datetime import datetime

import psycopg2

from src import config
from src.logger import get_logger

log = get_logger("db")


def connect(autocommit: bool = False):
    """Sambung ke DWH. Gagal sambung dicoba lagi (jeda 2, 4, 8, 16, 30 detik) karena server bisa sedang sibuk."""
    waits = (2, 4, 8, 16, 30)
    for attempt in range(len(waits) + 1):
        try:
            conn = psycopg2.connect(connect_timeout=30, client_encoding="UTF8", **config.DB)
            conn.autocommit = autocommit
            return conn
        except psycopg2.OperationalError as exc:
            if attempt == len(waits):
                raise
            log.warning("Sambung ke database gagal (%s). Coba lagi dalam %ds", str(exc).splitlines()[0], waits[attempt])
            time.sleep(waits[attempt])


@contextmanager
def transaction():
    """Satu transaksi: commit jika sukses, rollback jika gagal."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def with_retry(func):
    """Ulangi fungsi sampai RETRY_MAX kali dengan jeda 2, 4, 8 detik (backoff)."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        for attempt in range(1, config.RETRY_MAX + 1):
            try:
                return func(*args, **kwargs)
            except (FileNotFoundError, ValueError):
                raise  # kesalahan data/konfigurasi: mengulang tidak akan membantu
            except Exception as exc:  # noqa: BLE001
                if attempt == config.RETRY_MAX:
                    log.error("%s gagal setelah %d percobaan: %s", func.__name__, attempt, exc)
                    raise
                wait = config.RETRY_WAIT_SECONDS[min(attempt - 1, len(config.RETRY_WAIT_SECONDS) - 1)]
                log.warning("%s gagal (percobaan %d): %s. Ulang dalam %ds", func.__name__, attempt, exc, wait)
                try:
                    log_etl(kwargs.get("batch_id"), func.__name__, "RETRY", message=str(exc)[:500])
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(wait)
    return wrapper


def log_etl(batch_id, task_name, status, rows_in=None, rows_out=None, rows_rejected=None,
            duration_seconds=None, message=None, dag_id=None):
    """Catat ke ops.etl_log dengan koneksi sendiri (tetap tersimpan walau transaksi utama rollback)."""
    conn = connect(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO ops.etl_log (batch_id, dag_id, task_name, status, rows_in, rows_out,
                                            rows_rejected, duration_seconds, message)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (batch_id, dag_id, task_name, status, rows_in, rows_out, rows_rejected,
                 duration_seconds, message))
    finally:
        conn.close()


def new_batch(note: str = "") -> str:
    """Buat batch baru (satu kali jalan pipeline) dan kembalikan batch_id."""
    now = datetime.now()
    batch_id = now.strftime("B%Y%m%d_%H%M%S_%f")[:-3]
    conn = connect(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO ops.batch_control (batch_id, run_date, status, note) "
                        "VALUES (%s,%s,'RUNNING',%s)", (batch_id, now.date(), note))
    finally:
        conn.close()
    return batch_id


def finish_batch(batch_id: str, status: str, note: str = None):
    conn = connect(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE ops.batch_control SET status=%s, finished_at=now(), "
                        "note=COALESCE(%s, note) WHERE batch_id=%s", (status, note, batch_id))
    finally:
        conn.close()
