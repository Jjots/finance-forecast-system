import asyncio
import os
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import annual, data_loader, inference, registry, training

TOKEN = os.getenv("SERVICE_TOKEN", "")
IS_LIVE = os.getenv("DATA_MODE", "demo") == "live"


def auth(x_service_token: str = Header("")):
    if not TOKEN or not secrets.compare_digest(x_service_token.encode(), TOKEN.encode()):
        raise HTTPException(401)


app = FastAPI(title="FFS ML Service")


class Forecast(BaseModel):
    artifact_ref: str
    company_id: int
    metric: str
    steps: int = Field(ge=1, le=60)


class Train(BaseModel):
    items: list[dict]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/forecast", dependencies=[Depends(auth)])
async def forecast(body: Forecast):
    dates, values = (await data_loader.load_many({(body.company_id, body.metric)}, annual=IS_LIVE))[(body.company_id, body.metric)]
    if IS_LIVE:
        artifact = await asyncio.to_thread(registry.load, body.artifact_ref)
        if body.steps > annual.MAX_STEPS or artifact.get("step") != "year":
            raise HTTPException(422, "Требуется годовая модель и горизонт до трёх шагов")
        context = await data_loader.annual_context({body.company_id})
        try:
            return {"points": await asyncio.to_thread(annual.forecast, artifact, dates, values, context, body.company_id, body.steps)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return {"points": await asyncio.to_thread(inference.forecast, body.artifact_ref, dates, values, body.steps)}


@app.post("/v1/train", dependencies=[Depends(auth)])
async def train(body: Train):
    series = await data_loader.load_many({(x["company_id"], x["metric"]) for x in body.items}, annual=IS_LIVE)
    if IS_LIVE:
        context = await data_loader.annual_context({x["company_id"] for x in body.items})
        results = await asyncio.to_thread(annual.train, body.items, series, context)
        return {"results": results}
    # enough history and strictly positive values are required for log transforms
    ok = [x for x in body.items if len(v := series[(x["company_id"], x["metric"])][1]) >= 72 and (v > 0).all()]

    def run():
        out = [training.train_arima(x, *series[(x["company_id"], x["metric"])]) for x in ok if x["algorithm"] == "ARIMA"]
        for metric in sorted({x["metric"] for x in ok}):
            out += training.train_xgb([x for x in ok if x["metric"] == metric and x["algorithm"] == "XGBoost"], series)
        return out

    return {"results": await asyncio.to_thread(run)}
