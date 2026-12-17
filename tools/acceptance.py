#!/usr/bin/env python3
"""Приёмочные испытания P01-P03 против работающего стека.

  BASE_URL=http://127.0.0.1:8000 DEMO_PASSWORD=... ADMIN_EMAIL=... ADMIN_PASSWORD=... python tools/acceptance.py [--out docs/acceptance_result.json]

P01: 50 одновременных запросов к Backend API, цель p95 <= 2 с.
P02: полный сценарий прогноза по одной компании (вход, карточка, расчёт, чтение), цель <= 120 с.
P03: MAPE действующих версий моделей по компаниям, показателям и горизонтам, порог 15%.
"""
import argparse
import json
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1"
LIMIT_P95, LIMIT_P02, MAPE_LIMIT = 2.0, 120.0, 15.0


def login(email, password):
    r = httpx.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=30)
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def burst(requests, concurrency=50, rounds=10):
    """requests: callables (client)->status. Each round fires `concurrency` simultaneous calls."""
    times, errors = [], 0
    with httpx.Client(timeout=60, limits=httpx.Limits(max_connections=concurrency)) as client:
        for _ in range(rounds):
            gate = threading.Barrier(concurrency)

            def one(i):
                gate.wait()
                t = time.perf_counter()
                try:
                    ok = requests[i % len(requests)](client)
                except httpx.HTTPError:
                    ok = False
                return time.perf_counter() - t, ok

            with ThreadPoolExecutor(concurrency) as pool:
                for dt, ok in pool.map(one, range(concurrency)):
                    times.append(dt)
                    errors += not ok
    return {"n": len(times), "errors": errors, "p50": round(statistics.median(times), 3),
            "p95": round(pct(times, .95), 3), "max": round(max(times), 3)}


def get(path, headers, params=None):
    return lambda c: c.get(BASE + path, headers=headers, params=params).status_code == 200


def p01(investor, analyst, company_ids):
    read_mix = [get("/feed", investor), get("/companies", investor, {"limit": 20}), get("/industries", investor),
                get(f"/companies/{company_ids[0]}", investor), get(f"/companies/{company_ids[1]}/series", investor, {"metric": "revenue"}),
                get("/forecasts", investor)]
    out = {"чтение (смесь из 6 запросов)": burst(read_mix)}
    body = {"company_id": company_ids[0], "metric_code": "revenue", "horizon_unit": "month", "steps": 1}
    post = lambda c: c.post(BASE + "/forecasts", headers=analyst, json=body).status_code == 200
    out["расчёт прогноза (одна и та же компания, 50 одновременно)"] = burst([post], rounds=3)
    return out


def p01_uncached(risk, company_ids):
    """50 различных расчётов без кеша: каждый идёт в ML-сервис. Повторный запуск попадёт в кеш."""
    metrics = [m["metric_code"] for m in httpx.get(f"{BASE}/metrics", headers=risk, timeout=30).json()]
    combos = [(c, m, a) for c in company_ids for m in metrics for a in ("ARIMA", "XGBoost")][:50]
    calls = [(lambda c, b={"company_id": c_, "metric_code": m_, "horizon_unit": "month", "steps": 1, "algorithm": a_}:
              c.post(BASE + "/forecasts", headers=risk, json=b).status_code == 200) for c_, m_, a_ in combos]
    result = burst(calls, concurrency=len(calls), rounds=1)
    result["комбинаций"] = len(calls)
    return result


def p02(analyst, company_ids):
    rows = []
    for cid in company_ids:
        t0 = time.perf_counter()
        with httpx.Client(timeout=130) as c:
            card = c.get(f"{BASE}/companies/{cid}", headers=analyst)
            created = c.post(f"{BASE}/forecasts", headers=analyst, json={
                "company_id": cid, "metric_code": "net_profit", "horizon_unit": "month", "steps": 1})
            fid = created.json().get("forecast_id") if created.status_code == 200 else None
            read = c.get(f"{BASE}/forecasts/{fid}", headers=analyst) if fid else None
        rows.append({"company_id": cid, "seconds": round(time.perf_counter() - t0, 2),
                     "ok": card.status_code == 200 and created.status_code == 200 and bool(read) and read.status_code == 200,
                     "from_cache": created.json().get("served_from_cache") if created.status_code == 200 else None})
    return rows


def p03(admin):
    versions = httpx.get(f"{BASE}/models", headers=admin, timeout=60).json()
    active = [v for v in versions if v["is_active"]]
    by_horizon = {}
    for v in active:
        by_horizon.setdefault("1", []).append(v["mape"])
        for step, score in (v.get("horizon_scores") or {}).items():
            by_horizon.setdefault(step, []).append(score.get("mape"))
    summary = {}
    for step, values in sorted(by_horizon.items(), key=lambda kv: int(kv[0])):
        known = [x for x in values if x is not None]
        summary[step] = {"моделей": len(values), "с MAPE": len(known),
                         "среднее MAPE, %": round(statistics.mean(known), 2) if known else None,
                         "медиана, %": round(statistics.median(known), 2) if known else None,
                         "максимум, %": round(max(known), 2) if known else None,
                         "доля <= 15%": round(sum(x <= MAPE_LIMIT for x in known) / len(known), 3) if known else None}
    rows = [{"company": v["company_name"], "metric": v["metric_code"], "algorithm": v["algorithm"], "version": v["version_no"],
             "mape_step1": v["mape"], "n_test": v["n_test"], "horizons": v.get("horizon_scores") or {}} for v in active]
    return {"active_models": len(active), "rejected_versions": sum(not v["is_active"] and bool(v["reject_reason"]) for v in versions),
            "by_horizon": summary, "models": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="acceptance_result.json")
    args = ap.parse_args()
    demo = os.environ["DEMO_PASSWORD"]
    investor, analyst = login("investor@ffs.local", demo), login("analyst@ffs.local", demo)
    admin = login(os.environ["ADMIN_EMAIL"], os.environ["ADMIN_PASSWORD"])
    companies = httpx.get(f"{BASE}/companies", headers=investor, params={"limit": 20}, timeout=30).json()["items"]
    ids = [c["company_id"] for c in companies]
    result = {"base_url": BASE, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "cpu_cores_client_host": os.cpu_count()}
    risk = login("risk@ffs.local", demo)
    result["P01"] = p01(investor, analyst, ids)
    result["P01"]["50 разных расчётов без кеша (первый прогон)"] = p01_uncached(risk, ids)
    result["P02"] = p02(analyst, ids[:5])
    result["P03"] = p03(admin)
    result["verdict"] = {
        "P01": all(v["p95"] <= LIMIT_P95 and v["errors"] == 0 for v in result["P01"].values()),
        "P02": all(r["ok"] and r["seconds"] <= LIMIT_P02 for r in result["P02"]),
    }
    json.dump(result, open(args.out, "w"), ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in result.items() if k != "P03"}, ensure_ascii=False, indent=2))
    print("P03:", json.dumps(result["P03"]["by_horizon"], ensure_ascii=False))
    return 0 if all(result["verdict"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
