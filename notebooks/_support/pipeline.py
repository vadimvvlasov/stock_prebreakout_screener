"""One screening run over daily bars, built only from the screener's features.

PROTOTYPE, notebooks only. Do not import this module from ``src`` or from
any service.

Notebooks 07 and 08 share this module so both show the same numbers:

1. completed weekly bars (``_support.weekly``) and weekly ATR(14);
2. every eligible base window (13-52 weeks, depth <= 25%) is evaluated with all
   six score groups, and the best one is chosen by ADR-013;
3. the nine mandatory checks come from ``screener.filters.mandatory`` (#45,
   ADR-016), fed with the chosen window's results;
4. the candidate state comes from ``screener.filters.candidate_state`` (#46,
   spec section 13), for the last day only, with the chosen window's live
   resistance level and no weekly confirmation.

Nothing here recomputes a financial rule: it only calls ``screener.features``
and ``screener.filters`` and arranges their results. A group that could not be
computed stays visible as "no input" instead of being replaced by a number.
``Confirmed breakout`` needs the weekly confirmation of #47 and per-day inputs
(#181), so the run only returns ``Pre-breakout`` or ``Breakout watch``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from _support.weekly import to_weekly
from screener.domain.enums import CandidateState
from screener.features.atr import atr as compute_atr
from screener.features.base_windows import BaseWindows, enumerate_base_windows
from screener.features.benchmark_corrections import (
    CorrectionsResult,
    benchmark_corrections,
)
from screener.features.benchmark_outperformance import (
    OutperformanceResult,
    benchmark_outperformance,
)
from screener.features.best_window import BestWindow, select_best_window
from screener.features.price_position import PricePositionResult, price_position
from screener.features.prior_impulse import PriorImpulse, detect_prior_impulse
from screener.features.pullback_depth import PullbackDepth, pullback_depth_contraction
from screener.features.relative_strength_line import (
    RsLineResult,
    relative_strength_line,
)
from screener.features.resistance import Resistance, find_resistance
from screener.features.rising_lows import RisingLows, check_rising_lows
from screener.features.score import (
    DEFAULT_WEIGHTS,
    ScoreInputs,
    ScoreResult,
    score_candidate,
)
from screener.features.swing_points import (
    KIND_HIGH,
    KIND_LOW,
    SwingPoints,
    detect_swing_points,
)
from screener.features.volatility_contraction import (
    VolatilityContractionResult,
    volatility_contraction,
)
from screener.features.volume_behaviour import (
    VolumeBehaviourResult,
    volume_behaviour,
)
from screener.filters.candidate_state import assign_candidate_states
from screener.filters.mandatory import (
    MandatoryCheck,
    MandatoryChecksResult,
    MandatoryInputs,
    evaluate_mandatory_checks,
)

OHLC = ("Open", "High", "Low", "Close", "Volume")
BENCHMARK_NAMES = ("spy", "sector", "industry")

GROUP_LABELS: Mapping[str, str] = {
    "relative_strength": "Relative strength",
    "base_structure": "Base structure",
    "price_position": "Price position",
    "volume_behaviour": "Volume behaviour",
    "volatility_pullback": "Volatility & pullbacks",
    "resilience": "Resilience in corrections",
}

STATE_LABELS: Mapping[CandidateState, str] = {
    CandidateState.PRE_BREAKOUT: "Pre-breakout",
    CandidateState.BREAKOUT_WATCH: "Breakout watch",
    CandidateState.CONFIRMED_BREAKOUT: "Confirmed breakout",
}


@dataclass(frozen=True)
class WindowEvaluation:
    """All features and the score of one base window ending at the last week."""

    weeks: int
    start_idx: int
    depth: float
    highest_high: float
    lowest_low: float
    resistance: Resistance
    rising_lows: RisingLows
    price_position: PricePositionResult
    volume: VolumeBehaviourResult
    volatility: VolatilityContractionResult
    pullback: PullbackDepth
    rs_line: RsLineResult
    prior_impulse: PriorImpulse
    inputs: ScoreInputs
    score: ScoreResult


@dataclass(frozen=True)
class GroupRow:
    """One score group as shown to the user."""

    key: str
    label: str
    nominal_weight: float
    effective_weight: float
    points: float
    state: str  # "scored", "no input" or "not testable (weight redistributed)"


@dataclass(frozen=True)
class ScreenerRun:
    ticker: str
    synthetic: bool
    weekly: pd.DataFrame
    daily_close: float | None
    swings: SwingPoints | None
    bases: BaseWindows | None
    windows: tuple[WindowEvaluation, ...]
    best: WindowEvaluation | None
    outperformance: OutperformanceResult | None
    corrections: CorrectionsResult | None
    mandatory: MandatoryChecksResult | None
    score: ScoreResult | None
    state: CandidateState | None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def checks(self) -> tuple[MandatoryCheck, ...]:
        """The nine checks in ADR-016 order, empty when the run stopped early."""
        return () if self.mandatory is None else self.mandatory.checks

    @property
    def mandatory_passed(self) -> bool:
        """The library's verdict: every check passed (ADR-012 exception kept)."""
        return self.mandatory is not None and self.mandatory.mandatory_passed

    @property
    def state_label(self) -> str:
        return "Not a candidate" if self.state is None else STATE_LABELS[self.state]

    @property
    def groups(self) -> tuple[GroupRow, ...]:
        if self.score is None:
            return ()
        rows = []
        for key, nominal in DEFAULT_WEIGHTS.items():
            if key in self.score.redistributed:
                state = "not testable (weight redistributed)"
            elif key in self.score.no_input:
                state = "no input"
            else:
                state = "scored"
            rows.append(
                GroupRow(
                    key=key,
                    label=GROUP_LABELS.get(key, key),
                    nominal_weight=nominal,
                    effective_weight=self.score.weights[key],
                    points=self.score.points[key],
                    state=state,
                )
            )
        return tuple(rows)

    @property
    def groups_scored(self) -> int:
        return sum(1 for g in self.groups if g.state == "scored")


def _naive(frame: pd.DataFrame) -> pd.DataFrame:
    """Same bars on a tz-naive calendar-date index, so frames can be aligned."""
    out = frame.copy()
    index = pd.DatetimeIndex(out.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    out.index = index.normalize()
    out.attrs = dict(frame.attrs)
    return out


def _aligned(series: pd.Series, index: pd.Index) -> np.ndarray | None:
    """Values on ``index`` or None when any value is missing."""
    values = series.reindex(index).to_numpy(dtype=float)
    return None if np.isnan(values).any() else values


def _in_window(
    swings: SwingPoints, kind: int, start: int, end: int
) -> tuple[np.ndarray, np.ndarray]:
    mask = (
        (swings.ticker == 0)
        & (swings.kind == kind)
        & (swings.extreme_idx >= start)
        & (swings.extreme_idx <= end)
    )
    return swings.price[mask], swings.extreme_idx[mask]


class _Context:
    """Series shared by every window of one run."""

    def __init__(
        self,
        weekly: pd.DataFrame,
        daily_close: float,
        bench_weekly: Mapping[str, np.ndarray | None],
        outperformance: OutperformanceResult | None,
        corrections: CorrectionsResult | None,
    ) -> None:
        self.high = weekly["High"].to_numpy(dtype=float)
        self.low = weekly["Low"].to_numpy(dtype=float)
        self.close = weekly["Close"].to_numpy(dtype=float)
        self.volume = weekly["Volume"].to_numpy(dtype=float)
        atr, atr_pct = compute_atr(
            self.high[None, :], self.low[None, :], self.close[None, :]
        )
        self.atr_pct = atr_pct[0]
        last = atr[0][-1] if atr.shape[1] else float("nan")
        self.atr_last = float(last) if np.isfinite(last) else None
        self.swings = detect_swing_points(self.high[None, :], self.low[None, :])
        self.daily_close = daily_close
        self.bench_weekly = bench_weekly
        self.outperformance = outperformance
        self.corrections = corrections


def _evaluate_window(
    ctx: _Context, bases: BaseWindows, column: int
) -> WindowEvaluation:
    n = len(ctx.close)
    weeks = int(bases.lengths[column])
    start = int(bases.start_idx[0, column])
    hh = float(bases.highest_high[0, column])
    ll = float(bases.lowest_low[0, column])
    depth = float(bases.depth[0, column])

    high_p, high_w = _in_window(ctx.swings, KIND_HIGH, start, n - 1)
    low_p, low_w = _in_window(ctx.swings, KIND_LOW, start, n - 1)

    resistance = find_resistance(high_p, ctx.atr_last)
    lows = check_rising_lows(low_p, low_w, ctx.atr_last)
    position = price_position(ll, hh, ctx.daily_close, resistance.level)
    volume = volume_behaviour(ctx.close, ctx.volume, weeks)
    volatility = volatility_contraction(ctx.atr_pct, weeks)
    pullback = pullback_depth_contraction(high_p, high_w, low_p, low_w)
    rs_line = relative_strength_line(ctx.close, ctx.bench_weekly, weeks, tolerance=0.0)
    impulse = detect_prior_impulse(
        ctx.high[None, :],
        ctx.low[None, :],
        ctx.close[None, :],
        base_start=np.array([start]),
    )
    inputs = ScoreInputs(
        outperformance=ctx.outperformance,
        rs_line=rs_line,
        resistance=resistance,
        base_depth=depth,
        rising_lows=lows,
        price_position=position,
        volume=volume,
        volatility=volatility,
        pullback=pullback,
        corrections=ctx.corrections,
    )
    return WindowEvaluation(
        weeks=weeks,
        start_idx=start,
        depth=depth,
        highest_high=hh,
        lowest_low=ll,
        resistance=resistance,
        rising_lows=lows,
        price_position=position,
        volume=volume,
        volatility=volatility,
        pullback=pullback,
        rs_line=rs_line,
        prior_impulse=impulse,
        inputs=inputs,
        score=score_candidate(inputs),
    )


def _mandatory_inputs(
    ticker: str,
    daily: pd.DataFrame,
    ctx: _Context,
    bases: BaseWindows,
    choice: BestWindow,
    best: WindowEvaluation | None,
) -> MandatoryInputs:
    """Inputs of the library's nine checks; window results belong to ``best``."""
    return MandatoryInputs(
        daily_close=pd.DataFrame({ticker: daily["Close"]}),
        daily_volume=pd.DataFrame({ticker: daily["Volume"]}),
        base_windows=bases,
        best_window=choice,
        prior_impulse=best.prior_impulse if best else None,
        weekly_atr=ctx.atr_last,
        resistance=best.resistance if best else None,
        rising_lows=best.rising_lows if best else None,
        price_position=best.price_position if best else None,
        outperformance=ctx.outperformance,
        rs_line=best.rs_line if best else None,
        corrections=ctx.corrections,
    )


def _empty_run(ticker: str, synthetic: bool, why: str) -> ScreenerRun:
    return ScreenerRun(
        ticker=ticker,
        synthetic=synthetic,
        weekly=pd.DataFrame(columns=list(OHLC)),
        daily_close=None,
        swings=None,
        bases=None,
        windows=(),
        best=None,
        outperformance=None,
        corrections=None,
        mandatory=None,
        score=None,
        state=None,
        notes=(why,),
    )


def _up_to(frame: pd.DataFrame, as_of: dt.date | None) -> pd.DataFrame:
    """Bars on or before ``as_of`` (a tz-naive frame), attrs preserved."""
    if as_of is None:
        return frame
    out = frame.loc[: pd.Timestamp(as_of)]
    out.attrs = dict(frame.attrs)
    return out


def run_screener(
    ticker: str,
    daily: pd.DataFrame,
    benchmarks: Mapping[str, pd.DataFrame | None],
    as_of: dt.date | None = None,
) -> ScreenerRun:
    """Screen one ticker. ``benchmarks`` maps spy/sector/industry to daily bars.

    With ``as_of`` only bars up to that date are used, for the stock and every
    benchmark, which reproduces what the screener saw on that day.

    A benchmark that is missing, or does not cover every stock week, is treated
    as unavailable (and reported in ``notes``), never filled.
    """
    synthetic = bool(daily.attrs.get("synthetic", False))
    if daily.empty:
        return _empty_run(ticker, synthetic, "No daily data")
    daily = _up_to(_naive(daily.sort_index()), as_of)
    if daily.empty:
        return _empty_run(ticker, synthetic, f"No daily data on or before {as_of}")
    weekly = to_weekly(daily)
    if len(weekly) < 13:
        return _empty_run(
            ticker, synthetic, f"Only {len(weekly)} completed weeks (needs 13)"
        )

    notes: list[str] = []
    daily_close = float(daily["Close"].iloc[-1])

    bench_daily: dict[str, np.ndarray | None] = {}
    bench_weekly: dict[str, np.ndarray | None] = {}
    bench_swings: dict[str, SwingPoints | None] = {}
    for name in BENCHMARK_NAMES:
        frame = benchmarks.get(name)
        bench_daily[name] = bench_weekly[name] = bench_swings[name] = None
        if frame is None or frame.empty:
            notes.append(f"{name}: no data, treated as unavailable")
            continue
        frame = _up_to(_naive(frame.sort_index()), as_of)
        weekly_b = to_weekly(frame)
        close_d = _aligned(frame["Close"], daily.index)
        close_w = _aligned(weekly_b["Close"], weekly.index)
        high_w = _aligned(weekly_b["High"], weekly.index)
        low_w = _aligned(weekly_b["Low"], weekly.index)
        if close_d is None or close_w is None or high_w is None or low_w is None:
            notes.append(f"{name}: does not cover every stock bar, unavailable")
            continue
        if frame.attrs.get("synthetic"):
            notes.append(f"{name}: synthetic benchmark")
        bench_daily[name] = close_d
        bench_weekly[name] = close_w
        bench_swings[name] = detect_swing_points(high_w[None, :], low_w[None, :])

    stock_close_w = weekly["Close"].to_numpy(dtype=float)
    outperformance = benchmark_outperformance(
        daily["Close"].to_numpy(dtype=float), bench_daily
    )
    corrections = benchmark_corrections(stock_close_w, bench_weekly, bench_swings)

    ctx = _Context(weekly, daily_close, bench_weekly, outperformance, corrections)
    bases = enumerate_base_windows(ctx.high[None, :], ctx.low[None, :])

    evaluated: dict[int, WindowEvaluation] = {}
    scores = np.full(bases.eligible.shape, np.nan)
    for column in np.flatnonzero(bases.eligible[0]):
        evaluation = _evaluate_window(ctx, bases, int(column))
        evaluated[int(column)] = evaluation
        scores[0, column] = evaluation.score.total
    choice = select_best_window(bases, scores)
    best = (
        evaluated[int(choice.column_idx[0])] if int(choice.column_idx[0]) >= 0 else None
    )

    mandatory = evaluate_mandatory_checks(
        _mandatory_inputs(ticker, daily, ctx, bases, choice, best)
    )

    score = (
        best.score
        if best is not None
        else score_candidate(
            ScoreInputs(outperformance=outperformance, corrections=corrections)
        )
    )
    run = ScreenerRun(
        ticker=ticker,
        synthetic=synthetic,
        weekly=weekly,
        daily_close=daily_close,
        swings=ctx.swings,
        bases=bases,
        windows=tuple(evaluated[c] for c in sorted(evaluated)),
        best=best,
        outperformance=outperformance,
        corrections=corrections,
        mandatory=mandatory,
        score=score,
        state=None,
        notes=tuple(notes),
    )
    return _with_state(run)


def _with_state(run: ScreenerRun) -> ScreenerRun:
    """Spec section 13 via the library, one ticker and one day, not confirmed.

    A missing close or resistance level is passed as NaN, which the library
    treats as "not a candidate".
    """
    close = np.nan if run.daily_close is None else run.daily_close
    level = run.best.resistance.level if run.best is not None else None
    states = assign_candidate_states(
        close=np.array([[close]], dtype=float),
        resistance=np.array([[np.nan if level is None else level]], dtype=float),
        mandatory_passed=np.array([[run.mandatory_passed]], dtype=bool),
        weekly_confirmed=np.array([[False]], dtype=bool),
    )
    return ScreenerRun(**{**run.__dict__, "state": states.state[0, 0]})
