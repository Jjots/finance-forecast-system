from collections import defaultdict
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from .. import config
from ..errors import ApiError
from ..infra import db
from ..security import require
from .analytics import category, risk_of, volatility

router = APIRouter(tags=["Компании"])
read = require("companies.read")
CATALOG = "live_eligible" if config.IS_LIVE else "is_demo"


def current_financial_year() -> int:
    return datetime.now(ZoneInfo("Europe/Moscow")).year


async def live_forecast_options() -> dict[int, dict[str, list[str]]]:
    """Expose only admitted annual models with data recent enough for a current forecast."""
    series = await db.rows(db.dwh, """SELECT company_id, metric_code FROM live_yearly_financial
        GROUP BY company_id, metric_code HAVING max(observed_on)>=:recent AND min(value)>0
        AND count(*)>=13 AND count(*)=extract(year FROM max(observed_on))-extract(year FROM min(observed_on))+1""",
                           recent=date(current_financial_year() - 1, 12, 31))
    available = {(row["company_id"], row["metric_code"]) for row in series}
    models = await db.rows(db.main, """SELECT m.company_id,m.metric_code,m.algorithm FROM models m
        JOIN model_versions v USING(model_id) WHERE m.step_unit='year' AND v.is_active AND v.mape<=:limit
        ORDER BY m.metric_code,m.algorithm""",limit=config.MAPE_LIMIT)
    options = {}
    for row in models:
        company, metric = row["company_id"], row["metric_code"]
        if (company, metric) in available:
            options.setdefault(company, {}).setdefault(metric, []).append(row["algorithm"])
    return options


async def latest_year(company_id: int, metric: str) -> float | None:
    """Sum the latest 12 months for flows, use the last snapshot for assets."""
    r = await db.one(db.dwh, f"""SELECT sum(value) v FROM (SELECT value FROM {config.FINANCIAL_VIEW}
        WHERE company_id=:c AND metric_code=:m ORDER BY observed_on DESC LIMIT :n) t""",
                     c=company_id, m=metric, n=1 if config.IS_LIVE or metric == "assets" else 12)
    return float(r["v"]) if r and r["v"] is not None else None


@router.get("/companies")
async def companies(q: str = "", inn: str = "", industry: str = "", page: int = Query(1, ge=1),
                    size: int = Query(20, ge=1, le=100), sort: Literal["name", "inn", "industry"] = "name", user=Depends(read)):
    capitals = "ABCDEFGHIJKLMNOPQRSTUVWXYZАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
    where = f"""WHERE {CATALOG} AND (:q='' OR strpos(translate(company_name,:upper,:lower),:q)>0
        OR strpos(translate(coalesce(ticker,''),:upper,:lower),:q)>0 OR starts_with(inn,:q))
        AND (:inn='' OR starts_with(inn,:inn)) AND (:ind='' OR industry=:ind)"""
    p = dict(q=q.strip().lower(), inn=inn.strip(), ind=industry, upper=capitals, lower=capitals.lower())
    options = await live_forecast_options() if config.IS_LIVE else {}
    if config.IS_LIVE:
        where += " AND company_id=ANY(:ids)"
        p["ids"] = list(options)
    order = {"name": "company_name", "inn": "inn", "industry": "industry, company_name"}[sort]
    total = (await db.one(db.main, f"SELECT count(*) n FROM companies {where}", **p))["n"]
    items = await db.rows(db.main, f"SELECT * FROM companies {where} ORDER BY {order}, company_id LIMIT :l OFFSET :o",
                          **p, l=size, o=(page - 1) * size)
    histories = defaultdict(list)
    if items:
        for point in await db.rows(db.dwh, f"""SELECT company_id, metric_code, observed_on, value
            FROM {config.FINANCIAL_VIEW}
            WHERE company_id=ANY(:ids) AND metric_code IN ('revenue', 'net_profit')
            ORDER BY observed_on DESC""", ids=[c["company_id"] for c in items]):
            histories[point["company_id"], point["metric_code"]].append(point)
    periods = 1 if config.IS_LIVE else 12
    for c in items:
        cid = c["company_id"]
        if config.IS_LIVE:
            c["forecast_options"] = options[cid]
        for metric in ("revenue", "net_profit"):
            recent = histories[cid, metric][:periods]
            c[metric] = float(sum(p["value"] for p in recent)) if recent else None
        revenue = {
            (p["observed_on"].year, p["observed_on"].month): float(p["value"])
            for p in histories[cid, "revenue"]
        }
        c["risk"] = category(volatility(revenue, annual=config.IS_LIVE))
    return {"items": items, "total": total, "page": page, "size": size}


async def get_company(company_id: int) -> dict:
    c = await db.one(db.main, f"SELECT * FROM companies WHERE company_id=:c AND {CATALOG}", c=company_id)
    if not c:
        raise ApiError(404, "NOT_FOUND", "Компания не найдена")
    return c


@router.get("/companies/{company_id}")
async def company(company_id: int, user=Depends(read)):
    c = await get_company(company_id)
    metadata = await db.one(db.dwh, """SELECT max(observed_on) AS period_end, max(ingested_at) AS updated_at
        FROM live_yearly_financial WHERE company_id=:c""", c=company_id) if config.IS_LIVE else {}
    instrument = await db.one(db.main, """SELECT ticker,isin,board,issuer_name,verified_at
        FROM market_instruments WHERE company_id=:c AND issuer_inn=:inn""", c=company_id, inn=c["inn"]) if config.IS_LIVE else None
    return {**c, **metadata, "market_instrument": instrument, "data_mode": config.DATA_MODE, "revenue": await latest_year(company_id, "revenue"), "net_profit": await latest_year(company_id, "net_profit"),
            "risk": (await risk_of(company_id, "revenue"))["category"]}


@router.get("/industries")
async def industries(user=Depends(read)):
    if config.IS_LIVE:
        return [r["industry"] for r in await db.rows(db.main, """SELECT DISTINCT industry FROM companies
            WHERE live_eligible AND company_id=ANY(:ids) ORDER BY 1""", ids=list(await live_forecast_options()))]
    return [r["industry"] for r in await db.rows(db.main, f"SELECT DISTINCT industry FROM companies WHERE {CATALOG} ORDER BY 1")]


@router.get("/metrics")
async def metrics(user=Depends(read)):
    return await db.rows(db.dwh, f"""SELECT DISTINCT m.* FROM metrics m
        JOIN {config.FINANCIAL_VIEW} f USING(metric_code) ORDER BY m.metric_code""")


@router.get("/me/favorites")
async def favorites(user=Depends(require("favorites.manage"))):
    r = await db.one(db.main, "SELECT settings->'favorite_company_ids' AS ids FROM user_settings WHERE user_id=:u",
                     u=user["user_id"])
    ids = (r["ids"] or []) if r else []
    if not ids:
        return []
    if config.IS_LIVE:
        allowed = set(await live_forecast_options())
    else:
        visible = await db.rows(db.main, "SELECT company_id FROM companies WHERE is_demo AND company_id=ANY(:ids)", ids=ids)
        allowed = {company["company_id"] for company in visible}
    return [i for i in ids if i in allowed]


@router.put("/me/favorites/{company_id}")
async def add_favorite(company_id: int, user=Depends(require("favorites.manage"))):
    await get_company(company_id)
    await db.rows(db.main, """INSERT INTO user_settings(user_id,settings)
        VALUES(:u,jsonb_build_object('favorite_company_ids',jsonb_build_array(cast(:c AS bigint))))
        ON CONFLICT(user_id) DO UPDATE SET settings=jsonb_set(user_settings.settings,'{favorite_company_ids}',
        coalesce(user_settings.settings->'favorite_company_ids','[]') || (excluded.settings->'favorite_company_ids'))
        WHERE NOT coalesce(user_settings.settings->'favorite_company_ids','[]')
            @> (excluded.settings->'favorite_company_ids')""", u=user["user_id"], c=company_id)
    return {"ok": True}


@router.delete("/me/favorites/{company_id}")
async def remove_favorite(company_id: int, user=Depends(require("favorites.manage"))):
    await db.rows(db.main, """UPDATE user_settings SET settings=jsonb_set(settings,'{favorite_company_ids}',
        (SELECT coalesce(jsonb_agg(id),'[]') FROM jsonb_array_elements(settings->'favorite_company_ids') AS ids(id)
        WHERE id <> to_jsonb(cast(:c AS bigint)))) WHERE user_id=:u""", u=user["user_id"], c=company_id)
    return {"ok": True}


async def series_points(company_id: int, metric: str, start: date | None = None, end: date | None = None) -> list[dict]:
    if start and end and start > end:
        raise ApiError(422, "INVALID_PERIOD", "Начало периода должно быть раньше окончания", "from")
    metadata = ", source_code, grain, ingested_at, period_start, available_on" if config.IS_LIVE else ""
    r = await db.rows(db.dwh, f"""SELECT observed_on AS date, value, is_demo{metadata} FROM {config.FINANCIAL_VIEW}
        WHERE company_id=:c AND metric_code=:m
          AND observed_on >= coalesce(:a, observed_on) AND observed_on <= coalesce(:b, observed_on)
        ORDER BY observed_on""", c=company_id, m=metric, a=start, b=end)
    return [{**x, "value": float(x["value"])} for x in r]


@router.get("/companies/{company_id}/series")
async def series(company_id: int, metric: str = "revenue", start: date | None = Query(None, alias="from"),
                 end: date | None = Query(None, alias="to"), user=Depends(read)):
    await get_company(company_id)
    return await series_points(company_id, metric, start, end)


class Compare(BaseModel):
    company_ids: list[int] = Field(min_length=2, max_length=5)
    metric: str = "revenue"
    start: date | None = Field(None, alias="from")
    end: date | None = Field(None, alias="to")


@router.post("/compare")
async def compare(body: Compare, user=Depends(require("compare.run"))):
    ids = list(dict.fromkeys(body.company_ids))
    limit = 3 if user["is_mobile"] else 5
    if not 2 <= len(ids) <= limit:
        raise ApiError(422, "COMPARE_LIMIT", f"Выберите от 2 до {limit} компаний", "company_ids")
    out = []
    for cid in ids:
        c = await get_company(cid)
        fc = await db.one(db.main, """SELECT f.forecast_id, v.mape::float FROM forecasts f
            JOIN models m USING(model_id) JOIN model_versions v USING(model_id, version_no)
            WHERE m.company_id=:c AND m.metric_code=:m AND f.status='approved' AND f.horizon='year' AND m.step_unit=:step
            ORDER BY f.created_at DESC, f.forecast_id DESC LIMIT 1""", c=cid, m=body.metric, step=config.MODEL_STEP)
        forecast = await db.rows(db.main, """SELECT target_date AS date, value::float FROM forecast_points
            WHERE forecast_id=:f ORDER BY target_date""", f=fc["forecast_id"]) if fc else []
        total = forecast[0]["value"] if config.IS_LIVE and forecast else (forecast[-1]["value"] if body.metric == "assets" else sum(p["value"] for p in forecast)) if forecast else None
        out.append({"company": c, "series": await series_points(cid, body.metric, body.start, body.end),
                    "forecast_year": total, "forecast": forecast, "mape": fc["mape"] if fc else None,
                    "risk": (await risk_of(cid, body.metric))["category"]})
    return out
