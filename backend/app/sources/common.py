from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from time import sleep

import httpx


@dataclass(frozen=True)
class Observation:
    metric: str
    label: str
    unit: str
    kind: str
    grain: str
    entity: str
    day: date
    value: Decimal
    company: int | None = None
    period_start: date | None = None
    available_on: date | None = None


def number(value) -> Decimal | None:
    if value is None:
        return None
    try:
        result = Decimal(str(value).strip().replace("\u00a0", "").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def request(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    for attempt in range(3):
        try:
            response = client.request(method, url, **kwargs)
            response.raise_for_status()
            return response
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in (429, 500, 502, 503, 504):
                raise
            if attempt == 2:
                raise
            seconds = exc.response.headers.get("Retry-After", "") if isinstance(exc, httpx.HTTPStatusError) else ""
            sleep(min(60, int(seconds)) if seconds.isdecimal() else 2 ** attempt)
    raise AssertionError("Request retry loop exhausted")
