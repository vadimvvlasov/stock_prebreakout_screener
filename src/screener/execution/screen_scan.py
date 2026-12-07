"""Daily scanner service (#57): snapshot to candidate rows, written to a directory.

Steps, in order:

1. ``load_panel`` (verified, ``split_adjusted``) and ``resample_weekly`` with
   ``as_of`` = the last daily date. The decision date is the last session of the
   panel; the command never uses a later date. ``as_of`` (library use only, the
   CLI has no such option) cuts the daily panel first, so nothing after it is read.
2. ``candidate_states_from_panel`` (#181), the entry point ``run_backtest``
   calls, with the sources of the injected engine factory (``screen_wiring``).
3. One row per evaluated ticker (``candidate_rows``), sorted, counts per state.
4. Only after everything succeeded: ``candidates.parquet`` and ``screen.json``
   under the output directory. A failure writes nothing.

Evaluated tickers are the panel tickers that are not a benchmark ETF of any
panel ticker (SPY and the sector / industry ETFs are data, not candidates).

``screen.json`` carries ``snapshot_id``, ``snapshot_hash``, ``as_of_date``,
``data_through``, ``rule_version``, ``pit_labels``, ``data_kind`` and the state
counts, and no clock value. ``data_kind`` is ``synthetic`` when the manifest's
provider name is ``synthetic`` (what the synthetic generator's snapshots
carry), else ``market``. PIT labels come from ``compute_pit_labels`` with the
only facts a manifest holds: the universe is a current list, classification is
unknown, prices are complete when no symbol failed and every symbol has all
its expected sessions.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from screener.calendars import NyseCalendar
from screener.calendars.protocol import CalendarRangeError, TradingCalendar
from screener.data.panel_loader import Panel, load_panel
from screener.data.snapshot_freeze import MANIFEST_NAME, SnapshotError
from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode
from screener.domain.pit_coverage import (
    ClassificationSource,
    PitCoverageInputs,
    UniverseSource,
    compute_pit_labels,
)
from screener.execution.candidate_rows import (
    CANDIDATE_STATES,
    NOT_CANDIDATE,
    build_row,
    sort_rows,
)
from screener.execution.candidates_table import write_candidates, write_screen_json
from screener.execution.screen_wiring import RULE_VERSION, ScreenServices
from screener.features.benchmark_resolver import ReasonSource
from screener.filters.candidate_state_panel import candidate_states_from_panel

SYNTHETIC_PROVIDER = "synthetic"
FIELDS = ("open", "high", "low", "close", "volume")


class ScreenError(Exception):
    """The scan cannot run; the message is the reason shown to the user."""


@dataclass(frozen=True)
class ScreenResult:
    summary: dict[str, Any]
    rows: tuple[dict[str, Any], ...]
    classification_unavailable: int

    @property
    def counts(self) -> dict[str, int]:
        return self.summary["counts"]


def cut_panel(daily: Panel, as_of: dt.date) -> Panel:
    """Daily panel with the dates ``<= as_of`` only."""
    n = sum(1 for day in daily.dates if day <= as_of)
    if n == 0 or daily.dates[n - 1] != as_of:
        raise ScreenError(f"as_of {as_of} is not a session of the panel")
    return dataclasses.replace(
        daily,
        dates=daily.dates[:n],
        **{name: getattr(daily, name)[:, :n] for name in FIELDS},
    )


def _provenance(snapshot_dir: Path) -> tuple[str, list[str]]:
    """``(data_kind, pit_labels)`` from the manifest of a verified snapshot."""
    manifest = json.loads((snapshot_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    provider = (manifest.get("provider") or {}).get("name")
    coverage = manifest.get("coverage") or []
    complete = not manifest.get("failed_symbols") and all(
        entry.get("present_sessions") == entry.get("expected_sessions")
        for entry in coverage
    )
    labels = compute_pit_labels(
        PitCoverageInputs(
            UniverseSource.CURRENT_LIST, complete, ClassificationSource.UNKNOWN
        )
    )
    kind = "synthetic" if provider == SYNTHETIC_PROVIDER else "market"
    return kind, [label.value for label in labels]


def _no_symbols(snapshot_dir: Path) -> bool:
    """True when a readable manifest lists no symbol (other errors surface later)."""
    try:
        manifest = json.loads(
            (snapshot_dir / MANIFEST_NAME).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("coverage") == []


def scan_panel(
    daily: Panel,
    calendar: TradingCalendar,
    services: ScreenServices,
    *,
    data_kind: str = "market",
    pit_labels: list[str] | None = None,
    as_of: dt.date | None = None,
) -> ScreenResult:
    """Run the engine on the panel and arrange the rows of its last session."""
    data_through = daily.dates[-1] if daily.dates else None
    if as_of is not None:
        daily = cut_panel(daily, as_of)
    if not daily.tickers or not daily.dates:
        raise ScreenError("snapshot has no tickers")
    on = daily.dates[-1]
    weekly = resample_weekly(daily, calendar, on)
    resolver = services.resolver()
    resolutions = {t: resolver.resolve(t, on) for t in daily.tickers}
    etfs = {
        b.etf_ticker
        for resolution in resolutions.values()
        for b in resolution.benchmarks.values()
        if b.etf_ticker is not None
    }
    evaluated = [t for t in daily.tickers if t not in etfs]
    if not evaluated:
        raise ScreenError("snapshot has no tickers")
    engine = services.engine(weekly, daily, resolver)
    states = candidate_states_from_panel(
        weekly,
        daily,
        engine.week_source,
        outperformance=engine.outperformance,
        corrections=engine.corrections,
    )
    rows = sort_rows(
        [
            build_row(
                states,
                daily,
                resolutions[t],
                services.classification.as_of(t, on),
                services.listings.listing(t),
                t,
            )
            for t in evaluated
        ]
    )
    counts = Counter(row["state"] for row in rows)
    unavailable = sum(
        1
        for t in evaluated
        if resolutions[t].benchmarks["sector"].reason_source
        is ReasonSource.CLASSIFICATION
    )
    summary = {
        "snapshot_id": daily.snapshot_id,
        "snapshot_hash": daily.snapshot_hash,
        "as_of_date": on.isoformat(),
        "data_through": (data_through or on).isoformat(),
        "rule_version": RULE_VERSION,
        "pit_labels": pit_labels or [],
        "data_kind": data_kind,
        "counts": {
            **{state: counts.get(state, 0) for state in CANDIDATE_STATES},
            NOT_CANDIDATE: counts.get(NOT_CANDIDATE, 0),
        },
        "evaluated": len(rows),
    }
    return ScreenResult(summary, tuple(rows), unavailable)


def screen_snapshot(
    snapshot_dir: Path,
    services: ScreenServices,
    calendar: TradingCalendar | None = None,
) -> ScreenResult:
    """Load the frozen snapshot and scan its last session. Writes nothing."""
    if not snapshot_dir.is_dir():
        raise ScreenError(
            f"snapshot {snapshot_dir.name} not found in {snapshot_dir.parent}"
        )
    calendar = calendar or NyseCalendar()
    if _no_symbols(snapshot_dir):
        raise ScreenError("snapshot has no tickers")
    try:
        daily = load_panel(snapshot_dir, AdjustmentMode.SPLIT_ADJUSTED, calendar)
        kind, labels = _provenance(snapshot_dir)
        return scan_panel(daily, calendar, services, data_kind=kind, pit_labels=labels)
    except (SnapshotError, CalendarRangeError) as error:
        raise ScreenError(str(error)) from error


def write_screen(result: ScreenResult, output_dir: Path) -> None:
    """Write ``candidates.parquet`` and ``screen.json`` under ``output_dir``."""
    write_candidates(result.rows, output_dir)
    write_screen_json(result.summary, output_dir)


def format_header(result: ScreenResult) -> str:
    s = result.summary
    c = result.counts
    parts = [
        f"snapshot {s['snapshot_id']}",
        f"as_of {s['as_of_date']}",
        *[f"{state} {c[state]}" for state in CANDIDATE_STATES],
        f"evaluated {s['evaluated']}",
        f"classification_unavailable {result.classification_unavailable}",
    ]
    if s["data_kind"] == "synthetic":
        parts.append("synthetic")
    return " | ".join(parts)


def format_lines(result: ScreenResult) -> list[str]:
    lines = []
    for row in result.rows:
        if row["state"] == NOT_CANDIDATE:
            continue
        score = row["score_total"]
        lines.append(
            f"{row['ticker']} {row['state']} score {score:.1f} "
            f"close {row['close']:.2f} resistance {row['resistance']:.2f}"
        )
    return lines
