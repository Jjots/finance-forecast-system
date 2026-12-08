from datetime import date

import numpy as np

from app import features, metrics, models, registry, training


def test_features_do_not_see_the_future():
    dates = [date(2020 + i // 12, i % 12 + 1, 1) for i in range(30)]
    a = np.linspace(100, 130, 30)
    b = a.copy()
    b[20:] *= 5
    xa, _ = features.training_rows(dates, a, 0)
    xb, _ = features.training_rows(dates, b, 0)
    k = 20 - features.MIN_HISTORY  # row predicting month 20 uses months < 20
    assert np.allclose(xa[: k + 1], xb[: k + 1])


def test_mape_skips_zero_facts():
    assert metrics.evaluate([0] * 10, [1] * 10)["mape"] is None
    assert metrics.evaluate([100] * 6, [90] * 6)["mape"] == 10


def test_next_month_crosses_year():
    assert models.next_month(date(2026, 12, 1)) == date(2027, 1, 1)


def test_retraining_uses_previously_saved_mape_only_for_same_test_sample(monkeypatch, tmp_path):
    monkeypatch.setattr(registry, "ROOT", tmp_path)
    dates = [date(2020 + i // 12, i % 12 + 1, 1) for i in range(30)]
    values = np.arange(1.0, 31.0)
    item = {"company_id": 1, "metric": "revenue", "algorithm": "XGBoost"}
    first = training._result(item, dates, values, {"mape": 8}, {})
    item["active_ref"] = first["artifact_ref"]
    assert training._result(item, dates, values, {"mape": 14}, {})["baseline_mape"] == 8
    values[-1] += 1
    assert training._result(item, dates, values, {"mape": 14}, {})["baseline_mape"] is None
