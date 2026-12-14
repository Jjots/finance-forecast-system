from airflow.models import DagBag


def test_dags_import_and_schedule():
    bag = DagBag("dags", include_examples=False)
    assert not bag.import_errors, bag.import_errors
    ingest, retrain = bag.dags["ffs_ingest_daily"], bag.dags["ffs_retrain_weekly"]
    assert {t.task_id for t in ingest.tasks} == {"import_rfsd", "import_cbr", "import_moex"}
    assert str(ingest.timetable.summary) == "30 6 * * *" and str(retrain.timetable.summary) == "0 3 * * 1"
    assert ingest.catchup is False and retrain.max_active_runs == 1
