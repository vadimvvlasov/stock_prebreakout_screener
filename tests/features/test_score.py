"""Tests for the six-group score (task 44, ADR-015). Expected values are hand-computed."""

from __future__ import annotations

import copy
import dataclasses
import math

import pytest

from screener.features.benchmark_corrections import (
    BenchmarkCorrectionResult,
    CorrectionResult,
    CorrectionsResult,
)
from screener.features.benchmark_outperformance import (
    BenchmarkComparison,
    OutperformanceResult,
)
from screener.features.price_position import PricePositionResult
from screener.features.pullback_depth import PullbackDepth
from screener.features.relative_strength_line import RsLineComparison, RsLineResult
from screener.features.resistance import Resistance
from screener.features.rising_lows import RisingLows
from screener.features.score import (
    BASE_STRUCTURE,
    DEFAULT_WEIGHTS,
    GROUPS,
    PRICE_POSITION,
    RELATIVE_STRENGTH,
    RESILIENCE,
    VOLATILITY,
    VOLUME,
    GroupFraction,
    ScoreInputs,
    score_candidate,
)
from screener.features.volatility_contraction import VolatilityContractionResult
from screener.features.volume_behaviour import VolumeBehaviourResult

HORIZONS = (126, 252)
NAMES = ("spy", "sector", "industry")


# ---- builders -------------------------------------------------------------


def outperf(
    margins: dict[str, tuple[float | None, float | None]],
    *,
    stock_valid: bool = True,
    statuses: dict[str, str] | None = None,
) -> OutperformanceResult:
    statuses = statuses or {}
    benchmarks = {}
    for name in NAMES:
        status = statuses.get(name, "ok" if name in margins else "unavailable")
        m = margins.get(name, (None, None))
        benchmarks[name] = BenchmarkComparison(
            name, status, name != "industry",  # type: ignore[arg-type]
            {}, dict(zip(HORIZONS, m, strict=True)), {},
        )  # fmt: skip
    return OutperformanceResult(HORIZONS, stock_valid, {}, benchmarks, {}, True)


def rs_line(
    flags: dict[str, tuple[bool, bool, bool]],
    *,
    stock_valid: bool = True,
    statuses: dict[str, str] | None = None,
) -> RsLineResult:
    """flags[name] = (distance_ok, slope_ok, bonus)."""
    statuses = statuses or {}
    benchmarks = {}
    for name in NAMES:
        status = statuses.get(name, "ok" if name in flags else "unavailable")
        d, s, b = flags.get(name, (False, False, False))
        benchmarks[name] = RsLineComparison(
            name, status, name != "industry", None, None, d, s, b, d and s,  # type: ignore[arg-type]
        )  # fmt: skip
    return RsLineResult(stock_valid, benchmarks, True)


def lows(share: float | None = 1.0, slope_ok: bool = True, enough: bool = True):
    return RisingLows(
        True, 5, 4, 4, 0, 0, share, 0.1, 0.1, enough, True, slope_ok
    )  # fmt: skip


def position(pos: float | None = 1.0, near: bool = True, status: str = "ok"):
    return PricePositionResult(status, pos, True, 0.0, near, False)  # type: ignore[arg-type]


def volume(
    ratio: float | None = 1.5,
    share: float | None = 1.0,
    rel: float | None = 0.8,
    status: str = "ok",
) -> VolumeBehaviourResult:
    return VolumeBehaviourResult(
        status, 1.0, 1.0, 1.0, ratio, True, 2, 2, share, rel, True  # type: ignore[arg-type]
    )  # fmt: skip


def vol_contraction(ratio: float | None = 0.6, status: str = "ok"):
    return VolatilityContractionResult(status, 1.0, 1.0, ratio, True, 4)  # type: ignore[arg-type]


def pullback(share: float | None = 1.0, status: str = "ok") -> PullbackDepth:
    return PullbackDepth(status, (0.1, 0.05), 3, 2, share)  # type: ignore[arg-type]


def corrections(
    results: dict[str, list[bool]],
    *,
    testable: bool = True,
    statuses: dict[str, str] | None = None,
) -> CorrectionsResult:
    """results[name] = pass flag of each tested correction."""
    statuses = statuses or {}
    benchmarks = {}
    for name in NAMES:
        status = statuses.get(name, "tested" if name in results else "unavailable")
        items = tuple(
            CorrectionResult(1, 5, "tested", 0.1, 0.05, p)
            for p in results.get(name, [])
        )
        benchmarks[name] = BenchmarkCorrectionResult(
            name, status, name != "industry", items, all(results.get(name, [])),  # type: ignore[arg-type]
        )  # fmt: skip
    return CorrectionsResult(benchmarks, testable, testable)


def perfect(*, industry: bool = True, testable: bool = True) -> ScoreInputs:
    names = NAMES if industry else NAMES[:2]
    return ScoreInputs(
        outperformance=outperf({n: (0.10, 0.10) for n in names}),
        rs_line=rs_line({n: (True, True, True) for n in names}),
        resistance=Resistance(100.0, 3, meets_minimum=True, is_plus=True),
        base_depth=0.10,
        rising_lows=lows(),
        price_position=position(),
        volume=volume(),
        volatility=vol_contraction(),
        pullback=pullback(),
        corrections=corrections({n: [True, True] for n in names}, testable=testable),
    )


def replace(inputs: ScoreInputs, **changes: object) -> ScoreInputs:
    return dataclasses.replace(inputs, **changes)  # type: ignore[arg-type]


# ---- weights and full input ----------------------------------------------


def test_default_weights_sum_to_100_and_match_spec() -> None:
    assert dict(DEFAULT_WEIGHTS) == {
        RELATIVE_STRENGTH: 30,
        BASE_STRUCTURE: 25,
        PRICE_POSITION: 15,
        VOLUME: 15,
        VOLATILITY: 10,
        RESILIENCE: 5,
    }
    assert sum(DEFAULT_WEIGHTS.values()) == 100


def test_score_perfect_inputs_gives_exactly_100() -> None:
    result = score_candidate(perfect())
    assert result.total == 100
    assert dict(result.points) == dict(DEFAULT_WEIGHTS)
    assert dict(result.weights) == dict(DEFAULT_WEIGHTS)
    assert result.redistributed == ()
    assert result.no_input == ()
    assert result.industry_absent is False


def test_score_empty_inputs_gives_zero_and_every_group_without_input() -> None:
    result = score_candidate(ScoreInputs())
    assert result.total == 0
    assert result.no_input == GROUPS
    assert result.redistributed == ()
    assert dict(result.weights) == dict(DEFAULT_WEIGHTS)


def test_score_mixed_inputs_matches_hand_computed_points() -> None:
    inputs = ScoreInputs(
        # Outperformance: spy margins (0.05, 0.20) -> (0.5, 1.0) mean 0.75;
        # sector (0.10, 0.0) -> (1, 0) mean 0.5; out mean 0.625.
        # RS line: spy distance+slope 0.8, sector distance only 0.4, mean 0.6.
        # fraction 0.5*0.625 + 0.5*0.6 = 0.6125 -> 30 * 0.6125 = 18.375
        outperformance=outperf({"spy": (0.05, 0.20), "sector": (0.10, 0.0)}),
        rs_line=rs_line({"spy": (True, True, False), "sector": (True, False, False)}),
        # Depth 0.175 -> 0.5; lows 5/8*0.8 + 0 = 0.5; resistance 2 touches 0.6.
        # 0.28*0.5 + 0.32*0.5 + 0.4*0.6 = 0.54 -> 25 * 0.54 = 13.5
        base_depth=0.175,
        rising_lows=lows(share=0.8, slope_ok=False),
        resistance=Resistance(100.0, 2, meets_minimum=True),
        # Position 0.75 -> 0.5, not near: 2/3 * 0.5 = 1/3 -> 15 / 3 = 5.0
        price_position=position(0.75, near=False),
        # Ratio 1.25 -> 0.5; share 0.5; rel 0.9 -> 0.5; fraction 0.5 -> 7.5
        volume=volume(1.25, 0.5, 0.9),
        # Ratio 0.8 -> 0.5; share 0.5: 0.6*0.5 + 0.4*0.5 = 0.5 -> 5.0
        volatility=vol_contraction(0.8),
        pullback=pullback(0.5),
        # spy 1 of 2 passed 0.5, sector 1 of 1 passed 1.0, mean 0.75 -> 3.75
        corrections=corrections({"spy": [True, False], "sector": [True]}),
    )
    result = score_candidate(inputs)
    assert result.points[RELATIVE_STRENGTH] == pytest.approx(18.375)
    assert result.points[BASE_STRUCTURE] == pytest.approx(13.5)
    assert result.points[PRICE_POSITION] == pytest.approx(5.0)
    assert result.points[VOLUME] == pytest.approx(7.5)
    assert result.points[VOLATILITY] == pytest.approx(5.0)
    assert result.points[RESILIENCE] == pytest.approx(3.75)
    assert result.total == pytest.approx(53.125)
    assert result.industry_absent is True


# ---- resilience: not testable vs tested and failed -----------------------


def test_resilience_not_testable_redistributes_weight_proportionally() -> None:
    result = score_candidate(perfect(testable=False))
    # 100 / 95 = 1.0526...: 30 -> 31.58, 25 -> 26.32, 15 -> 15.79, 10 -> 10.53
    expected = {
        RELATIVE_STRENGTH: 30 * 100 / 95,
        BASE_STRUCTURE: 25 * 100 / 95,
        PRICE_POSITION: 15 * 100 / 95,
        VOLUME: 15 * 100 / 95,
        VOLATILITY: 10 * 100 / 95,
        RESILIENCE: 0.0,
    }
    for name, weight in expected.items():
        assert result.weights[name] == pytest.approx(weight)
    assert result.weights[RELATIVE_STRENGTH] == pytest.approx(31.58, abs=0.005)
    assert result.weights[BASE_STRUCTURE] == pytest.approx(26.32, abs=0.005)
    assert result.weights[PRICE_POSITION] == pytest.approx(15.79, abs=0.005)
    assert result.weights[VOLATILITY] == pytest.approx(10.53, abs=0.005)
    assert sum(result.weights.values()) == pytest.approx(100)
    assert result.points[RESILIENCE] == 0
    assert result.total == pytest.approx(100)
    assert result.redistributed == (RESILIENCE,)
    assert RESILIENCE not in result.no_input


def test_resilience_not_testable_scores_same_as_all_five_groups_perfect() -> None:
    result = score_candidate(perfect(testable=False))
    assert sum(result.points.values()) == pytest.approx(100)


def test_resilience_tested_and_failed_keeps_weights_and_scores_low() -> None:
    failed = corrections({"spy": [False], "sector": [False]})
    result = score_candidate(replace(perfect(), corrections=failed))
    assert dict(result.weights) == dict(DEFAULT_WEIGHTS)
    assert result.redistributed == ()
    assert result.points[RESILIENCE] == 0
    assert result.total == pytest.approx(95)


def test_resilience_not_testable_scores_above_tested_and_failed() -> None:
    base = perfect()
    not_testable = score_candidate(
        replace(base, corrections=corrections({}, testable=False))
    )
    failed = score_candidate(
        replace(base, corrections=corrections({"spy": [False], "sector": [False]}))
    )
    # Not testable: five groups perfect scale to 100. Failed: 95 of 100.
    assert not_testable.total == pytest.approx(100)
    assert failed.total == pytest.approx(95)
    assert not_testable.total > failed.total


def test_resilience_missing_input_keeps_weight_and_is_listed() -> None:
    result = score_candidate(replace(perfect(), corrections=None))
    assert dict(result.weights) == dict(DEFAULT_WEIGHTS)
    assert result.redistributed == ()
    assert result.no_input == (RESILIENCE,)
    assert result.total == pytest.approx(95)


def test_resilience_partial_pass_ignores_unavailable_industry() -> None:
    inputs = replace(
        perfect(industry=False), corrections=corrections({"spy": [True, False]})
    )
    # one tested benchmark: 1 of 2 passed -> 0.5 * 5 = 2.5
    assert score_candidate(inputs).points[RESILIENCE] == pytest.approx(2.5)


def test_resilience_invalid_benchmark_counts_zero() -> None:
    cr = corrections({"spy": [True]}, statuses={"sector": "invalid"})
    # spy 1.0, sector invalid 0.0, mean 0.5 -> 2.5
    result = score_candidate(replace(perfect(), corrections=cr))
    assert result.points[RESILIENCE] == pytest.approx(2.5)


# ---- industry ETF ---------------------------------------------------------


def test_industry_absent_perfect_spy_and_sector_still_reach_30() -> None:
    result = score_candidate(perfect(industry=False))
    assert result.points[RELATIVE_STRENGTH] == 30
    assert result.weights[RELATIVE_STRENGTH] == 30
    assert result.industry_absent is True
    assert result.total == 100


def test_industry_present_perfect_reaches_30() -> None:
    result = score_candidate(perfect(industry=True))
    assert result.points[RELATIVE_STRENGTH] == 30
    assert result.industry_absent is False


def test_industry_present_but_weaker_scores_below_absent() -> None:
    weaker = replace(
        perfect(),
        outperformance=outperf(
            {"spy": (0.1, 0.1), "sector": (0.1, 0.1), "industry": (0.05, 0.05)}
        ),
        rs_line=rs_line(
            {
                "spy": (True, True, True),
                "sector": (True, True, True),
                "industry": (True, True, True),
            }
        ),
    )
    absent = score_candidate(perfect(industry=False)).points[RELATIVE_STRENGTH]
    present = score_candidate(weaker).points[RELATIVE_STRENGTH]
    # out mean (1 + 1 + 0.5) / 3 = 5/6, rs mean 1; fraction 11/12 -> 27.5
    assert present == pytest.approx(27.5)
    assert absent >= present


def test_industry_invalid_is_not_treated_as_absent() -> None:
    inputs = replace(
        perfect(industry=False),
        outperformance=outperf(
            {"spy": (0.1, 0.1), "sector": (0.1, 0.1)}, statuses={"industry": "invalid"}
        ),
        rs_line=rs_line(
            {"spy": (True, True, True), "sector": (True, True, True)},
            statuses={"industry": "invalid"},
        ),
    )
    result = score_candidate(inputs)
    # invalid industry counts 0 in both means: 2/3 -> 30 * 2/3 = 20
    assert result.industry_absent is False
    assert result.points[RELATIVE_STRENGTH] == pytest.approx(20.0)


# ---- relative strength details -------------------------------------------


@pytest.mark.parametrize(
    ("margin", "expected"),
    [
        (-0.05, 0.0),  # below zero
        (0.0, 0.0),  # exactly zero fails (spec 8.2)
        (0.05, 7.5),  # half of full: out mean 0.5 -> 0.5*0.5 -> 7.5 (rs part 0)
        (0.10, 15.0),  # exactly full margin
        (0.50, 15.0),  # capped
        (None, 0.0),
        (math.nan, 0.0),
    ],
)
def test_outperformance_margin_curve(margin: float | None, expected: float) -> None:
    inputs = ScoreInputs(
        outperformance=outperf({"spy": (margin, margin), "sector": (margin, margin)}),
        rs_line=rs_line({}),
    )
    # spy+sector are both at margin; industry absent. out part: 30 * 0.5 * frac.
    result = score_candidate(inputs)
    assert result.points[RELATIVE_STRENGTH] == pytest.approx(expected)


def test_rs_line_bonus_adds_points_over_plain_pass() -> None:
    plain = ScoreInputs(
        rs_line=rs_line({"spy": (True, True, False), "sector": (True, True, False)})
    )
    bonus = ScoreInputs(
        rs_line=rs_line({"spy": (True, True, True), "sector": (True, True, True)})
    )
    # plain 0.8 -> 30 * 0.5 * 0.8 = 12; bonus 1.0 -> 15
    assert score_candidate(plain).points[RELATIVE_STRENGTH] == pytest.approx(12.0)
    assert score_candidate(bonus).points[RELATIVE_STRENGTH] == pytest.approx(15.0)


def test_relative_strength_larger_margin_gives_at_least_as_many_points() -> None:
    def pts(margin: float) -> float:
        inputs = ScoreInputs(
            outperformance=outperf(
                {"spy": (margin, margin), "sector": (margin, margin)}
            )
        )
        return score_candidate(inputs).points[RELATIVE_STRENGTH]

    margins = [0.0, 0.01, 0.03, 0.05, 0.09, 0.10, 0.2]
    values = [pts(m) for m in margins]
    assert values == sorted(values)
    assert values[0] < values[-1]


def test_relative_strength_invalid_stock_gives_zero_and_no_input() -> None:
    inputs = ScoreInputs(
        outperformance=outperf(
            {"spy": (0.1, 0.1), "sector": (0.1, 0.1)}, stock_valid=False
        ),
        rs_line=rs_line({"spy": (True, True, True)}, stock_valid=False),
    )
    result = score_candidate(inputs)
    assert result.points[RELATIVE_STRENGTH] == 0
    assert RELATIVE_STRENGTH in result.no_input


def test_relative_strength_mandatory_benchmark_unavailable_counts_zero() -> None:
    inputs = ScoreInputs(
        outperformance=outperf({"spy": (0.1, 0.1)}),  # sector unavailable
        rs_line=rs_line({"spy": (True, True, True)}),
    )
    # spy 1.0, sector 0.0 -> mean 0.5 -> 15
    assert score_candidate(inputs).points[RELATIVE_STRENGTH] == pytest.approx(15.0)


# ---- missing input per group ---------------------------------------------


@pytest.mark.parametrize(
    ("group", "changes"),
    [
        (RELATIVE_STRENGTH, {"outperformance": None, "rs_line": None}),
        (
            BASE_STRUCTURE,
            {"base_depth": None, "rising_lows": None, "resistance": None},
        ),
        (
            BASE_STRUCTURE,
            {
                "base_depth": math.nan,
                "rising_lows": lows(None, False, enough=False),
                "resistance": Resistance(None, 0),
            },
        ),
        (PRICE_POSITION, {"price_position": None}),
        (PRICE_POSITION, {"price_position": position(None, False, "invalid")}),
        (VOLUME, {"volume": None}),
        (VOLUME, {"volume": volume(None, None, None, "insufficient")}),
        (VOLUME, {"volume": volume(None, None, None, "invalid")}),
        (VOLATILITY, {"volatility": None, "pullback": None}),
        (
            VOLATILITY,
            {
                "volatility": vol_contraction(None, "invalid"),
                "pullback": pullback(None, "insufficient"),
            },
        ),
        (RESILIENCE, {"corrections": None}),
    ],
)
def test_group_without_input_scores_zero_keeps_weight_and_is_listed(
    group: str, changes: dict[str, object]
) -> None:
    result = score_candidate(replace(perfect(), **changes))
    assert result.points[group] == 0
    assert result.weights[group] == DEFAULT_WEIGHTS[group]
    assert result.no_input == (group,)
    assert result.redistributed == ()
    # other groups are untouched
    for other in GROUPS:
        if other != group:
            assert result.points[other] == DEFAULT_WEIGHTS[other]
    assert result.total == pytest.approx(100 - DEFAULT_WEIGHTS[group])


# ---- monotonic, one test per group ---------------------------------------


def _points(group: str, **changes: object) -> float:
    return score_candidate(replace(ScoreInputs(), **changes)).points[group]  # type: ignore[arg-type]


def test_relative_strength_better_rs_line_gives_equal_or_more() -> None:
    worse = _points(
        RELATIVE_STRENGTH,
        rs_line=rs_line({"spy": (True, False, False), "sector": (True, False, False)}),
    )
    better = _points(
        RELATIVE_STRENGTH,
        rs_line=rs_line({"spy": (True, True, False), "sector": (True, True, False)}),
    )
    assert better > worse


@pytest.mark.parametrize(
    ("worse", "better"),
    [
        ({"base_depth": 0.25}, {"base_depth": 0.15}),
        ({"base_depth": 0.15}, {"base_depth": 0.10}),
        ({"rising_lows": lows(0.6, True)}, {"rising_lows": lows(0.8, True)}),
        ({"rising_lows": lows(0.8, False)}, {"rising_lows": lows(0.8, True)}),
        (
            {"resistance": Resistance(1.0, 2, meets_minimum=True)},
            {"resistance": Resistance(1.0, 3, meets_minimum=True, is_plus=True)},
        ),
        (
            {"resistance": Resistance(1.0, 1)},
            {"resistance": Resistance(1.0, 2, meets_minimum=True)},
        ),
    ],
)
def test_base_structure_better_input_gives_equal_or_more(worse, better) -> None:
    assert _points(BASE_STRUCTURE, **better) >= _points(BASE_STRUCTURE, **worse)
    assert _points(BASE_STRUCTURE, **better) > _points(BASE_STRUCTURE, **worse)


@pytest.mark.parametrize(
    ("worse", "better"),
    [
        (position(0.75, False), position(0.90, False)),
        (position(0.90, False), position(0.90, True)),
        (position(0.40, False), position(0.75, False)),
    ],
)
def test_price_position_better_input_gives_equal_or_more(worse, better) -> None:
    assert _points(PRICE_POSITION, price_position=better) > _points(
        PRICE_POSITION, price_position=worse
    )


@pytest.mark.parametrize(
    ("worse", "better"),
    [
        (volume(1.0, 0.5, 0.9), volume(1.3, 0.5, 0.9)),
        (volume(1.3, 0.0, 0.9), volume(1.3, 1.0, 0.9)),
        (volume(1.3, 0.5, 1.0), volume(1.3, 0.5, 0.85)),
    ],
)
def test_volume_better_input_gives_equal_or_more(worse, better) -> None:
    assert _points(VOLUME, volume=better) > _points(VOLUME, volume=worse)


@pytest.mark.parametrize(
    ("worse", "better"),
    [
        (
            {"volatility": vol_contraction(0.9), "pullback": pullback(0.5)},
            {"volatility": vol_contraction(0.7), "pullback": pullback(0.5)},
        ),
        (
            {"volatility": vol_contraction(0.7), "pullback": pullback(0.0)},
            {"volatility": vol_contraction(0.7), "pullback": pullback(1.0)},
        ),
    ],
)
def test_volatility_better_input_gives_equal_or_more(worse, better) -> None:
    assert _points(VOLATILITY, **better) > _points(VOLATILITY, **worse)


def test_resilience_better_input_gives_equal_or_more() -> None:
    worse = corrections({"spy": [True, False], "sector": [True]})
    better = corrections({"spy": [True, True], "sector": [True]})
    assert _points(RESILIENCE, corrections=better) > _points(
        RESILIENCE, corrections=worse
    )


def test_better_on_one_feature_and_equal_on_rest_never_scores_less() -> None:
    base = perfect()
    weaker = replace(base, base_depth=0.20)
    assert score_candidate(base).total >= score_candidate(weaker).total


# ---- boundaries -----------------------------------------------------------


@pytest.mark.parametrize(
    ("depth", "expected_fraction"),
    [
        (0.25, 0.0),  # at the eligibility limit
        (0.10, 1.0),  # at the best depth
        (0.05, 1.0),  # shallower is capped
        (0.30, 0.0),  # deeper than the limit is capped at zero
        (0.175, 0.5),  # midway
    ],
)
def test_base_depth_curve_boundaries(depth: float, expected_fraction: float) -> None:
    # depth share 0.28 of 25 points = 7 points at full
    points = _points(BASE_STRUCTURE, base_depth=depth)
    assert points == pytest.approx(7.0 * expected_fraction)


@pytest.mark.parametrize(
    ("pos", "expected"),
    [(0.5, 0.0), (0.75, 5.0), (1.0, 10.0), (1.2, 10.0), (0.2, 0.0)],
)
def test_position_curve_boundaries(pos: float, expected: float) -> None:
    # 10 of 15 points from position: zero at 0.5, half at 0.75, full at 1.0
    assert _points(
        PRICE_POSITION, price_position=position(pos, False)
    ) == pytest.approx(expected)


def test_proximity_bonus_is_five_points() -> None:
    near = _points(PRICE_POSITION, price_position=position(0.5, True))
    assert near == pytest.approx(5.0)


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [(1.0, 0.0), (1.25, 3.0), (1.5, 6.0), (2.0, 6.0), (0.8, 0.0)],
)
def test_volume_ratio_curve_boundaries(ratio: float, expected: float) -> None:
    # ratio part is 6 of 15 points
    assert _points(VOLUME, volume=volume(ratio, 0.0, 1.0)) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [(1.0, 0.0), (0.8, 3.0), (0.6, 6.0), (0.3, 6.0), (1.2, 0.0)],
)
def test_contraction_ratio_curve_boundaries(ratio: float, expected: float) -> None:
    # contraction part is 6 of 10 points: zero at 1.0, full at 0.6
    got = _points(VOLATILITY, volatility=vol_contraction(ratio), pullback=pullback(0.0))
    assert got == pytest.approx(expected)


def test_volume_no_pullbacks_still_scores_up_down_ratio() -> None:
    vb = volume(1.5, None, None)
    assert _points(VOLUME, volume=vb) == pytest.approx(6.0)
    result = score_candidate(ScoreInputs(volume=vb))
    assert VOLUME not in result.no_input


# ---- invariants -----------------------------------------------------------


@pytest.mark.parametrize(
    "inputs",
    [
        perfect(),
        perfect(industry=False),
        perfect(testable=False),
        ScoreInputs(),
        replace(perfect(), base_depth=-1.0, volume=volume(math.inf, 5.0, -3.0)),
        replace(perfect(), price_position=position(math.nan, True)),
        replace(perfect(), pullback=pullback(7.0), volatility=vol_contraction(-4.0)),
    ],
)
def test_points_stay_within_bounds_and_total_is_sum(inputs: ScoreInputs) -> None:
    result = score_candidate(inputs)
    for name in GROUPS:
        assert 0 <= result.points[name] <= result.weights[name] + 1e-12
    assert result.total == pytest.approx(sum(result.points.values()))
    assert 0 <= result.total <= 100 + 1e-9
    assert sum(result.weights.values()) == pytest.approx(100)


def test_score_is_deterministic_and_does_not_mutate_inputs() -> None:
    inputs = perfect(industry=False, testable=False)
    snapshot = repr(copy.deepcopy(inputs))
    first = score_candidate(inputs)
    second = score_candidate(inputs)
    assert first == second
    assert repr(inputs) == snapshot


def test_result_is_immutable() -> None:
    result = score_candidate(perfect())
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.total = 1.0  # type: ignore[misc]
    with pytest.raises(TypeError):
        result.points["x"] = 1.0  # type: ignore[index]
    with pytest.raises(TypeError):
        result.weights["x"] = 1.0  # type: ignore[index]


def test_score_never_raises_on_empty_or_garbage_results() -> None:
    inputs = ScoreInputs(
        outperformance=outperf({}, stock_valid=True),
        rs_line=rs_line({}),
        resistance=Resistance(None, 0),
        corrections=corrections({}, testable=True),
    )
    result = score_candidate(inputs)
    assert result.total == 0


# ---- injection (open/closed, dependency inversion) -----------------------


class _FixedScorer:
    def __init__(self, name: str, fraction: float, dropped: bool = False) -> None:
        self.name = name
        self._fraction = fraction
        self._dropped = dropped

    def score(self, inputs: ScoreInputs) -> GroupFraction:
        return GroupFraction(self._fraction, True, self._dropped)


def test_custom_scorers_and_weights_are_injected() -> None:
    scorers = (_FixedScorer("a", 0.5), _FixedScorer("b", 1.0))
    result = score_candidate(ScoreInputs(), {"a": 60.0, "b": 40.0}, scorers)
    # a: 0.5 * 60 = 30, b: 1.0 * 40 = 40
    assert result.points["a"] == pytest.approx(30.0)
    assert result.points["b"] == pytest.approx(40.0)
    assert result.total == pytest.approx(70.0)


def test_fraction_above_one_is_clipped_to_group_weight() -> None:
    result = score_candidate(
        ScoreInputs(),
        {"a": 60.0, "b": 40.0},
        (_FixedScorer("a", 3.0), _FixedScorer("b", -1.0)),
    )
    assert result.points["a"] == 60.0
    assert result.points["b"] == 0.0


def test_dropped_group_weight_is_spread_in_proportion() -> None:
    scorers = (
        _FixedScorer("a", 1.0),
        _FixedScorer("b", 1.0),
        _FixedScorer("c", 0.0, True),
    )
    result = score_candidate(ScoreInputs(), {"a": 50.0, "b": 30.0, "c": 20.0}, scorers)
    # kept 80, scale 100/80: a 62.5, b 37.5
    assert result.weights["a"] == pytest.approx(62.5)
    assert result.weights["b"] == pytest.approx(37.5)
    assert result.total == pytest.approx(100.0)
