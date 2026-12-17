"""ARIMA (per series) and XGBoost (pooled per metric): training and recursive inference."""
import itertools
import warnings
from datetime import date

import numpy as np
from statsmodels.tsa.statespace.sarimax import SARIMAX
from statsmodels.tsa.stattools import adfuller
from xgboost import XGBRegressor

from . import features

Z80 = 1.2816


def next_month(d: date) -> date:
    return date(d.year + d.month // 12, d.month % 12 + 1, 1)


def _sarimax(logs: np.ndarray, order, seasonal):
    return SARIMAX(logs, order=order, seasonal_order=seasonal, trend="c" if order[1] + seasonal[1] < 2 else "n",
                   enforce_stationarity=False, enforce_invertibility=False)


def select_order(values: np.ndarray) -> tuple:
    """d by the ADF test, p and q by AIC; a seasonal difference covers yearly seasonality."""
    logs = np.log(values)
    seasonal = (0, 1, 1, 12) if len(values) >= 48 else (0, 0, 0, 0)
    base = logs[12:] - logs[:-12] if seasonal[1] else logs
    d = 0 if adfuller(base)[1] < 0.05 else 1
    best = None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for p, q in itertools.product(range(3), range(2)):
            fit = _sarimax(logs, (p, d, q), seasonal).fit(disp=False, maxiter=50)
            if best is None or fit.aic < best[0]:
                best = (fit.aic, (p, d, q), seasonal)
    return best[1], best[2]


def arima_forecast(values: np.ndarray, spec: tuple, steps: int) -> list[dict]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fc = _sarimax(np.log(values), *spec).fit(disp=False, maxiter=50).get_forecast(steps)
    mean, sd = np.asarray(fc.predicted_mean), np.asarray(fc.se_mean)
    return [{"value": float(np.exp(m)), "lower": float(np.exp(m - Z80 * s)), "upper": float(np.exp(m + Z80 * s))} for m, s in zip(mean, sd)]


def fit_xgb(data: list[tuple[list, np.ndarray, int]]) -> XGBRegressor:
    x, y = [], []
    for dates, values, industry in data:
        a, b = features.training_rows(dates, values, industry)
        x += a
        y += b
    model = XGBRegressor(n_estimators=150, max_depth=3, learning_rate=0.05, subsample=0.9, random_state=42, n_jobs=2)
    return model.fit(np.array(x), np.array(y))


def xgb_path(model: XGBRegressor, dates: list, values: np.ndarray, industry: int, steps: int) -> list[float]:
    vals, day, out = list(values), dates[-1], []
    for _ in range(steps):
        day = next_month(day)
        x = features.row(np.diff(np.log(vals)), day.month, vals[-1], industry)
        vals.append(float(vals[-1] * np.exp(model.predict(np.array([x]))[0])))
        out.append(vals[-1])
    return out
