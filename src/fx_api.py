"""Ambil kurs terbaru dari Frankfurter API dan tambahkan ke data/source/frankfurter/fx_rates_idr.csv.

Dipanggil oleh task `download_fx` di Airflow sebelum extract. Hanya mengambil tanggal sesudah baris terakhir di file,
sehingga pemanggilan harian ringan. Bila API timeout atau error HTTP, dicoba ulang dengan jeda 2, 4, dan 8 detik;
bila tetap gagal, file lama dipakai apa adanya (kurs hari kerja terakhir yang tersimpan) dan kejadiannya dicatat di
ops.etl_log. Task tidak gagal karena itu adalah perilaku yang dirancang.

Manual:  python -m src.fx_api
"""
import csv
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from src import config
from src.db import log_etl
from src.logger import get_logger

log = get_logger("fx_api")
BASE_URL = "https://api.frankfurter.dev/v1"
CURRENCIES = ["USD", "EUR", "CNY", "GBP"]
QUOTE = "IDR"
CSV_PATH = config.SOURCE_DIR / "frankfurter" / "fx_rates_idr.csv"


def _get_json(url, params):
    for attempt, wait in enumerate(config.RETRY_WAIT_SECONDS, start=1):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            log.warning("HTTP %s dari %s (percobaan %d)", r.status_code, url, attempt)
        except requests.RequestException as exc:
            log.warning("Permintaan gagal: %s (percobaan %d)", exc, attempt)
        time.sleep(wait)
    return None


def refresh(batch_id: str = None, today: date = None) -> int:
    """Kembalikan jumlah baris kurs baru yang ditambahkan (0 bila tidak ada atau API gagal)."""
    today = today or datetime.now(ZoneInfo("Asia/Jakarta")).date()
    if not CSV_PATH.exists():
        raise FileNotFoundError(f"{CSV_PATH} belum ada: jalankan sekali download awal (download_kurs.py)")
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    last = max(date.fromisoformat(r["rate_date"]) for r in rows)
    start = last + timedelta(days=1)
    if start > today:
        log_etl(batch_id, "download_fx", "SUCCESS", rows_out=0, message=f"kurs sudah terbaru sampai {last}")
        return 0

    new = []
    for cur in CURRENCIES:
        data = _get_json(f"{BASE_URL}/{start}..{today}", {"base": cur, "symbols": QUOTE})
        if data is None or not isinstance(data.get("rates"), dict):
            msg = f"API kurs gagal untuk {cur}; memakai kurs terakhir yang tersimpan ({last})"
            log.error(msg)
            log_etl(batch_id, "download_fx", "FAILED", message=msg)
            return 0          # semua mata uang atau tidak sama sekali, supaya file tetap konsisten
        new += [(d, cur, QUOTE, v[QUOTE]) for d, v in data["rates"].items()]
    existing = {(r["rate_date"], r["base_currency"]) for r in rows}
    new = sorted(r for r in set(new) if (r[0], r[1]) not in existing)
    if new:
        with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(new)
    log_etl(batch_id, "download_fx", "SUCCESS", rows_out=len(new), message=f"{start}..{today}")
    log.info("Kurs baru: %d baris (%s sampai %s)", len(new), start, today)
    return len(new)


if __name__ == "__main__":
    refresh()
