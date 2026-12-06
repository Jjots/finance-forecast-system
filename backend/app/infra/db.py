"""Repository layer: the only place that talks to the databases (S06)."""
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .. import config

main = create_async_engine(config.MAIN_DSN, pool_size=20, max_overflow=30)
dwh = create_async_engine(config.DWH_DSN, pool_size=10, max_overflow=20)
SQL_DIR = Path(__file__).resolve().parents[2] / "sql"


async def rows(engine, sql: str, **p) -> list[dict]:
    async with engine.begin() as c:
        r = await c.execute(text(sql), p)
        return [dict(x) for x in r.mappings()] if r.returns_rows else []


async def one(engine, sql: str, **p) -> dict | None:
    r = await rows(engine, sql, **p)
    return r[0] if r else None


async def migrate() -> None:
    for engine, name in ((main, "main.sql"), (dwh, "dwh.sql")):
        async with engine.connect() as c:
            raw = (await c.get_raw_connection()).driver_connection
            await raw.execute((SQL_DIR / name).read_text())
