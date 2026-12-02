"""Company classification table: GICS sector and industry per ticker over time.

Pieces are kept apart: ``SCHEMA`` (names and dtypes, declared once),
``ClassificationValidator`` (row rules), ``ClassificationStore`` (the Parquet
table, atomic write, ``ingested_at`` passed in) and ``ClassificationLookup``
(as-of lookup returning a typed result, never raising for a miss).
The validity-range helpers at the bottom are shared with ``gics_etf_mapping``.
"""

import os
import tempfile
from collections.abc import Hashable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from pathlib import Path

import pandas as pd

SCHEMA: dict[str, str] = {
    "ticker": "string",
    "gics_sector": "string",
    "gics_industry": "string",
    "valid_from": "object",  # datetime.date
    "valid_to": "object",  # datetime.date or None (open-ended)
    "current_only": "bool",
    "source": "string",
    "version": "string",
    "ingested_at": "datetime64[us, UTC]",
}
COLUMNS = list(SCHEMA)
DATE_COLUMNS = ("valid_from", "valid_to")


class ClassificationError(Exception):
    """Base class for explicit classification-table errors."""


class SchemaError(ClassificationError):
    def __init__(self, column: str, detail: str) -> None:
        super().__init__(f"column {column!r}: {detail}")


class InvalidRangeError(ClassificationError):
    def __init__(self, key: Hashable, valid_from: object, valid_to: object) -> None:
        super().__init__(
            f"{key}: valid_from {valid_from} must be before valid_to {valid_to}"
        )


class OverlappingRangeError(ClassificationError):
    def __init__(self, key: Hashable) -> None:
        super().__init__(f"{key}: overlapping validity ranges")


class CurrentOnlyHistoryError(ClassificationError):
    def __init__(self, key: Hashable, valid_from: date, ingest_date: date) -> None:
        super().__init__(
            f"{key}: current_only row has valid_from {valid_from} earlier "
            f"than ingest date {ingest_date} (implies history we do not have)"
        )


class LookupStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class UnavailableReason(StrEnum):
    NO_INDUSTRY_ETF = "no_industry_etf"
    UNKNOWN_NAME = "unknown_name"
    NOT_VALID_ON_DATE = "not_valid_on_date"


@dataclass(frozen=True)
class ClassificationRow:
    ticker: str
    gics_sector: str
    gics_industry: str
    valid_from: date
    valid_to: date | None
    current_only: bool
    source: str
    version: str

    @property
    def key(self) -> str:
        return self.ticker


@dataclass(frozen=True)
class ClassificationResult:
    status: LookupStatus
    gics_sector: str | None = None
    gics_industry: str | None = None
    version: str | None = None
    reason: UnavailableReason | None = None


def empty_table() -> pd.DataFrame:
    """Empty table with the full schema and dtypes."""
    return pd.DataFrame({c: pd.Series([], dtype=dtype) for c, dtype in SCHEMA.items()})[
        COLUMNS
    ]


# --- shared validity-range helpers -------------------------------------------


def covers(valid_from: date, valid_to: date | None, on: date) -> bool:
    """``valid_from`` inclusive, ``valid_to`` exclusive, ``None`` open-ended."""
    return valid_from <= on and (valid_to is None or on < valid_to)


def check_range(key: Hashable, valid_from: date, valid_to: date | None) -> None:
    if valid_to is not None and valid_from >= valid_to:
        raise InvalidRangeError(key, valid_from, valid_to)


def check_no_overlap(ranges: Iterable[tuple[Hashable, date, date | None]]) -> None:
    """Reject two ranges of one key that share a day. Touching ranges pass."""
    by_key: dict[Hashable, list[tuple[date, date | None]]] = {}
    for key, start, end in ranges:
        by_key.setdefault(key, []).append((start, end))
    for key, spans in by_key.items():
        spans.sort(key=lambda span: span[0])
        for (_, prev_end), (next_start, _) in pairwise(spans):
            if prev_end is None or next_start < prev_end:
                raise OverlappingRangeError(key)


def check_schema(frame: pd.DataFrame) -> pd.DataFrame:
    """Raise ``SchemaError`` naming the first missing or wrongly typed column."""
    return check_columns(frame, SCHEMA)


def check_columns(frame: pd.DataFrame, schema: dict[str, str]) -> pd.DataFrame:
    for column, dtype in schema.items():
        if column not in frame.columns:
            raise SchemaError(column, "missing")
        actual = frame[column]
        if column in DATE_COLUMNS:
            for value in actual:
                if value is None or value is pd.NaT:
                    if column == "valid_from":
                        raise SchemaError(column, "null value not allowed")
                    continue
                if isinstance(value, datetime) or not isinstance(value, date):
                    raise SchemaError(column, f"expected date, got {value!r}")
        elif str(actual.dtype) != dtype:
            raise SchemaError(column, f"expected dtype {dtype}, got {actual.dtype}")
    return frame[list(schema)]


def write_parquet_atomic(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    os.close(handle)
    try:
        frame.to_parquet(temp_name, engine="pyarrow", index=False)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def require_utc(ingested_at: datetime) -> None:
    if ingested_at.tzinfo is None or ingested_at.utcoffset() != timedelta(0):
        raise ValueError("ingested_at must be timezone-aware UTC")


# --- classification ------------------------------------------------------------


class ClassificationValidator:
    """Row rules: range order, current_only history, no overlap per ticker."""

    def validate(
        self,
        stored: pd.DataFrame,
        rows: list[ClassificationRow],
        ingested_at: datetime,
    ) -> None:
        ingest_date = ingested_at.date()
        for row in rows:
            check_range(row.key, row.valid_from, row.valid_to)
            if row.current_only and row.valid_from < ingest_date:
                raise CurrentOnlyHistoryError(row.key, row.valid_from, ingest_date)
        ranges = [
            (r.ticker, r.valid_from, None if pd.isna(r.valid_to) else r.valid_to)
            for r in stored.itertuples(index=False)
        ]
        ranges += [(r.key, r.valid_from, r.valid_to) for r in rows]
        check_no_overlap(ranges)


class ClassificationStore:
    """The classification Parquet table. The path is injected."""

    def __init__(
        self, path: Path, validator: ClassificationValidator | None = None
    ) -> None:
        self._path = path
        self._validator = validator or ClassificationValidator()

    def read(self) -> pd.DataFrame:
        if not self._path.exists():
            return empty_table()
        frame = pd.read_parquet(self._path, engine="pyarrow")
        frame = frame.astype({c: "object" for c in DATE_COLUMNS if c in frame.columns})
        for column in DATE_COLUMNS:
            if column in frame.columns:
                frame[column] = [
                    None if pd.isna(v) else (v.date() if isinstance(v, datetime) else v)
                    for v in frame[column]
                ]
        return check_schema(frame)

    def append(self, rows: list[ClassificationRow], ingested_at: datetime) -> None:
        """Validate then add rows; nothing is written if any row is rejected."""
        require_utc(ingested_at)
        table = self.read()
        self._validator.validate(table, rows, ingested_at)
        added = pd.DataFrame(
            [{**vars(r), "ingested_at": ingested_at} for r in rows],
            columns=COLUMNS,
        )
        merged = pd.concat([table, added], ignore_index=True)
        merged = merged.sort_values(["ticker", "valid_from"], kind="stable")
        self._write(merged.reset_index(drop=True))

    def _write(self, frame: pd.DataFrame) -> None:
        out = frame.copy()
        for column, dtype in SCHEMA.items():
            if column == "ingested_at":
                out[column] = pd.to_datetime(out[column], utc=True).astype(dtype)
            elif column not in DATE_COLUMNS:
                out[column] = out[column].astype(dtype)
        write_parquet_atomic(out[COLUMNS], self._path)


class ClassificationLookup:
    """As-of lookup over a classification table; a miss is a result, not an error."""

    def __init__(self, table: pd.DataFrame) -> None:
        self._table = table

    def as_of(self, ticker: str, on: date) -> ClassificationResult:
        for row in self._table.itertuples(index=False):
            valid_to = None if pd.isna(row.valid_to) else row.valid_to
            if row.ticker == ticker and covers(row.valid_from, valid_to, on):
                return ClassificationResult(
                    LookupStatus.AVAILABLE,
                    gics_sector=row.gics_sector,
                    gics_industry=row.gics_industry,
                    version=row.version,
                )
        known = bool((self._table["ticker"] == ticker).any())
        reason = (
            UnavailableReason.NOT_VALID_ON_DATE
            if known
            else UnavailableReason.UNKNOWN_NAME
        )
        return ClassificationResult(LookupStatus.UNAVAILABLE, reason=reason)
