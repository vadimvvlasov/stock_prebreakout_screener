"""Revision check: bars of one ticker that changed between two fetches.

``earlier`` and ``later`` must be on the same basis (both raw or both
adjusted); mixing them is the caller's responsibility. A date present in both
fetches is ``REVISED`` when any of Open, High, Low, Close, Volume differs by
more than ``revision_tolerance`` (relative to the earlier value; 0.0 means
exact equality). NaN equals NaN; NaN against a number is a change. Dates
present in only one fetch are not reported. Inputs are not modified.
"""

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from screener.data.split_adjuster import BAR_COLUMNS
from screener.domain.enums import BarQuality


class RevisionCheckError(ValueError):
    """Base class for explicit revision-check errors."""


class MissingRevisionColumnsError(RevisionCheckError):
    def __init__(self, which: str, missing: list[str]) -> None:
        super().__init__(f"{which} fetch is missing columns {missing}")


class InvalidRevisionIndexError(RevisionCheckError):
    def __init__(self, which: str, reason: str) -> None:
        super().__init__(f"{which} fetch index {reason}")


@dataclass(frozen=True)
class RevisionConfig:
    revision_tolerance: float = 0.0

    def __post_init__(self) -> None:
        tol = self.revision_tolerance
        if (
            isinstance(tol, bool)
            or not isinstance(tol, (int, float))
            or not np.isfinite(tol)
            or tol < 0
        ):
            raise ValueError(f"revision_tolerance must be a number >= 0, got {tol!r}")


@dataclass(frozen=True)
class ColumnChange:
    column: str
    old: float
    new: float


@dataclass(frozen=True)
class RevisedBar:
    day: date
    changes: tuple[ColumnChange, ...]
    status: BarQuality = BarQuality.REVISED

    @property
    def changed_columns(self) -> tuple[str, ...]:
        return tuple(c.column for c in self.changes)


class RevisionChecker:
    def __init__(self, config: RevisionConfig | None = None) -> None:
        self._tolerance = (config or RevisionConfig()).revision_tolerance

    def check(self, earlier: pd.DataFrame, later: pd.DataFrame) -> list[RevisedBar]:
        if len(earlier) == 0 or len(later) == 0:
            return []
        self._validate("earlier", earlier)
        self._validate("later", later)
        old_rows = self._values(earlier)
        revised = []
        for day, new_row in self._values(later).items():
            if day not in old_rows:
                continue
            changes = tuple(
                ColumnChange(column, old, new)
                for column, old, new in zip(
                    BAR_COLUMNS, old_rows[day], new_row, strict=True
                )
                if self._changed(old, new)
            )
            if changes:
                revised.append(RevisedBar(day, changes))
        return revised

    def _changed(self, old: float, new: float) -> bool:
        if np.isnan(old) or np.isnan(new):
            return not (np.isnan(old) and np.isnan(new))
        return bool(abs(new - old) > self._tolerance * abs(old))

    @staticmethod
    def _values(frame: pd.DataFrame) -> dict[date, tuple[float, ...]]:
        numeric = frame[BAR_COLUMNS].apply(pd.to_numeric, errors="coerce")
        return {
            ts.date(): tuple(row)
            for ts, row in zip(
                frame.index, numeric.to_numpy(dtype="float64"), strict=True
            )
        }

    @staticmethod
    def _validate(which: str, frame: pd.DataFrame) -> None:
        missing = [c for c in BAR_COLUMNS if c not in frame.columns]
        if missing:
            raise MissingRevisionColumnsError(which, missing)
        if not isinstance(frame.index, pd.DatetimeIndex):
            raise InvalidRevisionIndexError(which, "is not a DatetimeIndex")
        if not frame.index.is_unique:
            raise InvalidRevisionIndexError(which, "has duplicate dates")
