"""Membangun tabel fitur harian dari mart.sales_daily (+ kalender promo dari dwh.dim_promotion).

Dua kumpulan fitur:
  BASELINE_FEATURES : hanya temporal dan historis (kalender + lag/rata-rata bergerak omzet).
  FULL_FEATURES     : baseline + promo + kurs + toko + komposisi penjualan.
Aturan anti-bocor: semua nilai yang dihasilkan pada hari yang sama (omzet, order, kurs, komposisi, ...) hanya
dipakai lewat lag >= 1 hari. Yang boleh memakai nilai hari-H hanya yang sudah diketahui sebelumnya:
kalender dan kalender promo.
"""
import numpy as np
import pandas as pd

from src.db import connect

TARGET = "revenue_idr"

CALENDAR = ["day_of_week", "is_weekend", "day_of_month", "month", "quarter", "week_of_year"]
HISTORY = ["lag_1", "lag_7", "lag_14", "lag_28", "roll_mean_7", "roll_mean_14", "roll_mean_28", "roll_std_7"]
BASELINE_FEATURES = CALENDAR + HISTORY

PROMO = ["promo_active", "max_promo_discount", "days_into_promo", "days_to_promo_end", "days_to_next_promo"]
FX = ["fx_usd_lag1", "fx_eur_lag1", "fx_cny_lag1", "fx_gbp_lag1",
      "fx_usd_chg7", "fx_eur_chg7", "fx_cny_chg7", "fx_gbp_chg7"]
STORE = ["active_stores_lag1"]
MIX = ["orders_lag1", "units_lag1", "return_share_lag1", "share_discounted_lag1", "avg_discount_lag1",
       "share_new_customers_lag1", "share_rev_usd_lag1", "share_rev_eur_lag1", "share_rev_cny_lag1",
       "share_rev_gbp_lag1", "share_cat_feminine_lag1", "share_cat_masculine_lag1", "share_cat_children_lag1"]
FULL_FEATURES = BASELINE_FEATURES + PROMO + FX + STORE + MIX

FEATURE_GROUPS = {"kalender": CALENDAR, "historis": HISTORY, "promo": PROMO, "kurs": FX,
                  "toko": STORE, "komposisi": MIX}


def load_daily() -> pd.DataFrame:
    conn = connect(autocommit=True)
    try:
        daily = pd.read_sql("SELECT * FROM mart.sales_daily ORDER BY sale_date", conn)
        promos = pd.read_sql("SELECT start_date, end_date, discount_rate FROM dwh.dim_promotion", conn)
    finally:
        conn.close()
    daily["sale_date"] = pd.to_datetime(daily["sale_date"])
    for c in daily.columns:
        if c not in ("sale_date", "refreshed_at", "promo_active", "is_weekend"):
            daily[c] = pd.to_numeric(daily[c], errors="coerce")
    promos["start_date"] = pd.to_datetime(promos["start_date"])
    promos["end_date"] = pd.to_datetime(promos["end_date"])
    promos["discount_rate"] = pd.to_numeric(promos["discount_rate"])
    return daily.set_index("sale_date"), promos


def _promo_features(index: pd.DatetimeIndex, promos: pd.DataFrame) -> pd.DataFrame:
    """Fitur dari kalender promo (diketahui jauh hari, jadi boleh memakai nilai hari-H)."""
    cap = 60
    rows = []
    starts = promos["start_date"].sort_values().to_numpy()
    for d in index:
        active = promos[(promos["start_date"] <= d) & (promos["end_date"] >= d)]
        if len(active):
            main = active.sort_values("discount_rate", ascending=False).iloc[0]
            into = (d - active["start_date"].min()).days
            to_end = (active["end_date"].max() - d).days
            nxt = 0
            mx = float(active["discount_rate"].max())
            act = 1
        else:
            future = starts[starts > np.datetime64(d)]
            nxt = min((pd.Timestamp(future[0]) - d).days, cap) if len(future) else cap
            into = to_end = 0
            mx = 0.0
            act = 0
        rows.append((act, mx, into, to_end, nxt))
    return pd.DataFrame(rows, index=index, columns=PROMO)


def build_features(daily: pd.DataFrame, promos: pd.DataFrame) -> pd.DataFrame:
    y = daily[TARGET].astype(float)
    df = pd.DataFrame(index=daily.index)
    df[TARGET] = y

    # --- kalender
    df["day_of_week"] = daily.index.dayofweek
    df["is_weekend"] = (daily.index.dayofweek >= 5).astype(int)
    df["day_of_month"] = daily.index.day
    df["month"] = daily.index.month
    df["quarter"] = daily.index.quarter
    df["week_of_year"] = daily.index.isocalendar().week.astype(int).to_numpy()

    # --- historis (selalu digeser >= 1 hari)
    for k in (1, 7, 14, 28):
        df[f"lag_{k}"] = y.shift(k)
    past = y.shift(1)
    for w in (7, 14, 28):
        df[f"roll_mean_{w}"] = past.rolling(w).mean()
    df["roll_std_7"] = past.rolling(7).std()

    # --- promo (kalender promo diketahui sebelumnya)
    df = df.join(_promo_features(daily.index, promos))

    # --- kurs: nilai kemarin dan perubahan 7 hari (kurs hari ini belum diketahui saat memprediksi)
    for cur in ("usd", "eur", "cny", "gbp"):
        s = daily[f"fx_{cur}_idr"].astype(float)
        df[f"fx_{cur}_lag1"] = s.shift(1)
        df[f"fx_{cur}_chg7"] = s.shift(1) / s.shift(8) - 1

    # --- toko dan komposisi penjualan: hanya nilai kemarin
    df["active_stores_lag1"] = daily["active_stores"].astype(float).shift(1)
    df["orders_lag1"] = daily["orders"].astype(float).shift(1)
    df["units_lag1"] = daily["units_net"].astype(float).shift(1)
    df["return_share_lag1"] = daily["return_share"].astype(float).shift(1)
    df["share_discounted_lag1"] = daily["share_discounted_lines"].astype(float).shift(1)
    df["avg_discount_lag1"] = daily["avg_discount_effective"].astype(float).shift(1)
    df["share_new_customers_lag1"] = daily["share_new_customers"].astype(float).shift(1)
    for c in ("usd", "eur", "cny", "gbp"):
        df[f"share_rev_{c}_lag1"] = daily[f"share_rev_{c}"].astype(float).shift(1)
    for c in ("feminine", "masculine", "children"):
        df[f"share_cat_{c}_lag1"] = daily[f"share_cat_{c}"].astype(float).shift(1)

    return df


def split_by_time(df: pd.DataFrame, train_frac: float = 0.8):
    """Pembagian berdasarkan waktu: 80% hari awal untuk latih, 20% hari akhir untuk uji.
    Batas dihitung dari panjang seluruh deret (bukan dari baris yang lolos syarat lag), supaya
    kedua model memakai batas dan baris yang sama."""
    cutoff = df.index[int(len(df) * train_frac)]
    usable = df.dropna(subset=BASELINE_FEATURES)      # baris yang punya lag_28 lengkap (sama untuk kedua model)
    train = usable[usable.index < cutoff]
    test = usable[usable.index >= cutoff]
    return train, test, cutoff
