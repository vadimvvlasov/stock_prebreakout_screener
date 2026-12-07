"""One screening run over daily bars, built only from the screener's features.

PROTOTYPE, notebooks only. Steps 3 and 4 below stand in for tasks #45
(mandatory filter pipeline) and #46 (candidate state machine), which are not
in ``src/screener`` yet. Threshold texts in the check reasons ("needs >= 30%")
are copies for display and can drift from the library. Once #45 and #46 land,
replace steps 3 and 4 with calls to them and delete the local copies. Do not
import this module from ``src`` or from any service.

Notebooks 07 and 08 share this module so both show the same numbers:

1. completed weekly bars (``_support.weekly``) and weekly ATR(14);
2. every eligible base window (13-52 weeks, depth <= 25%) is evaluated with all
   six score groups, and the best one is chosen by ADR-013;
3. nine mandatory checks (spec section 12) are read from the chosen window;
4. the candidate state follows spec section 13.

Nothing here recomputes a financial rule: it only calls ``screener.features``
and ``screener.filters`` and arranges their results. A group that could not be
computed stays visible as "no input" instead of being replaced by a number.
``Confirmed breakout`` needs weekly confirmation that is not implemented yet,
so the run only returns ``Pre-breakout`` or ``Breakout watch``.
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
from screener.features.best_window import select_best_window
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
from screener.filters.price_liquidity import price_liquidity_filter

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
class FilterOutcome:
    """One mandatory check. ``passed`` is None when it could not be evaluated."""

    name: str
    passed: bool | None
    reason: str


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
    filters: tuple[FilterOutcome, ...]
    score: ScoreResult | None
    state: CandidateState | None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def mandatory_passed(self) -> bool:
        """Every check passed; an untestable corrections check does not block."""
        return bool(self.filters) and all(
            f.passed is True or (f.passed is None and f.name == CORRECTIONS)
            for f in self.filters
        )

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


CORRECTIONS = "9. Market corrections"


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


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _price_liquidity(daily: pd.DataFrame) -> FilterOutcome:
    name = "1. Price & liquidity"
    close = pd.DataFrame({"t": daily["Close"]})
    volume = pd.DataFrame({"t": daily["Volume"]})
    ok = price_liquidity_filter(close, volume)
    if ok.empty:
        return FilterOutcome(name, None, "No daily bars")
    last = daily["Close"].iloc[-1]
    dollar_volume = (daily["Close"] * daily["Volume"]).tail(20).mean()
    passed = bool(ok.iloc[-1, 0])
    return FilterOutcome(
        name,
        passed,
        f"Close ${last:,.2f}, 20-day avg dollar volume ${dollar_volume / 1e6:,.1f}M "
        "(needs > $5 and >= $10M)",
    )


def _window_filters(
    best: WindowEvaluation | None,
    corrections: CorrectionsResult | None,
    outperformance: OutperformanceResult | None,
) -> list[FilterOutcome]:
    if best is None:
        missing = "No base window of 13-52 weeks with depth <= 25%"
        names = (
            "2. Prior impulse",
            "3. Base window",
            "4. Resistance",
            "5. Rising lows",
            "6. Price position",
            "8. Relative strength line",
        )
        out = [FilterOutcome(n, None, "Needs a base window") for n in names]
        out[1] = FilterOutcome("3. Base window", False, missing)
    else:
        impulse = best.prior_impulse
        res, lows, pos = best.resistance, best.rising_lows, best.price_position
        gain = None
        if impulse.n_swing_lows[0] >= 1 and impulse.n_swing_highs[0] >= 1:
            gain = impulse.last_swing_high[0] / impulse.first_swing_low[0] - 1
        out = [
            FilterOutcome(
                "2. Prior impulse",
                bool(impulse.qualified[0]),
                f"Gain {_pct(gain)} in the window before the base (needs >= 30%)"
                if gain is not None
                else "Too few swing points before the base",
            ),
            FilterOutcome(
                "3. Base window",
                True,
                f"{best.weeks} weeks, depth {_pct(best.depth)} (needs <= 25%)",
            ),
            FilterOutcome(
                "4. Resistance",
                res.meets_minimum,
                f"{res.touches} touches at {res.level:,.2f} (needs >= 2)"
                if res.level is not None
                else "No cluster of at least 2 swing highs within 1 ATR",
            ),
            FilterOutcome(
                "5. Rising lows",
                lows.passed,
                f"{lows.n_lows} swing lows, {_pct(lows.positive_share)} rising, "
                f"slope {'+' if lows.slope_ok else '-'} (needs >= 3 lows, >= 60%)",
            ),
            FilterOutcome(
                "6. Price position",
                pos.passed if pos.status == "ok" else None,
                f"Position {_pct(pos.position)} of the base range (needs >= 75%)"
                if pos.status == "ok"
                else "Base range is not usable",
            ),
            FilterOutcome(
                "8. Relative strength line",
                best.rs_line.passed,
                _rs_reason(best.rs_line),
            ),
        ]
    out.append(_outperformance_outcome(outperformance))
    out.append(_corrections_outcome(corrections))
    return out


def _outperformance_outcome(result: OutperformanceResult | None) -> FilterOutcome:
    name = "7. Outperformance (6M, 12M)"
    if result is None:
        return FilterOutcome(name, None, "Not evaluated")
    if not result.stock_valid:
        return FilterOutcome(name, None, "Not enough daily history (needs 253 bars)")
    parts = []
    for bench, cmp in result.benchmarks.items():
        if cmp.status != "ok":
            parts.append(f"{bench}: {cmp.status}")
        else:
            margins = ", ".join(_pct(m) for m in cmp.margins.values())
            parts.append(f"{bench}: margins {margins}")
    return FilterOutcome(name, result.passed, "; ".join(parts))


def _rs_reason(result: RsLineResult) -> str:
    if not result.stock_valid:
        return "Stock series is not usable for an RS line"
    parts = []
    for bench, cmp in result.benchmarks.items():
        if cmp.status != "ok":
            parts.append(f"{bench}: {cmp.status}")
        else:
            parts.append(
                f"{bench}: {_pct(cmp.distance)} below 52w high, "
                f"slope {'>= 0' if cmp.slope_ok else '< 0'}"
            )
    return "; ".join(parts)


def _corrections_outcome(result: CorrectionsResult | None) -> FilterOutcome:
    if result is None:
        return FilterOutcome(CORRECTIONS, None, "Not evaluated")
    if not result.testable:
        return FilterOutcome(
            CORRECTIONS, None, "Not testable: no benchmark correction (no penalty)"
        )
    parts = []
    for bench, res in result.benchmarks.items():
        if res.status != "tested":
            parts.append(f"{bench}: {res.status}")
            continue
        held = sum(1 for c in res.corrections if c.passed)
        parts.append(
            f"{bench}: held up in {held} of {len(res.corrections)} corrections"
        )
    return FilterOutcome(CORRECTIONS, result.passed, "; ".join(parts))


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
        filters=(),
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

    filters = [_price_liquidity(daily)] + _window_filters(
        best, corrections, outperformance
    )
    filters.sort(key=lambda f: f.name)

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
        filters=tuple(filters),
        score=score,
        state=None,
        notes=tuple(notes),
    )
    return _with_state(run)


def _with_state(run: ScreenerRun) -> ScreenerRun:
    """Spec section 13: filters passed, then position relative to resistance."""
    state = None
    if run.mandatory_passed and run.best is not None:
        state = (
            CandidateState.BREAKOUT_WATCH
            if run.best.price_position.above_resistance
            else CandidateState.PRE_BREAKOUT
        )
    return ScreenerRun(**{**run.__dict__, "state": state})
