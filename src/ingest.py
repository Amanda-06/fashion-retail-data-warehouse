"""Ingestion: file sumber (CSV) -> zona raw (PostgreSQL), apa adanya (semua teks) + kolom lineage.

Jalankan:  python -m src.ingest                 (semua sumber)
           python -m src.ingest transactions    (satu sumber)
Aman dijalankan ulang: file dengan isi yang sama (sha256 sama) dilewati.
"""
import hashlib
import io
import sys
import time
from pathlib import Path

import pandas as pd

from src import config
from src.db import connect, finish_batch, log_etl, new_batch, with_retry
from src.logger import get_logger

log = get_logger("ingest")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def detect_sep(path: Path) -> str:
    """Pemisah kolom ditebak dari baris header (file sumber memakai ; atau ,)."""
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        header = f.readline()
    return max([";", ",", "\t", "|"], key=header.count)


@with_retry
def ingest_source(name: str, batch_id: str) -> dict:
    spec = config.SOURCES[name]
    path = config.SOURCE_DIR / spec["file"]
    if not path.exists():
        raise FileNotFoundError(f"File sumber tidak ditemukan: {path}")

    started = time.time()
    digest = sha256_of(path)
    size = path.stat().st_size
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT batch_id FROM ops.file_registry WHERE source_name=%s AND sha256=%s",
                        (name, digest))
            seen = cur.fetchone()
            if seen:
                msg = f"dilewati: file identik sudah dimuat pada batch {seen[0]}"
                log.info("[%s] %s", name, msg)
                log_etl(batch_id, f"ingest_{name}", "SKIPPED", message=msg)
                return {"source": name, "rows": 0, "skipped": True}

            sep = detect_sep(path)
            cols = spec["columns"]
            total = 0
            target = ", ".join(cols + ["_batch_id", "_source_file"])
            log_etl(batch_id, f"ingest_{name}", "STARTED", message=f"{path.name} ({size/1e6:.1f} MB)")

            reader = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False, na_filter=False,
                                 encoding="utf-8-sig", chunksize=config.CHUNK_ROWS)
            for chunk in reader:
                if chunk.shape[1] != len(cols):
                    raise ValueError(f"{path.name}: jumlah kolom {chunk.shape[1]} != yang diharapkan "
                                     f"{len(cols)} (kolom wajib hilang/bertambah)")
                chunk.columns = cols
                chunk["_batch_id"] = batch_id
                chunk["_source_file"] = path.name
                buf = io.StringIO()
                chunk.to_csv(buf, index=False, header=False)
                buf.seek(0)
                cur.copy_expert(f"COPY {spec['table']} ({target}) FROM STDIN WITH (FORMAT csv)", buf)
                total += len(chunk)
                log.info("[%s] %s baris dimuat...", name, f"{total:,}")

            cur.execute("""INSERT INTO ops.file_registry
                           (batch_id, source_name, source_file, sha256, size_bytes, row_count)
                           VALUES (%s,%s,%s,%s,%s,%s)""",
                        (batch_id, name, str(path.name), digest, size, total))
        conn.commit()          # tabel raw + registry tersimpan bersama-sama, atau tidak sama sekali
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    secs = round(time.time() - started, 2)
    log_etl(batch_id, f"ingest_{name}", "SUCCESS", rows_in=total, rows_out=total, duration_seconds=secs)
    log.info("[%s] selesai: %s baris, %.1f detik", name, f"{total:,}", secs)
    return {"source": name, "rows": total, "skipped": False}


def run(sources=None) -> str:
    sources = sources or list(config.SOURCES)
    batch_id = new_batch(note="ingestion: " + ", ".join(sources))
    try:
        results = [ingest_source(s, batch_id=batch_id) for s in sources]
    except Exception as exc:  # noqa: BLE001
        finish_batch(batch_id, "FAILED", str(exc)[:500])
        raise
    finish_batch(batch_id, "SUCCESS")
    log.info("Batch %s selesai: %s", batch_id, results)
    return batch_id


if __name__ == "__main__":
    run(sys.argv[1:] or None)
