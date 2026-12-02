"""Corporate actions store: raw yfinance frames to a normalized Parquet table.

Pieces are kept apart: ``RawSnapshotReader`` (raw Parquet + sidecar from #14),
``ActionExtractor`` (frame to events, with validation), ``CorporateActionsStore``
(the table on disk, idempotent merge, atomic write) and
``CorporateActionsIngester`` (wires them with an injected clock). This module
does not import yfinance and never touches the raw files.
"""

import json
import math
import numbers
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from screener.domain.enums import CorporateActionType

SOURCE = "yfinance"
COLUMNS = ["instrument", "ex_date", "type", "value", "source", "ingested_at"]
DIVIDENDS = "Dividends"
SPLITS = "Stock Splits"
EVENT_COLUMNS = {
    SPLITS: CorporateActionType.SPLIT,
    DIVIDENDS: CorporateActionType.DIVIDEND,
}

Clock = Callable[[], datetime]


class CorporateActionsError(Exception):
    """Base class for explicit corporate-actions errors."""


class MissingColumnsError(CorporateActionsError):
    def __init__(self, symbol: str, missing: list[str]) -> None:
        super().__init__(f"{symbol}: raw frame is missing columns {missing}")


class NotDatetimeIndexError(CorporateActionsError):
    def __init__(self, symbol: str) -> None:
        super().__init__(f"{symbol}: raw frame index is not a DatetimeIndex")


class InvalidValueError(CorporateActionsError):
    def __init__(self, symbol: str, ex_date: date, kind: str, value: object) -> None:
        super().__init__(f"{symbol} {ex_date}: invalid {kind} value {value!r}")


class DuplicateEventError(CorporateActionsError):
    def __init__(self, symbol: str, ex_date: date, kind: str) -> None:
        super().__init__(f"{symbol} {ex_date}: duplicate {kind} events on one date")


class ConflictingValueError(CorporateActionsError):
    def __init__(self, key: tuple[str, date, str], stored: object, new: object) -> None:
        instrument, ex_date, kind = key
        super().__init__(
            f"conflicting value for key ({instrument}, {ex_date}, {kind}): "
            f"stored {stored!r}, new {new!r}"
        )


class SidecarError(CorporateActionsError):
    pass


@dataclass(frozen=True)
class CorporateAction:
    instrument: str
    ex_date: date
    type: CorporateActionType
    value: float | None
    source: str = SOURCE

    @property
    def key(self) -> tuple[str, date, str]:
        return (self.instrument, self.ex_date, self.type.value)


def empty_table() -> pd.DataFrame:
    """Empty table with the full schema and dtypes."""
    return pd.DataFrame(
        {
            "instrument": pd.Series([], dtype="string"),
            "ex_date": pd.Series([], dtype="object"),
            "type": pd.Series([], dtype="string"),
            "value": pd.Series([], dtype="float64"),
            "source": pd.Series([], dtype="string"),
            "ingested_at": pd.Series([], dtype="datetime64[us, UTC]"),
        }
    )[COLUMNS]


class ActionExtractor:
    """Turns a raw yfinance-shaped frame into validated corporate actions."""

    def extract(self, symbol: str, frame: pd.DataFrame) -> list[CorporateAction]:
        if not isinstance(frame.index, pd.DatetimeIndex):
            raise NotDatetimeIndexError(symbol)
        missing = [c for c in (DIVIDENDS, SPLITS) if c not in frame.columns]
        if missing:
            raise MissingColumnsError(symbol, missing)
        actions: list[CorporateAction] = []
        seen: set[tuple[date, str]] = set()
        for column, kind in EVENT_COLUMNS.items():
            for stamp, raw in zip(frame.index, frame[column], strict=True):
                value = self._validate(symbol, stamp.date(), kind.value, raw)
                if value is None:
                    continue
                ex_date = stamp.date()  # exchange-local calendar date, no UTC shift
                if (ex_date, kind.value) in seen:
                    raise DuplicateEventError(symbol, ex_date, kind.value)
                seen.add((ex_date, kind.value))
                actions.append(CorporateAction(symbol, ex_date, kind, value))
        return actions

    @staticmethod
    def _validate(symbol: str, ex_date: date, kind: str, raw: object) -> float | None:
        if raw is None or raw is pd.NA:
            return None
        if isinstance(raw, bool) or not isinstance(raw, numbers.Real):
            raise InvalidValueError(symbol, ex_date, kind, raw)
        number = float(raw)
        if math.isnan(number):
            return None
        if math.isinf(number) or number < 0:
            raise InvalidValueError(symbol, ex_date, kind, raw)
        return None if number == 0.0 else number


class RawSnapshotReader:
    """Reads a raw ``<SYMBOL>.parquet`` and its sidecar; read-only."""

    def read(self, parquet_path: Path) -> tuple[str, pd.DataFrame]:
        sidecar_path = Path(f"{parquet_path}.json")
        try:
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SidecarError(
                f"{sidecar_path}: cannot read sidecar: {error}"
            ) from error
        symbol = sidecar.get("symbol") if isinstance(sidecar, dict) else None
        if not isinstance(symbol, str) or not symbol:
            raise SidecarError(f"{sidecar_path}: sidecar has no symbol")
        return symbol, pd.read_parquet(parquet_path, engine="pyarrow")


class CorporateActionsStore:
    """The corporate-actions Parquet table. The path is injected."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def read(self) -> pd.DataFrame:
        if not self._path.exists():
            return empty_table()
        return pd.read_parquet(self._path, engine="pyarrow")[COLUMNS]

    def upsert(self, actions: list[CorporateAction], ingested_at: datetime) -> None:
        """Add new keys; keep existing rows; raise on a differing value."""
        table = self.read()
        stored = {
            (row.instrument, row.ex_date, row.type): row.value
            for row in table.itertuples(index=False)
        }
        new_rows = []
        for action in actions:
            if action.key in stored:
                old = stored[action.key]
                if not self._same(old, action.value):
                    raise ConflictingValueError(
                        action.key, None if pd.isna(old) else old, action.value
                    )
                continue
            new_rows.append(
                {
                    "instrument": action.instrument,
                    "ex_date": action.ex_date,
                    "type": action.type.value,
                    "value": action.value,
                    "source": action.source,
                    "ingested_at": ingested_at,
                }
            )
        if not new_rows and self._path.exists():
            return
        added = self._typed(pd.DataFrame(new_rows, columns=COLUMNS))
        merged = pd.concat([table, added], ignore_index=True) if len(added) else table
        merged = merged.sort_values(
            ["instrument", "ex_date", "type"], kind="stable"
        ).reset_index(drop=True)
        self._write_atomic(self._typed(merged))

    @staticmethod
    def _same(old: object, new: float | None) -> bool:
        if pd.isna(old):
            return new is None
        return new is not None and float(old) == new  # type: ignore[arg-type]

    @staticmethod
    def _typed(frame: pd.DataFrame) -> pd.DataFrame:
        schema = empty_table().dtypes.to_dict()
        out = frame.copy()
        for column, dtype in schema.items():
            if column == "ingested_at":
                out[column] = pd.to_datetime(out[column], utc=True).astype(dtype)
            elif column != "ex_date":
                out[column] = out[column].astype(dtype)
        return out[COLUMNS]

    def _write_atomic(self, frame: pd.DataFrame) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(
            dir=self._path.parent, prefix=f".{self._path.name}.", suffix=".tmp"
        )
        os.close(handle)
        try:
            frame.to_parquet(temp_name, engine="pyarrow", index=False)
            os.replace(temp_name, self._path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise


class CorporateActionsIngester:
    def __init__(
        self,
        reader: RawSnapshotReader,
        extractor: ActionExtractor,
        store: CorporateActionsStore,
        clock: Clock,
    ) -> None:
        self._reader = reader
        self._extractor = extractor
        self._store = store
        self._clock = clock

    def ingest(self, parquet_path: Path) -> None:
        symbol, frame = self._reader.read(parquet_path)
        actions = self._extractor.extract(symbol, frame)
        self._store.upsert(actions, self._clock())
