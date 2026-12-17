import secrets
import json
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header
from sqlalchemy import text
from pydantic import BaseModel

from .. import config
from ..errors import ApiError
from ..infra import db, ml_client
from ..security import require

router = APIRouter(prefix="/models", tags=["Модели"])
IDLE = {"job_id": None, "status": "idle", "message": ""}


def gate(mape: float | None, baseline: float | None, has_active: bool = False) -> str | None:
    """F29/R12: reason for rejection, or None if a version can be activated."""
    if mape is None:
        return "MAPE неприменима"
    if mape > config.MAPE_LIMIT:
        return f"MAPE {mape:.1f}% выше порога {config.MAPE_LIMIT:.0f}%"
    if has_active and baseline is None:
        return "У действующей версии нет оценки на той же контрольной выборке"
    if baseline is not None and mape > baseline:
        return f"Хуже действующей версии: {mape:.1f}% против {baseline:.1f}%"
    return None


async def training_items() -> list:
    catalog = "live_eligible" if config.IS_LIVE else "is_demo"
    companies = await db.rows(db.main, f"SELECT company_id, industry FROM companies WHERE {catalog} ORDER BY company_id")
    metrics = [m["metric_code"] for m in await db.rows(db.dwh, f"SELECT DISTINCT metric_code FROM {config.FINANCIAL_VIEW}")]
    active = {(r["company_id"], r["metric_code"], r["algorithm"]): r["artifact_ref"] for r in await db.rows(db.main, """
        SELECT m.company_id, m.metric_code, m.algorithm, v.artifact_ref FROM models m JOIN model_versions v USING(model_id) WHERE v.is_active AND m.step_unit=:step""", step=config.MODEL_STEP)}
    items = [{"company_id": c["company_id"], "industry": c["industry"], "metric": m, "algorithm": a,
              "active_ref": active.get((c["company_id"], m, a))} for c in companies for m in metrics for a in ("ARIMA", "XGBoost")]
    return items


async def register_results(c, items, results, job_id=None):
    active = {(it["company_id"], it["metric"], it["algorithm"]): it["active_ref"] for it in items}
    activated = rejected = 0
    for r in results:
        key = (r["company_id"], r["metric"], r["algorithm"])
        mid = (await c.execute(text("""INSERT INTO models(company_id,metric_code,algorithm,step_unit) VALUES(:company_id,:metric,:algorithm,:step)
            ON CONFLICT(company_id,metric_code,algorithm,step_unit) DO UPDATE SET metric_code=excluded.metric_code RETURNING model_id"""), {**r, "step": config.MODEL_STEP})).scalar_one()
        current = (await c.execute(text("SELECT artifact_ref FROM model_versions WHERE model_id=:m AND is_active"), {"m": mid})).scalar()
        reason = gate(r["mape"], r["baseline_mape"], has_active=bool(current))
        if current != active.get(key):
            reason = "Действующая версия изменилась во время обучения"
        if reason is None:
            await c.execute(text("UPDATE model_versions SET is_active=false WHERE model_id=:m AND is_active"), {"m": mid})
        await c.execute(text("""INSERT INTO model_versions(model_id,version_no,artifact_ref,is_active,mae,rmse,mape,n_test,reject_reason,job_id,horizon_scores)
            SELECT :m, coalesce(max(version_no),0)+1, :ref, :on, :mae, :rmse, :mape, :n, :why, :job, cast(:scores AS jsonb) FROM model_versions WHERE model_id=:m"""),
                        dict(m=mid, ref=r["artifact_ref"], on=reason is None, mae=r["mae"], rmse=r["rmse"], mape=r["mape"], n=r["n_test"], why=reason, job=job_id,
                             scores=json.dumps(r.get("horizon_scores", {}))))
        activated += reason is None
        rejected += reason is not None
    return {"activated": activated, "rejected": rejected, "skipped": len(items) - len(results)}


async def retrain_all():
    items = await training_items()
    results = await ml_client.train(items) if items else []
    async with db.main.begin() as conn:
        return await register_results(conn, items, results)


@router.post("/retrain", status_code=202)
async def retrain(user=Depends(require("models.retrain")), x_run_id: UUID | None = Header(None)):
    scheduled = user["role_code"] == "scheduler"
    job_id = str(x_run_id if scheduled and x_run_id else uuid4())
    async with db.main.begin() as conn:
        row = (await conn.execute(text("""INSERT INTO retrain_jobs(job_id,actor_id,status,data_mode,source)
            VALUES(:j,:u,'queued',:mode,:source) ON CONFLICT DO NOTHING RETURNING job_id,status,created_at,source"""),
            dict(j=job_id,u=user["user_id"],mode=config.DATA_MODE,
                 source="scheduler" if user["role_code"] == "scheduler" else "manual"))).mappings().first()
        if not row and scheduled and x_run_id:
            row = (await conn.execute(text("""SELECT job_id,status,created_at,source FROM retrain_jobs
                WHERE job_id=:j AND actor_id=:u AND data_mode=:mode AND source='scheduler'"""),
                dict(j=job_id,u=user["user_id"],mode=config.DATA_MODE))).mappings().first()
            if row:
                return dict(row)
        if not row:
            raise ApiError(409, "ALREADY_RUNNING", "Переобучение уже запланировано или выполняется")
        await conn.execute(text("""INSERT INTO audit_log(actor_id,action,entity_type,entity_id)
            VALUES(:u,'models.retrain','retrain_job',:j)"""),dict(u=user["user_id"],j=job_id))
    return dict(row)


def worker_auth(x_service_token: str = Header("")):
    if not secrets.compare_digest(x_service_token, config.SERVICE_TOKEN) or not x_service_token:
        raise ApiError(401,"UNAUTHORIZED","Требуется сервисный токен")


@router.post("/internal/{job_id}/claim", dependencies=[Depends(worker_auth)])
async def claim(job_id: UUID):
    token = uuid4()
    row = await db.one(db.main, """UPDATE retrain_jobs SET status='running',attempts=attempts+1,
        token=:token,started_at=coalesce(started_at,now()),lease_until=now()+interval '90 seconds'
        WHERE job_id=:id AND data_mode=:mode AND attempts<3 AND
        ((status IN ('queued','retrying') AND next_attempt_at<=now()) OR
         (status='running' AND lease_until<now())) RETURNING *""", id=job_id,token=token,mode=config.DATA_MODE)
    if not row:
        old = await db.one(db.main,"SELECT status,attempts FROM retrain_jobs WHERE job_id=:id AND data_mode=:mode",id=job_id,mode=config.DATA_MODE)
        return {"claimed":False,"status":old["status"] if old else "unknown"}
    items = await training_items()
    await db.rows(db.main,"UPDATE retrain_jobs SET parameters=cast(:p AS jsonb) WHERE job_id=:id AND token=:t",
                  p=json.dumps({"items":items}),id=job_id,t=token)
    return {"claimed":True,"token":token,"items":items}


class Result(BaseModel):
    token: UUID
    results: list[dict] | None = None
    error: str | None = None


@router.post("/internal/{job_id}/heartbeat", dependencies=[Depends(worker_auth)])
async def heartbeat(job_id: UUID, body: Result):
    await db.rows(db.main,"""UPDATE retrain_jobs SET lease_until=now()+interval '90 seconds'
        WHERE job_id=:id AND token=:t AND status='running'""",id=job_id,t=body.token)
    return {"ok":True}


@router.post("/internal/{job_id}/finish", dependencies=[Depends(worker_auth)])
async def finish(job_id: UUID, body: Result):
    async with db.main.begin() as c:
        row = (await c.execute(text("SELECT * FROM retrain_jobs WHERE job_id=:id AND data_mode=:mode FOR UPDATE"),
                               dict(id=job_id,mode=config.DATA_MODE))).mappings().first()
        if not row or row["token"] != body.token or row["status"] != "running":
            return {"status":row["status"] if row else "unknown"}
        if body.error:
            status = "failed" if row["attempts"]>=3 else "retrying"
            message = body.error[:1000]
        else:
            summary = await register_results(c,row["parameters"]["items"],body.results or [],job_id)
            status = "succeeded"
            message = f"Активировано: {summary['activated']}, отклонено: {summary['rejected']}, пропущено: {summary['skipped']}"
        await c.execute(text("""UPDATE retrain_jobs SET status=:s,message=:m,
            finished_at=CASE WHEN :s IN ('failed','succeeded') THEN now() ELSE NULL END,
            next_attempt_at=now()+interval '10 seconds',published_at=NULL,lease_until=NULL WHERE job_id=:id"""),
                        dict(s=status,m=message,id=job_id))
        return {"status":status}


PUBLIC_JOB_FIELDS = "job_id, actor_id, status, source, data_mode, attempts, created_at, started_at, finished_at, message"


@router.get("/job")
async def job_status(user=Depends(require("models.view"))):
    return await db.one(db.main, f"SELECT {PUBLIC_JOB_FIELDS} FROM retrain_jobs WHERE data_mode=:mode ORDER BY created_at DESC LIMIT 1",mode=config.DATA_MODE) or IDLE


@router.get("/jobs")
async def jobs(user=Depends(require("models.view"))):
    return await db.rows(db.main, f"SELECT {PUBLIC_JOB_FIELDS} FROM retrain_jobs WHERE data_mode=:mode ORDER BY created_at DESC LIMIT 50",mode=config.DATA_MODE)


@router.get("/jobs/{job_id}/versions")
async def job_versions(job_id: UUID, user=Depends(require("models.view"))):
    return await db.rows(db.main, """SELECT m.metric_code,m.algorithm,c.company_name,v.version_no,v.mae::float,
        v.rmse::float,v.mape::float,v.is_active,v.reject_reason FROM model_versions v
        JOIN models m USING(model_id) JOIN companies c USING(company_id)
        JOIN retrain_jobs j ON j.job_id=v.job_id WHERE v.job_id=:id AND j.data_mode=:mode
        ORDER BY c.company_name,m.metric_code,m.algorithm""",id=job_id,mode=config.DATA_MODE)


@router.get("/jobs/{job_id}")
async def job_by_id(job_id: UUID, user=Depends(require("models.view"))):
    job = await db.one(db.main, f"SELECT {PUBLIC_JOB_FIELDS} FROM retrain_jobs WHERE job_id=:id AND data_mode=:mode", id=job_id,mode=config.DATA_MODE)
    if not job:
        raise ApiError(404, "NOT_FOUND", "Задание не найдено")
    return job


@router.get("")
async def versions(company_id: int | None = None, user=Depends(require("models.view"))):
    return await db.rows(db.main, """SELECT m.model_id, c.company_name, m.metric_code, m.algorithm, v.version_no, v.trained_at, v.is_active,
        v.mae::float, v.rmse::float, v.mape::float, v.n_test, v.reject_reason, v.job_id, v.horizon_scores FROM models m JOIN model_versions v USING(model_id)
        JOIN companies c USING(company_id) WHERE m.step_unit=:step AND (cast(:c AS bigint) IS NULL OR m.company_id=:c)
        ORDER BY c.company_name, m.metric_code, m.algorithm, v.version_no DESC""", c=company_id, step=config.MODEL_STEP)
