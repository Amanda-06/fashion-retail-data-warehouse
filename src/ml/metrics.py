import numpy as np


def evaluate(y_true, y_pred) -> dict:
    y = np.asarray(y_true, dtype=float)
    p = np.asarray(y_pred, dtype=float)
    err = y - p
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    wape = float(np.sum(np.abs(err)) / np.sum(np.abs(y)) * 100)            # % ; stabil untuk omzet kecil
    smape = float(np.mean(2 * np.abs(err) / (np.abs(y) + np.abs(p) + 1e-9)) * 100)
    nz = y != 0
    mape = float(np.mean(np.abs(err[nz] / y[nz])) * 100) if nz.any() else float("nan")
    ss_res, ss_tot = float(np.sum(err ** 2)), float(np.sum((y - y.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot else float("nan")
    return {"mae": mae, "rmse": rmse, "wape": wape, "smape": smape, "mape": mape, "r2": r2}
