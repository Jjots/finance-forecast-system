from asyncio import gather, timeout, create_task
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError

from . import config, errors
from .infra import db
from .infra.retrain_queue import publish_loop
from .modules import admin, analytics, auth, companies, forecast, model_mgmt
from .security import require


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.migrate()
    for table in ("forecast_jobs", "ingest_batches"):
        column = "message" if table == "retrain_jobs" else "error_message"
        condition = "AND source_code='manual_upload'" if table == "ingest_batches" else ""
        await db.rows(db.main, f"""UPDATE {table} SET status='failed', finished_at=now(),
            {column}='Операция прервана перезапуском. Запустите её повторно.' WHERE status='running' {condition}""")
    publisher = create_task(publish_loop())
    yield
    publisher.cancel()
    await gather(publisher, return_exceptions=True)


app = FastAPI(title="Finance Forecast System", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_exception_handler(errors.ApiError, errors.api_error)
app.add_exception_handler(RequestValidationError, errors.validation_error)
for m in (auth, companies, forecast, analytics, model_mgmt, admin):
    app.include_router(m.router, prefix="/api/v1")


@app.get("/api/v1/health")
async def health():
    return {"status": "ok"}


@app.get("/api/v1/data/mode")
async def data_mode(user=Depends(require("companies.read"))):
    return {"mode": config.DATA_MODE, "grain": config.MODEL_STEP}


@app.get("/api/v1/system/status")
async def system_status(user=Depends(require("system.view"))):
    async def database_ok(engine):
        try:
            async with timeout(2):
                await db.one(engine, "SELECT 1")
            return True
        except Exception:
            return False

    async def ml_ok():
        try:
            async with httpx.AsyncClient(base_url=config.ML_URL, timeout=2) as client:
                response = await client.get("/health")
                return response.is_success
        except httpx.HTTPError:
            return False

    main_ok, dwh_ok, ml_available = await gather(database_ok(db.main), database_ok(db.dwh), ml_ok())
    return {"backend": True, "main_db": main_ok, "dwh": dwh_ok, "ml_service": ml_available}
