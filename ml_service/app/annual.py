"""Annual RFSD models. Rolling one-year holdouts use only earlier periods."""
import warnings
from datetime import date

import numpy as np
from statsmodels.tsa.arima.model import ARIMA
from xgboost import XGBRegressor

from . import training
from .metrics import evaluate

HOLDOUT = 6
MIN_YEARS = 13
MAX_STEPS = 3


def eligible(dates, values):
    return len(values) >= MIN_YEARS and np.isfinite(values).all() and (values > 0).all() and all(
        b.year == a.year + 1 for a, b in zip(dates, dates[1:]))


def exog(context, cid, year):
    # Information observed before the target year. Missing inputs remain missing.
    return context.get((cid, year - 1), [np.nan] * 5)


def arima_path(values, steps, exog_train=None, exog_next=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = ARIMA(np.log(values), order=(1, 1, 0), exog=exog_train).fit()
        result = model.get_forecast(steps, exog=exog_next)
    return [
        dict(value=float(np.exp(mean)), lower=float(np.exp(lo)), upper=float(np.exp(hi)))
        for mean, (lo, hi) in zip(result.predicted_mean, result.conf_int(alpha=.2))
    ]


def arima_scenario(dates, values, context, cid, column, steps):
    if column is None:
        return arima_path(values, steps)
    past = np.asarray([exog(context, cid, day.year)[column] for day in dates])
    last_known = exog(context, cid, dates[-1].year + 1)[column]
    if not np.isfinite(past).all() or not np.isfinite(last_known):
        raise ValueError("Missing exogenous observations for the annual ARIMA model")
    # Keep the most recent observed covariate fixed beyond the forecast origin.
    return arima_path(values, steps, past[:, None], np.full((steps, 1), last_known))


def forecast_arima(dates, values, context, cid, column):
    return arima_scenario(dates, values, context, cid, column, 1)[0]


def row(values, context, cid, year, industry, indicator):
    growth = np.diff(np.log(values[-4:]))
    return [*growth[-2:], float(np.mean(growth)), float(np.log(values[-1])), industry, indicator, *exog(context, cid, year)]


def panel_rows(panel, context):
    rows = []
    for cid, industry, indicator, dates, values in panel:
        for index in range(4, len(values)):
            year = dates[index].year
            window = values[index - 4:index + 1]
            if dates[index - 4].year != year - 4 or not np.isfinite(window).all() or not (window > 0).all():
                continue
            rows.append((year, row(window[:-1], context, cid, year, industry, indicator),
                         float(np.log(window[-1] / window[-2]))))
    return rows


def fit_panel(rows, cutoff):
    training = [(features, target) for year, features, target in rows if year < cutoff]
    if len(training) < 12:
        return None
    x, y = zip(*training)
    model = XGBRegressor(n_estimators=100, max_depth=2, learning_rate=.05, random_state=42, n_jobs=2)
    return model.fit(np.asarray(x), np.asarray(y))


def predict_xgb(model, dates, values, context, company, industry, indicator):
    features = row(values, context, company, dates[-1].year + 1, industry, indicator)
    return float(values[-1] * np.exp(model.predict(np.asarray([features]))[0]))


def xgb_path(model, dates, values, context, cid, industry, indicator, steps):
    history = np.asarray(values)
    year = dates[-1].year
    values_out = []
    for step in range(1, steps + 1):
        features = row(history, context if step == 1 else {}, cid, year + step, industry, indicator)
        value = float(history[-1] * np.exp(model.predict(np.asarray([features]))[0]))
        values_out.append(value)
        history = np.append(history, value)
    return values_out


def horizon_metrics(values, predict):
    scores = {}
    for step in range(2, MAX_STEPS + 1):
        actual, forecast = [], []
        for cut in range(len(values) - HOLDOUT - step + 1, len(values) - step + 1):
            try:
                prediction = predict(cut, step)
            except (ValueError, np.linalg.LinAlgError, OverflowError):
                continue
            if prediction is not None and np.isfinite(prediction):
                actual.append(values[cut + step - 1])
                forecast.append(prediction)
        if actual:
            scores[str(step)] = evaluate(actual, forecast)
    return scores


def train(items, series, context):
    candidates = [it for it in items if eligible(*series[(it["company_id"], it["metric"])])]
    output = []
    for it in candidates:
        if it["algorithm"] != "ARIMA":
            continue
        cid = it["company_id"]
        dates, values = series[(cid, it["metric"])]
        matrix = np.asarray([exog(context, cid, day.year) for day in dates])
        # Select a single covariate from the pre-test prefix only; otherwise use univariate ARIMA.
        column = next((i for i in (0, 1) if np.isfinite(matrix[:-HOLDOUT, i]).all()
                       and np.std(matrix[:-HOLDOUT, i]) > 1e-8), None)
        try:
            prediction = [forecast_arima(dates[:cut], values[:cut], context, cid, column)["value"]
                          for cut in range(len(values) - HOLDOUT, len(values))]
            forecast_arima(dates, values, context, cid, column)
        except (ValueError, np.linalg.LinAlgError, OverflowError):
            continue
        scores = evaluate(values[-HOLDOUT:], prediction)
        if np.isfinite(list(scores.values())).all():
            earliest = len(values) - HOLDOUT - MAX_STEPS + 1
            early_column = next((i for i in (0, 1) if np.isfinite(matrix[:earliest, i]).all()
                                 and np.std(matrix[:earliest, i]) > 1e-8), None)
            extra = horizon_metrics(values, lambda cut, step: arima_scenario(
                dates[:cut], values[:cut], context, cid, column, step)[-1]["value"]) if early_column == column else {}
            output.append(training.annual_result(it, dates, values, scores, {"column": column}, extra))

    group = [it for it in items if it["algorithm"] == "XGBoost"]
    industries = {name: i for i, name in enumerate(sorted({it["industry"] for it in group}))}
    indicators = {name: i for i, name in enumerate(sorted({it["metric"] for it in group}))}
    panel = [(it["company_id"], industries[it["industry"]], indicators[it["metric"]],
              *series[(it["company_id"], it["metric"])]) for it in group]
    examples = panel_rows(panel, context)
    fits = {}

    def fit(year):
        if year not in fits:
            fits[year] = fit_panel(examples, year)
        return fits[year]

    calibrations = {}
    eligible_ids = {(it["company_id"], it["metric"]) for it in candidates if it["algorithm"] == "XGBoost"}
    for it, (cid, industry, indicator, dates, values) in zip(group, panel):
        if (cid, it["metric"]) not in eligible_ids:
            continue
        start = dates[-HOLDOUT].year
        final = fit(dates[-1].year + 1)
        predictions = [fit(day.year) for day in dates[-HOLDOUT:]]
        if final is None or any(model is None for model in predictions):
            continue
        if start not in calibrations:
            calibration = []
            for year, features, target in examples:
                if start - 3 <= year < start and (model := fit(year)) is not None:
                    calibration.append(float(target - model.predict(np.asarray([features]))[0]))
            calibrations[start] = calibration
        calibration = calibrations[start]
        if len(calibration) < 6:
            continue
        actual = values[-HOLDOUT:]
        predicted = [predict_xgb(model, dates[:cut], values[:cut], context, cid, industry, indicator)
                     for cut, model in enumerate(predictions, start=len(values) - HOLDOUT)]
        scores = evaluate(actual, predicted)
        if np.isfinite(list(scores.values())).all():
            def predict(cut, step):
                model = fit(dates[cut].year)
                if model is None:
                    return None
                return xgb_path(model, dates[:cut], values[:cut], context, cid, industry, indicator, step)[-1]

            output.append(training.annual_result(it, dates, values, scores, {
                "model": final, "industry": industry, "indicator": indicator,
                "quantiles": np.quantile(calibration, [.1, .9]).tolist(),
            }, horizon_metrics(values, predict)))
    return output


def forecast(artifact, dates, values, context, company, steps=1):
    if not eligible(dates, values):
        raise ValueError("Недостаточно непрерывной годовой истории")
    if artifact["algorithm"] == "ARIMA":
        points = arima_scenario(dates, values, context, company, artifact["column"], steps)
    else:
        path = xgb_path(artifact["model"], dates, values, context, company,
                        artifact["industry"], artifact["indicator"], steps)
        lo, hi = artifact["quantiles"]
        points = [dict(value=value, lower=None, upper=None) for value in path]
        points[0].update(lower=float(path[0] * np.exp(min(0, lo))), upper=float(path[0] * np.exp(max(0, hi))))
    if not all(np.isfinite(value) for point in points for value in point.values() if value is not None):
        raise ValueError("Модель вернула некорректное значение")
    return [{**point, "date": date(dates[-1].year + step, 12, 31).isoformat()}
            for step, point in enumerate(points, start=1)]
