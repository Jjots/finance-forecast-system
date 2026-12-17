"""RabbitMQ consumer in the ML Service image. Backend commits all model metadata."""
import asyncio
import json
import logging
import os
import time
from uuid import UUID
from pathlib import Path

import aio_pika
import httpx

from .api import Train, train

MODE = os.getenv("DATA_MODE","demo")
READY = Path("/tmp/worker-ready")


async def call(client, job, operation, data=None):
    response = await client.post(f"/api/v1/models/internal/{job}/{operation}",json=data)
    response.raise_for_status()
    return response.json()


async def process(message, channel, client):
    try:
        payload = json.loads(message.body)
        UUID(payload["job_id"])
        valid = payload.get("version")==1 and payload.get("data_mode")==MODE
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        await channel.default_exchange.publish(aio_pika.Message(message.body,delivery_mode=2),
                                               routing_key="ffs.retrain."+MODE+".dead",mandatory=True)
        await message.ack()
        return
    job = payload["job_id"]
    claimed = await call(client,job,"claim")
    if not claimed["claimed"]:
        await message.ack()
        return
    token = claimed["token"]

    async def heartbeat():
        while True:
            await asyncio.sleep(15)
            await call(client,job,"heartbeat",{"token":token})

    pulse = asyncio.create_task(heartbeat())
    try:
        try:
            results = (await train(Train(items=claimed["items"])))["results"]
            await call(client,job,"finish",{"token":token,"results":results})
        except Exception as exc:
            await call(client,job,"finish",{"token":token,"error":f"{type(exc).__name__}: {str(exc)[:700]}"})
        await message.ack()
    finally:
        pulse.cancel()
        await asyncio.gather(pulse,return_exceptions=True)


async def main():
    logging.basicConfig(level=logging.INFO)
    while True:
        READY.unlink(missing_ok=True)
        try:
            connection=await aio_pika.connect_robust(host="queue",login=os.getenv("RABBITMQ_USER","ffs"),
                password=os.environ["RABBITMQ_PASSWORD"])
            async with connection, httpx.AsyncClient(base_url="http://backend:8000",
                    headers={"X-Service-Token":os.environ["SERVICE_TOKEN"]},timeout=30) as client:
                channel=await connection.channel(publisher_confirms=True)
                await channel.set_qos(prefetch_count=1)
                name="ffs.retrain."+MODE
                queue=await channel.declare_queue(name,durable=True)
                await channel.declare_queue(name+".dead",durable=True)
                READY.write_text(str(time.time()))
                async with queue.iterator() as messages:
                    async for message in messages:
                        await process(message,channel,client)
        except Exception:
            logging.exception("Worker reconnecting")
            await asyncio.sleep(3)


if __name__=="__main__":
    asyncio.run(main())
