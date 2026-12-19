import os
import re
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


def tls_context():
    context = ssl.create_default_context()
    if bundle := os.getenv("MOEX_CA_FILE"):
        context.load_verify_locations(bundle)
    return context


def discover_issuers() -> list[dict]:
    """Match active ruble shares on the main board to their Russian issuer INN."""
    with httpx.Client(verify=tls_context(), timeout=35, follow_redirects=False) as client:
        board = rows(get(client, "/engines/stock/markets/shares/boards/TQBR/securities.json",
                         {"iss.only": "securities"}), "securities")
        instruments = {row["SECID"]: row for row in board
                       if row["STATUS"] == "A" and row["CURRENCYID"] in ("SUR", "RUB")}
        directory = pages(client, "/securities.json", "securities", {
            "iss.only": "securities", "group_by": "group", "group_by_filter": "stock_shares", "is_trading": 1,
        })
        matches = []
        for row in directory:
            instrument = instruments.get(row["secid"])
            inn, name = str(row["emitent_inn"] or ""), (row["emitent_title"] or "").strip()
            if (instrument and row["group"] == "stock_shares" and row["isin"] == instrument["ISIN"]
                    and re.fullmatch(r"[0-9]{10}", inn) and name):
                matches.append((instrument["SECTYPE"] != "1", row["secid"], inn, name))
    issuers = {}
    for _, ticker, inn, name in sorted(matches):
        issuers.setdefault(inn, {"inn": inn, "company_name": name, "ticker": ticker})
    if not issuers:
        raise ValueError("Справочник MOEX не вернул подтверждённых эмитентов")
    return list(issuers.values())


def fetch(start: date, end: date, last: dict[str, date], companies: list[dict]):
    observations, instruments, notes = [], [], []
    with httpx.Client(verify=tls_context(), timeout=35, follow_redirects=False) as client:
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
