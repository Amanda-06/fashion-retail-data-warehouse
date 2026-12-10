"""Prediksi omzet harian untuk beberapa hari setelah data terakhir, dari model hasil run terbaru.

Model dilatih untuk memprediksi 1 hari ke depan. Untuk horizon lebih dari 1 hari, prediksi hari sebelumnya dipakai
sebagai omzet kemarin (rekursif), sedangkan kurs, jumlah toko, dan komposisi penjualan dianggap sama seperti hari data
terakhir. Karena itu makin jauh harinya makin kurang pasti. Kalender promo dibaca dari dwh.dim_promotion.

Jalankan (setelah python -m src.ml.train):   python -m src.ml.forecast --days 7
"""
import argparse

import numpy as np
import pandas as pd
from xgboost import XGBRegressor

from src import config
from src.db import connect, log_etl
from src.logger import get_logger
from src.ml.features import BASELINE_FEATURES, FULL_FEATURES, TARGET, build_features, load_daily

log = get_logger("ml")

MODELS = {"xgb_baseline": BASELINE_FEATURES, "xgb_full": FULL_FEATURES}
CARRY = (["active_stores", "orders", "units_net", "return_share", "share_discounted_lines", "avg_discount_effective",
          "share_new_customers"] + [f"share_rev_{c}" for c in ("usd", "eur", "cny", "gbp")]
         + [f"share_cat_{c}" for c in ("feminine", "masculine", "children")] + [f"fx_{c}_idr" for c in ("usd", "eur", "cny", "gbp")])

DDL = """
CREATE TABLE IF NOT EXISTS mart.forecast_future (
    run_id text NOT NULL, model_name text NOT NULL, forecast_date date NOT NULL, horizon_days smallint NOT NULL,
    predicted_idr double precision NOT NULL, lower_idr double precision, upper_idr double precision,
    promo_active boolean, created_at timestamptz DEFAULT now(),
    PRIMARY KEY (run_id, model_name, forecast_date)
);
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bi_reader') THEN
        GRANT SELECT ON mart.forecast_future TO bi_reader;
    END IF;
END $$;
"""


def load_models(run_dir, name):
    """Memuat model hasil run. Bila semua seed tersimpan (name_seed*.json) dirata-ratakan, bila tidak dipakai name.json."""
    paths = sorted(run_dir.glob(f"{name}_seed*.json")) or [run_dir / f"{name}.json"]
    models = []
    for p in paths:
        m = XGBRegressor()
        m.load_model(str(p))
        models.append(m)
    return models


def forecast_ahead(daily, promos, models, features, horizon):
    """Prediksi rekursif `horizon` hari setelah hari terakhir di `daily`. Hasil: DataFrame (tanggal, prediksi, promo_active)."""
    last = daily.index.max()
    idx = pd.date_range(last + pd.Timedelta(days=1), periods=horizon, freq="D")
    work = pd.concat([daily, pd.DataFrame(index=idx, columns=daily.columns)])
    for c in CARRY:
        work[c] = pd.to_numeric(work[c], errors="coerce")
        work.loc[idx, c] = work[c].loc[last]
    work[TARGET] = pd.to_numeric(work[TARGET], errors="coerce")
    rows = []
    for d in idx:
        feats = build_features(work.loc[:d], promos)
        x = feats.loc[[d], features]
        p = float(np.mean([m.predict(x)[0] for m in models]))
        work.loc[d, TARGET] = p
        rows.append((d, p, bool(feats.loc[d, "promo_active"])))
    return pd.DataFrame(rows, columns=["forecast_date", "predicted_idr", "promo_active"])


def residual_band(cur, run_id, name, lo=0.10, hi=0.90):
    """Selisih (sebenarnya - prediksi) pada hari pengujian: kuantil bawah dan atas dipakai sebagai rentang kesalahan lazim."""
    cur.execute("SELECT actual_idr - predicted_idr FROM mart.forecast_result WHERE run_id = %s AND model_name = %s AND split = 'test'",
                (run_id, name))
    r = np.array([float(x[0]) for x in cur.fetchall()])
    return (float(np.quantile(r, lo)), float(np.quantile(r, hi))) if len(r) else (0.0, 0.0)


def run(days=7):
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT run_id FROM mart.model_metrics ORDER BY created_at DESC LIMIT 1")
            row = cur.fetchone()
            if not row:
                raise SystemExit("Belum ada hasil model. Jalankan python -m src.ml.train terlebih dahulu.")
            run_id = row[0]
            cur.execute(DDL)
            run_dir = config.PROJECT_ROOT / "models" / run_id
            daily, promos = load_daily()
            out = []
            for name, cols in MODELS.items():
                f = forecast_ahead(daily, promos, load_models(run_dir, name), cols, days)
                lo, hi = residual_band(cur, run_id, name)
                for i, r in enumerate(f.itertuples(), 1):
                    out.append((run_id, name, r.forecast_date.date(), i, r.predicted_idr,
                                r.predicted_idr + lo, r.predicted_idr + hi, r.promo_active))
            cur.execute("DELETE FROM mart.forecast_future WHERE run_id = %s", (run_id,))
            cur.executemany("""INSERT INTO mart.forecast_future (run_id, model_name, forecast_date, horizon_days, predicted_idr,
                                      lower_idr, upper_idr, promo_active) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", out)
        conn.commit()
        log_etl(None, "ml_forecast", "SUCCESS", rows_out=len(out), message=run_id)
        log.info("Prediksi %d hari setelah %s disimpan (run %s)", days, daily.index.max().date(), run_id)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7, help="jumlah hari setelah data terakhir (1-14)")
    run(max(1, min(14, ap.parse_args().days)))