"""Demo data (make demo). All series are synthetic and flagged is_demo=true."""
import asyncio
import math
import random
from datetime import date

from sqlalchemy import text

from . import config
from .infra import db
from .modules.forecast import Request, create as create_forecast
from .modules.model_mgmt import retrain_all
from .security import PERMISSIONS, hasher


def inn(prefix9: str) -> str:
    w = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    return prefix9 + str(sum(int(d) * k for d, k in zip(prefix9, w)) % 11 % 10)


# (id, inn, name, ticker, industry, yearly revenue RUB, monthly growth, noise)
# Region code 00 does not exist, so invented companies cannot collide with a real INN.
COMPANIES = [
    (1, "7707083893", "Сбербанк", "SBER", "Финансы", 3.2e12, .006, .015),
    (2, "7736050003", "Газпром", "GAZP", "Энергетика", 8.1e12, -.001, .04),
    (3, "7736207543", "Яндекс", "YDEX", "ИТ", 1.1e12, .018, .025),
    (4, "7708004767", "Лукойл", "LKOH", "Энергетика", 7.4e12, .004, .03),
    (5, "8401005730", "Норникель", "GMKN", "Металлургия", 1.3e12, .001, .07),
    (6, "7740000076", "МТС", "MTSS", "Телеком", 6.7e11, .005, .015),
    (7, inn("009900001"), "Ритейл 01", None, "Ритейл", 4.0e11, .009, .02),
    (8, inn("009900002"), "Агро 02", None, "Сельское хозяйство", 9.0e10, .003, .05),
]
# Issuer INNs verified against the MOEX ISS instrument directory.
LIVE_COMPANIES = [
    (9, "3900019850", "МКПАО Яндекс", "YDEX", "ИТ"),
    (10, "1644003838", "Татнефть", "TATN", "Энергетика"),
    (11, "2309085638", "Магнит", "MGNT", "Ритейл"),
    (12, "3528000597", "Северсталь", "CHMF", "Металлургия"),
    (13, "4823006703", "НЛМК", "NLMK", "Металлургия"),
    (14, "7707049388", "Ростелеком", "RTKM", "Телеком"),
    (15, "7706061801", "Транснефть", "TRNFP", "Энергетика"),
    (16, "6316031581", "НОВАТЭК", "NVTK", "Энергетика"),
    (17, "7736216869", "ФосАгро", "PHOR", "Химическая промышленность"),
    (18, "2320109650", "Интер РАО", "IRAO", "Энергетика"),
]
METRICS = [("revenue", "Выручка", 1.0), ("net_profit", "Чистая прибыль", .14), ("assets", "Активы", 2.1), ("cash_flow", "Денежный поток", .18)]


def months(n: int = 120, end: date = date(2026, 11, 1)) -> list[date]:
    base = end.year * 12 + end.month - 1
    return [date((base - i) // 12, (base - i) % 12 + 1, 1) for i in reversed(range(n))]


async def main() -> None:
    if not config.DEMO_PASSWORD or not config.ADMIN_PASSWORD:
        raise SystemExit("Задайте DEMO_PASSWORD и ADMIN_PASSWORD")
    await db.migrate()
    for role, perms in PERMISSIONS.items():
        await db.rows(db.main, "INSERT INTO roles VALUES(:r) ON CONFLICT DO NOTHING", r=role)
        for p in perms:
            await db.rows(db.main, "INSERT INTO role_permissions VALUES(:r,:p) ON CONFLICT DO NOTHING", r=role, p=p)
    for email, role, pwd in [(config.ADMIN_EMAIL, "admin", config.ADMIN_PASSWORD)] + [
            (f"{n}@ffs.local", r, config.DEMO_PASSWORD) for n, r in (("analyst", "analyst"), ("risk", "risk_manager"), ("investor", "investor"))]:
        await db.rows(db.main, "INSERT INTO users(email,password_hash,role_code) VALUES(:e,:h,:r) ON CONFLICT DO NOTHING",
                      e=email, h=hasher.hash(pwd), r=role)
    if config.SCHEDULER_PASSWORD:
        await db.rows(db.main, """INSERT INTO users(email,password_hash,role_code) VALUES(:e,:h,'scheduler')
            ON CONFLICT DO NOTHING""", e=config.SCHEDULER_EMAIL, h=hasher.hash(config.SCHEDULER_PASSWORD))
    for s in ("rfsd_dataset", "cbr_api", "moex_api", "manual_upload", "demo_seed"):
        await db.rows(db.dwh, "INSERT INTO sources VALUES(:s) ON CONFLICT DO NOTHING", s=s)
    await db.rows(db.dwh, """UPDATE series SET source_code='demo_seed'
        WHERE source_code='rfsd_dataset' AND is_demo AND starts_with(source_series_key,'demo:')""")
    for code, name, _ in METRICS:
        await db.rows(db.dwh, "INSERT INTO metrics VALUES(:c,:n,'RUB','financial') ON CONFLICT DO NOTHING", c=code, n=name)
    for cid, tin, name, ticker, industry, *_ in COMPANIES:
        eligible = cid in (1, 2, 4, 5, 6)
        if config.IS_LIVE and not eligible:
            continue
        await db.rows(db.main, """INSERT INTO companies(company_id,inn,company_name,ticker,industry,is_demo,live_eligible)
          VALUES(:c,:i,:n,:t,:d,:demo,:eligible) ON CONFLICT(inn) DO UPDATE
          SET live_eligible=companies.live_eligible OR excluded.live_eligible,
              is_demo=companies.is_demo OR excluded.is_demo""", c=cid, i=tin, n=name, t=ticker, d=industry,
                      demo=not config.IS_LIVE, eligible=eligible)
    if config.IS_LIVE:
        for cid, tin, name, ticker, industry in LIVE_COMPANIES:
            await db.rows(db.main, """INSERT INTO companies(company_id,inn,company_name,ticker,industry,live_eligible)
                VALUES(:c,:i,:n,:t,:d,true) ON CONFLICT(inn) DO UPDATE SET live_eligible=true""",
                          c=cid, i=tin, n=name, t=ticker, d=industry)
        return
    for cid, tin, name, ticker, industry, yearly, growth, noise in COMPANIES:
        for k, (code, _, share) in enumerate(METRICS):
            rnd = random.Random(cid * 100 + k)
            vals, shock = [], 0.0
            for i, day in enumerate(months()):
                shock = .5 * shock + rnd.gauss(0, noise)
                season = 1 + .06 * math.sin(2 * math.pi * day.month / 12) if code != "assets" else 1
                vals.append(yearly / 12 * share * math.exp(growth * (i - 114)) * season * math.exp(shock))
            async with db.dwh.begin() as c:
                sid = (await c.execute(text("""INSERT INTO series(source_code,metric_code,company_id,series_type,grain,entity_key,source_series_key,is_demo)
                    VALUES('demo_seed',:m,:c,'financial','month',:e,:k,true)
                    ON CONFLICT(source_code,source_series_key) DO UPDATE SET is_demo=true RETURNING series_id"""),
                                       dict(m=code, c=cid, e=tin, k=f"demo:{cid}:{code}"))).scalar_one()
                await c.execute(text("""INSERT INTO dated_observations(series_id,series_type,observed_on,value) VALUES(:s,'financial',:d,:v)
                    ON CONFLICT(series_id,observed_on) DO NOTHING"""),
                                [{"s": sid, "d": d, "v": round(v, 2)} for d, v in zip(months(), vals)])
    if not await db.one(db.main, "SELECT 1 AS x FROM model_versions JOIN models USING(model_id) WHERE step_unit='month' LIMIT 1"):
        print("Обучение:", await retrain_all())
    if not await db.one(db.main, "SELECT 1 AS x FROM model_versions JOIN models USING(model_id) WHERE step_unit='month' AND is_active LIMIT 1"):
        raise SystemExit("Нет моделей, прошедших проверку качества")
    analyst = await db.one(db.main, "SELECT user_id, role_code FROM users WHERE email='analyst@ffs.local'")
    ready = await db.rows(db.main, """SELECT DISTINCT m.company_id FROM models m JOIN model_versions v USING(model_id)
        WHERE v.is_active AND m.step_unit='month' AND m.company_id IN (1,2,3) AND m.metric_code='revenue'
        AND NOT EXISTS (SELECT 1 FROM forecasts f JOIN models fm USING(model_id)
            WHERE fm.company_id=m.company_id AND fm.metric_code=m.metric_code AND fm.step_unit='month' AND f.horizon='year')
        ORDER BY m.company_id""")
    for row in ready:
        await create_forecast(Request(company_id=row["company_id"], horizon_unit="year"), user=analyst)


if __name__ == "__main__":
    asyncio.run(main())
