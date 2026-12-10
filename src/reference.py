"""Memuat tabel pemetaan dari data/reference/*.csv ke skema ref (file ini ikut di repositori)."""
import csv

from src import config
from src.logger import get_logger

log = get_logger("reference")


def load_city_map(conn) -> int:
    path = config.DATA_DIR / "reference" / "city_map.csv"
    if not path.exists():
        log.info("city_map.csv tidak ada: pemetaan kota dilewati")
        return 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [(r["source_country"].strip(), r["source_city"].strip(), r["city_en"].strip())
                for r in csv.DictReader(f) if r.get("source_city", "").strip() and r.get("city_en", "").strip()]
    with conn.cursor() as cur:
        cur.executemany("""INSERT INTO ref.city_map (source_country, source_city, city_en) VALUES (%s,%s,%s)
                           ON CONFLICT (source_country, source_city) DO UPDATE SET city_en = EXCLUDED.city_en""", rows)
    log.info("ref.city_map: %d pemetaan kota dimuat dari %s", len(rows), path.name)
    return len(rows)
