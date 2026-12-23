"""
Tests for reading how many items a sanction covers.

The wordings follow the patterns seen in the register, with made-up amounts. A
misread in either direction does harm: a missed bulk order looks far too costly,
and a wrong count makes a costly work look ordinary.
"""

import numpy as np
import pandas as pd
import pytest

from mplad_shield.risk import aggregates as agg
from mplad_shield.risk import features as ft
from mplad_shield.risk import pipeline as rp
from mplad_shield.risk.config import RiskConfig
from mplad_shield.risk.quantity import points_to_several, read_item_count

from test_risk import make_works


@pytest.mark.parametrize(
    "text, amount, items",
    [
        ("installation of 69 semi high mast light as per the list", 1_50_00_000, 69),
        ("semi high mast light at 7 places as per list each cost 273600", 19_15_200, 7),
        ("semi high mast light at various public places each cost 2.48 lakh", 1_33_92_000, 54),
        ("PER L.E.D LIGHT COST 283000 AND 27 NUMBER OF COST 7641000", 1_69_80_000, 60),
        ("High Mast LED Light (9.5 mtrs MS Pole with 6 LED Light 150 W) 169500X90", 1_52_55_000, 90),
        ("S I OF LED SEMI HIGH MAST LIGHT AT 123 DIFFERENT PLACES", 2_98_89_000, 123),
        ("13 solar lights at different public places amount 50000 par light", 6_50_000, 13),
        ("high mast lights at various places. total Nos. 95 units.", 1_80_00_000, 95),
    ],
)
def test_reads_the_number_of_items(text, amount, items):
    assert read_item_count(pd.Series([text]), pd.Series([float(amount)])).item() == items


@pytest.mark.parametrize(
    "text",
    [
        "High Mast LED Light (9.5 mtrs MS Pole with 6 LED Light 150 W)",
        "6 X 200 WATT SEMI HIGH MAST LIGHT",
        "Me 12.5 Meter 10 Nag Electric High Mast Ka Karya",
        "5000 ltr water tanker",
        "mark 2 hand pump at ward no 1",
        "Ward no 12 high mast light",
        "1. One high mast light 2. Solar lights",
        "Construction of CC road 200 meter",
        "semi high mast light as per the attached list",
        "",
        None,
    ],
)
def test_other_numbers_stay_one_item(text):
    assert read_item_count(pd.Series([text]), pd.Series([2_50_000.0])).item() == 1


def test_a_unit_price_that_does_not_divide_the_amount_is_ignored():
    text = pd.Series(["semi high mast light as per list each cost 273600"])
    assert read_item_count(text, pd.Series([10_00_000.0])).item() == 1


def test_wording_that_points_to_several_items_is_noticed():
    text = pd.Series(["Please see the attached list", "light at various places", "CC road", None])
    assert points_to_several(text).tolist() == [True, True, False, False]


@pytest.fixture
def lights() -> pd.DataFrame:
    """Single lights at about Rs 5 lakh, plus one order for twenty at that price."""
    works = make_works(60)
    works.loc[0, "work_description"] = "installation of 20 semi high mast light"
    works.loc[0, "sanction_amount"] = works["sanction_amount"].median() * 20
    return works


def test_a_bulk_order_is_compared_per_item(lights):
    built = ft.build(lights, RiskConfig())
    assert built.loc[0, "item_count"] == 20
    assert built.loc[0, "cost_per_item"] == pytest.approx(lights["sanction_amount"].median(), rel=0.02)
    assert abs(built.loc[0, "cost_robust_z"]) < 0.5


def test_reading_one_count_never_moves_another_work(lights):
    """The yardstick is the group's own sanctions, whatever one description says."""
    unread = lights.copy()
    unread.loc[0, "work_description"] = "installation of semi high mast light"
    before = ft.build(unread, RiskConfig())
    after = ft.build(lights, RiskConfig())
    pd.testing.assert_series_equal(before["cost_robust_z"][1:], after["cost_robust_z"][1:])
    assert before.loc[0, "cost_robust_z"] > 4


def test_an_implausible_count_falls_back_to_the_whole_amount():
    """Twenty lights for the price of one: the number is counting something else."""
    works = make_works(60)
    works.loc[0, "work_description"] = "installation of 20 semi high mast light"
    built = ft.build(works, RiskConfig())
    assert built.loc[0, "item_count"] == 1
    assert built.loc[0, "cost_per_item"] == works.loc[0, "sanction_amount"]


def test_the_reason_and_briefing_state_the_number_of_items(lights):
    scored = rp.run(lights, RiskConfig())["scored"]
    row = scored.loc[0]
    assert "for 20 items" in rp._reason("cost_deviation", row)
    assert "20 items" in agg.briefing(row)


def test_an_unstated_number_is_said_out_loud(lights):
    lights.loc[0, "work_description"] = "semi high mast light as per the attached list"
    row = rp.run(lights, RiskConfig())["scored"].loc[0]
    assert "without a number" in rp._reason("cost_deviation", row)
    assert "without a number" in agg.briefing(row)


def test_the_input_frame_is_not_changed(lights):
    before = lights.copy(deep=True)
    ft.build(lights, RiskConfig())
    pd.testing.assert_frame_equal(lights, before)


def test_the_score_still_equals_its_points(lights):
    scored = rp.run(lights, RiskConfig())["scored"]
    points = scored[[c for c in scored if c.startswith("points_")]].sum(axis=1)
    assert np.allclose(points, scored["risk_score"], atol=0.01)
