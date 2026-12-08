from dataclasses import FrozenInstanceError, replace
from datetime import date

import pytest

from screener.domain.walk_forward import (
    DateRange,
    WalkForwardConfig,
    WalkForwardMode,
    split_walk_forward,
)

# Base: start 2020-01-01, train 100d, val 30d, step 30d, gap 0, 3 folds.
# fold0 train 2020-01-01..2020-04-09 (Jan31+Feb29+Mar31=91, +9 = Apr 9),
# val 2020-04-10..2020-05-09; fold1 val 2020-05-10..2020-06-08;
# fold2 val 2020-06-09..2020-07-08. OOS from 2020-07-09.
BASE = WalkForwardConfig(
    start=date(2020, 1, 1),
    end=date(2020, 12, 31),
    oos_start=date(2020, 7, 9),
    fold_count=3,
    step_days=30,
    train_days=100,
    validation_days=30,
    gap_days=0,
    mode=WalkForwardMode.EXPANDING,
)


def d(m, day):
    return date(2020, m, day)


def test_expanding_first_and_last_fold_have_hand_computed_dates():
    s = split_walk_forward(BASE)
    assert s.folds[0].train == DateRange(d(1, 1), d(4, 9))
    assert s.folds[0].validation == DateRange(d(4, 10), d(5, 9))
    assert s.folds[2].validation == DateRange(d(6, 9), d(7, 8))
    assert s.oos == DateRange(d(7, 9), d(12, 31))


def test_expanding_train_start_fixed_and_end_grows():
    s = split_walk_forward(BASE)
    assert [f.train.start for f in s.folds] == [d(1, 1)] * 3
    # step 30 days: Apr 9, May 9, Jun 8
    assert [f.train.end for f in s.folds] == [d(4, 9), d(5, 9), d(6, 8)]


def test_rolling_windows_same_length_and_move_by_step():
    s = split_walk_forward(replace(BASE, mode=WalkForwardMode.ROLLING))
    assert [f.train.start for f in s.folds] == [d(1, 1), d(1, 31), d(3, 1)]
    for f in s.folds:
        assert (f.train.end - f.train.start).days + 1 == 100


def test_gap_separates_train_and_validation():
    s = split_walk_forward(replace(BASE, gap_days=5, oos_start=d(7, 20)))
    f = s.folds[0]
    assert f.train.end == d(4, 9)
    assert f.validation.start == d(4, 15)  # 5 days skipped: Apr 10..14


def test_validation_adjacent_to_next_when_step_equals_validation():
    s = split_walk_forward(BASE)
    assert s.folds[1].validation.start == date(2020, 5, 10)
    assert s.folds[0].validation.end == date(2020, 5, 9)


def test_validation_gap_between_folds_when_step_larger():
    s = split_walk_forward(replace(BASE, step_days=31, oos_start=d(7, 20)))
    assert s.folds[0].validation.end == d(5, 9)
    assert s.folds[1].validation.start == d(5, 11)


def test_single_fold():
    s = split_walk_forward(replace(BASE, fold_count=1))
    assert len(s.folds) == 1
    assert s.folds[0].validation == DateRange(d(4, 10), d(5, 9))


def test_oos_directly_after_last_validation_is_allowed():
    s = split_walk_forward(BASE)
    assert s.folds[-1].validation.end == date(2020, 7, 8)
    assert s.oos.start == date(2020, 7, 9)


def test_oos_overlapping_last_validation_by_one_day_raises():
    with pytest.raises(ValueError, match="touches OOS"):
        split_walk_forward(replace(BASE, oos_start=d(7, 8)))


def test_oos_one_day_after_last_validation_leaves_gap_and_passes():
    s = split_walk_forward(replace(BASE, oos_start=d(7, 10)))
    assert s.oos.start == d(7, 10)


def test_window_larger_than_history_raises():
    with pytest.raises(ValueError, match="touches OOS"):
        split_walk_forward(replace(BASE, train_days=400))


def test_zero_folds_raises():
    with pytest.raises(ValueError, match="fold_count"):
        split_walk_forward(replace(BASE, fold_count=0))


@pytest.mark.parametrize("field", ["step_days", "train_days", "validation_days"])
def test_non_positive_sizes_raise(field):
    with pytest.raises(ValueError, match=field):
        split_walk_forward(replace(BASE, **{field: 0}))


def test_negative_gap_raises():
    with pytest.raises(ValueError, match="gap_days"):
        split_walk_forward(replace(BASE, gap_days=-1))


def test_step_smaller_than_validation_raises_overlap():
    with pytest.raises(ValueError, match="overlap"):
        split_walk_forward(replace(BASE, step_days=29))


def test_inverted_overall_range_raises():
    with pytest.raises(ValueError, match="inverted"):
        split_walk_forward(replace(BASE, start=date(2021, 1, 1)))


def test_oos_start_after_end_raises():
    with pytest.raises(ValueError, match="oos_start"):
        split_walk_forward(replace(BASE, oos_start=date(2021, 1, 1)))


def test_invalid_mode_raises():
    with pytest.raises(TypeError, match="mode"):
        split_walk_forward(replace(BASE, mode="expanding"))


def test_inverted_date_range_raises():
    with pytest.raises(ValueError, match="inverted"):
        DateRange(d(2, 2), d(2, 1))


def test_result_is_immutable_and_deterministic():
    a = split_walk_forward(BASE)
    assert a == split_walk_forward(BASE)
    with pytest.raises(FrozenInstanceError):
        a.oos = a.folds[0].train  # type: ignore[misc]
    assert isinstance(a.folds, tuple)


def test_every_range_ends_before_oos_start():
    s = split_walk_forward(BASE)
    for f in s.folds:
        assert f.train.end < s.oos.start
        assert f.validation.end < s.oos.start
        assert f.train.end < f.validation.start
