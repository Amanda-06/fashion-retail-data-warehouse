"""Akses data dashboard: hanya membaca skema mart (dan ops untuk status pipeline) lewat akun bi_reader."""
import os
import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
import psycopg2
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config  # noqa: E402  (membaca .env)

TTL = 300  # detik; mart hanya berubah setelah ETL harian


def _params():
    user = os.getenv("BI_DB_USER") or config.DB["user"]
    password = os.getenv("BI_DB_PASSWORD") or config.DB["password"]
    return {**config.DB, "user": user, "password": password}


@st.cache_data(ttl=TTL, show_spinner=False)
def query(sql: str, params=None) -> pd.DataFrame:
    conn = psycopg2.connect(connect_timeout=15, client_encoding="UTF8", **_params())
    try:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(sql, params)
            cols = [c[0] for c in cur.description]
            df = pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        conn.close()
    for c in df.columns:
        s = df[c].dropna()
        if len(s) and isinstance(s.iloc[0], Decimal):
            df[c] = df[c].astype(float)
    return df


def sales_daily() -> pd.DataFrame:
    df = query("SELECT * FROM mart.sales_daily ORDER BY sale_date")
    df["sale_date"] = pd.to_datetime(df["sale_date"])
    df["promo_active"] = df["promo_active"].fillna(False).astype(bool)
    return df


def category_daily() -> pd.DataFrame:
    df = query("SELECT sale_date, category, sub_category, revenue_idr, margin_idr, units_net FROM mart.sales_category_daily")
    df["sale_date"] = pd.to_datetime(df["sale_date"])
    return df


def product_performance() -> pd.DataFrame:
    return query("SELECT * FROM mart.product_performance")


def promo_effect() -> pd.DataFrame:
    return query("SELECT * FROM mart.promo_effect")


def customer_segment() -> pd.DataFrame:
    """Ringkasan pelanggan per segmen, usia, gender, negara (kecil, dibangun dari mart.customer_rfm)."""
    return query("SELECT segment, age_group, gender, country, customers, monetary_idr FROM mart.customer_segment_summary")


def supplier_comparison() -> pd.DataFrame:
    return query("SELECT * FROM mart.supplier_comparison")


def latest_run() -> str | None:
    df = query("SELECT run_id FROM mart.model_metrics ORDER BY created_at DESC LIMIT 1")
    return df.run_id.iloc[0] if len(df) else None

def forecast_future(run_id: str) -> pd.DataFrame:
    """Prediksi hari-hari setelah data terakhir (python -m src.ml.forecast). Kosong bila belum dibuat."""
    try:
        df = query("SELECT model_name, forecast_date, horizon_days, predicted_idr, lower_idr, upper_idr, promo_active "
                   "FROM mart.forecast_future WHERE run_id = %(r)s ORDER BY model_name, forecast_date", {"r": run_id})
    except Exception:  # noqa: BLE001  (tabel belum ada atau belum ada hak baca)
        return pd.DataFrame()
    df["forecast_date"] = pd.to_datetime(df["forecast_date"])
    return df

def model_tables(run_id: str):
    met = query("SELECT * FROM mart.model_metrics WHERE run_id = %(r)s", {"r": run_id}).set_index("model_name")
    fc = query("SELECT model_name, forecast_date, split, actual_idr, predicted_idr FROM mart.forecast_result "
               "WHERE run_id = %(r)s ORDER BY forecast_date", {"r": run_id})
    fc["forecast_date"] = pd.to_datetime(fc["forecast_date"])
    imp = query("SELECT model_name, feature, feature_group, importance_share, rank FROM mart.feature_importance "
                "WHERE run_id = %(r)s ORDER BY model_name, rank", {"r": run_id})
    return met, fc, imp


def last_refresh():
    df = query("SELECT max(refreshed_at) AS t FROM mart.sales_daily")
    return df.t.iloc[0] if len(df) else None
