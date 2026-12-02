"""Daily universe snapshot job: download, parse, classify, store and diff.

Orchestration only. Downloading, parsing, eligibility and diffing live in their
own modules and are used as they are. A parsed snapshot is built in a hidden
temporary directory and renamed into place, so a directory with a timestamp
name is always complete and a crash never leaves a "previous" snapshot behind.
"""

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from screener.universe.dataframes import (
    eligibility_to_frame,
    listings_to_frame,
    review_rows_to_frame,
)
from screener.universe.eligibility import EligibilityDecision, classify_listings
from screener.universe.nasdaq_trader import (
    Listing,
    ParseResult,
    parse_nasdaq_listed,
    parse_other_listed,
)
from screener.universe.nasdaq_trader_download import (
    FILE_NAMES,
    Clock,
    HttpClient,
    SnapshotExistsError,
    download_nasdaq_trader,
    snapshot_dir_name,
)
from screener.universe.snapshot_diff import (
    STATUS_ORDER,
    diff_snapshots,
    write_diff,
)

DEFAULT_PARSED_ROOT = Path("data/universe")
SNAPSHOT_FILE = "snapshot.json"
DIFF_DIR = "diff"

_NAME_PATTERN = re.compile(r"\d{8}T\d{6}Z")
_PARSERS = {
    "nasdaqlisted.txt": parse_nasdaq_listed,
    "otherlisted.txt": parse_other_listed,
}


class SnapshotJobError(Exception):
    """The snapshot cannot be produced; the message is the reason."""


@dataclass(frozen=True)
class SnapshotJobResult:
    name: str
    raw_directory: Path
    parsed_directory: Path
    decision_counts: dict[str, int]
    diff_summary: dict[str, Any] | None
    previous_name: str | None


def _decode(raw_directory: Path, file_name: str) -> str:
    try:
        return (raw_directory / file_name).read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise SnapshotJobError(f"{file_name} is not valid UTF-8: {error}") from error


def _parse_files(raw_directory: Path) -> dict[str, ParseResult]:
    results: dict[str, ParseResult] = {}
    for file_name in FILE_NAMES:
        try:
            results[file_name] = _PARSERS[file_name](_decode(raw_directory, file_name))
        except ValueError as error:
            raise SnapshotJobError(f"{file_name}: {error}") from error
    return results


def _combined_listings(results: dict[str, ParseResult]) -> tuple[Listing, ...]:
    listings = tuple(item for r in results.values() for item in r.listings)
    if not listings:
        raise SnapshotJobError("no listings after parsing")
    seen: set[str] = set()
    duplicated: set[str] = set()
    for listing in listings:
        (duplicated if listing.symbol in seen else seen).add(listing.symbol)
    if duplicated:
        raise SnapshotJobError(
            f"symbols present in more than one file: {sorted(duplicated)}"
        )
    return listings


def _creation_times(results: dict[str, ParseResult]) -> dict[str, str]:
    return {name: result.file_creation_time for name, result in results.items()}


def _creation_label(times: dict[str, str]) -> str:
    return "; ".join(f"{name}={time}" for name, time in times.items())


def _decision_counts(eligibility: tuple) -> dict[str, int]:
    counts = {decision.value: 0 for decision in EligibilityDecision}
    for result in eligibility:
        counts[result.decision.value] += 1
    return counts


def find_previous_snapshot(parsed_root: Path, name: str) -> Path | None:
    """Latest completed parsed directory strictly earlier than ``name``."""
    if not parsed_root.is_dir():
        return None
    candidates = sorted(
        path.name
        for path in parsed_root.iterdir()
        if _NAME_PATTERN.fullmatch(path.name)
        and path.name < name
        and (path / SNAPSHOT_FILE).is_file()
    )
    return parsed_root / candidates[-1] if candidates else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def _build(
    directory: Path,
    results: dict[str, ParseResult],
    listings: tuple[Listing, ...],
    raw_name: str,
    previous: Path | None,
) -> tuple[dict[str, int], dict[str, Any] | None]:
    eligibility = classify_listings(listings)
    review = tuple(row for r in results.values() for row in r.needs_review)
    current = listings_to_frame(listings)
    directory.mkdir()
    current.to_parquet(directory / "listings.parquet", index=False)
    eligibility_to_frame(eligibility).to_parquet(
        directory / "eligibility.parquet", index=False
    )
    review_rows_to_frame(review).to_parquet(
        directory / "needs_review.parquet", index=False
    )
    times = _creation_times(results)
    counts = _decision_counts(eligibility)
    summary = None
    if previous is not None:
        previous_times = json.loads((previous / SNAPSHOT_FILE).read_text("utf-8"))[
            "file_creation_time"
        ]
        diff = diff_snapshots(pd.read_parquet(previous / "listings.parquet"), current)
        write_diff(
            diff,
            directory / DIFF_DIR,
            _creation_label(previous_times),
            _creation_label(times),
        )
        summary = json.loads((directory / DIFF_DIR / "summary.json").read_text("utf-8"))
    _write_json(
        directory / SNAPSHOT_FILE,
        {
            "file_creation_time": times,
            "decision_counts": counts,
            "raw_directory": raw_name,
        },
    )
    return counts, summary


def run_universe_snapshot(
    client: HttpClient,
    clock: Clock,
    raw_root: Path,
    parsed_root: Path = DEFAULT_PARSED_ROOT,
) -> SnapshotJobResult:
    """Run one snapshot. Raises ``SnapshotJobError`` or a download/parse error.

    The raw download stays on disk when a later step fails (provenance); the
    parsed directory only appears once complete.
    """
    moment = clock()
    name = snapshot_dir_name(moment)
    final = parsed_root / name
    if final.exists():
        raise SnapshotExistsError(final)

    raw_directory = download_nasdaq_trader(client, lambda: moment, raw_root)
    results = _parse_files(raw_directory)
    listings = _combined_listings(results)
    previous = find_previous_snapshot(parsed_root, name)

    parsed_root.mkdir(parents=True, exist_ok=True)
    temporary = parsed_root / f".tmp-{name}"
    shutil.rmtree(temporary, ignore_errors=True)
    try:
        counts, summary = _build(
            temporary, results, listings, raw_directory.name, previous
        )
        temporary.rename(final)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return SnapshotJobResult(
        name,
        raw_directory,
        final,
        counts,
        summary,
        previous.name if previous else None,
    )


def format_diff_counts(summary: dict[str, Any]) -> str:
    return ", ".join(
        f"{status.value}={summary[status.value]}" for status in STATUS_ORDER
    )
