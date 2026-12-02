"""Tests for the ATR contraction feature (ADR-010)."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from screener.features.volatility_contraction import (
    CONTRACTION_RATIO_LIMIT,
    VolatilityContractionResult,
    volatility_contraction,
)


def base30(first: float, middle: float, last: float) -> np.ndarray:
    """30 rows: n = 10, first 10 rows, middle 10 rows, last 10 rows."""
    return np.array([first] * 10 + [middle] * 10 + [last] * 10)


def test_limit_constant_is_point_eight():
    assert CONTRACTION_RATIO_LIMIT == 0.80


def test_ratio_exactly_at_limit_is_contracted():
    # first mean 0.05, last mean 0.04, ratio 0.04 / 0.05 = 0.8
    r = volatility_contraction(base30(0.05, 0.07, 0.04), 30)
    assert r.status == "ok"
    assert r.first_mean == pytest.approx(0.05)
    assert r.last_mean == pytest.approx(0.04)
    assert r.ratio == pytest.approx(0.8)
    assert r.contracted is True


def test_ratio_just_above_limit_is_not_contracted():
    # 0.041 / 0.05 = 0.82
    r = volatility_contraction(base30(0.05, 0.05, 0.041), 30)
    assert r.ratio == pytest.approx(0.82)
    assert r.contracted is False


def test_strong_decline_is_contracted():
    # 0.03 / 0.05 = 0.6
    r = volatility_contraction(base30(0.05, 0.05, 0.03), 30)
    assert r.ratio == pytest.approx(0.6)
    assert r.contracted is True


def test_rising_volatility_gives_ratio_above_one_without_error():
    # 0.06 / 0.05 = 1.2
    r = volatility_contraction(base30(0.05, 0.05, 0.06), 30)
    assert r.status == "ok"
    assert r.ratio == pytest.approx(1.2)
    assert r.contracted is False


def test_middle_values_do_not_change_result():
    a = volatility_contraction(base30(0.05, 0.01, 0.04), 30)
    b = volatility_contraction(base30(0.05, 0.99, 0.04), 30)
    assert a == b


def test_non_monotonic_thirds_with_same_means_give_same_result():
    # first third mean 0.05 and last third mean 0.04 in both cases
    smooth = base30(0.05, 0.05, 0.04)
    first = [0.09, 0.01] * 5  # mean 0.05
    last = [0.01, 0.07] * 5  # mean 0.04
    jagged = np.array(first + [0.05] * 10 + last)
    a = volatility_contraction(smooth, 30)
    b = volatility_contraction(jagged, 30)
    assert b.ratio == pytest.approx(a.ratio)
    assert b.contracted is True


@pytest.mark.parametrize(
    ("length", "n", "first_rows", "last_rows"),
    [
        (13, 4, range(4), range(9, 13)),  # middle rows 4-8 (5 rows)
        (14, 4, range(4), range(10, 14)),  # middle rows 4-9 (6 rows)
        (15, 5, range(5), range(10, 15)),  # middle rows 5-9 (5 rows)
        (52, 17, range(17), range(35, 52)),  # middle rows 17-34
    ],
)
def test_thirds_use_exact_rows(length, n, first_rows, last_rows):
    # Row i holds 1 + i, so the expected means are hand-computed from indices.
    values = 1.0 + np.arange(length)
    r = volatility_contraction(values, length)
    assert r.n == n
    assert r.first_mean == pytest.approx(sum(1.0 + i for i in first_rows) / n)
    assert r.last_mean == pytest.approx(sum(1.0 + i for i in last_rows) / n)


def test_only_last_base_length_rows_are_used():
    history = np.concatenate([np.full(20, 9.0), base30(0.05, 0.05, 0.04)])
    r = volatility_contraction(history, 30)
    assert r.first_mean == pytest.approx(0.05)
    assert r.last_mean == pytest.approx(0.04)


@pytest.mark.parametrize("length", [12, 0, -5, 53])
def test_base_length_out_of_bounds_is_invalid(length):
    r = volatility_contraction(np.full(60, 0.05), length)
    assert (r.status, r.ratio, r.contracted) == ("invalid", None, False)


def test_base_longer_than_series_is_invalid():
    r = volatility_contraction(np.full(20, 0.05), 30)
    assert (r.status, r.ratio, r.contracted) == ("invalid", None, False)


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf, -0.01])
@pytest.mark.parametrize("index", [0, 9, 20, 29])
def test_bad_value_in_used_third_is_invalid(bad, index):
    values = base30(0.05, 0.05, 0.03)
    values[index] = bad
    r = volatility_contraction(values, 30)
    assert (r.status, r.ratio, r.contracted) == ("invalid", None, False)


@pytest.mark.parametrize("bad", [np.nan, np.inf, -1.0])
def test_bad_value_in_middle_or_before_base_is_ignored(bad):
    values = np.concatenate([[bad], base30(0.05, 0.05, 0.03)])
    values[1 + 15] = bad  # a middle row
    r = volatility_contraction(values, 30)
    assert r.status == "ok"
    assert r.contracted is True


def test_zero_first_mean_is_invalid_without_division_error():
    r = volatility_contraction(base30(0.0, 0.05, 0.03), 30)
    assert (r.status, r.ratio, r.contracted) == ("invalid", None, False)


def test_two_dimensional_input_raises():
    with pytest.raises(ValueError, match="1-D"):
        volatility_contraction(np.full((30, 2), 0.05), 30)


def test_later_weeks_do_not_change_result_for_earlier_decision_week():
    values = np.concatenate([np.full(5, 0.07), base30(0.05, 0.06, 0.04)])
    at_t = volatility_contraction(values, 30)
    extended = np.concatenate([values, [0.5, 0.9, 0.1]])
    # Decision week t is still the same row: slice the extended series at t.
    assert volatility_contraction(extended[: values.size], 30) == at_t


def test_result_is_frozen_and_has_no_passed_field():
    r = volatility_contraction(base30(0.05, 0.05, 0.04), 30)
    assert isinstance(r, VolatilityContractionResult)
    assert "passed" not in {f.name for f in dataclasses.fields(r)}
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.contracted = False  # type: ignore[misc]
