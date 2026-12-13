"""F24, P04-P06: ежедневный импорт РФСД, Банка России и MOEX.

Три источника загружаются параллельно и независимо: сбой одного не останавливает остальные.
Повторная загрузка безопасна: backend пишет только изменившиеся наблюдения.
"""
import os
from datetime import timedelta
from airflow.exceptions import AirflowSkipException

import pendulum
from airflow.decorators import dag, task

from ffs_scheduler.client import FFSClient, SOURCES

TZ = pendulum.timezone("Europe/Moscow")


@dag(
    dag_id="ffs_ingest_daily",
    schedule="30 6 * * *",  # торги MOEX и публикации ЦБ за вчера уже закрыты
    start_date=pendulum.datetime(2026, 12, 1, tz=TZ),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10), "execution_timeout": timedelta(hours=2)},
    tags=["ffs", "ingest"],
)
def ffs_ingest_daily():
    for source in SOURCES:
        @task(task_id=f"import_{source}")
        def import_source(source=source):
            if os.getenv("FFS_DATA_MODE") == "demo":
                raise AirflowSkipException("Импорт реальных данных выполняется на live-стенде")
            client = FFSClient()
            batch = client.start_source(source)
            row = client.wait_batch(batch, timeout=7000)
            return {"source": source, "batch_id": batch, "rows_loaded": row["rows_loaded"]}
        import_source()


ffs_ingest_daily()
