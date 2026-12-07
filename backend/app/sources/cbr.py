from calendar import monthrange
from datetime import date, datetime, timedelta
from html.parser import HTMLParser

import httpx
from defusedxml import ElementTree

from .common import Observation, number, request

BASE = "https://www.cbr.ru"
METRICS = {
    "usd_rub": ("Курс доллара США", "RUB/USD", "day"),
    "eur_rub": ("Курс евро", "RUB/EUR", "day"),
    "key_rate": ("Ключевая ставка", "% годовых", "day"),
    "inflation": ("Инфляция год к году", "% г/г", "month"),
}


class Tables(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self.cell: list[str] | None = None
        self.depth = 0
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.tables.append([])
        if self.depth == 1 and tag == "tr":
            self.tables[-1].append([])
        if self.depth == 1 and tag in ("td", "th") and self.tables[-1]:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if self.depth == 1 and tag in ("td", "th") and self.cell is not None:
            self.tables[-1][-1].append(" ".join("".join(self.cell).split()))
            self.cell = None
        if tag == "table":
            self.depth -= 1


def table_values(html: str, field: str, *, monthly: bool):
    fmt = "%m.%Y" if monthly else "%d.%m.%Y"
    for table in Tables(html).tables:
        for idx, header in enumerate(table):
            if "Дата" in header and field in header:
                date_col, value_col = header.index("Дата"), header.index(field)
                for row in table[idx + 1:]:
                    if len(row) <= max(date_col, value_col):
                        continue
                    day = datetime.strptime(row[date_col], fmt).date()
                    if monthly:
                        day = day.replace(day=monthrange(day.year, day.month)[1])
                    value = number(row[value_col])
                    if value is not None:
                        yield day, value
                return
    if "За выбранный вами период нет информации" not in html:
        raise ValueError(f"В ответе Банка России нет таблицы «{field}»")


def fx_values(content: bytes, code: str):
    root = ElementTree.fromstring(content)
    if root.tag != "ValCurs" or root.attrib.get("ID") != code:
        raise ValueError("Некорректный ответ XML_dynamic Банка России")
    for row in root.findall("Record"):
        nominal, amount = number(row.findtext("Nominal")), number(row.findtext("Value"))
        if nominal and nominal > 0 and amount is not None and amount > 0:
            yield datetime.strptime(row.attrib["Date"], "%d.%m.%Y").date(), amount / nominal


def key_rates(content: bytes):
    root = ElementTree.fromstring(content)
    data = root.find(".//KeyRate")
    if data is None:
        raise ValueError("Некорректный ответ KeyRateXML Банка России")
    for row in data.findall("KR"):
        value = number(row.findtext("Rate"))
        if value is not None:
            yield datetime.fromisoformat(row.findtext("DT")).date(), value


def fetch(start: date, end: date, last: dict[str, date]) -> list[Observation]:
    records = []
    with httpx.Client(timeout=35, follow_redirects=True) as client:
        for metric, (label, unit, grain) in METRICS.items():
            day = max(start, last.get(metric, start) - timedelta(days=93 if grain == "month" else 10))
            while day <= end:
                through = min(end, date(day.year, 12, 31))
                if metric in ("usd_rub", "eur_rub"):
                    code = "R01235" if metric == "usd_rub" else "R01239"
                    response = request(client, "GET", BASE + "/scripts/XML_dynamic.asp", params={
                        "date_req1": day.strftime("%d/%m/%Y"), "date_req2": through.strftime("%d/%m/%Y"), "VAL_NM_RQ": code,
                    })
                    values = fx_values(response.content, code)
                elif metric == "key_rate":
                    xml = f"""<?xml version="1.0"?>
                    <s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>
                      <KeyRateXML xmlns="http://web.cbr.ru/"><fromDate>{day}T00:00:00</fromDate>
                        <ToDate>{through}T00:00:00</ToDate></KeyRateXML>
                    </s:Body></s:Envelope>"""
                    response = request(client, "POST", BASE + "/DailyInfoWebServ/DailyInfo.asmx", content=xml.encode(),
                                       headers={"Content-Type": "text/xml; charset=utf-8",
                                                "SOAPAction": '"http://web.cbr.ru/KeyRateXML"'})
                    values = key_rates(response.content)
                else:
                    response = request(client, "GET", f"{BASE}/hd_base/infl/", params={
                        "UniDbQuery.Posted": "True", "UniDbQuery.From": day.strftime("%d.%m.%Y"),
                        "UniDbQuery.To": through.strftime("%d.%m.%Y"),
                    })
                    values = table_values(response.text, "Инфляция, % г/г", monthly=True)
                for observed, value in values:
                    if day <= observed <= through:
                        records.append(Observation(metric, label, unit, "macro", grain, "RU", observed, value,
                                                   period_start=observed.replace(day=1) if grain == "month" else None,
                                                   available_on=observed if grain == "day" else None))
                day = through + timedelta(days=1)
    return records
