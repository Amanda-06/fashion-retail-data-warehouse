"""Melatih dua model XGBoost untuk prediksi omzet harian (1 hari ke depan) dan membandingkannya.

  xgb_baseline : fitur temporal + historis saja
  xgb_full     : baseline + promo + kurs + toko + komposisi penjualan

Perlakuan sama untuk keduanya: pembagian waktu 80/20, ruang pencarian dan anggaran tuning yang sama
(RandomizedSearchCV + TimeSeriesSplit di data latih saja), 5 seed, baris latih/uji identik.
Data uji tidak pernah dipakai untuk memilih fitur atau parameter.

Jalankan:  python -m src.ml.train
"""
import json
import time
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.model_selection import RandomizedSearchCV, TimeSeriesSplit
from xgboost import XGBRegressor

from src import config
from src.db import connect, log_etl
from src.logger import get_logger
from src.ml.features import (BASELINE_FEATURES, FEATURE_GROUPS, FULL_FEATURES, TARGET, build_features,
                             load_daily, split_by_time)
from src.ml.metrics import evaluate

log = get_logger("ml")

SEEDS = [11, 22, 33, 44, 55]
N_ITER = 40
SEARCH_SPACE = {
    "n_estimators": [200, 400, 600],
    "max_depth": [3, 4, 5, 6],
    "learning_rate": [0.01, 0.03, 0.05, 0.1],
    "subsample": [0.7, 0.85, 1.0],
    "colsample_bytree": [0.6, 0.8, 1.0],
    "min_child_weight": [1, 3, 5],
    "reg_lambda": [1, 5, 10],
}
MODELS = {"xgb_baseline": BASELINE_FEATURES, "xgb_full": FULL_FEATURES}

DDL = """
CREATE TABLE IF NOT EXISTS mart.feature_importance (
    run_id text NOT NULL, model_name text NOT NULL, feature text NOT NULL, feature_group text,
    importance_gain double precision, importance_share double precision, rank smallint,
    PRIMARY KEY (run_id, model_name, feature)
);
ALTER TABLE mart.model_metrics
  ADD COLUMN IF NOT EXISTS wape numeric(10,4), ADD COLUMN IF NOT EXISTS smape numeric(10,4),
  ADD COLUMN IF NOT EXISTS mae_seed_std numeric(20,4), ADD COLUMN IF NOT EXISTS cv_mae numeric(20,4)
"""


def _group_of(feature):
    for g, cols in FEATURE_GROUPS.items():
        if feature in cols:
            return g
    return "lainnya"


def train_one(name, features, train, test, run_dir):
    X_tr, y_tr = train[features], train[TARGET]
    X_te, y_te = test[features], test[TARGET]

    t0 = time.time()
    search = RandomizedSearchCV(
        XGBRegressor(objective="reg:squarederror", tree_method="hist", n_jobs=2, random_state=42),
        SEARCH_SPACE, n_iter=N_ITER, cv=TimeSeriesSplit(n_splits=5),
        scoring="neg_mean_absolute_error", random_state=42, n_jobs=1, refit=False)
    search.fit(X_tr, y_tr)
    best = search.best_params_
    cv_mae = float(-search.best_score_)
    log.info("[%s] %d fitur | parameter terbaik %s | CV MAE %.3e | %.0f detik",
             name, len(features), best, cv_mae, time.time() - t0)

    preds_tr, preds_te, seed_mae, models = [], [], [], []
    for sd in SEEDS:
        m = XGBRegressor(objective="reg:squarederror", tree_method="hist", n_jobs=2, random_state=sd, **best)
        m.fit(X_tr, y_tr)
        preds_tr.append(m.predict(X_tr))
        pt = m.predict(X_te)
        preds_te.append(pt)
        seed_mae.append(float(np.mean(np.abs(y_te.to_numpy() - pt))))
        models.append(m)
    p_tr, p_te = np.mean(preds_tr, axis=0), np.mean(preds_te, axis=0)
    metrics = evaluate(y_te, p_te)
    metrics_train = evaluate(y_tr, p_tr)
    log.info("[%s] UJI  MAE %.3e | RMSE %.3e | WAPE %.2f%% | sMAPE %.2f%% | R2 %.3f",
             name, metrics["mae"], metrics["rmse"], metrics["wape"], metrics["smape"], metrics["r2"])

    gains = [m.get_booster().get_score(importance_type="gain") for m in models]
    gain = np.mean([[g.get(f, 0.0) for f in features] for g in gains], axis=0)
    imp = pd.DataFrame({"feature": features, "importance_gain": gain})
    imp["importance_share"] = imp["importance_gain"] / imp["importance_gain"].sum()
    imp["feature_group"] = imp["feature"].map(_group_of)
    imp = imp.sort_values("importance_gain", ascending=False).reset_index(drop=True)
    imp["rank"] = imp.index + 1
    models[0].save_model(str(run_dir / f"{name}.json"))
    for sd, mdl in zip(SEEDS, models): 
        mdl.save_model(str(run_dir / f"{name}_seed{sd}.json"))
    imp.to_csv(run_dir / f"feature_importance_{name}.csv", index=False)

    return {"name": name, "features": features, "best": best, "cv_mae": cv_mae, "metrics": metrics,
            "metrics_train": metrics_train, "seed_mae_std": float(np.std(seed_mae)),
            "pred_train": p_tr, "pred_test": p_te, "importance": imp}


def save_results(run_id, results, train, test):
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)
            for r in results:
                n = r["name"]
                for split, frame, pred in (("train", train, r["pred_train"]), ("test", test, r["pred_test"])):
                    cur.executemany(
                        """INSERT INTO mart.forecast_result (run_id, model_name, forecast_date, split,
                                  actual_idr, predicted_idr) VALUES (%s,%s,%s,%s,%s,%s)""",
                        [(run_id, n, d.date(), split, float(a), float(p))
                         for d, a, p in zip(frame.index, frame[TARGET], pred)])
                m = r["metrics"]
                cur.execute(
                    """INSERT INTO mart.model_metrics (run_id, model_name, mae, rmse, mape, r2, n_train, n_test,
                              feature_set, hyperparameters, wape, smape, mae_seed_std, cv_mae)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (run_id, n, m["mae"], m["rmse"], m["mape"], m["r2"], len(train), len(test),
                     ", ".join(r["features"]),
                     json.dumps({**r["best"], "n_features": len(r["features"]), "seeds": SEEDS,
                                 "train_metrics": r["metrics_train"]}, default=float),
                     m["wape"], m["smape"], r["seed_mae_std"], r["cv_mae"]))
                cur.executemany(
                    """INSERT INTO mart.feature_importance (run_id, model_name, feature, feature_group,
                              importance_gain, importance_share, rank) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    [(run_id, n, row.feature, row.feature_group, float(row.importance_gain),
                      float(row.importance_share), int(row.rank))
                     for row in r["importance"].itertuples()])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run():
    run_id = datetime.now().strftime("R%Y%m%d_%H%M%S")
    run_dir = config.PROJECT_ROOT / "models" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    daily, promos = load_daily()
    feats = build_features(daily, promos)
    train, test, cutoff = split_by_time(feats)
    log.info("Run %s | hari total %d | latih %d (%s s/d %s) | uji %d (%s s/d %s) | batas %s",
             run_id, len(feats), len(train), train.index.min().date(), train.index.max().date(),
             len(test), test.index.min().date(), test.index.max().date(), cutoff.date())
    log_etl(None, "ml_train", "STARTED", message=run_id)

    results = [train_one(name, cols, train, test, run_dir) for name, cols in MODELS.items()]
    save_results(run_id, results, train, test)

    b, f = results[0]["metrics"], results[1]["metrics"]
    log.info("PERBANDINGAN (uji): MAE %.3e -> %.3e (%+.1f%%) | RMSE %+.1f%% | WAPE %.2f%% -> %.2f%%",
             b["mae"], f["mae"], (f["mae"] / b["mae"] - 1) * 100, (f["rmse"] / b["rmse"] - 1) * 100,
             b["wape"], f["wape"])
    log_etl(None, "ml_train", "SUCCESS", rows_out=len(train) + len(test), message=run_id)
    (run_dir / "run_info.json").write_text(json.dumps(
        {"run_id": run_id, "cutoff": str(cutoff.date()), "n_train": len(train), "n_test": len(test),
         "seeds": SEEDS, "n_iter": N_ITER}, indent=2), encoding="utf-8")
    return run_id


if __name__ == "__main__":
    run()
