"""Tests for the volume behaviour features (ADR-011).

``make`` builds a 13-week base from a pattern string: U up, D down, F flat
week versus the previous close (the closes only matter by direction).
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from screener.features.volume_behaviour import (
    DECLINING_SHARE_MIN,
    MIN_PULLBACK_WEEKS,
    OUTLIER_CAP,
    VolumeBehaviourResult,
    volume_behaviour,
)

STEP = {"U": 1.0, "D": -1.0, "F": 0.0}


def make(pattern: str, vols: list[float]) -> tuple[np.ndarray, np.ndarray]:
    closes = [100.0]
    for ch in pattern:
        closes.append(closes[-1] + STEP[ch])
    # volume[0] belongs to the close before the base and is never used
    return np.array(closes), np.array([7.0, *vols])


def run(pattern: str, vols: list[float]) -> VolumeBehaviourResult:
    c, v = make(pattern, vols)
    return volume_behaviour(c, v, len(pattern))


def test_constants_match_adr():
    assert OUTLIER_CAP == 3.0
    assert MIN_PULLBACK_WEEKS == 2
    assert DECLINING_SHARE_MIN == 0.5


def test_up_down_values_on_13_week_series():
    # UUDDDUUDUUUUU, volumes sum 1300 -> baseline 100 (median 100, cap 300 inactive)
    # up volumes 100+120+140+130+110+100*4 = 1000 over 9 weeks -> up_rel 1000/9/100
    # down volumes 80+70+60+90 = 300 over 4 weeks -> down_rel 0.75
    # ratio = (10/9) / 0.75 = 40/27
    vols = [100, 120, 80, 70, 60, 140, 130, 90, 110, 100, 100, 100, 100]
    r = run("UUDDDUUDUUUUU", vols)
    assert r.status == "ok"
    assert r.baseline == pytest.approx(100.0)
    assert r.up_rel == pytest.approx(10 / 9)
    assert r.down_rel == pytest.approx(0.75)
    assert r.up_down_ratio == pytest.approx(40 / 27)
    assert r.up_dominant is True


def test_single_pullback_declining_values():
    # same series: one run (weeks 3-5, volumes 80,70,60) falling; week 8 is alone
    vols = [100, 120, 80, 70, 60, 140, 130, 90, 110, 100, 100, 100, 100]
    r = run("UUDDDUUDUUUUU", vols)
    assert r.pullback_count == 1
    assert r.declining_count == 1
    assert r.declining_share == pytest.approx(1.0)
    assert r.mean_pullback_rel == pytest.approx(0.7)  # (0.8+0.7+0.6)/3
    assert r.both_confirmed is True


def test_down_weeks_heavier_gives_ratio_below_one_without_error():
    # ups 9 * 80 = 720, downs 4 * 145 = 580, total 1300, baseline 100
    # up_rel 0.8, down_rel 1.45, ratio 0.8 / 1.45
    vols = [80, 80, 145, 145, 145, 80, 80, 145, 80, 80, 80, 80, 80]
    r = run("UUDDDUUDUUUUU", vols)
    assert r.status == "ok"
    assert r.up_down_ratio == pytest.approx(0.8 / 1.45)
    assert r.up_dominant is False
    assert r.both_confirmed is False


def test_equal_volumes_ratio_exactly_one_is_not_dominant():
    r = run("UUDDDUUDUUUUU", [100] * 13)
    assert r.up_down_ratio == 1.0
    assert r.up_dominant is False


def test_flat_volume_in_pullback_is_not_declining():
    # run weeks 3-5 all 145: slope 0 is not declining
    vols = [80, 80, 145, 145, 145, 80, 80, 145, 80, 80, 80, 80, 80]
    r = run("UUDDDUUDUUUUU", vols)
    assert r.pullback_count == 1
    assert r.declining_count == 0
    assert r.declining_share == 0.0


def test_two_pullbacks_one_declining_share_half_and_confirmed():
    # UDDDUDDDUUUUU: run1 weeks 2-4 vols 90,80,70 falling; run2 weeks 6-8 70,80,90 rising
    # ups: 130+130+5*112 = 820 /7 weeks; downs 480/6 = 80; baseline 1300/13 = 100
    # up_rel 1.1714..., down_rel 0.8, ratio 1.4643 > 1 -> up_dominant
    vols = [130, 90, 80, 70, 130, 70, 80, 90, 112, 112, 112, 112, 112]
    r = run("UDDDUDDDUUUUU", vols)
    assert r.baseline == pytest.approx(100.0)
    assert r.up_down_ratio == pytest.approx((820 / 700) / 0.8)
    assert r.pullback_count == 2
    assert r.declining_count == 1
    assert r.declining_share == 0.5
    assert r.mean_pullback_rel == pytest.approx(0.8)
    assert r.both_confirmed is True  # share 0.5 is inclusive


def test_both_confirmed_false_when_share_below_half():
    # UDDUDDUDDUUUU: run1 vols (100, 90) falling; run2 (70, 100) and run3 (70, 100) rising
    # declining 1 of 3 -> share 1/3 < 0.5; ups are heavy (150) so up_dominant is True
    vols = [150, 100, 90, 150, 70, 100, 150, 70, 100, 150, 150, 150, 150]
    r = run("UDDUDDUDDUUUU", vols)
    assert r.up_dominant is True
    assert r.pullback_count == 3
    assert r.declining_count == 1
    assert r.declining_share == pytest.approx(1 / 3)
    assert r.both_confirmed is False


def test_single_down_week_is_not_a_pullback_but_counts_in_feature_one():
    # UUUUDUUUUUUUU: one lone down week
    r = run("UUUUDUUUUUUUU", [100, 100, 100, 100, 60] + [100] * 8)
    assert r.status == "ok"
    assert r.down_rel == pytest.approx(60 / (1260 / 13))
    assert r.pullback_count is None
    assert r.declining_count is None
    assert r.declining_share is None
    assert r.mean_pullback_rel is None
    assert r.both_confirmed is False


def test_flat_week_is_in_neither_group_and_breaks_a_down_run():
    # UUDDFDDUUUUUU: flat week 5 has volume 130, others 100; baseline 1330/13
    # runs are weeks 3-4 and 6-7 (two runs); the flat week would otherwise join them
    vols = [100, 100, 100, 100, 130, 100, 100, 100, 100, 100, 100, 100, 100]
    r = run("UUDDFDDUUUUUU", vols)
    base = 1330 / 13
    assert r.baseline == pytest.approx(base)
    assert r.pullback_count == 2
    assert r.up_rel == pytest.approx(100 / base)  # flat 130 is not in the up mean
    assert r.down_rel == pytest.approx(100 / base)


def test_outlier_ten_times_median_is_capped_at_three_times():
    # week 1 (up) 1000, others 100: median 100, cap 300; baseline (1200+300)/13
    r = run("UUDDDUUDUUUUU", [1000] + [100] * 12)
    assert r.baseline == pytest.approx(1500 / 13)
    assert r.up_rel == pytest.approx(((300 + 800) / 9) / (1500 / 13))


def test_volume_exactly_at_cap_is_unchanged():
    at_cap = run("UUDDDUUDUUUUU", [300] + [100] * 12)
    assert at_cap.baseline == pytest.approx(1500 / 13)
    just_above = run("UUDDDUUDUUUUU", [301] + [100] * 12)
    assert just_above.baseline == at_cap.baseline


def test_gap_up_open_but_lower_close_is_a_down_week():
    # only closes matter: a week that opened far above the prior close but
    # closed below it appears as close[i] < close[i-1], so it is down
    c = np.array(
        [100.0] * 1 + [101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 99]
    )
    v = np.array([7.0] + [100.0] * 12 + [200.0])
    r = volume_behaviour(c, v, 13)
    assert r.status == "ok"
    assert r.down_rel == pytest.approx(200 / (1400 / 13))


@pytest.mark.parametrize("length", [12, 53])
def test_base_length_out_of_range_is_invalid(length):
    c, v = np.arange(1.0, 100.0), np.ones(99)
    r = volume_behaviour(c, v, length)
    assert r.status == "invalid"
    assert r.up_down_ratio is None
    assert r.up_dominant is False
    assert r.both_confirmed is False


def test_base_longer_than_arrays_is_invalid():
    # 13 weeks need 14 closes
    r = volume_behaviour(np.arange(1.0, 14.0), np.ones(13), 13)
    assert r.status == "invalid"
    assert r.baseline is None


@pytest.mark.parametrize("bad", [np.nan, np.inf, -1.0, 0.0])
def test_bad_volume_in_base_is_invalid(bad):
    c, v = make("UUDDDUUDUUUUU", [100] * 13)
    v[5] = bad
    assert volume_behaviour(c, v, 13).status == "invalid"


@pytest.mark.parametrize("bad", [np.nan, np.inf, -1.0, 0.0])
def test_bad_close_in_base_is_invalid(bad):
    c, v = make("UUDDDUUDUUUUU", [100] * 13)
    c[0] = bad  # the close before the base is used too
    assert volume_behaviour(c, v, 13).status == "invalid"


def test_bad_rows_before_base_are_ignored():
    c, v = make(
        "UUDDDUUDUUUUU", [100, 120, 80, 70, 60, 140, 130, 90, 110, 100, 100, 100, 100]
    )
    c = np.concatenate([[np.nan, -5.0], c])
    v = np.concatenate([[np.nan, 0.0], v])
    r = volume_behaviour(c, v, 13)
    assert r.status == "ok"
    assert r.up_down_ratio == pytest.approx(40 / 27)


@pytest.mark.parametrize("pattern", ["U" * 13, "D" * 13, "F" * 13])
def test_no_up_or_no_down_weeks_is_insufficient(pattern):
    r = run(pattern, [100] * 13)
    assert r.status == "insufficient"
    assert r.up_down_ratio is None
    assert r.up_dominant is False
    assert r.both_confirmed is False


def test_non_1d_input_raises():
    with pytest.raises(ValueError):
        volume_behaviour(np.ones((14, 1)), np.ones(14), 13)


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        volume_behaviour(np.ones(14), np.ones(15), 13)


def test_appending_later_weeks_does_not_change_earlier_result():
    c, v = make(
        "UUDDDUUDUUUUU", [100, 120, 80, 70, 60, 140, 130, 90, 110, 100, 100, 100, 100]
    )
    before = volume_behaviour(c, v, 13)
    c2 = np.concatenate([c, [50.0, 400.0]])
    v2 = np.concatenate([v, [9999.0, 1.0]])
    assert volume_behaviour(c2[: c.size], v2[: v.size], 13) == before


def test_result_is_frozen_and_has_no_passed_field():
    r = run("UUDDDUUDUUUUU", [100] * 13)
    assert "passed" not in {f.name for f in dataclasses.fields(r)}
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.up_dominant = True  # type: ignore[misc]
