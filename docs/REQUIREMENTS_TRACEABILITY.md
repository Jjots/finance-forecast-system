# Трассируемость требований FFS

Статус относится к локальному стенду и режимам `demo` и `live`. Сверка загрузок и оценки ML приведена в [руководстве по live](LIVE_DATA.md). Статус `done` для мобильного клиента отражает реализацию и проверку сценариев в веб-сборке React Native. Нативные пакеты JavaScript собраны для Android и iOS.

| Код | Статус |
|---|---|
| F01 | done |
| F02 | done |
| F03 | done |
| F04 | done |
| F05 | done |
| F06 | done |
| F07 | done |
| F08 | done |
| F09 | done |
| F10 | done |
| F11 | done |
| F12 | done |
| F13 | done |
| F14 | done |
| F15 | done |
| F16 | done |
| F17 | done |
| F18 | done |
| F19 | done |
| F20 | done |
| F21 | done |
| F22 | done |
| F23 | done |
| F24 | done |
| F25 | partial |
| F26 | done |
| F27 | done |
| F28 | done |
| F29 | done |
| F30 | done |
| U01 | partial |
| U02 | done |
| U03 | done |
| U04 | done |
| U05 | done |
| U06 | done |
| U07 | done |
| U08 | done |
| U09 | done |
| U10 | done |
| U11 | done |
| U12 | done |
| R01 | done |
| R02 | partial |
| R03 | done |
| R04 | done |
| R05 | done |
| R06 | done |
| R07 | done |
| R08 | done |
| R09 | done |
| R10 | done |
| R11 | done |
| R12 | done |
| P01 | partial |
| P02 | partial |
| P03 | partial |
| P04 | partial |
| P05 | done |
| P06 | done |
| P07 | done |
| P08 | done |
| P09 | partial |
| P10 | done |
| P11 | done |
| P12 | done |
| S01 | not implemented |
| S02 | not implemented |
| S03 | not implemented |
| S04 | done |
| S05 | partial |
| S06 | done |
| S07 | done |
| S08 | done |
| S09 | done |
| S10 | done |
| S11 | done |
| S12 | done |
| D01 | done |
| D02 | done |
| D03 | done |
| D04 | done |
| D05 | done |
| D06 | done |
| D07 | done |
| D08 | done |
| D09 | done |
| D10 | not implemented |
| Im01 | done |
| Im02 | done |
| Im03 | done |
| Im04 | done |
| Im05 | done |
| Im06 | done |
| Im07 | done |
| Im08 | done |
| Im09 | partial |
| Im10 | not implemented |
| In01 | partial |
| In02 | not implemented |
| In03 | not implemented |
| In04 | not implemented |
| In05 | done |
| In06 | done |
| In07 | done |
| In08 | not implemented |
| In09 | not implemented |
| In10 | not implemented |
| Ph01 | not implemented |
| Ph02 | not implemented |
| Ph03 | partial |
| Ph04 | not implemented |
| Ph05 | not implemented |
| Ph06 | not implemented |
| Ph07 | not implemented |
| Ph08 | partial |
| Ph09 | not implemented |
| Ph10 | not implemented |

## Ссылки на реализацию и проверки обновлённых сценариев

| Коды | Реализация | Проверка и границы |
|---|---|---|
| F06–F10 | [Backend компаний](../backend/app/modules/companies.py), [карточка и каталог](../web_app/src/pages/Companies.tsx) | `test_search`, `test_history_period_and_comparison` в [тестах API](../backend/tests/test_api.py). Выбор периода проверяется в карточке. |
| F11–F14 | [Прогнозы](../backend/app/modules/forecast.py), [сравнение](../web_app/src/pages/Compare.tsx) | Штатный тест прогноза сверяет горизонт и интервалы. Сравнение в Chrome проверяется на рядах с разными длинами. |
| F16–F18 | [Риски](../web_app/src/pages/Risks.tsx), [аналитика](../backend/app/modules/analytics.py) | Метрики всех версий, волатильность по компании и показателю, прогноз и факт при наличии совпадающих дат. |
| F19 | [Выгрузка прогноза](../web_app/src/pages/Forecast.tsx) | Книга Excel с четырьмя листами и печатная форма для сохранения в PDF. |
| F20–F22, U02, U12 | [Веб-лента](../web_app/src/pages/Feed.tsx), [избранное](../backend/app/modules/companies.py) | Веб-лента после одобрения, карточка, избранное и офлайн-просмотр доступны инвестору. Отдельный [React Native-клиент](../mobile_app/App.tsx) повторяет сценарии, проверенные в его веб-сборке. |
| F23, F25, F26, R04 | [Импорт](../backend/app/modules/admin.py), [слой месячных наблюдений](../backend/sql/dwh.sql) | Проверка форматов CSV/XLSX, ошибок и повторной записи. Внешние загрузки используют годовые, месячные и дневные ряды по периодичности источника. Пустые значения и непроверенные соответствия исключаются. |
| F28–F30, R06, R07, R12 | [Версии и задачи](../backend/app/modules/model_mgmt.py), [метрики ML](../ml_service/app/training.py) | [Тест сравнения кандидата](../backend/tests/test_model_gate.py), [тест сохранённой оценки](../ml_service/tests/test_ml.py). При отсутствии сопоставимой оценки действующая версия остаётся активной. |
| Im09, Ph03, Ph08 | [Docker Compose](../docker-compose.yml), [конфигурация Nginx](../web_app/nginx.conf) | Локальное развёртывание по HTTP, Backend на внутреннем порту 8000 и отдельная TimescaleDB. Целевые TLS и инфраструктура On-Premise не входят в проверку демо. |
| F24, R05, S07, S09, In05–In07 | [Адаптеры и CLI](../backend/app/sources), [панель администратора](../web_app/src/pages/Admin.tsx) | Загрузка и проверка обновлений RFSD, CBR и MOEX, отдельная диагностика и повторные попытки. Ежедневный запуск описан DAG-ом [ffs_ingest_daily](../scheduler/dags/ffs_ingest_daily.py), см. [AIRFLOW.md](AIRFLOW.md). |
| P03, F28–F30, S11 | [Годовые модели](../ml_service/app/annual.py), [допуск моделей](../backend/app/modules/model_mgmt.py) | Результаты подсчитываются по хронологической выборке и сохраняются. Для допуска сохраняется порог 15%. Фактические результаты приведены в руководстве по live. |
| F27, P04–P06, D07, Im08, S08 | [DAG-и Airflow](../scheduler/dags), [клиент API](../scheduler/ffs_scheduler/client.py) | Расписание: импорт ежедневно в 06:30, переобучение по понедельникам в 03:00 по Москве. Переобучение проходит через очередь RabbitMQ. Проверены Docker и тестовые прогоны. Долгосрочная доля успешных еженедельных запусков по P04 не измерялась. [Результаты](AIRFLOW.md). |
| P01–P03 | [Приёмочный инструмент](../tools/acceptance.py), [результаты](ACCEPTANCE.md) | Замеры на demo-данных и одной ВМ с 2 ядрами. Требования остаются partial: P01 не выполнен для 50 расчётов без кеша, MAPE по горизонтам на реальных данных не измерена. |


## Состояние проекта

Этап № 1 интегрировал RFSD, Банк России и MOEX и добавил обучение на реальных данных в режиме live. [Результаты и запуск](LIVE_DATA.md)

Этап № 2 добавил устойчивые очереди RabbitMQ, Worker из ML Service, повторные попытки и сохранение версий по `job_id`. Админка показывает состояние и метрики. Закрыты R09–R11, D08 и Im07. Интеграционные и регрессионные проверки описаны в [отчёте этапа № 2](RABBITMQ.md).

Этап № 3 подключил Airflow. Проверены реальные импорты, запуск через RabbitMQ и повтор логического интервала. [Запуск и проверка](AIRFLOW.md). Приёмочные замеры описаны в [ACCEPTANCE.md](ACCEPTANCE.md). Этап № 5 описан в [BACKUP.md](BACKUP.md): архивация WAL, базовые копии, восстановление и реплики проверены пробой на временных кластерах без Docker. Остался этап № 4 (включая AMQPS, In08). В этапе № 5 не закрыты запуск в Docker, проверка с TimescaleDB, копирование за пределы узла и измерение RTO на реальных данных.
