from datetime import date

import numpy as np

from app import annual


def test_annual_input_rejects_gaps_and_missing_history():
    dates = [date(y, 12, 31) for y in range(2011, 2026)]
    assert annual.eligible(dates, np.arange(100,115))
    assert not annual.eligible(dates[:-3], np.arange(100,112))
    assert not annual.eligible(dates[:3] + dates[4:], np.arange(100,114))
    assert not annual.eligible(dates, np.arange(-1,14))


def test_context_uses_only_pre_target_period():
    context = {(8, 2023): [1,2,3,4,5], (8, 2024): [6,7,8,9,10]}
    assert annual.exog(context, 8, 2024) == [1,2,3,4,5]
    assert np.isnan(annual.exog(context, 9, 2024)).all()


def test_panel_skips_gaps_and_preserves_metric_identity():
    dates = [date(y, 12, 31) for y in (2011, 2012, 2014, 2015, 2016, 2017, 2018)]
    rows = annual.panel_rows([(1, 2, 3, dates, np.arange(100,107))], {})
    assert len(rows) == 1 and rows[0][0] == 2018 and rows[0][1][5] == 3

def test_multiyear_backtest_uses_six_origins_per_horizon():
    values = np.arange(13, dtype=float) + 100
    calls = []

    def predict(cut, step):
        calls.append((cut, step))
        return values[cut - 1] + step

    scores = annual.horizon_metrics(values, predict)
    assert [(key, value["mape"], value["n_test"]) for key, value in scores.items()] == [
        ("2", 0.0, 6), ("3", 0.0, 6),
    ]
    assert calls[0] == (6, 2) and calls[6] == (5, 3)


def test_xgb_multiyear_rolls_forward():
    dates = [date(y, 12, 31) for y in range(2013, 2026)]

    class ConstantGrowth:
        def predict(self, features):
            return np.array([np.log(1.1)])

    artifact = {"algorithm": "XGBoost", "model": ConstantGrowth(), "industry": 0, "indicator": 0,
                "quantiles": [-.05, .05]}
    points = annual.forecast(artifact, dates, np.full(len(dates), 100.), {}, 6, 3)
    assert [point["date"] for point in points] == ["2026-12-31", "2027-12-31", "2028-12-31"]
    assert np.allclose([point["value"] for point in points], [110, 121, 133.1])
    assert points[0]["lower"] < points[0]["value"] < points[0]["upper"]
    assert points[1]["lower"] is None
