import csv
import io
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile
from fastapi.responses import Response
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field
from sqlalchemy import text

from .. import config
from ..errors import ApiError
from ..infra import db
from ..security import hasher, require
from ..sources import sync

router = APIRouter(tags=["Администрирование"])
Role = Literal["analyst", "investor", "risk_manager", "admin"]
manage = require("users.manage")
UNITS = {"RUB": 1, "тыс": 1_000, "млн": 1_000_000, "млрд": 1_000_000_000}
COLUMNS = ("company_inn", "metric_code", "period_end", "value", "unit")


class NewUser(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=200)
    role_code: Role


class Patch(BaseModel):
    role_code: Role | None = None
    is_active: bool | None = None


async def audit(actor: int, action: str, entity: str) -> None:
    await db.rows(db.main, "INSERT INTO audit_log(actor_id,action,entity_type,entity_id) VALUES(:a,:x,'user',:e)", a=actor, x=action, e=entity)


@router.get("/users")
async def users(user=Depends(manage)):
    return await db.rows(db.main, "SELECT user_id,email,role_code,is_active,created_at FROM users ORDER BY user_id")


@router.post("/users", status_code=201)
async def create_user(body: NewUser, user=Depends(manage)):
    r = await db.one(db.main, """INSERT INTO users(email,password_hash,role_code) VALUES(:e,:h,:r)
        ON CONFLICT DO NOTHING RETURNING user_id""", e=body.email, h=hasher.hash(body.password), r=body.role_code)
    if not r:
        raise ApiError(409, "EMAIL_TAKEN", "Пользователь с таким email уже есть", "email")
    await audit(user["user_id"], "users.create", str(r["user_id"]))
    return r


@router.patch("/users/{user_id}")
async def patch_user(user_id: int, body: Patch, user=Depends(manage)):
    if user_id == user["user_id"]:
        raise ApiError(409, "SELF_CHANGE", "Нельзя менять собственную роль или блокировать себя")
    if not await db.one(db.main, """UPDATE users SET role_code=coalesce(:r,role_code), is_active=coalesce(cast(:a AS boolean),is_active)
            WHERE user_id=:u RETURNING user_id""", r=body.role_code, a=body.is_active, u=user_id):
        raise ApiError(404, "NOT_FOUND", "Пользователь не найден")
    await db.rows(db.main, "UPDATE refresh_sessions SET revoked_at=now() WHERE user_id=:u AND revoked_at IS NULL", u=user_id)
    await audit(user["user_id"], "users.update", str(user_id))
    return {"ok": True}


def parse_rows(rows, inns: dict[str, int], metrics: set[str]) -> tuple[list[dict], list[dict]]:
    columns = tuple(str(x).strip() for x in next(rows, ()))
    if len(columns) != len(COLUMNS) or set(columns) != set(COLUMNS):
        raise ApiError(422, "BAD_COLUMNS", "Нужны столбцы " + ", ".join(COLUMNS), "file")
    good, bad = [], []
    seen = set()
    for n, cells in enumerate(rows, start=2):
        if n > 5001:
            raise ApiError(422, "TOO_MANY_ROWS", "В файле должно быть не более 5000 строк данных", "file")
        if not any(x is not None and str(x).strip() for x in cells):
            continue
        try:
            row = dict(zip(columns, cells, strict=True))
            cid = inns[str(row["company_inn"]).strip()]
            metric = str(row["metric_code"]).strip()
            raw_day = row["period_end"]
            day = (raw_day.date() if isinstance(raw_day, datetime) else date.fromisoformat(str(raw_day).strip())).replace(day=1)
            value = Decimal(str(row["value"]).strip()) * UNITS[str(row["unit"]).strip()]
            if metric not in metrics or not value.is_finite() or abs(value) >= 10**20:
                raise ValueError
            key = (cid, metric, day)
            if key in seen:
                bad.append({"row": n, "reason": "Этот показатель компании за указанный месяц уже есть в файле"})
                continue
            seen.add(key)
            good.append({"company_id": cid, "metric": metric, "date": day, "value": value})
        except (KeyError, ValueError, InvalidOperation):
            bad.append({"row": n, "reason": "Неизвестный ИНН/показатель/единица или неверный формат даты или числа"})
    return good, bad


def parse_upload(raw: bytes, filename: str, inns: dict[str, int], metrics: set[str]) -> tuple[list[dict], list[dict]]:
    if filename.lower().endswith(".xlsx"):
        try:
            with ZipFile(io.BytesIO(raw)) as archive:
                if sum(info.file_size for info in archive.infolist()) > 20_000_000:
                    raise ApiError(413, "TOO_LARGE", "Содержимое XLSX больше 20 МБ", "file")
            workbook = load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
            try:
                return parse_rows(workbook.worksheets[0].values, inns, metrics)
            finally:
                workbook.close()
        except (BadZipFile, InvalidFileException, IndexError, KeyError, OSError, ValueError, SyntaxError):
            raise ApiError(422, "BAD_XLSX", "Не удалось прочитать лист XLSX", "file")
    if not filename.lower().endswith(".csv"):
        raise ApiError(422, "BAD_FORMAT", "Выберите файл CSV или XLSX", "file")
    try:
        return parse_rows(csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True), inns, metrics)
    except (UnicodeDecodeError, csv.Error):
        raise ApiError(422, "BAD_CSV", "Не удалось прочитать CSV в кодировке UTF-8", "file")


@router.get("/data/template")
async def template(user=Depends(require("data.upload"))):
    return Response(",".join(COLUMNS) + "\n", media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="ffs-observations.csv"'})


@router.post("/data/upload")
async def upload(file: UploadFile, dry_run: bool = True, user=Depends(require("data.upload"))):
    if config.IS_LIVE:
        raise ApiError(409, "DEMO_IMPORT_ONLY", "Ручной формат CSV/XLSX предназначен для синтетических месячных рядов")
    batch = str(uuid.uuid4())
    await db.rows(db.main, """INSERT INTO ingest_batches(batch_id,source_code,status,is_preview)
        VALUES(:b,'manual_upload','running',:preview)""", b=batch, preview=dry_run)
    error_message = None
    try:
        raw = await file.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ApiError(413, "TOO_LARGE", "Файл больше 2 МБ", "file")
        inns = {r["inn"]: r["company_id"] for r in await db.rows(db.main, "SELECT inn,company_id FROM companies WHERE is_demo")}
        metrics = {r["metric_code"] for r in await db.rows(db.dwh, "SELECT metric_code FROM metrics WHERE kind='financial'")}
        good, bad = parse_upload(raw, file.filename or "", inns, metrics)
        if bad:
            error_message = "; ".join(f"Строка {entry['row']}: {entry['reason']}" for entry in bad[:3])
        elif not good:
            error_message = "Файл не содержит наблюдений"
        if not dry_run:
            if error_message:
                raise ApiError(422, "BAD_FILE", "Файл содержит ошибки или пуст, данные не записаны", "file")
            await write_observations(good)
    except Exception as error:
        if not error_message:
            error_message = error.message if isinstance(error, ApiError) else "Ошибка обработки файла"
        await finish_batch(batch, error_message)
        raise
    await finish_batch(batch, error_message, len(good) if not dry_run else 0)
    return {"valid_rows": len(good), "errors": bad[:50], "error_count": len(bad), "written": not dry_run}


async def finish_batch(batch: str, error: str | None, rows: int = 0) -> None:
    await db.rows(db.main, """UPDATE ingest_batches SET status=:status,finished_at=now(),
        rows_loaded=:rows,error_message=:error WHERE batch_id=:b""",
        b=batch, status="failed" if error else "succeeded", error=error, rows=rows)


async def write_observations(items: list[dict]) -> None:
    """Upsert in a dedicated demo series, leaving the seed observations intact."""
    async with db.dwh.begin() as c:
        for x in items:
            sid = (await c.execute(text("""INSERT INTO series(source_code,metric_code,company_id,series_type,grain,entity_key,source_series_key,is_demo)
                VALUES('manual_upload',:metric,:company_id,'financial','month',:e,:k,true)
                ON CONFLICT(source_code,source_series_key) DO UPDATE SET entity_key=excluded.entity_key
                RETURNING series_id"""),
                                   {**x, "e": str(x["company_id"]), "k": f"demo:{x['company_id']}:{x['metric']}:month"})).scalar_one()
            await c.execute(text("""INSERT INTO dated_observations(series_id,series_type,observed_on,value) VALUES(:s,'financial',:date,:value)
                ON CONFLICT(series_id,observed_on) DO UPDATE SET value=excluded.value, ingested_at=now()"""), {**x, "s": sid})


@router.get("/data/batches")
async def batches(user=Depends(require("data.batches.view"))):
    return await db.rows(db.main, "SELECT * FROM ingest_batches ORDER BY started_at DESC LIMIT 50")


class LoadRange(BaseModel):
    start: date = date(2011, 1, 1)
    end: date | None = None
    full: bool = False


@router.get("/data/sources")
async def sources(user=Depends(require("data.batches.view"))):
    result = {}
    for name, code in sync.SOURCES.items():
        result[name] = await db.one(db.main, """SELECT * FROM ingest_batches WHERE source_code=:s
            ORDER BY started_at DESC LIMIT 1""", s=code)
    return result


@router.post("/data/sources/{source}", status_code=202)
async def load_source(source: Literal["rfsd", "cbr", "moex"], body: LoadRange, tasks: BackgroundTasks,
                      user=Depends(require("data.upload"))):
    end = body.end or sync.today()
    if body.start > end or end > sync.today():
        raise ApiError(422, "INVALID_PERIOD", "Укажите прошедший период", "start")
    job = await sync.batch(source)
    await audit(user["user_id"], "data.sync", str(job))
    tasks.add_task(sync.run, source, job, body.start, end, body.full)
    return {"batch_id": job}
