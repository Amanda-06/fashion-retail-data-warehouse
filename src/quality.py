"""Mesin quality gate.

Tiap aturan = predikat SQL untuk baris GAGAL (alias tabel: t).
  0 gagal            -> PASS
  gagal <= 5%        -> QUARANTINE: baris ke ops.quarantine, dihapus dari tabel, proses lanjut
  gagal  > 5%        -> HOLD: batch ditahan (QualityHold)
  hold_always=True   -> HOLD bila ada satu baris pun gagal (mis. kurs)
Setiap hasil dicatat di ops.quality_result (koneksi sendiri, tetap tersimpan walau transaksi di-rollback).
"""
from src import config
from src.db import connect
from src.logger import get_logger

log = get_logger("quality")


class QualityHold(Exception):
    """Batch ditahan karena quality gate gagal."""


def record(batch_id, table, code, desc, total, failed, outcome, threshold=None):
    conn = connect(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO ops.quality_result (batch_id, table_name, rule_code, rule_description,
                          total_rows, failed_rows, threshold_pct, outcome)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (batch_id, table, code, desc, total, failed,
                 config.QUALITY_FAIL_THRESHOLD_PCT if threshold is None else threshold, outcome))
    finally:
        conn.close()


def apply_rule(conn, batch_id, relation, code, desc, predicate, hold_always=False):
    """Jalankan satu aturan pada tabel `relation` (mis. 'staging.transactions'). Mengembalikan jumlah gagal."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {relation}")
        total = cur.fetchone()[0]
        cur.execute(f"SELECT count(*) FROM {relation} t WHERE {predicate}")
        failed = cur.fetchone()[0]

        pct = 100.0 * failed / total if total else 0.0
        if failed == 0:
            outcome = "PASS"
        elif hold_always or pct > config.QUALITY_FAIL_THRESHOLD_PCT:
            outcome = "HOLD"
        else:
            outcome = "QUARANTINE"

        record(batch_id, relation, code, desc, total, failed, outcome,
               threshold=0 if hold_always else None)
        log.info("[%s] %-6s %-10s gagal %s dari %s (%.3f%%)", relation, code, outcome,
                 f"{failed:,}", f"{total:,}", pct)

        if outcome == "HOLD":
            raise QualityHold(f"{code} pada {relation}: {failed:,} dari {total:,} baris gagal "
                              f"({pct:.2f}%) - {desc}")
        if outcome == "QUARANTINE":
            cur.execute(
                f"""INSERT INTO ops.quarantine (batch_id, table_name, rule_code, reason, row_data)
                    SELECT %s, %s, %s, %s, to_jsonb(t) FROM {relation} t WHERE {predicate}""",
                (batch_id, relation, code, desc))
            cur.execute(f"DELETE FROM {relation} t WHERE {predicate}")
    return failed


def record_check(conn, batch_id, relation, code, desc, total, failed, hold_always=True, info=False):
    """Pemeriksaan hitungan (tanpa karantina), mis. rekonsiliasi raw vs clean."""
    pct = 100.0 * failed / total if total else 0.0
    if failed == 0:
        outcome = "PASS"
    elif hold_always or pct > config.QUALITY_FAIL_THRESHOLD_PCT:
        outcome = "HOLD"
    else:
        outcome = "PASS" if info else "QUARANTINE"   # info: baris dibuang/disaring, bukan dikarantina
    record(batch_id, relation, code, desc, total, failed, outcome,
           threshold=0 if hold_always else None)
    log.info("[%s] %-6s %-10s selisih %s dari %s", relation, code, outcome, f"{failed:,}", f"{total:,}")
    if outcome == "HOLD":
        raise QualityHold(f"{code} pada {relation}: {failed:,} dari {total:,} - {desc}")
