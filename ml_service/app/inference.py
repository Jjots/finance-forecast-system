from . import models, registry


def forecast(ref: str, dates: list, values, steps: int) -> list[dict]:
    art = registry.load(ref)
    if art["algorithm"] == "ARIMA":
        points = models.arima_forecast(values, art["spec"], steps)
    else:
        path = models.xgb_path(art["model"], dates, values, art["industry"], steps)
        q = [art["quantiles"][min(i, len(art["quantiles"]) - 1)] for i in range(steps)]
        points = [{"value": v, "lower": v * min(lo, 1), "upper": v * max(hi, 1)} for v, (lo, hi) in zip(path, q)]
    day = dates[-1]
    for p in points:
        day = models.next_month(day)
        p["date"] = day.isoformat()
    return points
