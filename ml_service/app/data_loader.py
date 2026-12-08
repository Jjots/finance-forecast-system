import asyncio
import os

import asyncpg
import numpy as np

DSN = os.getenv("DWH_DSN", "postgresql://ffs:ffs@localhost:5432/ffs_dwh").replace("+asyncpg", "")


async def load_many(keys: set[tuple[int, str]], *, annual: bool = False) -> dict[tuple[int, str], tuple[list, np.ndarray]]:
    """Read one provenance and frequency per request."""
    table = "live_yearly_financial" if annual else "demo_monthly_financial"
    conn = await asyncpg.connect(DSN)
    try:
        out = {}
        for cid, metric in keys:
            r = await conn.fetch(f"""SELECT observed_on, value FROM {table}
                WHERE company_id=$1 AND metric_code=$2 ORDER BY observed_on""", cid, metric)
            out[(cid, metric)] = ([x[0] for x in r], np.array([float(x[1]) for x in r]))
        return out
    finally:
        await conn.close()


if __name__ == "__main__":
    print(asyncio.run(load_many({(1, "revenue")})))


async def annual_context(companies: set[int]) -> dict:
    """Only unambiguously dated macro/trade data enter each historical feature row."""
    conn = await asyncpg.connect(DSN)
    try:
        records = await conn.fetch("""SELECT s.metric_code, extract(year FROM o.observed_on)::int yr, avg(o.value)::float v
            FROM dated_observations o JOIN series s USING(series_id)
            WHERE s.source_code='cbr_api' AND NOT s.is_demo
              AND s.metric_code IN ('usd_rub','key_rate','eur_rub') AND o.available_on <= make_date(extract(year FROM o.observed_on)::int,12,31)
            GROUP BY 1,2 HAVING count(*) >= 150""")
        macro = {(r["metric_code"], r["yr"]): r["v"] for r in records}
        records = await conn.fetch("""SELECT s.company_id, s.entity_key,
              extract(year FROM o.observed_at AT TIME ZONE 'Europe/Moscow')::int yr,
              (array_agg(o.value ORDER BY o.observed_at DESC))[1]::float v
            FROM market_observations o JOIN series s USING(series_id)
            WHERE s.source_code='moex_api' AND NOT s.is_demo
              AND ((s.metric_code='stock_close' AND s.company_id=ANY($1::bigint[]))
                OR (s.metric_code='index_close' AND s.entity_key='IMOEX'))
            GROUP BY 1,2,3 HAVING count(*) >= 150
              AND extract(month FROM max(o.observed_at AT TIME ZONE 'Europe/Moscow'))=12""", list(companies))
        market = {(r["company_id"], r["yr"]): r["v"] for r in records}
        years = {y for _, y in macro} | {y for _, y in market}

        def growth(cid, yr):
            last = market.get((cid, yr - 1))
            return market[(cid, yr)] / last - 1 if last and (cid, yr) in market else np.nan

        return {(cid, y): [macro.get((metric, y), np.nan) for metric in ("usd_rub", "key_rate", "eur_rub")]
                          + [growth(None, y), growth(cid, y)] for cid in companies for y in years}
    finally:
        await conn.close()
