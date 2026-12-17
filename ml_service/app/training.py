"""Walk-forward backtest on three origins (24, 18, 12 months back), then refit on all data."""
import uuid
from hashlib import sha256

import numpy as np

from . import models, registry
from .metrics import evaluate

H = 12
ORIGINS = (24, 18, 12)


def _result(item: dict, dates: list, values: np.ndarray, scores: dict, artifact: dict) -> dict:
    sample = sha256(repr((ORIGINS, H, [(d.isoformat(), float(v))
                    for d, v in zip(dates[-max(ORIGINS):], values[-max(ORIGINS):])])).encode()).hexdigest()
    active_ref = item.get("active_ref")
    previous = registry.load(active_ref).get("evaluation", {}) if active_ref else {}
    comparable = bool(previous.get("sample") == sample and previous.get("mape") is not None)
    ref = str(uuid.uuid4())
    registry.save(ref, {**artifact, "evaluation": {"sample": sample, "mape": scores["mape"]}})
    return {**{k: item[k] for k in ("company_id", "metric", "algorithm")}, **scores,
            "baseline_mape": previous["mape"] if comparable else None, "artifact_ref": ref}


def _backtest_arima(values, spec) -> dict:
    actual, pred = [], []
    for o in ORIGINS:
        cut = len(values) - o
        pred += [p["value"] for p in models.arima_forecast(values[:cut], spec, H)]
        actual += list(values[cut : cut + H])
    return evaluate(actual, pred)


def train_arima(item: dict, dates: list, values: np.ndarray) -> dict:
    spec = models.select_order(values[: -max(ORIGINS)])  # order chosen without test data
    scores = _backtest_arima(values, spec)
    return _result(item, dates, values, scores, {"algorithm": "ARIMA", "spec": spec})


def train_xgb(items: list[dict], series: dict) -> list[dict]:
    """One pooled model per metric; metrics and activation are decided per company."""
    if not items:
        return []
    codes = {name: i for i, name in enumerate(sorted({x["industry"] for x in items}))}
    full = [(*series[(x["company_id"], x["metric"])], codes[x["industry"]]) for x in items]
    cutoff = min(d[-1] for d, _, _ in full)
    eligible, data = [], []
    for item, (dates, values, ind) in zip(items, full):
        size = sum(day <= cutoff for day in dates)
        if size >= 72:
            eligible.append(item)
            data.append((dates[:size], values[:size], ind))
    if not data:
        return []

    def fit_until(back: int):
        return models.fit_xgb([(d[:-back], v[:-back], i) for d, v, i in data])

    # calibration window (36..24 months back) precedes every test window
    calib = fit_until(36)
    ratios = [[] for _ in range(H)]
    for dates, values, ind in data:
        for h, p in enumerate(models.xgb_path(calib, dates[:-36], values[:-36], ind, H)):
            ratios[h].append(values[len(values) - 36 + h] / p)
    quantiles = [(float(np.quantile(r, .1)), float(np.quantile(r, .9))) for r in ratios]
    tested = {o: fit_until(o) for o in ORIGINS}
    final = models.fit_xgb(full)
    out = []
    for item, (dates, values, ind) in zip(eligible, data):
        actual, pred = [], []
        for o, m in tested.items():
            cut = len(values) - o
            pred += models.xgb_path(m, dates[:cut], values[:cut], ind, H)
            actual += list(values[cut : cut + H])
        scores = evaluate(actual, pred)
        out.append(_result(item, dates, values, scores,
                           {"algorithm": "XGBoost", "model": final, "industry": ind, "quantiles": quantiles}))
    return out


def annual_result(item, dates, values, scores, artifact, horizon_scores):
    """Comparable annual errors must come from the same sequence of holdout observations."""
    sample = sha256(repr(("annual-v1", scores["n_test"], [(day.isoformat(), float(v)) for day, v in
        zip(dates[-scores["n_test"]:], values[-scores["n_test"]:])])).encode()).hexdigest()
    active = registry.load(item["active_ref"]).get("evaluation", {}) if item.get("active_ref") else {}
    ref = str(uuid.uuid4())
    registry.save(ref, {**artifact, "algorithm": item["algorithm"], "step": "year",
                       "evaluation": {"sample": sample, "mape": scores["mape"]}})
    return {**{k: item[k] for k in ("company_id", "metric", "algorithm")}, **scores, "artifact_ref": ref,
            "baseline_mape": active.get("mape") if active.get("sample") == sample else None,
            "horizon_scores": {"1": scores, **horizon_scores}}
