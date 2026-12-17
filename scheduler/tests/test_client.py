import httpx
import pytest

from ffs_scheduler.client import FFSClient, TaskFailed


def make(handler):
    return FFSClient(base_url="http://t", password="x", poll_seconds=0, transport=httpx.MockTransport(handler))


def test_relogin_on_expired_token():
    calls = {"login": 0}

    def handler(req):
        if req.url.path.endswith("/auth/login"):
            calls["login"] += 1
            return httpx.Response(200, json={"access_token": f"t{calls['login']}"})
        if req.headers["authorization"] == "Bearer t1":
            return httpx.Response(401, json={})
        return httpx.Response(200, json=[])
    c = make(handler)
    assert c.request("GET", "/models/jobs").status_code == 200
    assert calls["login"] == 2


def test_start_source_adopts_running_batch():
    def handler(req):
        if req.url.path.endswith("/auth/login"):
            return httpx.Response(200, json={"access_token": "t"})
        if req.method == "GET":
            return httpx.Response(200, json=[{"source_code": "cbr_api", "status": "running", "batch_id": "b1"}])
        raise AssertionError("POST не должен вызываться")
    assert make(handler).start_source("cbr") == "b1"


def test_wait_batch_failed_raises():
    def handler(req):
        if req.url.path.endswith("/auth/login"):
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(200, json=[{"batch_id": "b", "status": "failed", "error_message": "boom"}])
    with pytest.raises(TaskFailed, match="boom"):
        make(handler).wait_batch("b", 5)


def test_retrain_409_adopts_active_job():
    state = {"n": 0}

    def handler(req):
        if req.url.path.endswith("/auth/login"):
            return httpx.Response(200, json={"access_token": "t"})
        if req.method == "GET":
            state["n"] += 1
            return httpx.Response(200, json=[] if state["n"] == 1 else [{"job_id": "j9", "status": "running"}])
        return httpx.Response(409, json={"code": "ALREADY_RUNNING"})
    assert make(handler).start_retrain() == "j9"


def test_wait_job_timeout():
    def handler(req):
        if req.url.path.endswith("/auth/login"):
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(200, json={"status": "running"})
    with pytest.raises(TimeoutError):
        make(handler).wait_job("j", 0)


def test_scheduled_retrain_sends_stable_key_with_authorization():
    def handler(req):
        if req.url.path.endswith("/auth/login"):
            return httpx.Response(200, json={"access_token": "token"})
        assert req.headers["authorization"] == "Bearer token"
        assert req.headers["x-run-id"] == "week-key"
        assert req.method == "POST"
        return httpx.Response(202, json={"job_id": "stored-job"})

    client = make(handler)
    assert client.start_retrain("week-key") == "stored-job"
    assert client.start_retrain("week-key") == "stored-job"
