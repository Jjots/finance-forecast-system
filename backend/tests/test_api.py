"""Integration tests against a running, seeded stack."""
import os
import time
from datetime import date
from io import BytesIO

import httpx
import pytest
from openpyxl import Workbook

BASE = os.getenv("BASE_URL", "http://localhost:8000") + "/api/v1"
PWD = os.getenv("DEMO_PASSWORD", "")


def client(email: str, password: str = PWD) -> httpx.Client:
    c = httpx.Client(base_url=BASE, timeout=60)
    r = c.post("/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    return c


@pytest.fixture(scope="module")
def users():
    return {"analyst": client("analyst@ffs.local"), "risk": client("risk@ffs.local"), "investor": client("investor@ffs.local"),
            "admin": client("admin@ffs.local", os.getenv("ADMIN_PASSWORD", ""))}


def test_roles_are_enforced(users):
    assert users["analyst"].get("/users").status_code == 403
    assert users["investor"].post("/forecasts", json={"company_id": 1, "horizon_unit": "year"}).status_code == 403
    assert users["investor"].get("/models").status_code == 403
    assert httpx.get(BASE + "/companies").status_code == 401


def test_search(users):
    a = users["analyst"]
    assert a.get("/companies", params={"q": "газ"}).json()["items"][0]["ticker"] == "GAZP"
    assert a.get("/companies", params={"inn": "7707"}).json()["total"] == 1
    assert a.get("/companies", params={"industry": "Энергетика"}).json()["total"] == 2
    assert a.get("/companies", params={"q": "нет такой"}).json()["items"] == []


def test_history_period_and_comparison(users):
    a = users["analyst"]
    dates = {"from": "2024-02-01", "to": "2024-04-01"}
    points = a.get("/companies/1/series", params=dates).json()
    assert [p["date"] for p in points] == ["2024-02-01", "2024-03-01", "2024-04-01"]
    rows = a.post("/compare", json={"company_ids": [1, 2], **dates}).json()
    assert rows[0]["series"] == points
    assert a.get("/companies/1/series", params={"from": "2024-04-01", "to": "2024-02-01"}).status_code == 422


def test_compare_limit(users):
    assert users["investor"].post("/compare", json={"company_ids": [1, 2, 3, 4, 5]}).status_code == 200
    assert users["analyst"].post("/compare", json={"company_ids": [1, 2, 3, 4, 5]}).status_code == 200


def test_forecast_is_published_only_after_review(users):
    f = users["analyst"].post("/forecasts", json={"company_id": 1, "horizon_unit": "quarter"}).json()
    assert f["horizon_unit"] == "quarter"
    assert len(f["points"]) == 3
    assert all(p["lower"] <= p["value"] <= p["upper"] for p in f["points"])
    fid = f["forecast_id"]
    if f["status"] == "pending_review":
        assert users["investor"].get(f"/forecasts/{fid}").status_code == 404
        assert users["analyst"].post(f"/forecasts/{fid}/approve").status_code == 403
        assert users["risk"].post(f"/forecasts/{fid}/approve").status_code == 200
    assert users["investor"].get(f"/forecasts/{fid}").status_code == 200


def test_bad_input_and_upload(users):
    assert users["analyst"].post("/forecasts", json={"company_id": 1, "horizon_unit": "week"}).status_code == 422
    csv = "company_inn,metric_code,period_end,value,unit\n7707083893,revenue,bad,1,млн\n"
    r = users["admin"].post("/data/upload", files={"file": ("a.csv", csv.encode())}).json()
    assert r["errors"] and not r["written"]
    batches = users["admin"].get("/data/batches").json()
    assert any(b["is_preview"] and b["status"] == "failed" and "Строка 2" in b["error_message"] for b in batches)


def test_forecast_job_result_is_restricted_to_its_owner(users):
    analyst = users["analyst"]
    response = analyst.post("/forecast-jobs", json={"company_id": 1, "horizon_unit": "month"})
    assert response.status_code == 202, response.text
    path = f"/forecast-jobs/{response.json()['job_id']}"
    assert users["risk"].get(path).status_code == 404
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        job = analyst.get(path).json()
        if job["status"] != "running":
            break
        time.sleep(0.2)
    assert job["status"] == "done", job
    assert len(job["result"]["points"]) == 1


def test_admin_can_check_live_services(users):
    assert users["analyst"].get("/system/status").status_code == 403
    assert all(users["admin"].get("/system/status").json().values())


def test_mobile_login_is_only_for_investors():
    admin = httpx.post(BASE + "/auth/mobile/login", json={"email": "admin@ffs.local", "password": os.environ["ADMIN_PASSWORD"]})
    assert admin.status_code == 403
    login = httpx.post(BASE + "/auth/mobile/login", json={"email": "investor@ffs.local", "password": PWD})
    assert login.status_code == 200
    original = login.json()["refresh_token"]
    response = httpx.post(BASE + "/auth/mobile/refresh", json={"refresh_token": original})
    assert response.status_code == 200
    bearer = {"Authorization": "Bearer " + response.json()["access_token"]}
    assert httpx.post(BASE + "/compare", headers=bearer, json={"company_ids": [1, 2, 3, 4]}).status_code == 422
    assert httpx.post(BASE + "/auth/mobile/refresh", json={"refresh_token": original}).status_code == 401
    refresh = response.json()["refresh_token"]
    assert httpx.post(BASE + "/auth/mobile/logout", json={"refresh_token": refresh}).status_code == 204
    assert httpx.post(BASE + "/auth/mobile/refresh", json={"refresh_token": refresh}).status_code == 401


def test_xlsx_preview_uses_first_sheet_and_native_dates(users):
    book = Workbook()
    sheet = book.active
    sheet.append(["company_inn", "metric_code", "period_end", "value", "unit"])
    sheet.append(["7707083893", "revenue", date(2026, 11, 30), 123, "млн"])
    content = BytesIO()
    book.save(content)
    r = users["admin"].post("/data/upload", files={"file": ("test.xlsx", content.getvalue())})
    assert r.status_code == 200
    assert r.json() == {"valid_rows": 1, "error_count": 0, "errors": [], "written": False}


def test_favorites_store_one_id_and_are_account_scoped(users):
    investor = users["investor"]
    assert users["analyst"].get("/me/favorites").status_code == 403
    before = investor.get("/me/favorites").json()
    for _ in range(2):
        assert investor.put("/me/favorites/1").status_code == 200
    assert investor.get("/me/favorites").json().count(1) == 1
    if 1 not in before:
        assert investor.delete("/me/favorites/1").status_code == 200
        assert investor.get("/me/favorites").json() == before


def test_logout_kills_token():
    c = client("analyst@ffs.local")
    assert c.post("/auth/logout").status_code == 204
    assert c.get("/auth/me").status_code == 401
