"""Shared marimo building blocks: banner, methodology, tables.

Every chart or table built from synthetic prices carries a visible banner,
so mock data is never shown as if it were real.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

import marimo as mo
import pandas as pd

SYNTHETIC_TEXT = (
    "**Synthetic data.** No real market data for this ticker, so the "
    "prices below are generated. Shapes and numbers are illustrative only."
)


# Earliest as-of date offered: every demo ticker but TSLA has data from 2000,
# and the screener needs several years of history before the decision week.
EARLIEST_AS_OF = dt.date(2005, 1, 3)


def as_of_picker(value: dt.date | None = None) -> object:
    """Date input for the decision day; bars after it are never read."""
    today = dt.date.today()
    return mo.ui.date(
        start=EARLIEST_AS_OF,
        stop=today,
        value=value or today,
        label="As of",
    )


def history_start(as_of: dt.date, years: int) -> dt.date:
    """First day of a ``years``-long history that ends on ``as_of``."""
    return as_of - dt.timedelta(days=round(years * 365.25))


def synthetic_banner() -> object:
    """Warning callout that marks synthetic data."""
    return mo.callout(mo.md(SYNTHETIC_TEXT), kind="warn")


def with_data_label(element: object, *, synthetic: bool) -> object:
    """``element`` with the synthetic banner above it when needed."""
    if not synthetic:
        return element
    return mo.vstack([synthetic_banner(), element])


def header(title: str, summary: str, methodology: str) -> object:
    """Title and one-line summary, with the methodology folded away."""
    return mo.vstack(
        [
            mo.md(f"# {title}\n\n{summary}"),
            mo.accordion({"Methodology": mo.md(methodology)}),
        ]
    )


def data_table(frame: pd.DataFrame, numeric: Iterable[str] = (), **kwargs) -> object:
    """Read-only table: no dtype row, no index column, numbers right-aligned.

    ``numeric`` names columns that hold numbers formatted as text, so they
    still line up on the right.
    """
    return mo.ui.table(
        frame.reset_index(drop=True),
        selection=None,
        show_data_types=False,
        show_column_summaries=False,
        text_justify_columns={c: "right" for c in numeric},
        **kwargs,
    )
