from datetime import date

import numpy as np
import pandas as pd
import pytest

from screener.data.corporate_actions import COLUMNS
from screener.data.jump_check import (
    InvalidJumpIndexError,
    JumpChecker,
    JumpConfig,
    MissingJumpColumnsError,
    UnorderedSplitsError,
)
from screener.data.split_adjuster import DuplicateSplitError, InvalidSplitValueError

# Synthetic data (synthetic=True): hand-made bars, not from any provider.
DAYS = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])


def make_bars(closes, index=None):
    index = DAYS[: len(closes)] if index is None else index
    return pd.DataFrame(
        {
            "Open": closes,
            "High": closes,
            "Low": closes,
            "Close": closes,
            "Volume": [1000.0] * len(closes),
        },
        index=index,
    )


def splits(*rows, symbol="SYN"):
    return pd.DataFrame(
        [
            {
                "instrument": symbol,
                "ex_date": date.fromisoformat(d),
                "type": "split",
                "value": v,
                "source": "synthetic",
                "ingested_at": pd.Timestamp("2024-02-01", tz="UTC"),
            }
            for d, v in rows
        ],
        columns=COLUMNS,
    )


NO_SPLITS = splits()
check = JumpChecker().check


def test_split_jump_2_for_1_on_bar_date_is_explained():
    # 100 -> 50 is -0.5; 0.5 * ratio 2.0 = 1.0, so it matches.
    [f] = check("SYN", make_bars([100.0, 50.0]), splits(("2024-01-03", 2.0)))
    assert (f.day, f.previous_day) == (date(2024, 1, 3), date(2024, 1, 2))
    assert f.close_return == pytest.approx(-0.5)
    assert f.explained is True
    assert f.split_ratio == 2.0


def test_jump_without_split_is_unexplained():
    [f] = check("SYN", make_bars([100.0, 50.0]), NO_SPLITS)
    assert f.explained is False
    assert f.split_ratio is None


def test_reverse_split_up_jump_is_explained():
    # 10 -> 20 is +1.0; growth 2.0 * ratio 0.5 = 1.0.
    [f] = check("SYN", make_bars([10.0, 20.0]), splits(("2024-01-03", 0.5)))
    assert f.explained is True
    assert f.split_ratio == 0.5


def test_split_ex_date_in_gap_window_explains_jump_across_missing_session():
    bars = make_bars([100.0, 50.0], index=pd.to_datetime(["2024-01-02", "2024-01-05"]))
    [f] = check("SYN", bars, splits(("2024-01-04", 2.0)))
    assert f.explained is True


def test_split_on_previous_bar_date_does_not_explain():
    # Window is (previous, bar]: ex-date equal to the previous bar is outside.
    [f] = check("SYN", make_bars([100.0, 50.0]), splits(("2024-01-02", 2.0)))
    assert f.explained is False


def test_split_on_wrong_date_does_not_explain():
    bars = make_bars([100.0, 100.0, 50.0])
    [f] = check("SYN", bars, splits(("2024-01-03", 2.0)))
    assert f.day == date(2024, 1, 4)
    assert f.explained is False


def test_split_of_other_instrument_does_not_explain():
    [f] = check(
        "SYN", make_bars([100.0, 50.0]), splits(("2024-01-03", 2.0), symbol="OTH")
    )
    assert f.explained is False


@pytest.mark.parametrize(
    ("second_close", "explained"),
    [
        (62.5, True),  # 0.625 * 2 = 1.25, deviation 0.25 == tolerance (exact floats)
        (63.0, False),  # 0.63 * 2 = 1.26, deviation 0.26 > tolerance
    ],
)
def test_split_ratio_tolerance_boundary(second_close, explained):
    checker = JumpChecker(JumpConfig(split_tolerance=0.25))
    [f] = checker.check(
        "SYN", make_bars([100.0, second_close]), splits(("2024-01-03", 2.0))
    )
    assert f.explained is explained


def test_split_with_mismatching_ratio_leaves_jump_unexplained():
    # 100 -> 50 is a 2x drop, but the split is 3-for-1 (1/3 expected).
    [f] = check("SYN", make_bars([100.0, 50.0]), splits(("2024-01-03", 3.0)))
    assert f.explained is False
    assert f.split_ratio is None


@pytest.mark.parametrize(
    ("second_close", "flagged"),
    [
        (125.0, False),  # exactly +0.25: not flagged
        (125.5, True),  # +0.255: flagged
        (75.0, False),  # exactly -0.25
        (74.5, True),  # -0.255, down move flagged
    ],
)
def test_threshold_boundary(second_close, flagged):
    findings = check("SYN", make_bars([100.0, second_close]), NO_SPLITS)
    assert (len(findings) == 1) is flagged


def test_custom_threshold_is_used():
    checker = JumpChecker(JumpConfig(jump_threshold=0.1))
    assert len(checker.check("SYN", make_bars([100.0, 111.0]), NO_SPLITS)) == 1


def test_clean_series_returns_empty_list():
    assert check("SYN", make_bars([100.0, 101.0, 99.0, 100.0]), NO_SPLITS) == []


@pytest.mark.parametrize("bad", [np.nan, 0.0, -5.0, "abc", None])
def test_pair_with_bad_close_is_skipped(bad):
    bars = make_bars([100.0, 100.0, 100.0])
    bars["Close"] = pd.Series([100.0, bad, 100.0], index=bars.index, dtype="object")
    assert check("SYN", bars, NO_SPLITS) == []


def test_pair_after_nan_close_is_not_compared_to_older_bar():
    # The NaN bar breaks both pairs; 100 -> 200 across it is not compared.
    assert check("SYN", make_bars([100.0, np.nan, 200.0]), NO_SPLITS) == []


@pytest.mark.parametrize("n", [0, 1])
def test_fewer_than_two_rows_returns_empty(n):
    assert check("SYN", make_bars([100.0] * n), NO_SPLITS) == []


def test_appending_later_bars_does_not_change_earlier_findings():
    base = make_bars([100.0, 50.0, 51.0])
    longer = make_bars([100.0, 50.0, 51.0, 200.0])
    s = splits(("2024-01-03", 2.0))
    assert check("SYN", longer, s)[:1] == check("SYN", base, s)
    assert len(check("SYN", longer, s)) == 2


def test_input_frames_are_not_modified():
    bars = make_bars([100.0, 50.0])
    s = splits(("2024-01-03", 2.0))
    bars_before, s_before = bars.copy(deep=True), s.copy(deep=True)
    check("SYN", bars, s)
    pd.testing.assert_frame_equal(bars, bars_before)
    pd.testing.assert_frame_equal(s, s_before)


def test_missing_columns_raise():
    with pytest.raises(MissingJumpColumnsError):
        check("SYN", make_bars([100.0, 50.0]).drop(columns=["Volume"]), NO_SPLITS)


def test_non_datetime_index_raises():
    bars = make_bars([100.0, 50.0]).reset_index(drop=True)
    with pytest.raises(InvalidJumpIndexError):
        check("SYN", bars, NO_SPLITS)


def test_duplicate_bar_dates_raise():
    bars = make_bars([100.0, 50.0], index=pd.to_datetime(["2024-01-02"] * 2))
    with pytest.raises(InvalidJumpIndexError):
        check("SYN", bars, NO_SPLITS)


def test_out_of_order_bar_dates_raise():
    bars = make_bars([100.0, 50.0], index=pd.to_datetime(["2024-01-03", "2024-01-02"]))
    with pytest.raises(InvalidJumpIndexError):
        check("SYN", bars, NO_SPLITS)


def test_duplicate_split_dates_raise():
    s = splits(("2024-01-03", 2.0), ("2024-01-03", 2.0))
    with pytest.raises(DuplicateSplitError):
        check("SYN", make_bars([100.0, 50.0]), s)


def test_out_of_order_split_dates_raise():
    s = splits(("2024-01-04", 2.0), ("2024-01-03", 2.0))
    with pytest.raises(UnorderedSplitsError):
        check("SYN", make_bars([100.0, 50.0]), s)


@pytest.mark.parametrize("bad", [0.0, -2.0, np.nan])
def test_invalid_split_ratio_raises_split_adjuster_error(bad):
    with pytest.raises(InvalidSplitValueError):
        check("SYN", make_bars([100.0, 50.0]), splits(("2024-01-03", bad)))


@pytest.mark.parametrize("bad", [0, -0.1, np.nan, True])
def test_config_rejects_bad_threshold(bad):
    with pytest.raises(ValueError, match="jump_threshold"):
        JumpConfig(jump_threshold=bad)


@pytest.mark.parametrize("bad", [-0.01, np.nan])
def test_config_rejects_bad_split_tolerance(bad):
    with pytest.raises(ValueError, match="split_tolerance"):
        JumpConfig(split_tolerance=bad)


def test_config_defaults():
    config = JumpConfig()
    assert (config.jump_threshold, config.split_tolerance) == (0.25, 0.05)
