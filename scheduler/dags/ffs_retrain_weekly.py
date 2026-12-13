"""Im08, P05: еженедельное переобучение через существующую очередь RabbitMQ.

DAG только ставит задачу через POST /models/retrain и ждёт её итог. Само обучение выполняет Worker.
Решение об активации версий принимает backend по порогу MAPE (F29/R12); Airflow его не меняет.
"""
from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

import pendulum
from airflow.decorators import dag, task
from airflow.operators.python import get_current_context

from ffs_scheduler.client import FFSClient

TZ = pendulum.timezone("Europe/Moscow")


@dag(
    dag_id="ffs_retrain_weekly",
    schedule="0 3 * * 1",  # понедельник 03:00 по Москве
    start_date=pendulum.datetime(2026, 12, 1, tz=TZ),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=15), "execution_timeout": timedelta(hours=3)},
    tags=["ffs", "retrain"],
)
def ffs_retrain_weekly():
    @task
    def retrain():
        client = FFSClient()
        logical_date = get_current_context()["logical_date"].in_timezone("UTC").isoformat()
        job = client.start_retrain(str(uuid5(NAMESPACE_URL, f"ffs/retrain_weekly/{logical_date}")))
        result = client.wait_job(job, timeout=3 * 3600 - 300)
        return {"job_id": job, "status": result["status"], "message": result["message"]}

    retrain()


ffs_retrain_weekly()
