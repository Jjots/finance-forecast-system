import os
import ssl
from datetime import date, timedelta
from time import sleep

import httpx

from .common import Observation, number, request

BASE = "https://iss.moex.com/iss"
FIELDS = {"OPEN": ("open", "Открытие"), "CLOSE": ("close", "Закрытие"),
          "HIGH": ("high", "Максимум"), "LOW": ("low", "Минимум"), "VOLUME": ("volume", "Объём торгов")}


def rows(payload: dict, name: str) -> list[dict]:
    table = payload[name]
    columns = table["columns"]
    return [dict(zip(columns, record, strict=True)) for record in table["data"]]


def get(client, path, params=None):
    sleep(.22)
    return request(client, "GET", BASE + path, params={"iss.meta": "off", **(params or {})}).json()


def pages(client, path, name, params):
    offset = 0
    while True:
        payload = get(client, path, {**params, "start": offset})
        page = rows(payload, name)
        yield from page
        if not page:
            return
        offset += len(page)
        if name + ".cursor" in payload:
            cursor = rows(payload, name + ".cursor")[0]
            if offset >= cursor["TOTAL"]:
                return
        elif len(page) < 100:
            return


def fetch(start: date, end: date, last: dict[str, date], companies: list[dict]):
    context = ssl.create_default_context()
    if bundle := os.getenv("MOEX_CA_FILE"):
        context.load_verify_locations(bundle)
    observations, instruments, notes = [], [], []
    with httpx.Client(verify=context, timeout=35, follow_redirects=False) as client:
        for company in companies:
            ticker, inn = company["ticker"], company["inn"]
            if not ticker:
                continue
            data = get(client, f"/securities/{ticker}.json", {"iss.only": "description"})
            isin = next((x["value"] for x in rows(data, "description") if x["name"] == "ISIN"), None)
            match = next((x for x in pages(client, "/securities.json", "securities", {"q": isin or inn})
                          if x["secid"] == ticker and str(x["emitent_inn"]) == inn
                          and x["group"] == "stock_shares" and x["primary_boardid"]), None)
            if match is None:
                notes.append(f"{ticker}: соответствие эмитента ИНН {inn} не подтверждено")
                continue
            board = match["primary_boardid"]
            instruments.append({**match, "company_id": company["company_id"]})
            path = f"/history/engines/stock/markets/shares/boards/{board}/securities/{ticker}.json"
            observations.extend(history(client, path, ticker, company["company_id"], start, end, last))
        for index in ("IMOEX", "RTSI"):
            path = f"/history/engines/stock/markets/index/securities/{index}.json"
            observations.extend(history(client, path, index, None, start, end, last))
    return observations, instruments, notes


def history(client, path, entity, company, start, end, last):
    first = max(start, last.get(entity, start) - timedelta(days=7))
    if first > end:
        return
    params = {"from": first.isoformat(), "till": end.isoformat(), "iss.only": "history,history.cursor"}
    for row in pages(client, path, "history", params):
        if row.get("TRADINGSESSION") not in (None, 3, "3"):
            continue
        day = date.fromisoformat(row["TRADEDATE"])
        if not first <= day <= end:
            continue
        for field, (code, label) in FIELDS.items():
            value = number(row.get(field))
            if value is None or value < 0 or (field == "VOLUME" and company is None):
                continue
            currency = row.get("CURRENCYID")
            if company is not None and field != "VOLUME" and currency not in ("SUR", "RUB"):
                continue
            metric = ("stock_" if company is not None else "index_") + code
            unit = "шт." if field == "VOLUME" else "RUB" if company is not None else "пункты"
            yield Observation(metric, label, unit, "market", "day", entity, day, value, company, available_on=day)
