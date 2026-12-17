"""Run explicitly on an isolated live stack. Exercises the real broker and ML worker."""
from contextlib import closing
import os
import subprocess
import time

import httpx
import pytest

pytestmark = pytest.mark.skipif(os.getenv("RABBIT_INTEGRATION") != "1", reason="requires isolated RabbitMQ stack")
BASE = os.getenv("BASE_URL", "http://127.0.0.1:18083") + "/api/v1"
PROJECT = os.getenv("RABBIT_PROJECT","ffs-queue-test")


def compose(*args):
    return subprocess.run(["docker","compose","-p",PROJECT,*args],cwd="..",check=True,capture_output=True,text=True).stdout


def client():
    c=httpx.Client(base_url=BASE,timeout=30)
    token=c.post("/auth/login",json={"email":"admin@ffs.local","password":os.environ["ADMIN_PASSWORD"]}).raise_for_status().json()
    c.headers["Authorization"]="Bearer "+token["access_token"]
    return c


def wait(c,job,statuses,seconds=160):
    for _ in range(seconds):
        row=c.get("/models/jobs/"+job).raise_for_status().json()
        if row["status"] in statuses:
            return row
        time.sleep(1)
    raise AssertionError(row)


def start(c):
    response=c.post("/models/retrain")
    assert response.status_code==202,response.text
    return response.json()["job_id"]


def ready_messages():
    for _ in range(12):
        listing = compose("exec", "-T", "queue", "rabbitmqctl", "list_queues", "name", "messages_ready")
        for line in listing.splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[0] == "ffs.retrain.live" and int(fields[1]) >= 1:
                return int(fields[1])
        time.sleep(1)
    raise AssertionError(listing)


def test_broker_persistence_and_completed_job_redelivery():
    with closing(client()) as c:
        compose("stop","worker")
        job=start(c)
        assert ready_messages() >= 1
        compose("restart","queue")
        compose("up","-d","--no-deps","--wait","queue")
        assert ready_messages() >= 1
        compose("start","worker")
        row=wait(c,job,{"succeeded"})
        assert row["attempts"]>=1
        versions=c.get(f"/models/jobs/{job}/versions").raise_for_status().json()
        assert versions
        # A completed job is redelivered as a duplicate through the broker.
        code = """
import asyncio,json,aio_pika,os
async def go():
    c=await aio_pika.connect_robust(host='queue',login=os.getenv("RABBITMQ_USER", "ffs"),password=os.environ['RABBITMQ_PASSWORD'])
    async with c:
        ch=await c.channel()
        payload={'version':1,'job_id':JOB,'data_mode':'live'}
        await ch.default_exchange.publish(aio_pika.Message(json.dumps(payload).encode(),delivery_mode=2),routing_key='ffs.retrain.live')
asyncio.run(go())
""".replace("JOB", repr(job))
        compose("exec","-T","backend","python","-c",code)
        time.sleep(4)
        assert c.get(f"/models/jobs/{job}/versions").json()==versions
