"""GICS sector/industry to ETF mapping: versioned table with validity ranges.

Pieces: ``MappingSeedLoader`` (CSV seed to rows, version checks),
``MappingValidator`` (row rules), ``MappingStore`` (Parquet table, atomic write)
and ``EtfLookup`` (exact, as-of lookup returning a typed result; no fuzzy
matching, no fallback from industry to sector).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path

import pandas as pd

from screener.data.classification import (
    DATE_COLUMNS,
    ClassificationError,
    LookupStatus,
    UnavailableReason,
    check_columns,
    check_no_overlap,
    check_range,
    covers,
    require_utc,
    write_parquet_atomic,
)

SCHEMA: dict[str, str] = {
    "gics_level": "string",
    "gics_name": "string",
    "etf_ticker": "string",
    "valid_from": "object",
    "valid_to": "object",
    "source": "string",
    "version": "string",
    "ingested_at": "datetime64[us, UTC]",
}
COLUMNS = list(SCHEMA)
SEED_COLUMNS = [c for c in COLUMNS if c != "ingested_at"]
SEED_PATH = Path(__file__).parent / "reference" / "gics_etf_mapping_seed.csv"


class GicsLevel(StrEnum):
    SECTOR = "sector"
    INDUSTRY = "industry"


class MappingError(ClassificationError):
    """Base class for mapping-table errors."""


class SeedVersionError(MappingError):
    pass


class InvalidMappingRowError(MappingError):
    pass


@dataclass(frozen=True)
class MappingRow:
    gics_level: GicsLevel
    gics_name: str
    etf_ticker: str
    valid_from: date
    valid_to: date | None
    source: str
    version: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.gics_level.value, self.gics_name)


@dataclass(frozen=True)
class EtfResult:
    status: LookupStatus
    etf_ticker: str | None = None
    version: str | None = None
    reason: UnavailableReason | None = None


def empty_table() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series([], dtype=dtype) for c, dtype in SCHEMA.items()})[
        COLUMNS
    ]


class MappingSeedLoader:
    """Reads the seed CSV; refuses an empty or mixed version."""

    def load(self, path: Path | None = None) -> list[MappingRow]:
        frame = pd.read_csv(
            path or SEED_PATH,
            dtype=str,
            keep_default_na=False,
        )
        missing = [c for c in SEED_COLUMNS if c not in frame.columns]
        if missing:
            raise MappingError(f"seed file is missing column {missing[0]!r}")
        versions = set(frame["version"])
        if (
            len(versions) != 1
            or "" in versions
            or any(v != v.strip() for v in versions)
        ):
            raise SeedVersionError(
                f"seed file needs one non-empty version, got {sorted(versions)}"
            )
        return [self._row(r) for r in frame.to_dict("records")]

    @staticmethod
    def _row(record: dict[str, str]) -> MappingRow:
        for column in ("gics_name", "etf_ticker", "source"):
            if not record[column].strip():
                raise InvalidMappingRowError(f"empty {column} in seed row {record}")
        return MappingRow(
            GicsLevel(record["gics_level"]),
            record["gics_name"],
            record["etf_ticker"],
            date.fromisoformat(record["valid_from"]),
            date.fromisoformat(record["valid_to"]) if record["valid_to"] else None,
            record["source"],
            record["version"],
        )


class MappingValidator:
    def validate(self, stored: pd.DataFrame, rows: list[MappingRow]) -> None:
        for row in rows:
            check_range(row.key, row.valid_from, row.valid_to)
        ranges = [
            (
                (r.gics_level, r.gics_name),
                r.valid_from,
                None if pd.isna(r.valid_to) else r.valid_to,
            )
            for r in stored.itertuples(index=False)
        ]
        ranges += [(r.key, r.valid_from, r.valid_to) for r in rows]
        check_no_overlap(ranges)


class MappingStore:
    def __init__(self, path: Path, validator: MappingValidator | None = None) -> None:
        self._path = path
        self._validator = validator or MappingValidator()

    def read(self) -> pd.DataFrame:
        if not self._path.exists():
            return empty_table()
        frame = pd.read_parquet(self._path, engine="pyarrow")
        for column in DATE_COLUMNS:
            if column in frame.columns:
                frame[column] = pd.Series(
                    [
                        None
                        if pd.isna(v)
                        else (v.date() if isinstance(v, datetime) else v)
                        for v in frame[column]
                    ],
                    dtype="object",
                )
        return check_columns(frame, SCHEMA)

    def append(self, rows: list[MappingRow], ingested_at: datetime) -> None:
        require_utc(ingested_at)
        table = self.read()
        self._validator.validate(table, rows)
        added = pd.DataFrame(
            [
                {
                    **{c: getattr(r, c) for c in SEED_COLUMNS},
                    "gics_level": r.gics_level.value,
                    "ingested_at": ingested_at,
                }
                for r in rows
            ],
            columns=COLUMNS,
        )
        merged = pd.concat([table, added], ignore_index=True)
        merged = merged.sort_values(
            ["gics_level", "gics_name", "valid_from"], kind="stable"
        )
        out = merged.reset_index(drop=True)
        for column, dtype in SCHEMA.items():
            if column == "ingested_at":
                out[column] = pd.to_datetime(out[column], utc=True).astype(dtype)
            elif column not in DATE_COLUMNS:
                out[column] = out[column].astype(dtype)
        write_parquet_atomic(out[COLUMNS], self._path)


class EtfLookup:
    """Exact as-of lookup. A miss is an ``unavailable`` result, never an error.

    ``known_industries`` are the industry names known to exist (for example
    from the classification table); an industry that is known but has no
    mapping row is ``no_industry_etf``, any other absent name is ``unknown_name``.
    """

    def __init__(
        self, table: pd.DataFrame, known_industries: Iterable[str] = ()
    ) -> None:
        self._table = table
        self._known_industries = frozenset(known_industries)

    def lookup(self, level: GicsLevel, name: str, on: date) -> EtfResult:
        named = self._table[
            (self._table["gics_level"] == level.value)
            & (self._table["gics_name"] == name)
        ]
        if named.empty:
            return EtfResult(LookupStatus.UNAVAILABLE, reason=self._miss(level, name))
        for row in named.itertuples(index=False):
            valid_to = None if pd.isna(row.valid_to) else row.valid_to
            if covers(row.valid_from, valid_to, on):
                return EtfResult(
                    LookupStatus.AVAILABLE,
                    etf_ticker=row.etf_ticker,
                    version=row.version,
                )
        return EtfResult(
            LookupStatus.UNAVAILABLE, reason=UnavailableReason.NOT_VALID_ON_DATE
        )

    def _miss(self, level: GicsLevel, name: str) -> UnavailableReason:
        if level is GicsLevel.INDUSTRY and name in self._known_industries:
            return UnavailableReason.NO_INDUSTRY_ETF
        return UnavailableReason.UNKNOWN_NAME
