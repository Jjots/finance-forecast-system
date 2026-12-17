FROM apache/airflow:2.11.2-python3.12
USER airflow
COPY --chown=airflow:root requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY --chown=airflow:root dags /opt/airflow/dags
COPY --chown=airflow:root ffs_scheduler /opt/airflow/ffs_scheduler
ENV PYTHONPATH=/opt/airflow
