"""Golden fixtures for base detection (#54).

Synthetic data (synthetic=True): every chart in ``tests/fixtures/golden_base``
is built by the task 5 generator (``tests/golden_base_charts.py``) and stored as
CSV next to a hand-made ``<case>.expected.json``. The test runs the real panel
screener on each chart (``frozen_boundaries_from_panel`` and
``mandatory_checks_from_panel`` with the real ``ScoredWeekSource``, the panel
outperformance and corrections sources and the real benchmark resolver, no fake
feature results) and compares check statuses and base metrics with the file.

The expectation files hold hand computations in their ``notes``; JSON has no
comments, so every expected field ``checks.<id>`` / ``metrics.<name>`` needs a
non-empty note, and a test enforces it.

Scope: the base-related checks (base_window, resistance, rising_lows,
price_position, rs_line, prior_impulse). Golden fixtures for the other checks
and candidate states are issue #208.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from screener.calendars import NyseCalendar
from screener.data.panel_loader import VALID, Panel
from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode, CheckStatus, MandatoryCheckId
from screener.features.base_freeze_panel import frozen_boundaries_from_panel
from screener.features.base_windows import DEFAULT_MAX_DEPTH, DEFAULT_MIN_WEEKS
from screener.features.benchmark_corrections_panel import PanelCorrectionsSource
from screener.features.benchmark_outperformance_panel import PanelOutperformanceSource
from screener.features.benchmark_resolver import BenchmarkResolution
from screener.features.relative_strength_line_panel import BenchmarkResolving
from screener.filters.mandatory_panel import (
    ScoredWeekSource,
    mandatory_checks_from_panel,
)
from tests.features.test_base_freeze_panel import resolver
from tests.golden_base_charts import (
    CHART_NAMES,
    FIXTURE_DIR,
    fixture_files,
    write_fixtures,
)

SYNTHETIC = True
CAL = NyseCalendar()
CHECK_IDS = tuple(check.value for check in MandatoryCheckId)
STATUSES = frozenset(status.value for status in CheckStatus)
METRIC_NAMES = (
    "window_weeks",
    "highest_high",
    "lowest_low",
    "depth",
    "resistance_level",
    "resistance_touches",
)
PRICE_TOLERANCE = 1e-6  # levels are whole numbers, rounded to 6 decimals
DEPTH_TOLERANCE = 1e-9  # depth is a ratio of two exact levels
MARKER = "# synthetic=True"
EXPECTED_SUFFIX = ".expected.json"

# case -> the one check it must fail (None: nothing fails)
FAILS_ONLY = {
    "too_deep": "base_window",
    "one_resistance_touch": "resistance",
    "falling_lows": "rising_lows",
    "rs_deteriorating": "rs_line",
    "price_lower_half": "price_position",
    "depth_above_limit": "base_window",
    "clean_base": None,
    "depth_at_limit": None,
}
# Checks that cannot be isolated: no chosen base window means the window-based
# checks are unknown whatever their own data says (ADR-016).
NEEDS_WINDOW = frozenset(
    {"prior_impulse", "resistance", "rising_lows", "price_position", "rs_line"}
)


class ExpectationError(ValueError):
    """Expectation or chart file is missing or malformed."""


# --- loading --------------------------------------------------------------------


@dataclass(frozen=True)
class Expectation:
    case: str
    chart: str
    benchmark: str
    decision_date: dt.date
    overall_mandatory_passed: bool
    checks: Mapping[str, str]
    metrics: Mapping[str, Any]
    notes: Mapping[str, str]


def _field(data: Mapping[str, Any], key: str, kind: type | tuple, where: str) -> Any:
    if key not in data:
        raise ExpectationError(f"{where}: missing field {key!r}")
    value = data[key]
    if isinstance(value, bool) and kind is not bool:
        raise ExpectationError(f"{where}: field {key!r} has the wrong type")
    if not isinstance(value, kind):
        raise ExpectationError(f"{where}: field {key!r} has the wrong type")
    return value


def load_expectation(path: Path) -> Expectation:
    """Read and validate one expectation file; any problem raises."""
    where = path.name
    if not path.is_file():
        raise ExpectationError(f"{where}: expectation file is missing")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ExpectationError(f"{where}: not valid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ExpectationError(f"{where}: top level must be an object")
    checks = _field(data, "checks", dict, where)
    metrics = _field(data, "metrics", dict, where)
    notes = _field(data, "notes", dict, where)
    if set(checks) != set(CHECK_IDS):
        raise ExpectationError(f"{where}: checks must be exactly {CHECK_IDS}")
    bad = {k: v for k, v in checks.items() if v not in STATUSES}
    if bad:
        raise ExpectationError(f"{where}: unknown status in {bad}")
    if set(metrics) != set(METRIC_NAMES):
        raise ExpectationError(f"{where}: metrics must be exactly {METRIC_NAMES}")
    wanted = {f"checks.{k}" for k in checks} | {f"metrics.{k}" for k in metrics}
    missing = sorted(k for k in wanted if not str(notes.get(k, "")).strip())
    if missing:
        raise ExpectationError(f"{where}: no hand-computation note for {missing}")
    try:
        decision = dt.date.fromisoformat(_field(data, "decision_date", str, where))
    except ValueError as exc:
        raise ExpectationError(f"{where}: bad decision_date") from exc
    return Expectation(
        case=_field(data, "case", str, where),
        chart=_field(data, "chart", str, where),
        benchmark=_field(data, "benchmark", str, where),
        decision_date=decision,
        overall_mandatory_passed=_field(data, "overall_mandatory_passed", bool, where),
        checks=checks,
        metrics=metrics,
        notes=notes,
    )


def read_bars(path: Path) -> dict[str, list[Any]]:
    """Columns of a fixture CSV; a missing synthetic marker raises."""
    if not path.is_file():
        raise ExpectationError(f"{path.name}: chart file is missing")
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != MARKER:
        raise ExpectationError(f"{path.name}: first line must be {MARKER!r}")
    columns: dict[str, list[Any]] = {
        k: [] for k in ("date", "open", "high", "low", "close", "volume")
    }
    for line in lines[2:]:
        day, *values = line.split(",")
        columns["date"].append(dt.date.fromisoformat(day))
        for key, value in zip(("open", "high", "low", "close", "volume"), values):
            columns[key].append(float(value))
    return columns


def load_panel(chart: Path, benchmark: Path) -> Panel:
    """AAA from ``chart``; SPY and XLK both from ``benchmark``."""
    stock, bench = read_bars(chart), read_bars(benchmark)
    if stock["date"] != bench["date"]:
        raise ExpectationError("stock and benchmark dates differ")

    def field(name: str) -> np.ndarray:
        return np.array([stock[name], bench[name], bench[name]], dtype=float)

    return Panel(
        tickers=("AAA", "SPY", "XLK"),
        dates=tuple(stock["date"]),
        open=field("open"),
        high=field("high"),
        low=field("low"),
        close=field("close"),
        volume=field("volume"),
        quality=np.full(field("close").shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )


# --- running the screener -------------------------------------------------------


class MemoResolver:
    """Remembers the answers of a real resolver (same answer, fewer lookups)."""

    def __init__(self, inner: BenchmarkResolving) -> None:
        self._inner = inner
        self._answers: dict[tuple[str, dt.date], BenchmarkResolution] = {}

    def resolve(self, ticker: str, on: dt.date) -> BenchmarkResolution:
        if (ticker, on) not in self._answers:
            self._answers[(ticker, on)] = self._inner.resolve(ticker, on)
        return self._answers[(ticker, on)]


def run_screener(expected: Expectation, fixture_dir: Path = FIXTURE_DIR) -> dict:
    """Run the panel screener on the chart; return checks, overall and metrics."""
    daily = load_panel(fixture_dir / expected.chart, fixture_dir / expected.benchmark)
    weekly = resample_weekly(daily, CAL, expected.decision_date)
    known = MemoResolver(resolver())
    outperformance = PanelOutperformanceSource(daily, known)
    corrections = PanelCorrectionsSource(weekly, known)
    source = ScoredWeekSource(
        weekly,
        daily,
        known,
        outperformance=outperformance,
        corrections=corrections,
    )
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    panel = mandatory_checks_from_panel(
        weekly,
        daily,
        boundaries,
        source,
        outperformance=outperformance,
        corrections=corrections,
    )
    row = weekly.tickers.index("AAA")
    day = daily.dates.index(expected.decision_date)
    result = panel.results[row, day]
    week = int(panel.boundary_week_idx[row, day])
    window = source.window_checks(weekly.week_end[week])[row]
    return {
        "checks": {c.id.value: c.status.value for c in result.checks},
        "overall_mandatory_passed": bool(result.mandatory_passed),
        "metrics": _metrics(window),
    }


def _metrics(window: Any) -> dict[str, Any]:
    """Base metrics. HH, LL and depth are those of the shortest enumerated window."""
    windows = window.base_windows
    col = list(windows.lengths).index(DEFAULT_MIN_WEEKS)
    chosen = int(window.best_window.duration_weeks[0])
    resistance = window.resistance
    return {
        "window_weeks": None if chosen < 0 else chosen,
        "highest_high": float(windows.highest_high[0, col]),
        "lowest_low": float(windows.lowest_low[0, col]),
        "depth": float(windows.depth[0, col]),
        "resistance_level": None if resistance is None else resistance.level,
        "resistance_touches": None if resistance is None else resistance.touches,
    }


# --- comparing ------------------------------------------------------------------

TOLERANCES = {
    "highest_high": PRICE_TOLERANCE,
    "lowest_low": PRICE_TOLERANCE,
    "resistance_level": PRICE_TOLERANCE,
    "depth": DEPTH_TOLERANCE,
}


def _same(name: str, want: Any, got: Any) -> bool:
    if want is None or got is None:
        return want is None and got is None
    if name in TOLERANCES:
        return math.isclose(want, got, rel_tol=0.0, abs_tol=TOLERANCES[name])
    return want == got


def differences(expected: Expectation, actual: Mapping[str, Any]) -> list[str]:
    """One line per differing field, prefixed with the fixture name."""
    found = []
    for check_id in CHECK_IDS:
        want, got = expected.checks[check_id], actual["checks"][check_id]
        if want != got:
            found.append(f"{expected.case}: checks.{check_id}: want {want}, got {got}")
    want_all = expected.overall_mandatory_passed
    got_all = actual["overall_mandatory_passed"]
    if want_all != got_all:
        found.append(
            f"{expected.case}: overall_mandatory_passed: want {want_all}, got {got_all}"
        )
    for name in METRIC_NAMES:
        want, got = expected.metrics[name], actual["metrics"][name]
        if not _same(name, want, got):
            found.append(f"{expected.case}: metrics.{name}: want {want}, got {got}")
    return found


# --- tests ----------------------------------------------------------------------


def expectation_path(case: str, directory: Path = FIXTURE_DIR) -> Path:
    return directory / f"{case}{EXPECTED_SUFFIX}"


@pytest.mark.parametrize("case", CHART_NAMES)
def test_golden_base_case_screener_matches_expectation(case):
    expected = load_expectation(expectation_path(case))  # missing/malformed fails
    assert expected.case == case
    assert differences(expected, run_screener(expected)) == []


def test_fixture_set_has_the_six_named_cases_and_a_boundary_pair():
    assert set(CHART_NAMES) >= {
        "clean_base",
        "too_deep",
        "one_resistance_touch",
        "falling_lows",
        "rs_deteriorating",
        "price_lower_half",
        "depth_at_limit",
        "depth_above_limit",
    }
    assert set(CHART_NAMES) == set(FAILS_ONLY)


@pytest.mark.parametrize(
    "path", sorted(FIXTURE_DIR.glob("*.csv")), ids=lambda p: p.name
)
def test_fixture_chart_carries_the_synthetic_marker(path):
    assert path.read_text(encoding="utf-8").splitlines()[0] == MARKER
    assert read_bars(path)["date"]


def test_fixture_charts_are_exactly_what_the_generator_builds(tmp_path):
    write_fixtures(tmp_path)
    built = {p.name: p.read_text(encoding="utf-8") for p in tmp_path.glob("*.csv")}
    stored = {p.name: p.read_text(encoding="utf-8") for p in FIXTURE_DIR.glob("*.csv")}
    assert set(built) == set(fixture_files()) == set(stored)
    assert built == stored


def test_every_chart_has_an_expectation_file_and_every_file_a_chart():
    charts = {p.stem for p in FIXTURE_DIR.glob("*.csv") if p.stem in CHART_NAMES}
    expected = {
        p.name.removesuffix(EXPECTED_SUFFIX)
        for p in FIXTURE_DIR.glob(f"*{EXPECTED_SUFFIX}")
    }
    assert charts == expected == set(CHART_NAMES)


@pytest.mark.parametrize("case", CHART_NAMES)
def test_expectation_names_its_files_and_decision_monday(case):
    expected = load_expectation(expectation_path(case))
    assert expected.chart == f"{case}.csv"
    assert (FIXTURE_DIR / expected.benchmark).is_file()
    assert expected.decision_date == dt.date(2024, 2, 5)  # Monday after week 55


def test_clean_base_expects_all_nine_checks_passed():
    expected = load_expectation(expectation_path("clean_base"))
    assert set(expected.checks.values()) == {"passed"}
    assert expected.overall_mandatory_passed is True


@pytest.mark.parametrize(("case", "failing"), sorted(FAILS_ONLY.items()))
def test_case_expects_to_fail_exactly_its_check(case, failing):
    expected = load_expectation(expectation_path(case))
    failed = {k for k, v in expected.checks.items() if v == "failed"}
    assert failed == (set() if failing is None else {failing})
    unknown = {k for k, v in expected.checks.items() if v == "unknown"}
    if failing == "base_window":
        assert unknown == NEEDS_WINDOW  # cannot be isolated, see NEEDS_WINDOW
    else:
        assert unknown == set()
    assert expected.overall_mandatory_passed is (failing is None)


@pytest.mark.parametrize("case", CHART_NAMES)
def test_no_expectation_passes_a_check_by_being_unknown(case):
    expected = load_expectation(expectation_path(case))
    if expected.overall_mandatory_passed:
        assert set(expected.checks.values()) <= {"passed", "not_applicable"}


def test_boundary_pair_expects_depth_at_and_above_the_default_limit():
    at = load_expectation(expectation_path("depth_at_limit"))
    above = load_expectation(expectation_path("depth_above_limit"))
    assert at.metrics["depth"] == DEFAULT_MAX_DEPTH
    assert at.checks["base_window"] == "passed"
    assert above.metrics["depth"] == pytest.approx(DEFAULT_MAX_DEPTH + 0.01)
    assert above.checks["base_window"] == "failed"


@pytest.mark.parametrize("case", CHART_NAMES)
def test_every_expected_value_has_a_hand_computation_note(case):
    expected = load_expectation(expectation_path(case))
    wanted = {f"checks.{k}" for k in CHECK_IDS} | {f"metrics.{k}" for k in METRIC_NAMES}
    assert wanted <= set(expected.notes)
    assert all(expected.notes[k].strip() for k in wanted)


# --- harness behaviour (tmp_path only) ---------------------------------------------


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_load_expectation_missing_file_raises(tmp_path):
    with pytest.raises(ExpectationError, match="missing"):
        load_expectation(tmp_path / "nope.expected.json")


def test_load_expectation_invalid_json_raises(tmp_path):
    path = _write(tmp_path / "x.expected.json", "{not json")
    with pytest.raises(ExpectationError, match="not valid JSON"):
        load_expectation(path)


def _good() -> dict:
    return json.loads(expectation_path("clean_base").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.pop("checks"), "missing field 'checks'"),
        (lambda d: d["checks"].pop("rs_line"), "checks must be exactly"),
        (lambda d: d["checks"].update(rs_line="maybe"), "unknown status"),
        (lambda d: d["metrics"].pop("depth"), "metrics must be exactly"),
        (lambda d: d["notes"].pop("metrics.depth"), "no hand-computation note"),
        (lambda d: d["notes"].update({"checks.rs_line": "  "}), "no hand-computation"),
        (lambda d: d.update(decision_date="05/02/2024"), "bad decision_date"),
        (lambda d: d.update(overall_mandatory_passed="yes"), "wrong type"),
    ],
)
def test_load_expectation_malformed_content_raises(tmp_path, mutate, message):
    data = _good()
    mutate(data)
    path = _write(tmp_path / "x.expected.json", json.dumps(data))
    with pytest.raises(ExpectationError, match=message):
        load_expectation(path)


def test_read_bars_without_synthetic_marker_raises(tmp_path):
    path = _write(tmp_path / "c.csv", "date,open,high,low,close,volume\n")
    with pytest.raises(ExpectationError, match="synthetic=True"):
        read_bars(path)


def test_difference_report_names_fixture_and_field():
    expected = load_expectation(expectation_path("clean_base"))
    actual = {
        "checks": {**expected.checks, "rs_line": "failed"},
        "overall_mandatory_passed": False,
        "metrics": {**expected.metrics, "depth": 0.3},
    }
    assert differences(expected, actual) == [
        "clean_base: checks.rs_line: want passed, got failed",
        "clean_base: overall_mandatory_passed: want True, got False",
        "clean_base: metrics.depth: want 0.12, got 0.3",
    ]


def test_metric_inside_tolerance_is_equal_and_outside_is_not():
    expected = load_expectation(expectation_path("clean_base"))
    actual = {
        "checks": dict(expected.checks),
        "overall_mandatory_passed": True,
        "metrics": {**expected.metrics, "depth": 0.12 + DEPTH_TOLERANCE / 2},
    }
    assert differences(expected, actual) == []
    actual["metrics"]["depth"] = 0.12 + 2 * DEPTH_TOLERANCE
    assert len(differences(expected, actual)) == 1
