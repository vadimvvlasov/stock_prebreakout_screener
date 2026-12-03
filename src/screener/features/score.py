"""Score formulas and weight redistribution (task 44, ADR-015, Q12).

A pure function turns already computed feature results into a 100-point score:
points for each of six groups plus a total. Nothing is read from bars, files
or the network and inputs are never mutated.

Each group has a scorer (``GroupScorer``) that returns a *fraction* of the
group maximum in ``[0, 1]``. The combiner (``score_candidate``) multiplies the
fraction by the group's effective weight, so a group formula can change
without touching the combiner. Weights are injected, the default is
``DEFAULT_WEIGHTS``.

Missing, NaN or invalid input gives the group a zero fraction, keeps its
weight and lists the group in ``ScoreResult.no_input``. Only a resilience
group that is *not testable* (ADR-012) is dropped: its weight is spread over
the other groups in proportion to their weights. Formulas: ADR-015.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol

from screener.features.base_windows import DEFAULT_MAX_DEPTH
from screener.features.benchmark_corrections import CorrectionsResult
from screener.features.benchmark_outperformance import (
    DEFAULT_MANDATORY as OUTPERFORMANCE_MANDATORY,
)
from screener.features.benchmark_outperformance import OutperformanceResult
from screener.features.price_position import PricePositionResult
from screener.features.pullback_depth import PullbackDepth
from screener.features.relative_strength_line import (
    DEFAULT_MANDATORY as RS_LINE_MANDATORY,
)
from screener.features.relative_strength_line import RsLineResult
from screener.features.resistance import Resistance
from screener.features.rising_lows import RisingLows
from screener.features.volatility_contraction import VolatilityContractionResult
from screener.features.volume_behaviour import VolumeBehaviourResult

RELATIVE_STRENGTH = "relative_strength"
BASE_STRUCTURE = "base_structure"
PRICE_POSITION = "price_position"
VOLUME = "volume_behaviour"
VOLATILITY = "volatility_pullback"
RESILIENCE = "resilience"

GROUPS = (
    RELATIVE_STRENGTH,
    BASE_STRUCTURE,
    PRICE_POSITION,
    VOLUME,
    VOLATILITY,
    RESILIENCE,
)

DEFAULT_WEIGHTS: Mapping[str, float] = MappingProxyType(
    {
        RELATIVE_STRENGTH: 30.0,
        BASE_STRUCTURE: 25.0,
        PRICE_POSITION: 15.0,
        VOLUME: 15.0,
        VOLATILITY: 10.0,
        RESILIENCE: 5.0,
    }
)

# Curve constants (ADR-015).
MARGIN_FULL = 0.10  # outperformance margin that earns full points
RS_DISTANCE_SHARE = 0.4
RS_SLOPE_SHARE = 0.4
RS_BONUS_SHARE = 0.2
DEPTH_BEST = 0.10  # base depth with full points; DEFAULT_MAX_DEPTH gives zero
DEPTH_SHARE = 0.28
LOWS_SHARE = 0.32
LOWS_SHARE_OF_SHARE = 5 / 8
RESISTANCE_SHARE = 0.40
RESISTANCE_MINIMUM_FRACTION = 0.6
POSITION_FLOOR = 0.5  # position with zero points, 1.0 gives full points
POSITION_SHARE = 2 / 3
RATIO_FLOOR = 1.0  # up/down volume ratio with zero points
RATIO_FULL = 1.5
RATIO_SHARE = 0.4
DECLINING_SHARE = 1 / 3
PULLBACK_REL_FULL = 0.8  # mean pullback relative volume with full points
PULLBACK_REL_ZERO = 1.0
PULLBACK_REL_SHARE = 4 / 15
CONTRACTION_FULL = 0.6  # last/first ATR% ratio with full points
CONTRACTION_ZERO = 1.0
CONTRACTION_SHARE = 0.6
PULLBACK_DECREASE_SHARE = 0.4

INDUSTRY_ABSENT = "industry_absent"


@dataclass(frozen=True)
class ScoreInputs:
    """Already computed feature results. Any field may be ``None``.

    ``base_depth`` is the depth fraction of the chosen base window
    (``BaseWindows.depth`` at the chosen column).
    """

    outperformance: OutperformanceResult | None = None
    rs_line: RsLineResult | None = None
    resistance: Resistance | None = None
    base_depth: float | None = None
    rising_lows: RisingLows | None = None
    price_position: PricePositionResult | None = None
    volume: VolumeBehaviourResult | None = None
    volatility: VolatilityContractionResult | None = None
    pullback: PullbackDepth | None = None
    corrections: CorrectionsResult | None = None


@dataclass(frozen=True)
class GroupFraction:
    """One group's outcome: ``fraction`` of the group maximum, in ``[0, 1]``.

    ``dropped`` marks a group removed from the score (weight redistributed).
    ``notes`` carries flags such as ``industry_absent``.
    """

    fraction: float
    has_input: bool
    dropped: bool = False
    notes: tuple[str, ...] = ()


class GroupScorer(Protocol):
    """Strategy scoring one group from the inputs."""

    name: str

    def score(self, inputs: ScoreInputs) -> GroupFraction: ...


@dataclass(frozen=True)
class ScoreResult:
    """Immutable score: points and effective weight per group plus the total."""

    points: Mapping[str, float]
    weights: Mapping[str, float]
    total: float
    redistributed: tuple[str, ...]
    no_input: tuple[str, ...]
    industry_absent: bool


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def _ramp(value: float | None, zero: float, full: float) -> float:
    """Linear 0 at ``zero`` to 1 at ``full`` (either direction), clipped."""
    if not _finite(value):
        return 0.0
    assert value is not None
    return min(1.0, max(0.0, (value - zero) / (full - zero)))


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _share(value: float | None) -> float:
    return min(1.0, max(0.0, value)) if _finite(value) and value is not None else 0.0


def _included(benchmarks: Mapping[str, object], mandatory: Sequence[str]) -> list[str]:
    """Mandatory names always count; others only when supplied (not unavailable)."""
    extra = [
        name
        for name, cmp in benchmarks.items()
        if name not in mandatory
        and getattr(cmp, "status", "unavailable") != "unavailable"
    ]
    return [*mandatory, *extra]


class RelativeStrengthScorer:
    """Outperformance margins (spec 8.2) and RS line (spec 8.3) over benchmarks."""

    name = RELATIVE_STRENGTH

    def score(self, inputs: ScoreInputs) -> GroupFraction:
        out, rs = inputs.outperformance, inputs.rs_line
        out_ok = out is not None and out.stock_valid
        rs_ok = rs is not None and rs.stock_valid
        if not (out_ok or rs_ok):
            return GroupFraction(0.0, False)
        out_mean = self._outperformance(out) if out_ok and out is not None else 0.0
        rs_mean = self._rs_line(rs) if rs_ok and rs is not None else 0.0
        notes: tuple[str, ...] = ()
        if self._industry_absent(inputs):
            notes = (INDUSTRY_ABSENT,)
        return GroupFraction(0.5 * out_mean + 0.5 * rs_mean, True, notes=notes)

    @staticmethod
    def _outperformance(out: OutperformanceResult) -> float:
        per_benchmark = []
        for name in _included(out.benchmarks, OUTPERFORMANCE_MANDATORY):
            cmp = out.benchmarks.get(name)
            if cmp is None or cmp.status != "ok":
                per_benchmark.append(0.0)
                continue
            fractions = [
                _ramp(cmp.margins.get(h), 0.0, MARGIN_FULL) for h in out.horizons
            ]
            per_benchmark.append(_mean(fractions))
        return _mean(per_benchmark)

    @staticmethod
    def _rs_line(rs: RsLineResult) -> float:
        per_benchmark = []
        for name in _included(rs.benchmarks, RS_LINE_MANDATORY):
            cmp = rs.benchmarks.get(name)
            if cmp is None or cmp.status != "ok":
                per_benchmark.append(0.0)
                continue
            per_benchmark.append(
                RS_DISTANCE_SHARE * cmp.distance_ok
                + RS_SLOPE_SHARE * cmp.slope_ok
                + RS_BONUS_SHARE * cmp.bonus
            )
        return _mean(per_benchmark)

    @staticmethod
    def _industry_absent(inputs: ScoreInputs) -> bool:
        results = [r for r in (inputs.outperformance, inputs.rs_line) if r is not None]
        for result in results:
            for name, cmp in result.benchmarks.items():
                mandatory = name in OUTPERFORMANCE_MANDATORY
                if not mandatory and cmp.status != "unavailable":
                    return False
        return True


class BaseStructureScorer:
    """Base depth (7.2), rising lows (7.4) and resistance touches (7.3)."""

    name = BASE_STRUCTURE

    def score(self, inputs: ScoreInputs) -> GroupFraction:
        depth = _ramp(inputs.base_depth, DEFAULT_MAX_DEPTH, DEPTH_BEST)
        lows = inputs.rising_lows
        res = inputs.resistance
        has_input = (
            _finite(inputs.base_depth)
            or (lows is not None and lows.enough_lows)
            or (res is not None and res.level is not None)
        )
        lows_fraction = 0.0
        if lows is not None and lows.enough_lows:
            lows_fraction = LOWS_SHARE_OF_SHARE * _share(lows.positive_share) + (
                1 - LOWS_SHARE_OF_SHARE
            ) * float(lows.slope_ok)
        res_fraction = 0.0
        if res is not None and res.level is not None:
            if res.is_plus:
                res_fraction = 1.0
            elif res.meets_minimum:
                res_fraction = RESISTANCE_MINIMUM_FRACTION
        fraction = (
            DEPTH_SHARE * depth
            + LOWS_SHARE * lows_fraction
            + RESISTANCE_SHARE * res_fraction
        )
        return GroupFraction(fraction, has_input)


class PricePositionScorer:
    """Position in the base range (spec 9) and resistance proximity bonus."""

    name = PRICE_POSITION

    def score(self, inputs: ScoreInputs) -> GroupFraction:
        pp = inputs.price_position
        if pp is None or pp.status != "ok":
            return GroupFraction(0.0, False)
        position = _ramp(pp.position, POSITION_FLOOR, 1.0)
        fraction = POSITION_SHARE * position + (1 - POSITION_SHARE) * float(
            pp.near_resistance
        )
        return GroupFraction(fraction, True)


class VolumeScorer:
    """Up/down volume ratio and pullback volume (spec 10.2)."""

    name = VOLUME

    def score(self, inputs: ScoreInputs) -> GroupFraction:
        vb = inputs.volume
        if vb is None or vb.status != "ok":
            return GroupFraction(0.0, False)
        ratio = _ramp(vb.up_down_ratio, RATIO_FLOOR, RATIO_FULL)
        declining = _share(vb.declining_share)
        pull = _ramp(vb.mean_pullback_rel, PULLBACK_REL_ZERO, PULLBACK_REL_FULL)
        fraction = (
            RATIO_SHARE * ratio
            + DECLINING_SHARE * declining
            + PULLBACK_REL_SHARE * pull
        )
        return GroupFraction(fraction, True)


class VolatilityScorer:
    """ATR contraction (spec 10.1) and pullback depth contraction (spec 7.5)."""

    name = VOLATILITY

    def score(self, inputs: ScoreInputs) -> GroupFraction:
        vc, pb = inputs.volatility, inputs.pullback
        vc_ok = vc is not None and vc.status == "ok"
        pb_ok = pb is not None and pb.status == "ok"
        if not (vc_ok or pb_ok):
            return GroupFraction(0.0, False)
        contraction = 0.0
        if vc_ok and vc is not None:
            contraction = _ramp(vc.ratio, CONTRACTION_ZERO, CONTRACTION_FULL)
        decreasing = _share(pb.decreasing_share) if pb_ok and pb is not None else 0.0
        fraction = (
            CONTRACTION_SHARE * contraction + PULLBACK_DECREASE_SHARE * decreasing
        )
        return GroupFraction(fraction, True)


class ResilienceScorer:
    """Share of tested corrections passed (ADR-012); not testable is dropped."""

    name = RESILIENCE

    def score(self, inputs: ScoreInputs) -> GroupFraction:
        cr = inputs.corrections
        if cr is None:
            return GroupFraction(0.0, False)
        if not cr.testable:
            return GroupFraction(0.0, True, dropped=True)
        per_benchmark = []
        for bench in cr.benchmarks.values():
            if bench.status == "invalid":
                per_benchmark.append(0.0)
                continue
            if bench.status != "tested":
                continue
            tested = [c for c in bench.corrections if c.status == "tested"]
            if not tested:
                per_benchmark.append(0.0)
                continue
            per_benchmark.append(sum(c.passed for c in tested) / len(tested))
        return GroupFraction(_mean(per_benchmark), True)


DEFAULT_SCORERS: tuple[GroupScorer, ...] = (
    RelativeStrengthScorer(),
    BaseStructureScorer(),
    PricePositionScorer(),
    VolumeScorer(),
    VolatilityScorer(),
    ResilienceScorer(),
)


def score_candidate(
    inputs: ScoreInputs,
    weights: Mapping[str, float] = DEFAULT_WEIGHTS,
    scorers: Sequence[GroupScorer] = DEFAULT_SCORERS,
) -> ScoreResult:
    """Score one candidate. Never raises on missing input."""
    outcomes = {s.name: s.score(inputs) for s in scorers}
    names = [s.name for s in scorers]
    kept = [n for n in names if not outcomes[n].dropped]
    kept_weight = sum(weights[n] for n in kept)
    full_weight = sum(weights[n] for n in names)
    scale = full_weight / kept_weight if kept_weight > 0 else 0.0

    effective = {n: (weights[n] * scale if n in kept else 0.0) for n in names}
    points = {
        n: min(effective[n], max(0.0, outcomes[n].fraction * effective[n]))
        for n in names
    }
    return ScoreResult(
        points=MappingProxyType(points),
        weights=MappingProxyType(effective),
        total=sum(points.values()),
        redistributed=tuple(n for n in names if outcomes[n].dropped),
        no_input=tuple(n for n in names if not outcomes[n].has_input),
        industry_absent=INDUSTRY_ABSENT in outcomes.get(RELATIVE_STRENGTH, _NONE).notes,
    )


_NONE = GroupFraction(0.0, False)
