"""Database-backed publication recovery. Confirms may be lost, so duplicates are expected."""
import asyncio
import json
import logging
import os

import aio_pika

from .. import config
from . import db


async def publish_loop():
    while True:
        try:
            connection = await aio_pika.connect_robust(host="queue", login=os.getenv("RABBITMQ_USER","ffs"),
                password=os.environ["RABBITMQ_PASSWORD"])
            async with connection:
                channel = await connection.channel(publisher_confirms=True)
                name = "ffs.retrain." + config.DATA_MODE
                await channel.declare_queue(name, durable=True)
                await channel.declare_queue(name+".dead",durable=True)
                while True:
                    await db.rows(db.main,"""UPDATE retrain_jobs SET status='failed',finished_at=now(),
                        message='Исчерпаны попытки после остановки Worker',published_at=NULL
                        WHERE data_mode=:mode AND status='running' AND lease_until<now() AND attempts>=3""",mode=config.DATA_MODE)
                    jobs = await db.rows(db.main,"""SELECT * FROM retrain_jobs WHERE data_mode=:mode AND
                        ((status IN ('queued','retrying') AND next_attempt_at<=now()) OR
                         (status='running' AND lease_until<now()) OR (status='failed' AND published_at IS NULL))
                        AND (published_at IS NULL OR published_at<now()-interval '30 seconds')""",mode=config.DATA_MODE)
                    for job in jobs:
                        route = name+".dead" if job["status"]=="failed" else name
                        await channel.default_exchange.publish(aio_pika.Message(
                            json.dumps({"version":1,"job_id":str(job["job_id"]),"data_mode":config.DATA_MODE,
                                        "source":job["source"]}).encode(),
                            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,message_id=str(job["job_id"])),
                            routing_key=route,mandatory=True)
                        await db.rows(db.main, """UPDATE retrain_jobs SET published_at=now()
                            WHERE job_id=:id AND status=:status AND attempts=:attempts
                              AND token IS NOT DISTINCT FROM :token""", id=job["job_id"],
                                      status=job["status"], attempts=job["attempts"], token=job["token"])
                    await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("Retraining publisher reconnecting")
            await asyncio.sleep(3)
