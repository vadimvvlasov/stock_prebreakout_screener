"""Diff of two parsed symbol-directory snapshots.

``diff_snapshots`` is pure logic (no I/O); ``write_diff`` writes the result.
Snapshots are DataFrames built by ``listings_to_frame`` (one row per listing).
"""

import json
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any

import pandas as pd

KEY_COLUMN = "symbol"

# Fields whose difference makes a row ``changed``. Data, not algorithm.
COMPARED_FIELDS: tuple[str, ...] = (
    "name",
    "venue",
    "etf",
    "test_issue",
    "market_category",
    "financial_status",
)

# Fields whose equality pairs a removed and an added symbol as a rename.
RENAME_KEY_FIELD = "name"

DIFF_DTYPES: Mapping[str, str] = {
    "symbol": "string",
    "status": "string",
    "name": "string",
    "old_symbol": "string",
    "new_symbol": "string",
    "changed_fields": "string",
    "old_values": "string",
    "new_values": "string",
}
DIFF_COLUMNS: tuple[str, ...] = tuple(DIFF_DTYPES)


class DiffStatus(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    RENAMED = "renamed"
    CHANGED = "changed"
    UNCHANGED = "unchanged"


STATUS_ORDER: tuple[DiffStatus, ...] = tuple(DiffStatus)


def _validate(frame: pd.DataFrame, label: str, fields: Sequence[str]) -> None:
    required = (KEY_COLUMN, *fields)
    for column in required:
        if column not in frame.columns:
            raise ValueError(f"{label} snapshot is missing required column: {column}")
    duplicated = frame.loc[frame[KEY_COLUMN].duplicated(keep=False), KEY_COLUMN]
    if not duplicated.empty:
        symbols = sorted(set(duplicated.astype(str)))
        raise ValueError(f"{label} snapshot has duplicate symbols: {symbols}")


def _plain(value: Any) -> Any:
    return (
        None if pd.isna(value) else (value.item() if hasattr(value, "item") else value)
    )


def _records(frame: pd.DataFrame, fields: Sequence[str]) -> dict[str, dict[str, Any]]:
    return {
        str(row[KEY_COLUMN]): {name: _plain(row[name]) for name in fields}
        for _, row in frame.iterrows()
    }


def _row(status: DiffStatus, symbol: str, name: Any, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = dict.fromkeys(DIFF_COLUMNS)
    row.update(symbol=symbol, status=status.value, name=name, **extra)
    return row


def _json(values: Mapping[str, Any]) -> str:
    return json.dumps(values, sort_keys=True)


def _pair_renames(
    removed: Mapping[str, Mapping[str, Any]],
    added: Mapping[str, Mapping[str, Any]],
) -> dict[str, str]:
    """Map old symbol to new symbol where a name is held by exactly one of each."""
    removed_by_name: dict[Any, list[str]] = {}
    added_by_name: dict[Any, list[str]] = {}
    for symbols, target in ((removed, removed_by_name), (added, added_by_name)):
        for symbol, record in symbols.items():
            name = record[RENAME_KEY_FIELD]
            if name is not None:
                target.setdefault(name, []).append(symbol)
    return {
        old[0]: added_by_name[name][0]
        for name, old in removed_by_name.items()
        if len(old) == 1 and len(added_by_name.get(name, [])) == 1
    }


def diff_snapshots(
    previous: pd.DataFrame,
    current: pd.DataFrame,
    compared_fields: Sequence[str] = COMPARED_FIELDS,
) -> pd.DataFrame:
    """Classify every instrument as added, removed, renamed, changed or unchanged."""
    fields = tuple(dict.fromkeys((*compared_fields, RENAME_KEY_FIELD)))
    _validate(previous, "previous", fields)
    _validate(current, "current", fields)
    old = _records(previous, fields)
    new = _records(current, fields)

    rows: list[dict[str, Any]] = []
    for symbol in old.keys() & new.keys():
        differing = [f for f in compared_fields if old[symbol][f] != new[symbol][f]]
        if differing:
            rows.append(
                _row(
                    DiffStatus.CHANGED,
                    symbol,
                    new[symbol]["name"],
                    changed_fields=",".join(differing),
                    old_values=_json({f: old[symbol][f] for f in differing}),
                    new_values=_json({f: new[symbol][f] for f in differing}),
                )
            )
        else:
            rows.append(_row(DiffStatus.UNCHANGED, symbol, new[symbol]["name"]))

    removed = {s: old[s] for s in old.keys() - new.keys()}
    added = {s: new[s] for s in new.keys() - old.keys()}
    renames = _pair_renames(removed, added)
    for old_symbol, new_symbol in renames.items():
        rows.append(
            _row(
                DiffStatus.RENAMED,
                new_symbol,
                added[new_symbol]["name"],
                old_symbol=old_symbol,
                new_symbol=new_symbol,
            )
        )
    renamed_new = set(renames.values())
    for symbol, record in removed.items():
        if symbol not in renames:
            rows.append(_row(DiffStatus.REMOVED, symbol, record["name"]))
    for symbol, record in added.items():
        if symbol not in renamed_new:
            rows.append(_row(DiffStatus.ADDED, symbol, record["name"]))

    return _to_frame(rows)


def _to_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    rank = {status.value: i for i, status in enumerate(STATUS_ORDER)}
    rows.sort(key=lambda r: (rank[r["status"]], r["symbol"]))
    columns = {
        name: pd.Series(
            [row[name] for row in rows],
            dtype=dtype,
            index=pd.RangeIndex(len(rows)),
        )
        for name, dtype in DIFF_DTYPES.items()
    }
    return pd.DataFrame(columns, index=pd.RangeIndex(len(rows)))


def summarize_diff(
    diff: pd.DataFrame,
    previous_file_creation_time: str | None,
    current_file_creation_time: str | None,
) -> dict[str, Any]:
    counts = {s.value: int((diff["status"] == s.value).sum()) for s in STATUS_ORDER}
    return {
        **counts,
        "previous_row_count": counts["unchanged"]
        + counts["changed"]
        + counts["renamed"]
        + counts["removed"],
        "current_row_count": counts["unchanged"]
        + counts["changed"]
        + counts["renamed"]
        + counts["added"],
        "previous_file_creation_time": previous_file_creation_time,
        "current_file_creation_time": current_file_creation_time,
    }


def write_diff(
    diff: pd.DataFrame,
    directory: Path,
    previous_file_creation_time: str | None,
    current_file_creation_time: str | None,
) -> None:
    """Write ``diff.parquet`` and ``summary.json``; never overwrite."""
    directory = Path(directory)
    diff_path = directory / "diff.parquet"
    summary_path = directory / "summary.json"
    for path in (diff_path, summary_path):
        if path.exists():
            raise FileExistsError(f"refusing to overwrite {path}")
    directory.mkdir(parents=True, exist_ok=True)
    summary = summarize_diff(
        diff, previous_file_creation_time, current_file_creation_time
    )
    diff.to_parquet(diff_path, index=False)
    summary_path.write_text(
        json.dumps(summary, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
