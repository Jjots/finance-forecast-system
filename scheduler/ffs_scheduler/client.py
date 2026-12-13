"""HTTP client used by Airflow tasks.

Airflow never touches the databases or the broker directly. It calls the same public API that the
admin panel uses, under the service account `scheduler` (permissions: data.upload, data.batches.view,
models.retrain, models.view). Retraining therefore goes through Backend -> PostgreSQL -> RabbitMQ -> Worker.
"""
import os
import time
from dataclasses import dataclass, field

import httpx

API_PREFIX = "/api/v1"
SOURCES = ("rfsd", "cbr", "moex")
BATCH_DONE = {"succeeded", "failed"}
JOB_DONE = {"succeeded", "failed"}
JOB_ACTIVE = {"queued", "running", "retrying"}


class TaskFailed(Exception):
    """The remote run finished with status failed."""


@dataclass
class FFSClient:
    base_url: str = field(default_factory=lambda: os.environ.get("FFS_API_URL", "http://backend:8000"))
    email: str = field(default_factory=lambda: os.environ.get("FFS_SCHEDULER_EMAIL", "scheduler@ffs.local"))
    password: str = field(default_factory=lambda: os.environ.get("FFS_SCHEDULER_PASSWORD", ""))
    poll_seconds: float = field(default_factory=lambda: float(os.environ.get("FFS_POLL_SECONDS", "15")))
    ca_file: str | None = field(default_factory=lambda: os.environ.get("FFS_CA_FILE") or None)
    transport: httpx.BaseTransport | None = None
    _http: httpx.Client | None = None
    _token: str | None = None

    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(base_url=self.base_url + API_PREFIX, timeout=30, transport=self.transport,
                                      verify=self.ca_file or True)
        return self._http

    def login(self) -> None:
        if not self.password:
            raise RuntimeError("FFS_SCHEDULER_PASSWORD не задан")
        r = self._client().post("/auth/login", json={"email": self.email, "password": self.password})
        r.raise_for_status()
        self._token = r.json()["access_token"]

    def request(self, method: str, path: str, **kw) -> httpx.Response:
        if self._token is None:
            self.login()
        extra_headers = kw.pop("headers", {})
        for attempt in (0, 1):
            r = self._client().request(method, path, headers={**extra_headers, "Authorization": f"Bearer {self._token}"}, **kw)
            if r.status_code == 401 and attempt == 0:  # access token lives 15 minutes
                self.login()
                continue
            return r
        return r

    # -- ingestion -----------------------------------------------------------------------------
    def running_batch(self, source: str) -> str | None:
        rows = self.request("GET", "/data/batches")
        rows.raise_for_status()
        code = {"rfsd": "rfsd_dataset", "cbr": "cbr_api", "moex": "moex_api"}[source]
        for row in rows.json():
            if row["source_code"] == code and row["status"] == "running":
                return str(row["batch_id"])
        return None

    def start_source(self, source: str) -> str:
        """Start an import, or adopt the one already running (task retry after a worker restart)."""
        existing = self.running_batch(source)
        if existing:
            return existing
        r = self.request("POST", f"/data/sources/{source}", json={})
        r.raise_for_status()
        return str(r.json()["batch_id"])

    def wait_batch(self, batch_id: str, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            r = self.request("GET", "/data/batches")
            r.raise_for_status()
            row = next((b for b in r.json() if str(b["batch_id"]) == batch_id), None)
            if row is None:
                raise TaskFailed(f"Пакет {batch_id} не найден среди последних 50")
            if row["status"] in BATCH_DONE:
                if row["status"] == "failed":
                    raise TaskFailed(f"Импорт завершился ошибкой: {row.get('error_message')}")
                return row
            if time.monotonic() > deadline:
                raise TimeoutError(f"Импорт {batch_id} не завершился за {timeout:.0f} с")
            time.sleep(self.poll_seconds)

    # -- retraining ----------------------------------------------------------------------------
    def active_job(self) -> str | None:
        r = self.request("GET", "/models/jobs")
        r.raise_for_status()
        for job in r.json():
            if job["status"] in JOB_ACTIVE:
                return str(job["job_id"])
        return None

    def start_retrain(self, run_id: str | None = None) -> str:
        """Queue retraining, or adopt the active job (409 ALREADY_RUNNING)."""
        if run_id:
            response = self.request("POST", "/models/retrain", headers={"X-Run-Id": run_id})
            response.raise_for_status()
            return str(response.json()["job_id"])
        existing = self.active_job()
        if existing:
            return existing
        r = self.request("POST", "/models/retrain")
        if r.status_code == 409:
            adopted = self.active_job()
            if adopted:
                return adopted
        r.raise_for_status()
        return str(r.json()["job_id"])

    def wait_job(self, job_id: str, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            r = self.request("GET", f"/models/jobs/{job_id}")
            r.raise_for_status()
            job = r.json()
            if job["status"] in JOB_DONE:
                if job["status"] == "failed":
                    raise TaskFailed(f"Переобучение {job_id} завершилось ошибкой: {job.get('message')}")
                return job
            if time.monotonic() > deadline:
                raise TimeoutError(f"Переобучение {job_id} не завершилось за {timeout:.0f} с")
            time.sleep(self.poll_seconds)
