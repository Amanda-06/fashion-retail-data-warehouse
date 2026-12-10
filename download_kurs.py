"""
Download kurs harian ke IDR dari API Frankfurter (v1) untuk USD, EUR, CNY, GBP.
Tujuan: mendapatkan file sumber kurs + bukti jumlah record, periode, dan ukuran.
Jalankan dari folder proyek:   .venv\\Scripts\\python.exe download_kurs.py
Hasil:
  data/source/frankfurter/raw_json/<mata_uang>_<awal>_<akhir>.json   (jawaban API apa adanya)
  data/source/frankfurter/fx_rates_idr.csv                          (gabungan, tabel datar)
"""
import csv, json, sys, time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

BASE_URL = "https://api.frankfurter.dev/v1"
CURRENCIES = ["USD", "EUR", "CNY", "GBP"]        # mata uang di data transaksi
QUOTE = "IDR"
# Mulai 7 hari sebelum data (1 Jan 2023 hari Minggu: butuh kurs hari kerja sebelumnya)
START = date(2022, 12, 24)
END = date(2025, 3, 18)                          # tanggal transaksi terakhir
CHUNK_DAYS = 30                                  # per permintaan, aman dari pengelompokan rentang panjang
OUT = Path("data/source/frankfurter")
RAW = OUT / "raw_json"


def get_json(url, params, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            print(f"  HTTP {r.status_code} untuk {r.url}")
        except requests.RequestException as e:
            print(f"  gagal ({e})")
        time.sleep(2 ** (i + 1))                 # tunggu 2, 4, 8 detik
    raise SystemExit(f"Gagal setelah {tries} percobaan: {url} {params}")


def main():
    RAW.mkdir(parents=True, exist_ok=True)

    # 1) pastikan semua kode mata uang didukung
    supported = get_json(f"{BASE_URL}/currencies", {})
    missing = [c for c in CURRENCIES + [QUOTE] if c not in supported]
    if missing:
        raise SystemExit(f"Mata uang tidak didukung API: {missing}")
    print("Semua mata uang didukung:", CURRENCIES + [QUOTE])

    # 2) ambil per mata uang, per potongan 30 hari
    rows = []
    for cur in CURRENCIES:
        s = START
        while s <= END:
            e = min(s + timedelta(days=CHUNK_DAYS - 1), END)
            fname = RAW / f"{cur}_{s}_{e}.json"
            data = get_json(f"{BASE_URL}/{s}..{e}", {"base": cur, "symbols": QUOTE})
            fname.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            rates = data.get("rates")
            if not isinstance(rates, dict):
                print("Struktur jawaban tidak terduga, cuplikan:", str(data)[:300])
                raise SystemExit(1)
            for d, v in rates.items():
                rows.append((d, cur, QUOTE, v[QUOTE]))
            print(f"{cur} {s}..{e}: {len(rates)} tanggal")
            s = e + timedelta(days=1)
            time.sleep(0.3)                      # sopan ke server

    # 3) simpan gabungan, buang duplikat tanggal di batas potongan
    rows = sorted(set(rows))
    with open(OUT / "fx_rates_idr.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rate_date", "base_currency", "quote_currency", "rate"])
        w.writerows(rows)

    # 4) ringkasan untuk laporan
    print("\n=== RINGKASAN ===")
    for cur in CURRENCIES:
        ds = sorted(r[0] for r in rows if r[1] == cur)
        expected_bd = sum(1 for i in range((END - START).days + 1)
                          if (START + timedelta(days=i)).weekday() < 5)
        print(f"{cur}: {len(ds)} tanggal, {ds[0]} -> {ds[-1]} (hari kerja di rentang: {expected_bd})")
    size_kb = (OUT / "fx_rates_idr.csv").stat().st_size / 1024
    print(f"Total record: {len(rows)} | ukuran CSV: {size_kb:.1f} KB")
    print("Contoh 3 baris:", rows[:3])


if __name__ == "__main__":
    main()
