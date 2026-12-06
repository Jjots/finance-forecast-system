import statistics

from fastapi import APIRouter, Depends

from .. import config
from ..infra import db
from ..security import require

router = APIRouter(prefix="/analytics", tags=["Аналитика"])
LOW, HIGH = 0.05, 0.10  # thresholds of the variation of monthly year-over-year growth


def volatility(values: dict[tuple[int, int], float], *, annual: bool = False) -> float | None:
    """Std deviation of year-over-year growth for the latest 36 calendar months."""
    if not values:
        return None
    last_year, last_month = max(values)
    cutoff = last_year * 12 + last_month - (59 if annual else 35)
    growth = [value / prior - 1 for (year, month), value in values.items()
              if year * 12 + month >= cutoff and (prior := values.get((year - 1, month)))]
    return statistics.stdev(growth) if len(growth) > 2 else None


def category(v: float | None) -> str:
    return "н/д" if v is None else "Низкий" if v < LOW else "Средний" if v < HIGH else "Высокий"


async def risk_of(company_id: int, metric: str) -> dict:
    r = await db.rows(db.dwh, f"""SELECT observed_on, value FROM {config.FINANCIAL_VIEW}
        WHERE company_id=:c AND metric_code=:m ORDER BY observed_on""", c=company_id, m=metric)
    v = volatility({(x["observed_on"].year, x["observed_on"].month): float(x["value"]) for x in r}, annual=config.IS_LIVE)
    return {"volatility": v, "category": category(v)}


def recommendation(delta_pct: float | None, risk: str, mape: float | None) -> dict:
    """Deterministic rule engine (F18)."""
    change = f"{delta_pct:+.1f}%" if delta_pct is not None else "недостаточно данных"
    why = [f"Прогнозное изменение к сопоставимому периоду: {change}", f"Уровень волатильности: {risk.lower()}"]
    if mape is None or mape > 15:
        label = "Низкая надёжность прогноза"
    elif risk == "Высокий" or (delta_pct is not None and delta_pct < -3):
        label = "Осторожно"
    elif delta_pct is None or risk == "н/д":
        label = "Недостаточно данных для оценки"
    elif delta_pct > 3:
        label = "Позитивный"
    else:
        label = "Нейтральный"
    if mape is not None:
        why.append(f"MAPE активной модели на исторической выборке: {mape:.1f}%")
    return {"label": label, "rationale": why}


@router.get("/volatility")
async def get_volatility(company_id: int, metric: str = "revenue", user=Depends(require("risk.view"))):
    return await risk_of(company_id, metric)


@router.get("/market-snapshot")
async def market_snapshot(user=Depends(require("companies.read"))):
    if not config.IS_LIVE:
        return []
    return await db.rows(db.dwh, """SELECT s.entity_key, s.source_code, sm.name_ru, sm.unit, s.metric_code,
        newest.observed_on AS date, newest.ingested_at AS updated_at, newest.value::float
        FROM series s JOIN metrics sm USING(metric_code)
        JOIN LATERAL (SELECT observed_on, ingested_at, value FROM dated_observations o WHERE o.series_id=s.series_id
                      ORDER BY observed_on DESC LIMIT 1) newest ON true
        WHERE s.source_code='cbr_api' AND NOT s.is_demo
        UNION ALL
        SELECT s.entity_key, s.source_code, sm.name_ru, sm.unit, s.metric_code,
        (newest.observed_at AT TIME ZONE 'Europe/Moscow')::date, newest.ingested_at, newest.value::float
        FROM series s JOIN metrics sm USING(metric_code)
        JOIN LATERAL (SELECT observed_at, ingested_at, value FROM market_observations o WHERE o.series_id=s.series_id
                      ORDER BY observed_at DESC LIMIT 1) newest ON true
        WHERE s.source_code='moex_api' AND s.metric_code='index_close' AND NOT s.is_demo
        ORDER BY 2,5,1""")


@router.get("/model-quality")
async def quality(company_id: int, metric: str = "revenue", user=Depends(require("analytics.quality.read"))):
    return await db.rows(db.main, """SELECT m.algorithm, v.version_no, v.mae::float, v.rmse::float, v.mape::float, v.n_test, v.trained_at
        FROM models m JOIN model_versions v USING(model_id) WHERE m.company_id=:c AND m.metric_code=:m AND v.is_active AND m.step_unit=:step""",
                         c=company_id, m=metric, step=config.MODEL_STEP)


@router.get("/retro-accuracy")
async def retro(company_id: int, metric: str = "revenue", user=Depends(require("risk.view"))):
    """Past approved forecasts against facts that appeared later."""
    pts = await db.rows(db.main, """SELECT DISTINCT ON (p.target_date) p.target_date AS date, p.value::float AS forecast FROM forecast_points p
        JOIN forecasts f USING(forecast_id) JOIN models m USING(model_id)
        WHERE m.company_id=:c AND m.metric_code=:m AND f.status='approved' AND m.step_unit=:step
        ORDER BY p.target_date, f.created_at DESC, f.forecast_id DESC""", c=company_id, m=metric, step=config.MODEL_STEP)
    facts = {x["observed_on"]: float(x["value"]) for x in await db.rows(db.dwh, f"""SELECT observed_on, value
        FROM {config.FINANCIAL_VIEW} WHERE company_id=:c AND metric_code=:m""", c=company_id, m=metric)}
    return [{**p, "fact": facts[p["date"]]} for p in pts if p["date"] in facts]
