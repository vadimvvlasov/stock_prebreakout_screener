"""Pandas adapters for the parsed Nasdaq Trader symbol directory.

Columns are taken from the dataclass fields (declaration order), so a new
field is picked up automatically. The dtype of each column is declared once per
row type in a mapping; a field without an entry falls back to ``string``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import fields
from enum import Enum
from typing import Any

import pandas as pd

from screener.universe.eligibility import EligibilityResult
from screener.universe.nasdaq_trader import Listing, ReviewRow

LISTING_DTYPES: Mapping[str, str] = {
    "etf": "boolean",
    "test_issue": "boolean",
    "round_lot_size": "Int64",
}

REVIEW_ROW_DTYPES: Mapping[str, str] = {
    "line_number": "Int64",
}

_DEFAULT_DTYPE = "string"


def _plain(value: Any) -> Any:
    """Enum members become their value so the frame holds plain data."""
    return value.value if isinstance(value, Enum) else value


def _to_frame(
    row_type: type, rows: Sequence[Any], dtypes: Mapping[str, str]
) -> pd.DataFrame:
    names = [field.name for field in fields(row_type)]
    columns = {
        name: pd.Series(
            [_plain(getattr(row, name)) for row in rows],
            dtype=dtypes.get(name, _DEFAULT_DTYPE),
            index=pd.RangeIndex(len(rows)),
        )
        for name in names
    }
    return pd.DataFrame(columns, columns=names, index=pd.RangeIndex(len(rows)))


def listings_to_frame(listings: tuple[Listing, ...]) -> pd.DataFrame:
    """One row per listing, in input order, with fixed columns and dtypes."""
    return _to_frame(Listing, listings, LISTING_DTYPES)


def review_rows_to_frame(rows: tuple[ReviewRow, ...]) -> pd.DataFrame:
    """One row per review row, in input order, with fixed columns and dtypes."""
    return _to_frame(ReviewRow, rows, REVIEW_ROW_DTYPES)


def eligibility_to_frame(results: tuple[EligibilityResult, ...]) -> pd.DataFrame:
    """One row per eligibility result, in input order."""
    return _to_frame(EligibilityResult, results, {})
