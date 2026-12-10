"""Daftar kota non-Latin yang belum dipetakan (dari clean.customers) -> data/reference/city_unmapped.csv.
Salin barisnya ke data/reference/city_map.csv (isi kolom city_en), lalu jalankan ulang: python -m src.transform
Jalankan:  python scripts/export_city_list.py
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config          # noqa: E402
from src.db import connect      # noqa: E402

conn = connect(autocommit=True)
with conn.cursor() as cur:
    cur.execute("""SELECT c.country_orig, c.city_original, count(*) AS jumlah_pelanggan FROM (
                       SELECT s.country AS country_orig, c.city_original, c.city FROM clean.customers c
                       JOIN staging.customers s USING (customer_id)) c
                   WHERE c.city_original = c.city AND c.city ~ '[^\\x01-\\x7F]'
                   GROUP BY 1, 2 ORDER BY 3 DESC""")
    rows = cur.fetchall()
out = config.DATA_DIR / "reference" / "city_unmapped.csv"
with open(out, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["source_country", "source_city", "jumlah_pelanggan", "city_en"])
    w.writerows([(a, b, n, "") for a, b, n in rows])
print(f"{len(rows)} kota belum dipetakan -> {out}")
