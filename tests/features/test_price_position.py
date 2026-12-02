"""Tests for price position and resistance proximity (ADR-009)."""

from __future__ import annotations

import dataclasses
import math

import pytest

from screener.features.price_position import PricePositionResult, price_position

NAN = math.nan
INF = math.inf


def run(
    close: float,
    low: float = 100.0,
    high: float = 200.0,
    resistance: float | None = 200.0,
):
    return price_position(low, high, close, resistance)


# Range 100..200, width 100, so position = (close - 100) / 100.
@pytest.mark.parametrize(
    ("close", "position", "passed"),
    [
        (175.0, 0.75, True),  # (175-100)/100 = 0.75 exactly, inclusive
        (174.99, 0.7499, False),  # one step below
        (175.01, 0.7501, True),  # one step above
        (100.0, 0.0, False),  # at the low
        (200.0, 1.0, True),  # at the high
        (250.0, 1.5, True),  # above the high, not clipped: 150/100
        (50.0, -0.5, False),  # below the low, not clipped: -50/100
    ],
)
def test_position_values_and_threshold(close, position, passed):
    result = run(close)
    assert result.status == "ok"
    assert result.position == pytest.approx(position, abs=1e-12)
    assert result.passed is passed


def test_position_exactly_at_threshold_is_exact_float():
    assert run(175.0).position == 0.75


@pytest.mark.parametrize(
    ("low", "high", "close"),
    [
        (100.0, 100.0, 100.0),  # high == low
        (100.0, 90.0, 95.0),  # high < low
        (NAN, 200.0, 150.0),
        (100.0, NAN, 150.0),
        (100.0, 200.0, NAN),
        (INF, 200.0, 150.0),
        (100.0, INF, 150.0),
        (100.0, 200.0, INF),
        (-INF, 200.0, 150.0),
        (0.0, 200.0, 150.0),
        (-1.0, 200.0, 150.0),
        (100.0, 0.0, 150.0),
        (100.0, -5.0, 150.0),
        (100.0, 200.0, 0.0),
        (100.0, 200.0, -1.0),
    ],
)
def test_invalid_input_gives_invalid_status_and_fails(low, high, close):
    result = price_position(low, high, close, 200.0)
    assert result.status == "invalid"
    assert result.position is None
    assert result.passed is False


# Resistance 100, distance = (100 - close) / 100.
@pytest.mark.parametrize(
    ("close", "distance", "near", "above"),
    [
        (95.0, 0.05, True, False),  # 5/100 = 0.05 exactly, inclusive
        (94.99, 0.0501, False, False),  # one step below the limit
        (100.0, 0.0, True, False),  # at the level
        (101.0, -0.01, True, True),  # above the level: -1/100
    ],
)
def test_distance_boundaries(close, distance, near, above):
    result = price_position(100.0, 200.0, close, 100.0)
    assert result.distance == pytest.approx(distance, abs=1e-12)
    assert result.near_resistance is near
    assert result.above_resistance is above


def test_distance_at_limit_is_exact_float():
    assert price_position(100.0, 200.0, 95.0, 100.0).distance == 0.05


@pytest.mark.parametrize("resistance", [None, NAN, INF, -INF, 0.0, -10.0])
def test_unusable_resistance_gives_no_distance_and_keeps_position(resistance):
    result = price_position(100.0, 200.0, 175.0, resistance)
    assert result.distance is None
    assert result.near_resistance is False
    assert result.above_resistance is False
    # position test unaffected: 0.75 passes
    assert result.status == "ok"
    assert result.position == 0.75
    assert result.passed is True


def test_near_resistance_false_does_not_block_pass():
    # position (180-100)/100 = 0.8 passes; distance (300-180)/300 = 0.4 is far
    result = price_position(100.0, 200.0, 180.0, 300.0)
    assert result.passed is True
    assert result.near_resistance is False


def test_near_resistance_true_does_not_rescue_failed_position():
    # position (150-100)/100 = 0.5 fails; distance (152-150)/152 ~ 0.013 is near
    result = price_position(100.0, 200.0, 150.0, 152.0)
    assert result.passed is False
    assert result.near_resistance is True


def test_invalid_range_still_computes_distance():
    # high == low is invalid for position; the bonus depends on close and level only
    result = price_position(100.0, 100.0, 95.0, 100.0)
    assert result.status == "invalid"
    assert result.passed is False
    assert result.distance == 0.05


def test_result_is_immutable():
    result = run(175.0)
    assert isinstance(result, PricePositionResult)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.passed = False  # type: ignore[misc]


def test_result_is_deterministic_for_same_inputs():
    assert run(175.0) == run(175.0)
