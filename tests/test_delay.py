"""
Tests for the delay forecast.

The property that matters most is that a forecast made for a past date cannot
see anything that happened after it. Without that, the record shown on the page
would be made up, however good the numbers looked.
"""

import json

import numpy as np
import pandas as pd
import pytest

from mplad_shield.risk import delay
from mplad_shield.risk import pipeline as rp
from mplad_shield.risk.config import DelayParams, RiskConfig

from test_risk import _ingest_stub, make_works

AS_OF = pd.Timestamp("2026-01-01")


def make_history(n: int = 3000) -> pd.DataFrame:
    """Two years of works in a fast and a slow district, with real-looking gaps."""
    rng = np.random.default_rng(11)
    slow = rng.random(n) < 0.5
    sanction = AS_OF - pd.to_timedelta(rng.integers(1, 730, n), "D")
    days = rng.exponential(np.where(slow, 900, 120)).round() + 1
    done = pd.Series(sanction + pd.to_timedelta(days, "D"))
    return pd.DataFrame(
        {
            "work_id": [f"W{i:05d}" for i in range(n)],
            "district": np.where(slow, "Slowpur", "Fastpur"),
            "state": rng.choice(["Bihar", "Kerala"], n),
            "work_title": rng.choice(["Roads", "Lights"], n),
            "sanction_amount": 5_00_000.0,
            "sanction_date": sanction,
            # The register only knows about completions up to the as-of date.
            "completion_date": done.where(done <= AS_OF),
        }
    )


@pytest.fixture(scope="module")
def history() -> pd.DataFrame:
    return make_history()


@pytest.fixture(scope="module")
def forecast(history) -> dict:
    return delay.run(history, AS_OF)


def test_the_slow_district_gets_the_higher_chance(history, forecast):
    chance = forecast["works"]["delay_chance"].groupby(history["district"]).mean()
    assert chance["Slowpur"] > chance["Fastpur"] + 0.2


def test_a_past_forecast_cannot_see_the_future(history):
    """Rewriting everything after the date must leave the forecast unchanged."""
    params, today = DelayParams(), AS_OF - pd.Timedelta(days=200)
    changed = history.copy()
    later = ~(changed["completion_date"] <= today)
    changed.loc[later, "completion_date"] = today + pd.Timedelta(days=1)

    def rate(works: pd.DataFrame) -> pd.Series:
        rated = works[delay.rateable(works, today, params)]
        return delay.chance_still_open(delay.fit(works, today, params), rated, today, params)

    pd.testing.assert_series_equal(rate(history), rate(changed))


def test_only_recent_open_works_are_rated(history, forecast):
    age = (AS_OF - history["sanction_date"]).dt.days
    expected = history.index[(age < 180) & history["completion_date"].isna()]
    assert forecast["works"].index.equals(expected)


def test_chances_are_never_certain(forecast):
    works = forecast["works"]
    assert works["delay_chance"].between(0.01, 0.99).all()
    assert works["delay_usual_chance"].between(0.01, 0.99).all()
    assert set(works["delay_band"]) <= set(delay.BANDS)


def test_every_past_date_is_old_enough_to_check(forecast):
    dates = pd.to_datetime([d["date"] for d in forecast["summary"]["test_dates"]])
    assert len(dates) > 0
    assert (dates <= AS_OF - pd.Timedelta(days=180)).all()


def test_the_model_beats_the_simple_guesses(forecast):
    average = forecast["summary"]["average"]
    assert average["ranked_right_pct"] > max(average["age_only_pct"], average["state_only_pct"])


def test_the_reason_never_argues_against_the_number(forecast):
    works = forecast["works"]
    gap = works["delay_chance"] - works["delay_usual_chance"]
    slower = works["delay_reason"].str.contains("slower")
    faster = works["delay_reason"].str.contains("faster")
    assert slower.any() and faster.any()
    assert (gap[slower] >= 0).all()
    assert (gap[faster] <= 0).all()


def test_a_new_district_runs_at_the_usual_pace(history):
    params = DelayParams()
    model = delay.fit(history, AS_OF, params)
    new = history[delay.rateable(history, AS_OF, params)].head(5)
    new = new.assign(district="Newpur", state=None, work_title=None)
    usual = new.assign(district=None)
    pd.testing.assert_series_equal(
        delay.chance_still_open(model, new, AS_OF, params),
        delay.chance_still_open(model, usual, AS_OF, params),
    )


def test_too_little_history_gives_no_forecast(history):
    result = delay.run(history.head(100), AS_OF)
    assert result["summary"]["available"] is False
    assert result["works"].empty or result["works"].shape[1] == 0


def test_the_input_frame_is_not_changed(history):
    before = history.copy(deep=True)
    delay.run(history, AS_OF)
    pd.testing.assert_frame_equal(history, before)


def test_the_forecast_never_touches_a_score(tmp_path):
    """Same scores and points with the forecast and without it."""
    works = make_works(60)
    rated = pd.DataFrame({"delay_chance": 0.9, "delay_band": delay.BANDS[0]}, index=works.index[:5])
    stub = {"works": rated, "summary": {"available": True}}

    def exported(name: str, **extra) -> tuple[dict, dict]:
        paths = rp.export(rp.run(works, RiskConfig()), _ingest_stub(), tmp_path / name, **extra)
        payload = json.loads((tmp_path / name / "scored.json").read_text())
        return payload, json.loads(open(paths["work_details_json"]).read())

    plain, plain_details = exported("plain")
    payload, details = exported("with", delay_forecast=stub)

    assert plain["delay_forecast"] == {"available": False}
    assert sum("delay_chance" in w for w in payload["works"]) == 5
    for a, b in zip(plain["works"], payload["works"]):
        assert (a["risk_score"], a["risk_band"]) == (b["risk_score"], b["risk_band"])
    for key, record in plain_details.items():
        points = {k: v for k, v in record.items() if k.startswith("points_")}
        assert points == {k: details[key][k] for k in points}
