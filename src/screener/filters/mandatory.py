"""Mandatory filter pipeline: nine checks per ticker and decision date (ADR-016).

The pipeline combines results that the feature modules already computed for
one ticker on one decision date. It reads no files, network or clock, does
not resample bars, does not choose the base window and recomputes no
threshold rule: pass or fail of each check comes from the feature result's own
flag (``qualified``, ``meets_minimum``, ``passed``, ``testable``). Which window,
and live or frozen boundaries (ADR-014), feed it is the caller's job.

Status principle: ``failed`` when the available input already shows a
failure; ``unknown`` when input is missing or invalid and could change the
outcome; otherwise ``passed``. ``not_applicable`` exists only for
``correction_resilience`` when no correction was testable (ADR-012).
``unknown`` counts as a failure: unknown input never passes.

Each check is a separate rule (``CheckRule``), so one rule can change without
touching the others. Thresholds in reasons come from the library constants.
Array results (``BaseWindows``, ``BestWindow``, ``PriorImpulse``) are read at
row 0: the caller passes one ticker.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

import pandas as pd

from screener.domain.enums import CheckStatus, MandatoryCheckId
from screener.features.base_windows import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_WEEKS,
    DEFAULT_MIN_WEEKS,
    UNAVAILABLE,
    BaseWindows,
)
from screener.features.benchmark_corrections import (
    DEFAULT_RATIO,
    BenchmarkCorrectionResult,
    CorrectionResult,
    CorrectionsResult,
)
from screener.features.benchmark_outperformance import (
    HORIZON_6M,
    HORIZON_12M,
    BenchmarkComparison,
    OutperformanceResult,
)
from screener.features.best_window import BestWindow
from screener.features.price_position import POSITION_LIMIT, PricePositionResult
from screener.features.prior_impulse import (
    DEFAULT_MAX_WEEKS as IMPULSE_MAX_WEEKS,
)
from screener.features.prior_impulse import (
    DEFAULT_MIN_WEEKS as IMPULSE_MIN_WEEKS,
)
from screener.features.prior_impulse import (
    MIN_SWING_POINTS,
    PriorImpulse,
)
from screener.features.relative_strength_line import (
    DISTANCE_LIMIT,
    SLOPE_TOLERANCE,
    RsLineComparison,
    RsLineResult,
)
from screener.features.resistance import MIN_TOUCHES, Resistance
from screener.features.rising_lows import MIN_LOWS, MIN_POSITIVE_SHARE, RisingLows
from screener.features.trend_ma import DEFAULT_WINDOW as TREND_MA_WEEKS
from screener.filters.price_liquidity import (
    DEFAULT_MIN_AVG_DOLLAR_VOLUME,
    DEFAULT_MIN_PRICE,
    average_dollar_volume,
    price_liquidity_filter,
)
from screener.filters.price_liquidity import (
    DEFAULT_WINDOW as LIQUIDITY_WINDOW,
)

BENCHMARK_LABELS: Mapping[str, str] = {
    "spy": "SPY",
    "sector": "sector ETF",
    "industry": "industry ETF",
}
HORIZON_LABELS: Mapping[int, str] = {HORIZON_6M: "6M", HORIZON_12M: "12M"}
NEEDS_BASE_WINDOW = "needs a chosen base window"


@dataclass(frozen=True)
class MandatoryInputs:
    """Already computed results for one ticker on one decision date.

    Every field may be ``None`` (not computed). ``daily_close`` and
    ``daily_volume`` are raw single-column frames up to and including the
    decision date. The window-dependent results (``prior_impulse``,
    ``resistance``, ``rising_lows``, ``price_position``, ``rs_line``) must
    belong to the window chosen in ``best_window``.
    """

    daily_close: pd.DataFrame | None = None
    daily_volume: pd.DataFrame | None = None
    base_windows: BaseWindows | None = None
    best_window: BestWindow | None = None
    prior_impulse: PriorImpulse | None = None
    weekly_atr: float | None = None
    resistance: Resistance | None = None
    rising_lows: RisingLows | None = None
    price_position: PricePositionResult | None = None
    outperformance: OutperformanceResult | None = None
    rs_line: RsLineResult | None = None
    corrections: CorrectionsResult | None = None


@dataclass(frozen=True)
class Verdict:
    """Outcome of one rule: status and display reason."""

    status: CheckStatus
    reason: str


@dataclass(frozen=True)
class MandatoryCheck:
    """One item of ``checks`` (ADR-016)."""

    id: MandatoryCheckId
    name: str
    status: CheckStatus
    reason: str


@dataclass(frozen=True)
class MandatoryChecksResult:
    """Nine checks in ADR-016 order, the overall flag and the non-passing ids."""

    checks: tuple[MandatoryCheck, ...]
    mandatory_passed: bool
    failed_check_ids: tuple[MandatoryCheckId, ...]


class CheckRule(Protocol):
    """Strategy turning the inputs into the verdict of one check."""

    def __call__(self, inputs: MandatoryInputs) -> Verdict: ...


@dataclass(frozen=True)
class CheckSpec:
    id: MandatoryCheckId
    name: str
    rule: CheckRule


# --- formatting helpers -----------------------------------------------------


def _passed(reason: str) -> Verdict:
    return Verdict(CheckStatus.PASSED, reason)


def _failed(reason: str) -> Verdict:
    return Verdict(CheckStatus.FAILED, reason)


def _unknown(reason: str) -> Verdict:
    return Verdict(CheckStatus.UNKNOWN, reason)


def _verdict(ok: bool, reason: str) -> Verdict:
    return _passed(reason) if ok else _failed(reason)


def _usd(value: float) -> str:
    return f"${value:,.2f}"


def _usd_millions(value: float) -> str:
    return f"${value / 1_000_000:,.1f}M"


def _label(name: str) -> str:
    return BENCHMARK_LABELS.get(name, name)


def _horizon(sessions: int) -> str:
    return HORIZON_LABELS.get(sessions, f"{sessions} sessions")


def _finite_positive(value: object) -> float | None:
    """``value`` as float if it is a finite real number > 0, else None."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


# --- shared input readers ---------------------------------------------------


def _chosen_column(inputs: MandatoryInputs) -> int | None:
    """Column of the chosen base window in ``base_windows``, or None."""
    windows, best = inputs.base_windows, inputs.best_window
    if windows is None or best is None or best.column_idx.size == 0:
        return None
    if windows.valid.ndim != 2 or windows.valid.shape[0] == 0:
        return None
    column = int(best.column_idx[0])
    if column == UNAVAILABLE or not 0 <= column < windows.valid.shape[1]:
        return None
    return column


def _atr_problem(inputs: MandatoryInputs) -> str | None:
    if _finite_positive(inputs.weekly_atr) is None:
        return f"weekly ATR missing or invalid ({inputs.weekly_atr!r})"
    return None


def _benchmark_status(
    statuses: Iterable[tuple[str, bool, bool]],
) -> CheckStatus:
    """Combine ``(status, mandatory, passed)`` per benchmark (ADR-007/008).

    An ``ok`` benchmark that fails -> failed; else a mandatory benchmark that
    is not ``ok``, or any ``invalid`` one -> unknown; else passed. An
    unavailable optional benchmark is ignored.
    """
    items = list(statuses)
    if any(status == "ok" and not passed for status, _, passed in items):
        return CheckStatus.FAILED
    if any(
        status != "ok" and (mandatory or status == "invalid")
        for status, mandatory, _ in items
    ):
        return CheckStatus.UNKNOWN
    return CheckStatus.PASSED


def _reconcile(status: CheckStatus, feature_passed: bool) -> CheckStatus:
    """``passed`` only when the feature's own ``passed`` flag agrees."""
    if status is CheckStatus.PASSED and not feature_passed:
        return CheckStatus.FAILED
    return status


# --- 1. price and liquidity -------------------------------------------------


def check_price_liquidity(inputs: MandatoryInputs) -> Verdict:
    close, volume = inputs.daily_close, inputs.daily_volume
    if not isinstance(close, pd.DataFrame) or not isinstance(volume, pd.DataFrame):
        return _unknown("daily close or volume not supplied")
    if close.shape[0] == 0 or close.shape[1] != 1:
        return _unknown("no single-ticker daily close/volume rows")
    try:
        avg = float(average_dollar_volume(close, volume).iloc[-1, 0])
        ok = bool(price_liquidity_filter(close, volume).iloc[-1, 0])
    except (TypeError, ValueError) as exc:
        return _unknown(f"invalid daily close/volume data ({exc})")
    raw_close = close.iloc[-1, 0]
    last = _finite_positive(raw_close)
    if last is None:
        return _unknown(f"decision-date close is missing or invalid ({raw_close!r})")
    price_text = f"close {_usd(last)} (needs > {_usd(DEFAULT_MIN_PRICE)})"
    if last <= DEFAULT_MIN_PRICE:
        return _failed(price_text)
    if not math.isfinite(avg):
        return _unknown(
            f"{price_text}; {LIQUIDITY_WINDOW}-day average dollar volume "
            f"unavailable (needs {LIQUIDITY_WINDOW} valid daily bars)"
        )
    return _verdict(
        ok,
        f"{price_text}, {LIQUIDITY_WINDOW}-day average dollar volume "
        f"{_usd_millions(avg)} (needs >= "
        f"{_usd_millions(DEFAULT_MIN_AVG_DOLLAR_VOLUME)})",
    )


# --- 2. prior impulse (ADR-004) ---------------------------------------------


def check_prior_impulse(inputs: MandatoryInputs) -> Verdict:
    if _chosen_column(inputs) is None:
        return _unknown(f"prior impulse {NEEDS_BASE_WINDOW}")
    impulse = inputs.prior_impulse
    if impulse is None or impulse.qualified.size == 0:
        return _unknown("prior impulse not computed for the chosen base window")
    rule = (
        f"needs >= {MIN_SWING_POINTS} rising swing highs and lows and close "
        f"above a rising {TREND_MA_WEEKS}-week MA"
    )
    if not bool(impulse.qualified[0]):
        return _failed(
            f"no {IMPULSE_MIN_WEEKS}-{IMPULSE_MAX_WEEKS} week impulse before the "
            f"base ({rule})"
        )
    return _passed(
        f"{int(impulse.length[0])}-week impulse: "
        f"{int(impulse.n_swing_highs[0])} rising swing highs "
        f"({impulse.first_swing_high[0]:.2f} -> {impulse.last_swing_high[0]:.2f}), "
        f"{int(impulse.n_swing_lows[0])} rising swing lows "
        f"({impulse.first_swing_low[0]:.2f} -> {impulse.last_swing_low[0]:.2f}) "
        f"({rule})"
    )


# --- 3. base window ---------------------------------------------------------


def check_base_window(inputs: MandatoryInputs) -> Verdict:
    windows = inputs.base_windows
    rule = (
        f"needs {DEFAULT_MIN_WEEKS}-{DEFAULT_MAX_WEEKS} weeks, depth <= "
        f"{DEFAULT_MAX_DEPTH:.0%}"
    )
    if windows is None or windows.valid.ndim != 2 or windows.valid.shape[0] == 0:
        return _unknown("base windows not computed")
    column = _chosen_column(inputs)
    if column is not None:
        return _passed(
            f"{int(windows.lengths[column])}-week base, depth "
            f"{float(windows.depth[0, column]):.1%} ({rule})"
        )
    if inputs.best_window is None:
        return _unknown("best base window not selected")
    valid = windows.valid[0]
    if not valid.any():
        return _unknown(
            f"no valid base window (needs {DEFAULT_MIN_WEEKS} weeks of valid "
            "weekly bars)"
        )
    shallowest = float(windows.depth[0][valid].min())
    n_eligible = int(windows.eligible[0].sum())
    return _failed(
        f"no base window chosen: {int(valid.sum())} valid windows, "
        f"{n_eligible} eligible, shallowest depth {shallowest:.1%} ({rule})"
    )


# --- 4. resistance (ADR-005) ------------------------------------------------


def check_resistance(inputs: MandatoryInputs) -> Verdict:
    if _chosen_column(inputs) is None:
        return _unknown(f"resistance {NEEDS_BASE_WINDOW}")
    result = inputs.resistance
    if result is None:
        return _unknown("resistance not computed for the chosen base window")
    problem = _atr_problem(inputs)
    if problem is not None:
        return _unknown(problem)
    level = f" at {result.level:.2f}" if result.level is not None else ""
    return _verdict(
        result.meets_minimum,
        f"{result.touches} touches{level} (needs >= {MIN_TOUCHES})",
    )


# --- 5. rising lows (ADR-006) -----------------------------------------------


def check_rising_lows(inputs: MandatoryInputs) -> Verdict:
    if _chosen_column(inputs) is None:
        return _unknown(f"rising lows {NEEDS_BASE_WINDOW}")
    result = inputs.rising_lows
    if result is None:
        return _unknown("rising lows not computed for the chosen base window")
    problem = _atr_problem(inputs)
    if problem is not None:
        return _unknown(problem)
    lows = f"{result.n_lows} swing lows (needs >= {MIN_LOWS})"
    if result.positive_share is None or result.slope_atr is None:
        if result.n_lows >= MIN_LOWS:
            lows += ", invalid swing-low prices or weeks"
        return _verdict(result.passed, lows)
    return _verdict(
        result.passed,
        f"{lows}, {result.positive_share:.0%} rising (needs >= "
        f"{MIN_POSITIVE_SHARE:.0%}), slope {result.slope_atr:+.2f} ATR/week "
        "(needs > 0)",
    )


# --- 6. price position (ADR-009) --------------------------------------------


def check_price_position(inputs: MandatoryInputs) -> Verdict:
    if _chosen_column(inputs) is None:
        return _unknown(f"price position {NEEDS_BASE_WINDOW}")
    result = inputs.price_position
    if result is None:
        return _unknown("price position not computed for the chosen base window")
    if result.status == "invalid" or result.position is None:
        return _unknown("price position invalid: base range or daily close invalid")
    return _verdict(
        result.passed,
        f"position {result.position:.2f} of the base range (needs >= "
        f"{POSITION_LIMIT:.2f})",
    )


# --- 7. outperformance (ADR-007) --------------------------------------------


def _outperformance_item(comparison: BenchmarkComparison) -> str:
    name = _label(comparison.name)
    if comparison.status != "ok":
        return f"{name} {comparison.status}"
    margins = ", ".join(
        f"{_horizon(n)} {margin:+.1%}" if margin is not None else f"{_horizon(n)} n/a"
        for n, margin in comparison.margins.items()
    )
    return f"{name} {margins}"


def check_outperformance(inputs: MandatoryInputs) -> Verdict:
    result = inputs.outperformance
    if result is None:
        return _unknown("outperformance not computed")
    if not result.stock_valid:
        sessions = max(result.horizons) + 1
        return _unknown(f"stock returns invalid (needs {sessions} valid daily closes)")
    benchmarks = result.benchmarks.values()
    status = _benchmark_status(
        (c.status, c.mandatory, all(c.passed_by_horizon.values())) for c in benchmarks
    )
    status = _reconcile(status, result.passed)
    horizons = ", ".join(_horizon(n) for n in result.horizons)
    items = "; ".join(_outperformance_item(c) for c in benchmarks)
    return Verdict(
        status,
        f"margin vs {items} (needs > 0 on {horizons} vs every available benchmark)",
    )


# --- 8. relative strength line (ADR-008) ------------------------------------


def _rs_item(comparison: RsLineComparison) -> str:
    name = _label(comparison.name)
    if comparison.status != "ok":
        return f"{name} {comparison.status}"
    distance = (
        f"{comparison.distance:.1%}" if comparison.distance is not None else "n/a"
    )
    slope = f"{comparison.slope:+.4f}" if comparison.slope is not None else "n/a"
    return f"{name} distance {distance}, slope {slope}/week"


def check_rs_line(inputs: MandatoryInputs) -> Verdict:
    if _chosen_column(inputs) is None:
        return _unknown(f"RS line {NEEDS_BASE_WINDOW}")
    result = inputs.rs_line
    if result is None:
        return _unknown("RS line not computed for the chosen base window")
    if not result.stock_valid:
        return _unknown("stock weekly closes invalid for the RS line")
    benchmarks = result.benchmarks.values()
    status = _benchmark_status((c.status, c.mandatory, c.passed) for c in benchmarks)
    status = _reconcile(status, result.passed)
    items = "; ".join(_rs_item(c) for c in benchmarks)
    # ``0.0 - x`` rather than ``-x``: a zero tolerance prints "0", not "-0".
    return Verdict(
        status,
        f"{items} (needs distance <= {DISTANCE_LIMIT:.0%}, slope >= "
        f"{0.0 - SLOPE_TOLERANCE:g} vs every available benchmark)",
    )


# --- 9. correction resilience (ADR-012) -------------------------------------


def _worst_correction(
    corrections: Iterable[CorrectionResult],
) -> CorrectionResult | None:
    tested = [
        c
        for c in corrections
        if c.status == "tested"
        and c.stock_drawdown is not None
        and c.benchmark_drawdown is not None
    ]
    if not tested:
        return None
    return max(
        tested,
        key=lambda c: c.stock_drawdown - DEFAULT_RATIO * c.benchmark_drawdown,  # type: ignore[operator]
    )


def _correction_item(result: BenchmarkCorrectionResult) -> str:
    name = _label(result.name)
    if result.status == "not_testable":
        return f"{name} no tested correction"
    if result.status != "tested":
        return f"{name} {result.status}"
    worst = _worst_correction(result.corrections)
    if worst is None:
        return f"{name} tested"
    return (
        f"{name} stock drawdown {worst.stock_drawdown:.1%} vs "
        f"{worst.benchmark_drawdown:.1%}"
    )


def check_correction_resilience(inputs: MandatoryInputs) -> Verdict:
    result = inputs.corrections
    if result is None:
        return _unknown("correction resilience not computed")
    benchmarks = list(result.benchmarks.values())
    items = "; ".join(_correction_item(b) for b in benchmarks)
    rule = f"needs stock drawdown <= {DEFAULT_RATIO:g} x benchmark drawdown"
    if any(b.status == "tested" and not b.passed for b in benchmarks):
        return _failed(f"{items} ({rule})")
    if any(
        b.status == "invalid" or (b.mandatory and b.status == "unavailable")
        for b in benchmarks
    ):
        return _unknown(f"benchmark data missing or invalid: {items}")
    if result.testable:
        status = _reconcile(CheckStatus.PASSED, result.passed)
        return Verdict(status, f"{items} ({rule})")
    return Verdict(
        CheckStatus.NOT_APPLICABLE,
        f"no correction was testable, no penalty ({items})",
    )


# --- pipeline ---------------------------------------------------------------

CHECKS: tuple[CheckSpec, ...] = (
    CheckSpec(
        MandatoryCheckId.PRICE_LIQUIDITY, "Price and liquidity", check_price_liquidity
    ),
    CheckSpec(MandatoryCheckId.PRIOR_IMPULSE, "Prior impulse", check_prior_impulse),
    CheckSpec(MandatoryCheckId.BASE_WINDOW, "Base window", check_base_window),
    CheckSpec(MandatoryCheckId.RESISTANCE, "Resistance", check_resistance),
    CheckSpec(MandatoryCheckId.RISING_LOWS, "Rising lows", check_rising_lows),
    CheckSpec(MandatoryCheckId.PRICE_POSITION, "Price position", check_price_position),
    CheckSpec(MandatoryCheckId.OUTPERFORMANCE, "Outperformance", check_outperformance),
    CheckSpec(MandatoryCheckId.RS_LINE, "Relative strength line", check_rs_line),
    CheckSpec(
        MandatoryCheckId.CORRECTION_RESILIENCE,
        "Correction resilience",
        check_correction_resilience,
    ),
)

# not_applicable is accepted only where ADR-012 allows it.
_NOT_APPLICABLE_ALLOWED = frozenset({MandatoryCheckId.CORRECTION_RESILIENCE})


def _counts_as_passed(check: MandatoryCheck) -> bool:
    if check.status is CheckStatus.PASSED:
        return True
    return (
        check.status is CheckStatus.NOT_APPLICABLE
        and check.id in _NOT_APPLICABLE_ALLOWED
    )


def evaluate_mandatory_checks(inputs: MandatoryInputs) -> MandatoryChecksResult:
    """Run the nine mandatory checks in ADR-016 order."""
    checks = tuple(
        MandatoryCheck(spec.id, spec.name, verdict.status, verdict.reason)
        for spec in CHECKS
        for verdict in (spec.rule(inputs),)
    )
    failed = tuple(
        c.id for c in checks if c.status in (CheckStatus.FAILED, CheckStatus.UNKNOWN)
    )
    return MandatoryChecksResult(
        checks=checks,
        mandatory_passed=all(_counts_as_passed(c) for c in checks),
        failed_check_ids=failed,
    )
