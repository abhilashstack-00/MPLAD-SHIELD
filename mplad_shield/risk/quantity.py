"""
How many items one sanction covers, read from the work's own description.

A sanction for 69 mast lights is not one very expensive light. Compared whole
against single lights it looks about 90 times too costly; compared per light it
is ordinary. This module finds the number so the cost comparison can be fair.

Only two kinds of wording are trusted:

  price   a unit price is written, and it divides the sanctioned amount exactly
          ("9 semi high mast light ... each cost 273600", Rs 24,62,400)
  count   a number stands directly before something that is a whole work on its
          own ("69 semi high mast light", "at 22 different places")

A number that describes a single item is not a count: 200 watt, 5000 litre, six
bulbs on one pole, ward 12. Anything unclear stays one item, so vague wording
never makes a costly work look cheaper.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .config import Thresholds

_UNIT_PRICE = re.compile(
    r"(?:each|per\s+(?:[\w.]+\s+){1,2})\s*cost\D{0,8}(?P<price>\d[\d,]*(?:\.\d+)?)\s*(?P<lakh>la[ck])?"
    r"|\b(?P<times>\d{5,7})\s*[x*]\s*\d{1,3}\b",
    re.IGNORECASE,
)

# `label` catches numbers that name or describe one thing: "ward no 12 high mast
# light" is an address, "mark 2 hand pump" is a model, "pole with 6 lights" is a
# part. "Electric" is not skipped over like the other words, because "10 nag
# electric high mast" is ten lamps on one mast.
_COUNT = re.compile(
    r"(?P<label>\b(?:ward|sector|block|phase|plot|house|mark|with|no|nh|sh|km)\W*(?:no\W*)?)?"
    r"(?<![\w.,/*-])(?P<count>\d{1,3})[^\w.]{1,3}"
    r"(?:(?:nos?|nag|numbers?|sets?|units?|of|semi|mini|l\W?e\W?d|solar|street|new|different|public|various)\W+){0,4}"
    r"(?:high\W*mas\w*|semihigh\W*mas\w*|hand\W*pumps?|tube\W*wells?|bore\W*wells?"
    r"|water\W*tankers?|ambulances?|places?|locations?"
    r"|(?<=solar )(?:street )?lights?|lights?\W+(?:at|in)\W+(?:different|various|public)\W+(?:\w+\W+)?places?)\b"
    r"|\btotal\W+nos?\W+(?P<total>\d{1,3})\b",
    re.IGNORECASE,
)

# Wording that points to several items without saying how many.
_UNSTATED = re.compile(
    r"\b(?:list|attached|enclosed|annexure|serial no)\b"
    r"|\b(?:various|different|several|multiple)\W+(?:\w+\W+)?(?:places?|locations?|villages?|schools?)\b",
    re.IGNORECASE,
)


def _from_unit_price(text: pd.Series, amount: pd.Series) -> pd.Series:
    """Items implied by a written unit price, or NaN when it does not divide exactly."""
    found = text.str.extract(_UNIT_PRICE)
    price = pd.to_numeric(found["price"].str.replace(",", ""), errors="coerce")
    price = price.where(found["lakh"].isna(), price * 1_00_000)
    price = price.fillna(pd.to_numeric(found["times"], errors="coerce"))

    items = amount / price.where(price > 0)
    # Exact division is the check: a price that belongs to something else will
    # almost never divide the sanctioned amount without a remainder.
    exact = np.isclose(items, items.round(), rtol=0, atol=1e-3)
    return items.round().where(exact)


def _from_count(text: pd.Series) -> pd.Series:
    """Items stated directly before a countable thing, or NaN."""
    found = text.str.extract(_COUNT)
    stated = found["count"].where(found["label"].isna()).fillna(found["total"])
    return pd.to_numeric(stated, errors="coerce")


def read_item_count(
    description: pd.Series, amount: pd.Series, within: int = Thresholds.item_count_within
) -> pd.Series:
    """
    Number of items each work covers; 1 wherever the text does not clearly say.

    The written price is preferred over the stated count because it can be
    checked against the sanctioned amount, and the count cannot. The count is
    only looked for in the first `within` characters.
    """
    text = description.fillna("").astype(str)
    items = _from_unit_price(text, amount)
    items = items.where(items >= 2, _from_count(text.str[:within]))
    return items.where(items >= 2, 1).astype(int)


def points_to_several(description: pd.Series) -> pd.Series:
    """Works whose text refers to a list or to several places."""
    return description.fillna("").astype(str).str.contains(_UNSTATED)
