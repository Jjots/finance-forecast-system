import numpy as np


def evaluate(actual, predicted) -> dict:
    a, p = np.asarray(actual, float), np.asarray(predicted, float)
    err = a - p
    ok = np.abs(a) > 1e-9
    return {"mae": float(np.abs(err).mean()), "rmse": float(np.sqrt((err**2).mean())),
            # MAPE is undefined when too few non-zero facts remain (P03)
            "mape": float(np.abs(err[ok] / a[ok]).mean() * 100) if ok.sum() >= 6 else None, "n_test": int(len(a))}
