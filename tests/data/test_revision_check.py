import numpy as np
import pandas as pd
import pytest

from screener.data.revision_check import (
    InvalidRevisionIndexError,
    MissingRevisionColumnsError,
    RevisionChecker,
    RevisionConfig,
)
from screener.domain.enums import BarQuality

# Synthetic data (synthetic=True): hand-made bars, not from any provider.
DAYS = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])


def make_bars(close=(100.0, 101.0, 102.0), index=DAYS, volume=1000.0):
    return pd.DataFrame(
        {
            "Open": 99.0,
            "High": 103.0,
            "Low": 98.0,
            "Close": list(close),
            "Volume": volume,
        },
        index=index,
    )


def test_changed_close_is_reported_as_revised_with_old_and_new_values():
    later = make_bars(close=(100.0, 105.0, 102.0))
    [bar] = RevisionChecker().check(make_bars(), later)
    assert bar.day == pd.Timestamp("2024-01-03").date()
    assert bar.status is BarQuality.REVISED
    assert bar.changed_columns == ("Close",)
    assert (bar.changes[0].old, bar.changes[0].new) == (101.0, 105.0)


def test_identical_frames_report_nothing():
    assert RevisionChecker().check(make_bars(), make_bars()) == []


def test_several_changed_columns_are_all_listed():
    later = make_bars()
    later.loc[DAYS[0], ["Open", "Volume"]] = [98.0, 2000.0]
    [bar] = RevisionChecker().check(make_bars(), later)
    assert bar.changed_columns == ("Open", "Volume")


@pytest.mark.parametrize(
    ("new_close", "revised"),
    [
        (101.0, False),  # 1/100 = 0.01 == tolerance: not revised
        (101.5, True),  # 1.5 > 100 * 0.01
        (99.0, False),  # down by exactly tolerance
        (98.5, True),
    ],
)
def test_revision_tolerance_boundary(new_close, revised):
    checker = RevisionChecker(RevisionConfig(revision_tolerance=0.01))
    result = checker.check(
        make_bars(close=(100.0,), index=DAYS[:1]),
        make_bars(close=(new_close,), index=DAYS[:1]),
    )
    assert (len(result) == 1) is revised


def test_tiny_change_counts_with_default_exact_tolerance():
    later = make_bars(close=(100.0 + 1e-9, 101.0, 102.0))
    assert len(RevisionChecker().check(make_bars(), later)) == 1


def test_nan_equals_nan():
    a = make_bars(close=(np.nan, 101.0, 102.0))
    assert RevisionChecker().check(a, a.copy()) == []


def test_nan_versus_number_is_a_change_in_both_directions():
    nan_frame = make_bars(close=(np.nan, 101.0, 102.0))
    assert len(RevisionChecker().check(nan_frame, make_bars())) == 1
    assert len(RevisionChecker().check(make_bars(), nan_frame)) == 1


def test_dates_in_only_one_fetch_are_not_reported():
    later = make_bars(
        close=(1.0, 2.0), index=pd.to_datetime(["2024-01-04", "2024-01-05"])
    )
    [bar] = RevisionChecker().check(make_bars(), later)  # only 2024-01-04 overlaps
    assert bar.day == pd.Timestamp("2024-01-04").date()


def test_inputs_are_not_modified():
    a, b = make_bars(), make_bars(close=(100.0, 105.0, 102.0))
    a0, b0 = a.copy(deep=True), b.copy(deep=True)
    RevisionChecker().check(a, b)
    pd.testing.assert_frame_equal(a, a0)
    pd.testing.assert_frame_equal(b, b0)


@pytest.mark.parametrize("which", ["earlier", "later"])
def test_duplicate_dates_raise(which):
    dup = make_bars(index=pd.to_datetime(["2024-01-02"] * 3))
    args = (dup, make_bars()) if which == "earlier" else (make_bars(), dup)
    with pytest.raises(InvalidRevisionIndexError):
        RevisionChecker().check(*args)


def test_empty_frames_return_empty():
    empty = make_bars().iloc[:0]
    assert RevisionChecker().check(empty, make_bars()) == []
    assert RevisionChecker().check(make_bars(), empty) == []
    assert RevisionChecker().check(pd.DataFrame(), pd.DataFrame()) == []


def test_missing_columns_raise():
    with pytest.raises(MissingRevisionColumnsError):
        RevisionChecker().check(make_bars().drop(columns=["Close"]), make_bars())


def test_non_datetime_index_raises():
    with pytest.raises(InvalidRevisionIndexError):
        RevisionChecker().check(make_bars().reset_index(drop=True), make_bars())


@pytest.mark.parametrize("bad", [-0.1, np.nan, True, "x"])
def test_config_rejects_bad_tolerance(bad):
    with pytest.raises(ValueError, match="revision_tolerance"):
        RevisionConfig(revision_tolerance=bad)
