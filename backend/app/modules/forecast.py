import json
import logging
from asyncio import timeout
from datetime import date
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import text

from .. import config
from ..errors import ApiError
from ..infra import db, ml_client
from ..security import require
from .analytics import recommendation, risk_of
from .companies import current_financial_year, get_company, series_points

router = APIRouter(tags=["Прогнозы"])
STEPS = {"month": 1, "quarter": 3, "year": 12}
FULL = """SELECT f.*, m.company_id, m.metric_code, m.algorithm, v.mae::float, v.rmse::float, v.mape::float, v.n_test, v.horizon_scores,
    c.company_name, c.ticker, c.inn, m.step_unit, (m.step_unit='month') AS is_demo FROM forecasts f JOIN models m USING(model_id)
    JOIN model_versions v USING(model_id, version_no) JOIN companies c USING(company_id) """


class Request(BaseModel):
    company_id: int
    metric_code: str = "revenue"
    horizon_unit: Literal["month", "quarter", "year"]
    steps: int = Field(1, ge=1, le=2, description="2 в live: два следующих календарных года")
    algorithm: Literal["XGBoost", "ARIMA"] | None = None


def visible(f: dict, user: dict) -> bool:
    """Investors see approved forecasts only; analysts also see their own."""
    return f["status"] == "approved" or "risk.view" in user["permissions"] or (
        user["role_code"] != "investor" and f["user_id"] == user["user_id"])


async def present(f: dict, **extra) -> dict:
    pts = await db.rows(db.main, """SELECT target_date AS date, value::float, lower::float, upper::float, is_interpolated
        FROM forecast_points WHERE forecast_id=:f ORDER BY 1""", f=f["forecast_id"])
    history = await series_points(f["company_id"], f["metric_code"], end=f["base_date"])
    months = {(x["date"].year, x["date"].month): x["value"] for x in history}
    same_period = [months.get((p["date"].year - 1, p["date"].month)) for p in pts]
    if f["step_unit"] == "year":
        same_period, forecast = same_period[:1], pts[:1]
    elif f["metric_code"] == "assets":
        same_period, forecast = same_period[-1:], pts[-1:]
    else:
        forecast = pts
    base = sum(same_period) if same_period and all(v is not None for v in same_period) else None
    delta = (sum(x["value"] for x in forecast) / base - 1) * 100 if base else None
    risk = (await risk_of(f["company_id"], f["metric_code"]))["category"]
    return {**f, "points": pts, "history": history[-48:], "delta_pct": delta, "interval_level": 80,
            "recommendation": recommendation(delta, risk, f["mape"]), "data_mode": config.DATA_MODE, "served_from_cache": False, **extra}


async def save(user_id: int, model: dict, horizon: str, base_date: date, data_hash: str, points: list[dict]) -> int:
    """Header and points are written in one transaction (R02)."""
    async with db.main.begin() as c:
        fid = (await c.execute(text("""INSERT INTO forecasts(user_id,model_id,version_no,horizon,horizon_unit,horizon_steps,base_date,data_hash,status)
            VALUES(:u,:m,:v,:h,:h,:s,:b,:hash,'pending_review') RETURNING forecast_id"""),
                               dict(u=user_id, m=model["model_id"], v=model["version_no"], h=horizon,
                                    s=len(points), b=base_date, hash=data_hash))).scalar_one()
        await c.execute(text("""INSERT INTO forecast_points(forecast_id,target_date,value,lower,upper)
            VALUES(:f,:d,:value,:lower,:upper)"""),
                        [{"f": fid, "d": date.fromisoformat(p["date"]), **{k: p[k] for k in ("value", "lower", "upper")}} for p in points])
    return fid


async def calculate(body: Request, user: dict, *, ml_timeout: int = 8) -> dict:
    await get_company(body.company_id)
    if not config.IS_LIVE and body.steps != 1:
        raise ApiError(422, "INVALID_STEPS", "Для синтетических данных выберите один период", "steps")
    if config.IS_LIVE and body.horizon_unit != "year":
        raise ApiError(422, "ANNUAL_ONLY", "РСБУ содержит годовые наблюдения. Выберите прогноз на год", "horizon_unit")
    models = await db.rows(db.main, """SELECT m.model_id, v.version_no, v.artifact_ref FROM models m JOIN model_versions v USING(model_id)
        WHERE m.company_id=:c AND m.metric_code=:m AND m.step_unit=:step AND v.is_active AND (cast(:a AS text) IS NULL OR m.algorithm=:a)
        AND v.mape <= :limit ORDER BY v.mape, m.model_id""", c=body.company_id, m=body.metric_code,
                           a=body.algorithm, limit=config.MAPE_LIMIT, step=config.MODEL_STEP)
    history = await series_points(body.company_id, body.metric_code)
    if config.IS_LIVE and history and history[-1]["date"].year < current_financial_year() - 1:
        raise ApiError(409, "STALE_ANNUAL_HISTORY", f"Последний годовой отчёт — за {history[-1]['date'].year} год. Для актуального прогноза нужен более свежий годовой отчёт")
    steps = STEPS[body.horizon_unit]
    if config.IS_LIVE:
        steps = 1
        if body.steps == 2 and history:
            steps = current_financial_year() + 2 - history[-1]["date"].year
            if not 2 <= steps <= 3:
                raise ApiError(409, "INVALID_ANNUAL_BASE", "Год последнего факта несовместим с выбранным горизонтом")
    if models and history:
        data_hash = sha256(repr([(p["date"].isoformat(), p["value"]) for p in history]).encode()).hexdigest()
        for model in models:
            cached = await db.one(db.main, FULL + """WHERE f.model_id=:m AND f.version_no=:v AND f.horizon=:h AND f.base_date=:b
                AND f.horizon_steps=:steps AND f.data_hash=:hash AND f.status<>'rejected' AND (f.status='approved' OR f.user_id=:u)
                ORDER BY f.created_at DESC LIMIT 1""", m=model["model_id"], v=model["version_no"],
                                  h=body.horizon_unit, b=history[-1]["date"], hash=data_hash, steps=steps, u=user["user_id"])
            if cached:
                return await present(cached, served_from_cache=True)
            try:
                points = await ml_client.forecast(model["artifact_ref"], body.company_id, body.metric_code,
                                                  steps, timeout=ml_timeout)
            except httpx.HTTPError:
                continue
            if await series_points(body.company_id, body.metric_code) != history:
                raise ApiError(409, "DATA_CHANGED", "Данные обновились во время расчёта. Постройте прогноз ещё раз")
            fid = await save(user["user_id"], model, body.horizon_unit, history[-1]["date"], data_hash, points)
            return await present(await db.one(db.main, FULL + "WHERE f.forecast_id=:f", f=fid))
    # F30/R06: fall back to a stored forecast the user may see
    old = await db.one(db.main, FULL + """WHERE m.company_id=:c AND m.metric_code=:m AND m.step_unit=:step AND f.horizon=:h AND (cast(:a AS text) IS NULL OR m.algorithm=:a)
        AND (f.status='approved' OR (f.user_id=:u AND f.status<>'rejected'))
        AND (NOT :live OR (extract(year FROM f.base_date)>=:recent AND f.horizon_steps=:steps))
        ORDER BY f.created_at DESC LIMIT 1""",
                       c=body.company_id, m=body.metric_code, h=body.horizon_unit, a=body.algorithm, u=user["user_id"], step=config.MODEL_STEP, live=config.IS_LIVE, recent=current_financial_year()-1, steps=steps)
    if old:
        return await present(old, served_from_cache=True, stale_reason="Расчёт сейчас недоступен: показан ранее сохранённый прогноз")
    if config.IS_LIVE and not history:
        raise ApiError(409, "NO_LIVE_DATA", "По этому ИНН и показателю нет загруженных годовых наблюдений РСБУ")
    if config.IS_LIVE and not models:
        raise ApiError(409, "NO_ANNUAL_MODEL", f"Годовых наблюдений: {len(history)}. Нет модели, допущенной по итогам проверки качества")
    if not models:
        raise ApiError(409, "NO_ACTIVE_MODEL", "Нет активной модели, прошедшей проверку качества. Запустите переобучение")
    raise ApiError(503, "FORECAST_UNAVAILABLE", "Прогноз сейчас недоступен: сервис расчёта не отвечает")


@router.post("/forecasts")
async def create(body: Request, user=Depends(require("forecasts.create"))):
    return await calculate(body, user)


async def run_forecast(job_id: UUID, body: Request, user: dict) -> None:
    result = None
    message = None
    try:
        async with timeout(110):
            result = await calculate(body, user, ml_timeout=48)
    except ApiError as error:
        message = error.message
    except TimeoutError:
        message = "Время расчёта истекло"
    except Exception:
        logging.exception("forecast job failed")
        message = "Не удалось выполнить расчёт"
    await db.rows(db.main, """UPDATE forecast_jobs SET status=:status, finished_at=now(),
        result=cast(:result AS jsonb),error_message=:message WHERE job_id=:id AND status='running'""",
        id=job_id, status="failed" if message else "done", message=message,
        result=json.dumps(jsonable_encoder(result)) if result else None)


@router.post("/forecast-jobs", status_code=202)
async def start_forecast(body: Request, tasks: BackgroundTasks, user=Depends(require("forecasts.create"))):
    await get_company(body.company_id)
    job_id = uuid4()
    row = await db.one(db.main, """INSERT INTO forecast_jobs(job_id,user_id,status,data_mode)
        VALUES(:id,:u,'running',:mode) ON CONFLICT DO NOTHING RETURNING job_id,status""",
                       id=job_id, u=user["user_id"], mode=config.DATA_MODE)
    if not row:
        raise ApiError(409, "FORECAST_RUNNING", "Предыдущий расчёт ещё выполняется")
    tasks.add_task(run_forecast, job_id, body, user)
    return row


@router.get("/forecast-jobs/{job_id}")
async def forecast_job(job_id: UUID, user=Depends(require("forecasts.create"))):
    row = await db.one(db.main, "SELECT * FROM forecast_jobs WHERE job_id=:id AND user_id=:u AND data_mode=:mode",
                      id=job_id, u=user["user_id"], mode=config.DATA_MODE)
    if not row:
        raise ApiError(404, "NOT_FOUND", "Расчёт не найден")
    return row


@router.get("/forecasts/pending-review")
async def pending(user=Depends(require("forecasts.review"))):
    return await db.rows(db.main, FULL + "WHERE f.status='pending_review' ORDER BY f.created_at DESC LIMIT 100")


@router.get("/forecasts")
async def history(company_id: int | None = None, user=Depends(require("forecasts.read"))):
    return await db.rows(db.main, FULL + """WHERE m.step_unit=:step AND (cast(:c AS bigint) IS NULL OR m.company_id=:c)
        AND (f.status='approved' OR :review OR f.user_id=:owner)
        ORDER BY f.created_at DESC, f.forecast_id DESC LIMIT 200""", c=company_id, step=config.MODEL_STEP,
                         review="risk.view" in user["permissions"],
                         owner=None if user["role_code"] == "investor" else user["user_id"])


@router.get("/feed")
async def feed(user=Depends(require("forecasts.read"))):
    return await db.rows(db.main, """SELECT DISTINCT ON (m.company_id, m.metric_code)
        f.forecast_id, f.created_at, m.company_id, m.metric_code, c.company_name, c.industry, c.ticker, (m.step_unit='month') AS is_demo, v.mape::float,
        (SELECT CASE WHEN m.step_unit='year' THEN (array_agg(p.value ORDER BY p.target_date))[1]
                     WHEN m.metric_code IN ('assets','equity') THEN (array_agg(p.value ORDER BY p.target_date DESC))[1]
                     ELSE sum(p.value) END::float FROM forecast_points p WHERE p.forecast_id=f.forecast_id) AS forecast_year
        FROM forecasts f JOIN models m USING(model_id) JOIN companies c USING(company_id)
        JOIN model_versions v USING(model_id, version_no)
        WHERE f.status='approved' AND f.horizon='year' AND m.step_unit=:step
        ORDER BY m.company_id, m.metric_code, f.created_at DESC, f.forecast_id DESC""", step=config.MODEL_STEP)


@router.get("/forecasts/{forecast_id}")
async def get_one(forecast_id: int, user=Depends(require("forecasts.read"))):
    f = await db.one(db.main, FULL + "WHERE f.forecast_id=:f AND m.step_unit=:step", f=forecast_id, step=config.MODEL_STEP)
    if not f or not visible(f, user):
        raise ApiError(404, "NOT_FOUND", "Прогноз не найден")
    return await present(f)


class Reject(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


async def decide(forecast_id: int, user: dict, decision: str, reason: str | None):
    async with db.main.begin() as c:
        done = (await c.execute(text("UPDATE forecasts SET status=:s WHERE forecast_id=:f AND status='pending_review' AND EXISTS (SELECT 1 FROM models m WHERE m.model_id=forecasts.model_id AND m.step_unit=:step) RETURNING forecast_id"),
                                dict(s=decision, f=forecast_id, step=config.MODEL_STEP))).first()
        if not done:
            raise ApiError(409, "ALREADY_REVIEWED", "Прогноз уже проверен или не найден")
        await c.execute(text("INSERT INTO forecast_reviews(forecast_id,reviewer_id,decision,reason) VALUES(:f,:u,:s,:r)"),
                        dict(f=forecast_id, u=user["user_id"], s=decision, r=reason))
    return {"status": decision}


@router.post("/forecasts/{forecast_id}/approve")
async def approve(forecast_id: int, user=Depends(require("forecasts.review"))):
    return await decide(forecast_id, user, "approved", None)


@router.post("/forecasts/{forecast_id}/reject")
async def reject(forecast_id: int, body: Reject, user=Depends(require("forecasts.review"))):
    return await decide(forecast_id, user, "rejected", body.reason)
