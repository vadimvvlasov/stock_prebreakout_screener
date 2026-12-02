"""Close-to-close jump check on RAW daily bars.

``JumpChecker`` reports every consecutive-row move whose absolute size is
strictly above ``jump_threshold``. A jump is *explained* when a split has its
ex-date in (previous bar date, bar date] and the move matches the split ratio
within ``split_tolerance``. Unexplained jumps are findings only: no bar status
is changed here. Nothing is sorted, filled or dropped, and the input frame is
not modified.

Ratio convention (as in ``split_adjuster``): 2.0 = 2-for-1, 0.5 = reverse
split; a 2-for-1 split turns close 100 into 50, so ``close_t / close_prev *
ratio`` is 1.0. Pairs where either close is NaN, non-numeric or <= 0 are
skipped (bar-level checks flag those bars).
"""

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from screener.data.corporate_actions import CorporateActionsError
from screener.data.split_adjuster import BAR_COLUMNS, SplitFactorCalculator

DEFAULT_JUMP_THRESHOLD = 0.25
DEFAULT_SPLIT_TOLERANCE = 0.05


class JumpCheckError(CorporateActionsError):
    """Base class for explicit jump-check errors."""


class MissingJumpColumnsError(JumpCheckError):
    def __init__(self, missing: list[str]) -> None:
        super().__init__(f"bars are missing columns {missing}")


class InvalidJumpIndexError(JumpCheckError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"bar index {reason}")


class UnorderedSplitsError(JumpCheckError):
    def __init__(self, symbol: str, ex_date: date) -> None:
        super().__init__(f"{symbol} {ex_date}: split rows are not in ascending order")


def _positive_number(name: str, value: object, *, allow_zero: bool) -> None:
    ok = (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and np.isfinite(value)
        and (value >= 0 if allow_zero else value > 0)
    )
    if not ok:
        bound = ">= 0" if allow_zero else "> 0"
        raise ValueError(f"{name} must be a finite number {bound}, got {value!r}")


@dataclass(frozen=True)
class JumpConfig:
    jump_threshold: float = DEFAULT_JUMP_THRESHOLD
    split_tolerance: float = DEFAULT_SPLIT_TOLERANCE

    def __post_init__(self) -> None:
        _positive_number("jump_threshold", self.jump_threshold, allow_zero=False)
        _positive_number("split_tolerance", self.split_tolerance, allow_zero=True)


@dataclass(frozen=True)
class JumpFinding:
    day: date
    previous_day: date
    close_return: float
    explained: bool
    split_ratio: float | None


class SplitWindowMatcher:
    """Finds the split that explains a move between two bar dates."""

    def __init__(self, tolerance: float) -> None:
        self._tolerance = tolerance

    def match(
        self,
        splits: list[tuple[date, float]],
        previous_day: date,
        day: date,
        growth: float,
    ) -> float | None:
        for ex_date, ratio in splits:
            if previous_day < ex_date <= day and abs(growth * ratio - 1) <= (
                self._tolerance
            ):
                return ratio
        return None


class JumpChecker:
    def __init__(
        self,
        config: JumpConfig | None = None,
        calculator: SplitFactorCalculator | None = None,
    ) -> None:
        self._config = config or JumpConfig()
        self._calculator = calculator or SplitFactorCalculator()
        self._matcher = SplitWindowMatcher(self._config.split_tolerance)

    def check(
        self, symbol: str, bars: pd.DataFrame, actions: pd.DataFrame
    ) -> list[JumpFinding]:
        self._validate_bars(bars)
        splits = self._splits(symbol, actions)
        if len(bars) < 2:
            return []
        dates = [ts.date() for ts in bars.index]
        close = pd.to_numeric(bars["Close"], errors="coerce").to_numpy(dtype="float64")
        findings = []
        for i in range(1, len(bars)):
            prev, cur = close[i - 1], close[i]
            if not (prev > 0 and cur > 0):  # also False for NaN
                continue
            growth = float(cur / prev)
            move = growth - 1
            if abs(move) <= self._config.jump_threshold:
                continue
            ratio = self._matcher.match(splits, dates[i - 1], dates[i], growth)
            findings.append(
                JumpFinding(dates[i], dates[i - 1], move, ratio is not None, ratio)
            )
        return findings

    def _splits(self, symbol: str, actions: pd.DataFrame) -> list[tuple[date, float]]:
        splits = self._calculator.splits(actions, symbol)  # validates, raises
        rows = actions[(actions["instrument"] == symbol) & (actions["type"] == "split")]
        previous: date | None = None
        for raw in rows["ex_date"]:
            ex_date = pd.Timestamp(raw).date()
            if previous is not None and ex_date < previous:
                raise UnorderedSplitsError(symbol, ex_date)
            previous = ex_date
        return splits

    @staticmethod
    def _validate_bars(bars: pd.DataFrame) -> None:
        missing = [c for c in BAR_COLUMNS if c not in bars.columns]
        if missing:
            raise MissingJumpColumnsError(missing)
        if not isinstance(bars.index, pd.DatetimeIndex):
            raise InvalidJumpIndexError("is not a DatetimeIndex")
        if not bars.index.is_unique:
            raise InvalidJumpIndexError("has duplicate dates")
        if not bars.index.is_monotonic_increasing:
            raise InvalidJumpIndexError("is not sorted ascending")
