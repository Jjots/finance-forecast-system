# Airflow: плановая загрузка и переобучение

Планировщик вынесен в отдельные контейнеры `airflow-scheduler` и `airflow-web` (профиль Compose `scheduler`, порт 127.0.0.1:8088). Метаданные Airflow хранятся в базе `airflow_meta` на сервере `db`. Airflow не обращается к базам и брокеру напрямую: задачи вызывают API Backend от служебной учётной записи `scheduler`. Её права: `data.upload`, `data.batches.view`, `models.retrain`, `models.view`. Вход в веб-клиент для неё не предусмотрен, пароль задаётся переменной `SCHEDULER_PASSWORD`.

| DAG | Расписание (Europe/Moscow) | Что делает |
|---|---|---|
| `ffs_ingest_daily` | ежедневно 06:30 | Параллельно и независимо запускает импорт РФСД, Банка России и MOEX через `POST /data/sources/{source}` и ждёт статус пакета. 2 повтора с паузой 10 минут. |
| `ffs_retrain_weekly` | понедельник 03:00 | Вызывает `POST /models/retrain`, ждёт итог задачи. Обучение выполняет Worker из очереди RabbitMQ. Решение об активации версий (порог MAPE 15%) принимает Backend. 1 повтор. |

Повторы безопасны. Импорт может продолжить уже запущенный пакет. Недельная задача передаёт постоянный идентификатор логической даты запуска. Backend возвращает тот же `job_id` для повторного запроса, в том числе после завершения обучения. Если занята очередь другого запуска, Airflow повторяет попытку по своему расписанию. Задачи импорта используют инкрементальную загрузку Backend (перекрытие окна, контрольные точки РФСД). Задача в записи `retrain_jobs` получает `source=scheduler`.

## Запуск

~~~bash
# Для существующего .env задайте SCHEDULER_PASSWORD один раз.
export DATA_MODE=live FFS_WEB_PORT=8081 MOEX_CA_FILE=/source-certs/moex-root.pem
docker compose -p ffs-live exec -T db psql -U ffs -d ffs_main <<'SQL'
SELECT 'CREATE DATABASE airflow_meta'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='airflow_meta')\gexec
SQL
docker compose -p ffs-live --profile scheduler up --build -d airflow-scheduler airflow-web
docker compose -p ffs-live exec airflow-scheduler airflow dags list-import-errors
docker compose -p ffs-live exec airflow-scheduler airflow dags unpause ffs_ingest_daily
docker compose -p ffs-live exec airflow-scheduler airflow dags unpause ffs_retrain_weekly
~~~

После добавления `SCHEDULER_PASSWORD` в существующий `.env` перезапустите контейнер `demo`, он создаёт учётную запись при заполнении данных. У demo отдельный Compose-проект и метаданные. Ежедневный импорт в demo пропускается. Если запускаете оба интерфейса Airflow одновременно, задайте разный `AIRFLOW_PORT`.

## Проверки 17 декабря 2026 года

- Airflow 2.11.2 запущен в Docker с LocalExecutor и PostgreSQL. Оба DAG разобраны без ошибок. Проверены cron, часовой пояс Europe/Moscow и отсутствие зависимости между задачами импорта.
- Live. Недельный DAG через Backend и RabbitMQ завершил обучение за одну попытку. Зарегистрировано 50 версий, 10 активированы и 40 отклонены. Повтор задачи с той же логической датой вернул тот же job_id. Число попыток и версий сохранилось.
- Live. При отсутствии файла CA для MOEX его задача ушла в повтор. Банк России загрузил 4 записи, РФСД успешно проверил ревизию. После восстановления CA повтор MOEX добавил или обновил 83 записи. Контрольный запуск всего DAG прошёл успешно, по каждому источнику изменено 0 записей.
- Demo. Тестовый запуск дневного DAG пропустил три импорта. Оба стенда отвечали на запросы health. Интерфейсы Airflow работают на портах 8088 для live и 8089 для demo.
- Прошли 6 тестов клиента Airflow и 17 проверок Backend, включая ручной импорт на demo. Команда ручного переобучения и DAG используют один endpoint Backend. Проверены сценарии запуска и конфигурация расписания. Долгосрочная доля успешных запусков по P04 не измерялась.
