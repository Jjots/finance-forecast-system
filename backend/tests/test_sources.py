from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.sources import cbr, moex, rfsd
from app.sources.common import number, request

HERE = Path(__file__).parent / "fixtures"


def test_cbr_formats_keep_observation_grain_and_allow_empty_periods():
    assert list(cbr.fx_values((HERE / "cbr_fx.xml").read_bytes(), "R01235")) == [(date(2024,12,3), Decimal("107.1758"))]
    assert list(cbr.key_rates((HERE / "cbr_rates.xml").read_bytes())) == [(date(2024,12,9), Decimal("21.00"))]
    html = "<table><tr><th>Дата</th><th>Инфляция, % г/г</th></tr><tr><td>02.2024</td><td>7,69</td></tr></table>"
    assert list(cbr.table_values(html, "Инфляция, % г/г", monthly=True)) == [(date(2024,2,29), Decimal("7.69"))]
    assert list(cbr.table_values("За выбранный вами период нет информации.", "Инфляция, % г/г", monthly=True)) == []
    with pytest.raises(ValueError):
        list(cbr.table_values("<html>502</html>", "Инфляция, % г/г", monthly=True))
    assert all(number(value) is None for value in ("NaN", "Infinity", "?", None))


@pytest.mark.parametrize("groups", [1, 30])
def test_rfsd_selects_and_normalizes_parquet_over_ranges(groups):
    sink = pa.BufferOutputStream()
    pq.write_table(pa.table({"inn": ["7736050003", "7736050003", "7708004767"] * groups,
                            "filed": [1., 1., 1.] * groups, "imputed": [0., 1., 0.] * groups,
                            "line_2110": [450., 999., None] * groups, "line_2400": [-21., 999., 15.] * groups}),
                   sink, row_group_size=3)
    payload = sink.getvalue().to_pybytes()

    def respond(req):
        if req.method == "HEAD":
            return httpx.Response(302, headers={"x-linked-size": str(len(payload)), "location": "/cdn"})
        a, b = map(int, req.headers["Range"].removeprefix("bytes=").split("-"))
        return httpx.Response(206, headers={"Content-Range": f"bytes {a}-{b}/{len(payload)}"}, content=payload[a:b+1])

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        points = rfsd.read_partition(client, "test", 2024, "sample.parquet", [{"inn": "7736050003", "company_id": 2}])
    assert [(p.metric, p.value) for p in points] == [("revenue", Decimal(450000)), ("net_profit", Decimal(-21000))]
    assert all(p.grain == "year" and p.day == date(2024,12,31) and p.available_on is None for p in points)


def test_moex_paginates_and_filters_sessions(monkeypatch):
    monkeypatch.setattr(moex, "sleep", lambda _: None)
    columns = ["TRADEDATE", "CLOSE", "VOLUME", "CURRENCYID", "TRADINGSESSION"]
    offsets = []

    def respond(req):
        offset = int(req.url.params["start"])
        offsets.append(offset)
        row = ["2024-12-02", 235.17, 45142250, "SUR", 3] if offset == 0 else ["2024-12-03", 231, 123, "SUR", 1]
        return httpx.Response(200, json={"history": {"columns": columns, "data": [row]},
            "history.cursor": {"columns": ["INDEX", "TOTAL", "PAGESIZE"], "data": [[offset, 2, 1]]}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        points = list(moex.history(client, "/stock", "SBER", 1, date(2024,12,1), date(2024,12,5), {}))
    assert offsets == [0, 1]
    assert [(p.metric, p.value) for p in points] == [("stock_close", Decimal("235.17")), ("stock_volume", Decimal(45142250))]


def test_transient_http_errors_are_retried(monkeypatch):
    pauses = []
    monkeypatch.setattr("app.sources.common.sleep", pauses.append)
    statuses = iter([503, 429, 200])
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(next(statuses)))) as client:
        assert request(client, "GET", "https://example.org").status_code == 200
    assert pauses == [1, 2]
