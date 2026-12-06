import httpx

from .. import config

HEADERS = {"X-Service-Token": config.SERVICE_TOKEN}


async def forecast(artifact_ref: str, company_id: int, metric: str, steps: int, *, timeout: int = 8) -> list[dict]:
    async with httpx.AsyncClient(base_url=config.ML_URL, headers=HEADERS, timeout=timeout) as c:
        r = await c.post("/v1/forecast", json={"artifact_ref": artifact_ref, "company_id": company_id, "metric": metric, "steps": steps})
        r.raise_for_status()
        return r.json()["points"]


async def train(items: list[dict]) -> list[dict]:
    async with httpx.AsyncClient(base_url=config.ML_URL, headers=HEADERS, timeout=900) as c:
        r = await c.post("/v1/train", json={"items": items})
        r.raise_for_status()
        return r.json()["results"]
