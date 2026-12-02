"""Split-adjusted OHLCV from raw bars and the split rows of the actions store.

Two pieces, kept apart: ``SplitFactorCalculator`` (splits table to a price
factor per bar date) and ``SplitAdjuster`` (applies the factors to bars). The
splits table is an input; nothing is read from disk. Dividends and
``Adj Close`` are never used.

Ratio convention (as stored by ``corporate_actions``, taken from yfinance
``Stock Splits``): new shares per old share, 2.0 = 2-for-1 forward,
0.5 = 1-for-2 reverse. A split with ex-date after the last bar is ignored. For a bar dated strictly before a split's ex-date,
prices are multiplied by ``1 / ratio`` and volume by ``ratio``. Bars on or
after the ex-date are unchanged.
"""

import math
import numbers
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from screener.data.corporate_actions import COLUMNS, CorporateActionsError
from screener.domain.enums import AdjustmentMode, CorporateActionType

PRICE_COLUMNS = ["Open", "High", "Low", "Close"]
VOLUME_COLUMN = "Volume"
BAR_COLUMNS = [*PRICE_COLUMNS, VOLUME_COLUMN]
RAW_COLUMNS = [f"raw_{c.lower()}" for c in BAR_COLUMNS]


class SplitAdjustmentError(CorporateActionsError):
    """Base class for explicit split-adjustment errors."""


class InvalidSplitValueError(SplitAdjustmentError):
    def __init__(self, symbol: str, ex_date: date, value: object) -> None:
        super().__init__(f"{symbol} {ex_date}: invalid split value {value!r}")


class DuplicateSplitError(SplitAdjustmentError):
    def __init__(self, symbol: str, ex_date: date) -> None:
        super().__init__(f"{symbol} {ex_date}: duplicate split rows on one date")


class MissingActionColumnsError(SplitAdjustmentError):
    def __init__(self, missing: list[str]) -> None:
        super().__init__(f"actions table is missing columns {missing}")


class MissingBarColumnsError(SplitAdjustmentError):
    def __init__(self, symbol: str, missing: list[str]) -> None:
        super().__init__(f"{symbol}: bars are missing columns {missing}")


class InvalidBarIndexError(SplitAdjustmentError):
    def __init__(self, symbol: str, reason: str) -> None:
        super().__init__(f"{symbol}: bar index {reason}")


@dataclass(frozen=True)
class SplitAdjustedBars:
    frame: pd.DataFrame
    mode: AdjustmentMode


def _as_date(value: object) -> date:
    return pd.Timestamp(value).date()  # type: ignore[arg-type]


class SplitFactorCalculator:
    """Cumulative split ratio per bar date (product of later splits' ratios)."""

    def splits(self, actions: pd.DataFrame, symbol: str) -> list[tuple[date, float]]:
        """Validated (ex_date, ratio) pairs of one instrument, ascending by date."""
        missing = [c for c in COLUMNS if c not in actions.columns]
        if missing:
            raise MissingActionColumnsError(missing)
        rows = actions[
            (actions["instrument"] == symbol)
            & (actions["type"] == CorporateActionType.SPLIT.value)
        ]
        result: dict[date, float] = {}
        for ex_raw, value in zip(rows["ex_date"], rows["value"], strict=True):
            ex_date = _as_date(ex_raw)
            ratio = self._validate(symbol, ex_date, value)
            if ex_date in result:
                raise DuplicateSplitError(symbol, ex_date)
            result[ex_date] = ratio
        return sorted(result.items())

    @staticmethod
    def _validate(symbol: str, ex_date: date, value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise InvalidSplitValueError(symbol, ex_date, value)
        ratio = float(value)
        if not math.isfinite(ratio) or ratio <= 0:
            raise InvalidSplitValueError(symbol, ex_date, value)
        return ratio

    def cumulative_ratios(
        self, splits: list[tuple[date, float]], bar_dates: list[date]
    ) -> np.ndarray:
        """For each bar date, the product of ratios of splits with ex_date > date."""
        if not bar_dates:
            return np.ones(0, dtype="float64")
        # A split whose ex-date is after the last bar is ignored (issue #17).
        last_bar = max(bar_dates)
        splits = [(d, r) for d, r in splits if d <= last_bar]
        ex_dates = [d for d, _ in splits]
        ratios = [r for _, r in splits]
        # suffix[i] = product of ratios[i:], suffix[len] = 1
        suffix = [1.0] * (len(ratios) + 1)
        for i in range(len(ratios) - 1, -1, -1):
            suffix[i] = suffix[i + 1] * ratios[i]
        out = np.ones(len(bar_dates), dtype="float64")
        for n, bar_date in enumerate(bar_dates):
            # first split strictly after the bar date
            first = next((i for i, d in enumerate(ex_dates) if d > bar_date), None)
            if first is not None:
                out[n] = suffix[first]
        return out


class SplitAdjuster:
    """Applies split factors to raw daily bars; pure, does not mutate inputs."""

    def __init__(self, calculator: SplitFactorCalculator | None = None) -> None:
        self._calculator = calculator or SplitFactorCalculator()

    def adjust(
        self, symbol: str, bars: pd.DataFrame, actions: pd.DataFrame
    ) -> SplitAdjustedBars:
        self._validate_bars(symbol, bars)
        splits = self._calculator.splits(actions, symbol)
        bar_dates = [ts.date() for ts in bars.index]
        ratio = self._calculator.cumulative_ratios(splits, bar_dates)
        raw = bars[BAR_COLUMNS].astype("float64")
        out = pd.DataFrame(index=bars.index.copy())
        for column in PRICE_COLUMNS:
            out[column] = raw[column].to_numpy() / ratio
        out[VOLUME_COLUMN] = raw[VOLUME_COLUMN].to_numpy() * ratio
        for column, raw_column in zip(BAR_COLUMNS, RAW_COLUMNS, strict=True):
            out[raw_column] = raw[column].to_numpy()
        return SplitAdjustedBars(out, AdjustmentMode.SPLIT_ADJUSTED)

    @staticmethod
    def _validate_bars(symbol: str, bars: pd.DataFrame) -> None:
        missing = [c for c in BAR_COLUMNS if c not in bars.columns]
        if missing:
            raise MissingBarColumnsError(symbol, missing)
        if not isinstance(bars.index, pd.DatetimeIndex):
            raise InvalidBarIndexError(symbol, "is not a DatetimeIndex")
        if not bars.index.is_unique:
            raise InvalidBarIndexError(symbol, "has duplicate dates")
        if not bars.index.is_monotonic_increasing:
            raise InvalidBarIndexError(symbol, "is not sorted ascending")
