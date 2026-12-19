"""One-shot source imports shared by admin, CLI and the future scheduler."""
import argparse
import asyncio
import json
import logging
from collections import defaultdict
from datetime import date, datetime, time
from hashlib import sha256
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx

from .. import config
from ..infra import db
from . import cbr, moex, rfsd

SOURCES = {"rfsd": "rfsd_dataset", "cbr": "cbr_api", "moex": "moex_api"}


async def write(conn, source: str, observations) -> int:
    groups = defaultdict(dict)
    for observation in observations:
        key = (observation.metric, observation.entity)
        if observation.day in groups[key] and groups[key][observation.day] != observation:
            raise ValueError(f"Противоречащие наблюдения {key} на {observation.day}")
        groups[key][observation.day] = observation
    changed = 0
    for grain in groups.values():
        first = next(iter(grain.values()))
        await conn.execute("""INSERT INTO metrics(metric_code,name_ru,unit,kind) VALUES($1,$2,$3,$4)
            ON CONFLICT DO NOTHING""", first.metric, first.label, first.unit, first.kind)
        unit = await conn.fetchval("SELECT unit FROM metrics WHERE metric_code=$1", first.metric)
        if unit != first.unit:
            raise ValueError(f"Несовместимые единицы для {first.metric}: {unit}, {first.unit}")
        sid = await conn.fetchval("""INSERT INTO series(source_code,metric_code,company_id,series_type,grain,
            entity_key,source_series_key,is_demo) VALUES($1,$2,$3,$4,$5,$6,$7,false)
            ON CONFLICT (source_code,source_series_key) DO UPDATE SET entity_key=excluded.entity_key
            WHERE NOT series.is_demo AND series.company_id IS NOT DISTINCT FROM excluded.company_id
            RETURNING series_id""", source, first.metric, first.company, first.kind, first.grain, first.entity,
                                  f"{first.grain}:{first.entity}:{first.metric}")
        if sid is None:
            raise ValueError("Источник пытается изменить юридическое лицо существующего ряда")
        if first.kind == "market":
            args = [(sid, datetime.combine(item.day, time(), ZoneInfo("Europe/Moscow")), item.value)
                    for item in grain.values()]
            records = await conn.fetchmany("""INSERT INTO market_observations(series_id,series_type,observed_at,value)
                VALUES($1,'market',$2,$3) ON CONFLICT(series_id,observed_at) DO UPDATE
                SET value=excluded.value,ingested_at=now() WHERE market_observations.value IS DISTINCT FROM excluded.value
                RETURNING 1""", args)
        else:
            args = [(sid, item.kind, item.day, item.value, item.period_start, item.available_on) for item in grain.values()]
            records = await conn.fetchmany("""INSERT INTO dated_observations(series_id,series_type,observed_on,value,period_start,available_on)
                VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(series_id,observed_on) DO UPDATE
                SET value=excluded.value,period_start=excluded.period_start,available_on=excluded.available_on,ingested_at=now()
                WHERE (dated_observations.value,dated_observations.period_start,dated_observations.available_on)
                IS DISTINCT FROM (excluded.value,excluded.period_start,excluded.available_on)
                RETURNING 1""", args)
        changed += len(records)
    return changed


async def batch(source: str):
    job = uuid4()
    await db.rows(db.main, "INSERT INTO ingest_batches(batch_id,source_code,status) VALUES(:id,:source,'running')",
                  id=job, source=SOURCES[source])
    return job


async def discover_live_companies() -> int:
    issuers = await asyncio.to_thread(moex.discover_issuers)
    async with db.main.begin() as wrapped:
        conn = (await wrapped.get_raw_connection()).driver_connection
        await conn.executemany("""INSERT INTO companies(company_id,inn,company_name,ticker,industry,live_eligible)
            VALUES ($1,$2,$3,$4,'Не указана',true)
            ON CONFLICT(inn) DO UPDATE SET live_eligible=true,
            ticker=coalesce(companies.ticker, excluded.ticker)""",
            [(10_000_000_000 + int(row["inn"]), row["inn"], row["company_name"], row["ticker"]) for row in issuers])
    return len(issuers)


async def run(source: str, job, start: date, end: date, full: bool = False):
    code = SOURCES[source]
    changed = 0
    details: dict = {"from": str(start), "to": str(end)}
    error = None
    try:
        async with db.dwh.connect() as wrapped:
            conn = (await wrapped.get_raw_connection()).driver_connection
            # Session lock prevents overlapping CLI and admin runs for the same source.
            if not await conn.fetchval("SELECT pg_try_advisory_lock(hashtext($1))", code):
                raise ValueError("Загрузка этого источника уже выполняется")
            try:
                await conn.execute("INSERT INTO sources VALUES($1) ON CONFLICT DO NOTHING", code)
                if source == "rfsd" and config.IS_LIVE:
                    details["discovered_issuers"] = await discover_live_companies()
                companies = await db.rows(db.main, """SELECT company_id,inn,ticker FROM companies
                    WHERE live_eligible ORDER BY company_id""")
                if source == "rfsd":
                    with httpx.Client(timeout=60, follow_redirects=True) as client:
                        revision, parts = await asyncio.to_thread(rfsd.files, client, start, end)
                        scope = sha256(",".join(c["inn"] for c in companies).encode()).hexdigest()[:16]
                        details.update(revision=revision, partitions=0, seen=0)
                        pending = []
                        for year, path in parts:
                            key = f"{scope}:{path}"
                            previous = await conn.fetchval("SELECT revision FROM import_checkpoints WHERE source_code=$1 AND partition_key=$2", code, key)
                            if full or revision != previous:
                                pending.append((year, path, key))
                        failures = []
                        for offset in range(0, len(pending), 3):
                            chunk = pending[offset:offset + 3]
                            outcomes = await asyncio.gather(*(asyncio.to_thread(
                                rfsd.read_partition, client, revision, year, path, companies) for year, path, _ in chunk),
                                return_exceptions=True)
                            for (year, _, key), records in zip(chunk, outcomes):
                                if isinstance(records, BaseException):
                                    failures.append(f"{year}: {records}")
                                    continue
                                async with conn.transaction():
                                    committed = await write(conn, code, records)
                                    await conn.execute("""INSERT INTO import_checkpoints VALUES($1,$2,$3)
                                        ON CONFLICT(source_code,partition_key) DO UPDATE SET revision=excluded.revision""", code, key, revision)
                                changed += committed
                                details["partitions"] += 1
                                details["seen"] += len(records)
                        if failures:
                            details["warnings"] = failures
                            raise ValueError("; ".join(failures))
                else:
                    last = {}
                    if not full:
                        sql = ("""SELECT s.entity_key k,max((o.observed_at AT TIME ZONE 'Europe/Moscow')::date) d
                                FROM series s JOIN market_observations o USING(series_id)
                                WHERE s.source_code=$1 GROUP BY 1""" if source == "moex" else
                               """SELECT s.metric_code k,max(o.observed_on) d FROM series s
                                JOIN dated_observations o USING(series_id) WHERE s.source_code=$1 GROUP BY 1""")
                        last = {row["k"]: row["d"] for row in await conn.fetch(sql, code)}
                    if source == "cbr":
                        records = await asyncio.to_thread(cbr.fetch, start, end, last)
                    else:
                        records, instruments, notes = await asyncio.to_thread(moex.fetch, start, end, last, companies)
                        for item in instruments:
                            await db.rows(db.main, """INSERT INTO market_instruments(ticker,company_id,isin,board,issuer_name,issuer_inn)
                                VALUES(:ticker,:company_id,:isin,:board,:issuer,:inn)
                                ON CONFLICT(ticker) DO UPDATE SET company_id=excluded.company_id,isin=excluded.isin,
                                board=excluded.board,issuer_name=excluded.issuer_name,issuer_inn=excluded.issuer_inn,verified_at=now()""",
                                          ticker=item["secid"], company_id=item["company_id"], isin=item["isin"],
                                          board=item["primary_boardid"], issuer=item["emitent_title"], inn=item["emitent_inn"])
                        details.update(instruments=len(instruments), warnings=notes)
                    async with conn.transaction():
                        changed = await write(conn, code, records)
                    details["seen"] = len(records)
            finally:
                await conn.execute("SELECT pg_advisory_unlock(hashtext($1))", code)
    except Exception as exc:
        logging.exception("Source import failed: %s", source)
        error = f"{type(exc).__name__}: {str(exc)[:420]}"
    status = "failed" if error else "succeeded"
    await db.rows(db.main, """UPDATE ingest_batches SET status=:status,finished_at=now(),rows_loaded=:n,
        error_message=:error,details=cast(:details AS jsonb) WHERE batch_id=:id""",
                  status=status, n=changed, error=error, details=json.dumps(details, ensure_ascii=False), id=job)
    return {"source": source, "status": status, "changed": changed, "details": details, "error": error}


def today():
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


async def cli(args):
    await db.migrate()
    selections = list(SOURCES) if args.source == "all" else [args.source]
    jobs = {name: await batch(name) for name in selections}
    results = await asyncio.gather(*(run(name, job, args.start, args.end, args.full) for name, job in jobs.items()))
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return any(result["status"] == "failed" for result in results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=[*SOURCES, "all"])
    parser.add_argument("--from", dest="start", type=date.fromisoformat, default=date(2011, 1, 1))
    parser.add_argument("--to", dest="end", type=date.fromisoformat, default=today())
    parser.add_argument("--full", action="store_true", help="re-read the complete selected period")
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("--from must precede --to")
    raise SystemExit(asyncio.run(cli(args)))


if __name__ == "__main__":
    main()
