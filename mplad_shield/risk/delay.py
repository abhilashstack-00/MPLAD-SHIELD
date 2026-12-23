"""
Delay forecast: which recent works are likely to still be open six months after
they were sanctioned.

Kept apart from the risk score on purpose. The score describes what the record
shows today. This is a statement about the future, it can be wrong about any
single work, and a guess must never raise a work's score.

How it works:

1. Every work's life is cut into 30-day months, and each month asks one
   question: did the work finish in it? Works that are still open teach the
   model too, because every month they stayed open is an answer.
2. Each district, state and work type gets a pace: the works that finished,
   divided by the works that would have finished at the usual rate for works of
   the same age. 1.0 is usual, 0.5 is half as fast.
3. A logistic regression turns those paces into a chance of finishing in each
   month a work has left. Multiplying the chances of not finishing gives the
   chance that it is still open at six months.

The MP is deliberately not an input. It did not improve the forecast on past
dates, and a public tool should not rate an elected person's works by name.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from .config import DelayParams

# Column -> how the interface names it. `work_title` rather than `work_type`:
# the title carries the type for every work, while `work_type` comes from the
# payment file and so exists mostly for works that are already further along.
FACTORS = {"district": "District", "state": "State", "work_title": "Work type"}

BANDS = ["Very likely to stay open", "Likely to stay open", "May finish in time"]


@dataclass
class DelayModel:
    """Everything learned from the works known on one date."""

    usual: pd.Series
    paces: dict[str, pd.DataFrame]
    regression: LogisticRegression
    learned_from: int


def _logit(chance):
    return np.log(chance / (1 - chance))


def _work_months(works: pd.DataFrame, today: pd.Timestamp, params: DelayParams) -> pd.DataFrame:
    """
    One row per work per month that is already over on `today`.

    A month only counts once it is over, so nothing after `today` can leak in.
    """
    age = (today - works["sanction_date"]).dt.days
    duration = (works["completion_date"] - works["sanction_date"]).dt.days.fillna(np.inf)

    rows = []
    for month in range(params.horizon_days // params.month_days):
        start, end = month * params.month_days, (month + 1) * params.month_days
        # The first month keeps works completed on or before their sanction date.
        open_at_start = (duration > start) | (month == 0)
        seen = works.index[(age >= end) & open_at_start]
        rows.append(
            pd.DataFrame({"work": seen, "month": month, "finished": duration[seen].to_numpy() <= end})
        )
    return pd.concat(rows, ignore_index=True)


def _paces(
    months: pd.DataFrame, works: pd.DataFrame, params: DelayParams
) -> tuple[pd.Series, dict[str, pd.DataFrame]]:
    """Usual monthly chance of finishing, and each group's pace against it."""
    usual = months.groupby("month")["finished"].mean().clip(0.001, 0.999)
    counted = pd.DataFrame(
        {"finished": months["finished"], "expected": months["month"].map(usual)}
    )
    paces = {}
    for column in FACTORS:
        group = works[column].reindex(months["work"]).to_numpy()
        table = counted.groupby(group).sum()
        table["pace"] = (table["finished"] + params.pace_smoothing) / (
            table["expected"] + params.pace_smoothing
        )
        paces[column] = table
    return usual, paces


def _inputs(works: pd.DataFrame, month, usual: pd.Series, paces: dict) -> pd.DataFrame:
    """Model inputs. A group never seen before is assumed to run at the usual pace."""
    inputs = pd.DataFrame(
        {c: np.log(works[c].map(paces[c]["pace"]).fillna(1.0).astype(float)) for c in FACTORS}
    )
    inputs["usual"] = _logit(pd.Series(month, index=works.index).map(usual).astype(float))
    return inputs


def fit(works: pd.DataFrame, today: pd.Timestamp, params: DelayParams) -> DelayModel | None:
    """Learn from what was known on `today`; None when there is too little to learn from."""
    months = _work_months(works, today, params)
    learned_from = months["work"].nunique()
    if learned_from < params.min_works or months["finished"].nunique() < 2:
        return None
    groups = works[list(FACTORS)]

    # Each work's own outcome is part of its district's pace. Splitting the
    # works into folds keeps the regression from seeing the answer that way.
    rng = np.random.default_rng(params.random_state)
    fold = pd.Series(rng.integers(0, params.folds, len(works)), index=works.index)
    fold = months["work"].map(fold)
    parts = []
    for k in range(params.folds):
        usual, paces = _paces(months[fold != k], groups, params)
        held = months[fold == k]
        parts.append(_inputs(groups.loc[held["work"]], held["month"].to_numpy(), usual, paces))
    answers = pd.concat([months[fold == k] for k in range(params.folds)])["finished"]

    regression = LogisticRegression(C=params.regularisation, max_iter=500)
    regression.fit(pd.concat(parts), answers)
    usual, paces = _paces(months, groups, params)
    return DelayModel(usual, paces, regression, learned_from)


def rateable(works: pd.DataFrame, today: pd.Timestamp, params: DelayParams) -> pd.Series:
    """Works sanctioned, not finished, and still short of the six-month mark on `today`."""
    age = (today - works["sanction_date"]).dt.days
    unfinished = ~(works["completion_date"] <= today)
    return age.between(0, params.horizon_days - 1) & unfinished


def chance_still_open(
    model: DelayModel, works: pd.DataFrame, today: pd.Timestamp, params: DelayParams
) -> pd.Series:
    """Chance that each work is still open when it reaches the six-month mark."""
    age = (today - works["sanction_date"]).dt.days
    still_open = pd.Series(1.0, index=works.index)
    for month in range(params.horizon_days // params.month_days):
        end = (month + 1) * params.month_days
        left = ((end - age) / params.month_days).clip(0, 1)
        finish = model.regression.predict_proba(
            _inputs(works, month, model.usual, model.paces)
        )[:, 1]
        still_open *= (1 - finish) ** left
    return still_open


def _band(chance: pd.Series, params: DelayParams) -> pd.Series:
    return pd.Series(
        np.select([chance >= params.very_likely, chance >= params.likely], BANDS[:2], BANDS[2]),
        index=chance.index,
    )


def backtest(
    works: pd.DataFrame, as_of: pd.Timestamp, params: DelayParams
) -> tuple[list[dict], pd.DataFrame]:
    """
    Go back to past dates, forecast with what was known then, and check.

    Every test date is at least one horizon before `as_of`, so what really
    happened is known for every work it rates. Two plain guesses are scored the
    same way, because a model is only worth having if it beats them.
    """
    dates, checked = [], []
    for step in range(params.test_dates):
        today = as_of - pd.Timedelta(days=params.horizon_days + step * params.test_gap_days)
        model = fit(works, today, params)
        rated = works[rateable(works, today, params)]
        duration = (rated["completion_date"] - rated["sanction_date"]).dt.days
        stayed_open = ~(duration <= params.horizon_days)
        if model is None or stayed_open.nunique() < 2:
            continue

        chance = chance_still_open(model, rated, today, params)
        state_pace = rated["state"].map(model.paces["state"]["pace"]).fillna(1.0)
        dates.append(
            {
                "date": today.strftime("%Y-%m-%d"),
                "rated": int(len(rated)),
                "stayed_open_pct": round(float(stayed_open.mean()) * 100, 1),
                "ranked_right_pct": round(roc_auc_score(stayed_open, chance) * 100, 1),
                "age_only_pct": round(
                    roc_auc_score(stayed_open, (today - rated["sanction_date"]).dt.days) * 100, 1
                ),
                "state_only_pct": round(roc_auc_score(stayed_open, -state_pace) * 100, 1),
            }
        )
        checked.append(pd.DataFrame({"chance": chance, "stayed_open": stayed_open}))
    return dates, pd.concat(checked, ignore_index=True) if checked else pd.DataFrame()


def _factors(works: pd.DataFrame, model: DelayModel) -> pd.Series:
    """
    The counts behind each work's paces, strongest influence first.

    `effect` is the push on the model's log-odds: above zero makes the work more
    likely to stay open, below zero less.
    """
    weight = dict(zip([*FACTORS, "usual"], model.regression.coef_[0]))
    per_work: list[list[dict]] = [[] for _ in range(len(works))]
    for column, label in FACTORS.items():
        table = model.paces[column].reindex(works[column])
        for i, (name, seen) in enumerate(zip(works[column], table.itertuples(index=False))):
            if pd.isna(seen.pace):
                continue
            per_work[i].append(
                {
                    "factor": label,
                    "name": name,
                    "pace": round(float(seen.pace), 2),
                    "finished": int(seen.finished),
                    "expected": round(float(seen.expected), 1),
                    "effect": round(float(-weight[column] * np.log(seen.pace)), 3),
                }
            )
    return pd.Series(
        [sorted(f, key=lambda x: abs(x["effect"]), reverse=True) for f in per_work],
        index=works.index,
        dtype=object,
    )


def _reason(factors: list[dict], params: DelayParams) -> str:
    """
    One sentence on what moves this work away from the usual, with its counts.

    The factor is picked from those pushing the same way as the total, so the
    sentence can never argue against the number beside it.
    """
    total = sum(f["effect"] for f in factors)
    if abs(total) < params.notable_effect:
        return "Similar works finish at about the usual pace"
    top = max(factors, key=lambda f: f["effect"] * np.sign(total))
    subject = {
        "District": f"Works in {top['name']}",
        "State": f"Works under {top['name']}",
        "Work type": f"\u201c{top['name']}\u201d works",
    }[top["factor"]]
    speed = "slower" if total > 0 else "faster"
    return (
        f"{subject} finish {speed} than usual: {top['finished']:,} finished where "
        f"{top['expected']:,.0f} would be usual"
    )


def run(works: pd.DataFrame, as_of: pd.Timestamp, params: DelayParams | None = None) -> dict:
    """
    Forecast every recent open work and report how the method did on past dates.

    Returns `works`, a frame of per-work columns aligned to the input index, and
    `summary`, the block the interface reads.
    """
    params = params or DelayParams()
    model = fit(works, as_of, params)
    if model is None:
        return {
            "works": pd.DataFrame(index=works.index),
            "summary": {
                "available": False,
                "reason": f"Fewer than {params.min_works} works to learn from.",
            },
        }

    rated = works[rateable(works, as_of, params)]
    out = pd.DataFrame(index=rated.index)
    shown = (1 - params.most_certain, params.most_certain)
    out["delay_chance"] = chance_still_open(model, rated, as_of, params).clip(*shown).round(3)
    # The same age with every group at the usual pace, so a reader can tell a slow
    # district from a work that simply has few days left.
    nobody = rated.assign(**dict.fromkeys(FACTORS))
    out["delay_usual_chance"] = chance_still_open(model, nobody, as_of, params).clip(*shown).round(3)
    out["delay_band"] = _band(out["delay_chance"], params)
    out["delay_days_left"] = params.horizon_days - (as_of - rated["sanction_date"]).dt.days
    out["delay_factors"] = _factors(rated, model)
    out["delay_reason"] = out["delay_factors"].map(lambda f: _reason(f, params))

    dates, checked = backtest(works, as_of, params)
    bands = []
    tested_band = _band(checked["chance"], params) if len(checked) else pd.Series(dtype=object)
    for band in BANDS:
        now = rated.loc[out["delay_band"] == band, "sanction_amount"]
        past = checked[tested_band == band] if len(checked) else checked
        bands.append(
            {
                "band": band,
                "works": int(len(now)),
                "value": float(now.sum()),
                "tested": int(len(past)),
                "said_pct": round(float(past["chance"].mean()) * 100, 1) if len(past) else None,
                "stayed_open_pct": round(float(past["stayed_open"].mean()) * 100, 1)
                if len(past) else None,
            }
        )

    average = {
        key: round(float(np.mean([d[key] for d in dates])), 1) if dates else None
        for key in ("ranked_right_pct", "age_only_pct", "state_only_pct")
    }
    return {
        "works": out,
        "summary": {
            "available": True,
            "horizon_days": params.horizon_days,
            "horizon_note": "about half of the one year in which the scheme generally "
                            "expects a sanctioned work to be finished.",
            "very_likely_from_pct": round(params.very_likely * 100),
            "likely_from_pct": round(params.likely * 100),
            "rated": int(len(rated)),
            "rated_value": float(rated["sanction_amount"].sum()),
            "learned_from_works": int(model.learned_from),
            "bands": bands,
            "test_dates": dates,
            "tested": int(len(checked)),
            "average": average,
        },
    }
