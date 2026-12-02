from datetime import date

import numpy as np
import pandas as pd
import pytest

from screener.data.corporate_actions import COLUMNS
from screener.data.split_adjuster import (
    RAW_COLUMNS,
    DuplicateSplitError,
    InvalidBarIndexError,
    InvalidSplitValueError,
    MissingBarColumnsError,
    SplitAdjuster,
    SplitFactorCalculator,
)
from screener.domain.enums import AdjustmentMode

# Synthetic data (synthetic=True): hand-made bars, not from any provider.
DATES = pd.to_datetime(
    ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"]
)
# Close 100, 110, 120, 130, 140; Open=Close-1, High=Close+1, Low=Close-2;
# Volume 1000, 1100, 1200, 1300, 1400.
CLOSE = [100.0, 110.0, 120.0, 130.0, 140.0]


def make_bars(index=DATES, adj_close=None):
    data = {
        "Open": [c - 1 for c in CLOSE],
        "High": [c + 1 for c in CLOSE],
        "Low": [c - 2 for c in CLOSE],
        "Close": CLOSE,
        "Volume": [1000.0, 1100.0, 1200.0, 1300.0, 1400.0],
    }
    if adj_close is not None:
        data["Adj Close"] = adj_close
    return pd.DataFrame(data, index=index)


def make_actions(rows):
    """rows: (instrument, ex_date, type, value)."""
    frame = pd.DataFrame(
        [
            (i, d, t, v, "yfinance", pd.Timestamp("2026-01-01", tz="UTC"))
            for i, d, t, v in rows
        ],
        columns=COLUMNS,
    )
    return frame


FWD_AND_REV = [
    ("AAA", date(2024, 1, 4), "split", 2.0),  # 2-for-1 forward
    ("AAA", date(2024, 1, 8), "split", 0.5),  # 1-for-2 reverse
]


def adjust(bars=None, rows=(), symbol="AAA"):
    bars = make_bars() if bars is None else bars
    return SplitAdjuster().adjust(symbol, bars, make_actions(list(rows)))


def test_forward_and_reverse_split_adjusted_values_are_exact():
    out = adjust(rows=FWD_AND_REV).frame
    # Cumulative ratio of splits strictly after each bar:
    # 01-02, 01-03: 2.0*0.5 = 1.0 (compound back to identity)
    # 01-04, 01-05: only the reverse (0.5) is later -> prices /0.5 = x2, volume x0.5
    # 01-08 (reverse ex-date): unadjusted.
    assert out["Close"].tolist() == [100.0, 110.0, 240.0, 260.0, 140.0]
    assert out["Open"].tolist() == [99.0, 109.0, 238.0, 258.0, 139.0]
    assert out["High"].tolist() == [101.0, 111.0, 242.0, 262.0, 141.0]
    assert out["Low"].tolist() == [98.0, 108.0, 236.0, 256.0, 138.0]
    assert out["Volume"].tolist() == [1000.0, 1100.0, 600.0, 650.0, 1400.0]


def test_forward_split_alone_compounds_before_ex_date_only():
    out = adjust(rows=[FWD_AND_REV[0]]).frame
    # Bars before 01-04: prices /2, volume x2. Ex-date bar and later unchanged.
    assert out["Close"].tolist() == [50.0, 55.0, 120.0, 130.0, 140.0]
    assert out["Volume"].tolist() == [2000.0, 2200.0, 1200.0, 1300.0, 1400.0]


def test_output_columns_and_mode():
    result = adjust(rows=FWD_AND_REV)
    assert result.mode is AdjustmentMode.SPLIT_ADJUSTED
    assert list(result.frame.columns) == [
        "Open",
        "High",
        "Low",
        "Close",
        "Volume",
        *RAW_COLUMNS,
    ]
    assert RAW_COLUMNS == ["raw_open", "raw_high", "raw_low", "raw_close", "raw_volume"]
    assert "Adj Close" not in result.frame.columns


def test_raw_columns_equal_input_and_index_unchanged():
    bars = make_bars()
    out = adjust(bars, FWD_AND_REV).frame
    assert out["raw_close"].tolist() == CLOSE
    assert out["raw_volume"].tolist() == [1000.0, 1100.0, 1200.0, 1300.0, 1400.0]
    assert out.index.equals(bars.index)


def test_ex_date_bar_is_unadjusted_for_that_split():
    out = adjust(rows=[FWD_AND_REV[0]]).frame
    assert out.loc["2024-01-04", "Close"] == 120.0


def test_adj_close_is_never_read():
    base = adjust(rows=FWD_AND_REV).frame
    odd = adjust(make_bars(adj_close=[1.0, -5.0, np.nan, 9e9, 0.0]), FWD_AND_REV).frame
    pd.testing.assert_frame_equal(base, odd)


def test_dividend_rows_are_ignored():
    with_div = FWD_AND_REV + [("AAA", date(2024, 1, 3), "dividend", 0.5)]
    pd.testing.assert_frame_equal(
        adjust(rows=FWD_AND_REV).frame, adjust(rows=with_div).frame
    )


def test_no_splits_adjusted_equals_raw_and_mode_set():
    result = adjust(rows=[])
    for column, raw_column in zip(
        ["Open", "High", "Low", "Close", "Volume"], RAW_COLUMNS
    ):
        assert result.frame[column].tolist() == result.frame[raw_column].tolist()
    assert result.mode is AdjustmentMode.SPLIT_ADJUSTED


def test_split_before_first_bar_changes_nothing():
    out = adjust(rows=[("AAA", date(2023, 12, 1), "split", 4.0)]).frame
    assert out["Close"].tolist() == CLOSE


def test_split_after_last_bar_is_ignored():
    out = adjust(rows=[("AAA", date(2024, 2, 1), "split", 4.0)]).frame
    assert out["Close"].tolist() == CLOSE


def test_split_on_non_trading_day_applies_to_bars_strictly_before():
    # 2024-01-06 is a Saturday: bars 01-02..01-05 adjusted, 01-08 not.
    out = adjust(rows=[("AAA", date(2024, 1, 6), "split", 2.0)]).frame
    assert out["Close"].tolist() == [50.0, 55.0, 60.0, 65.0, 140.0]


@pytest.mark.parametrize("value", [0.0, -2.0, np.nan, np.inf, -np.inf])
def test_invalid_split_value_raises_naming_symbol_and_date(value):
    with pytest.raises(InvalidSplitValueError, match=r"AAA 2024-01-04"):
        adjust(rows=[("AAA", date(2024, 1, 4), "split", value)])


def test_duplicate_split_rows_raise():
    rows = [("AAA", date(2024, 1, 4), "split", 2.0)] * 2
    with pytest.raises(DuplicateSplitError, match=r"AAA 2024-01-04"):
        adjust(rows=rows)


@pytest.mark.parametrize("column", ["Open", "High", "Low", "Close", "Volume"])
def test_missing_bar_column_raises(column):
    with pytest.raises(MissingBarColumnsError, match=column):
        adjust(make_bars().drop(columns=[column]))


def test_non_datetime_index_raises():
    with pytest.raises(InvalidBarIndexError):
        adjust(make_bars(index=range(5)))


def test_unsorted_index_raises():
    with pytest.raises(InvalidBarIndexError):
        adjust(make_bars(index=DATES[::-1]))


def test_duplicate_index_raises():
    index = DATES.delete(1).insert(1, DATES[0])
    with pytest.raises(InvalidBarIndexError):
        adjust(make_bars(index=index))


def test_nan_bars_stay_nan():
    bars = make_bars()
    bars.loc["2024-01-03", "Close"] = np.nan
    out = adjust(bars, FWD_AND_REV).frame
    assert np.isnan(out.loc["2024-01-03", "Close"])
    assert np.isnan(out.loc["2024-01-03", "raw_close"])
    assert out.loc["2024-01-02", "Close"] == 100.0


def test_inputs_not_mutated_and_output_deterministic():
    bars, actions = make_bars(), make_actions(FWD_AND_REV)
    bars_before, actions_before = bars.copy(), actions.copy()
    first = SplitAdjuster().adjust("AAA", bars, actions).frame
    second = SplitAdjuster().adjust("AAA", bars, actions).frame
    pd.testing.assert_frame_equal(bars, bars_before)
    pd.testing.assert_frame_equal(actions, actions_before)
    pd.testing.assert_frame_equal(first, second)


def test_only_own_instrument_splits_are_applied():
    rows = FWD_AND_REV + [("BBB", date(2024, 1, 5), "split", 10.0)]
    pd.testing.assert_frame_equal(
        adjust(rows=FWD_AND_REV).frame, adjust(rows=rows).frame
    )


def test_tz_aware_index_uses_local_calendar_date():
    index = DATES.tz_localize("America/New_York")
    out = adjust(make_bars(index=index), [FWD_AND_REV[0]]).frame
    assert out["Close"].tolist() == [50.0, 55.0, 120.0, 130.0, 140.0]


def test_calculator_cumulative_ratios_compound_suffix_products():
    calc = SplitFactorCalculator()
    splits = [(date(2024, 1, 4), 2.0), (date(2024, 1, 8), 3.0)]
    dates = [date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 8)]
    # before both: 6; between (incl. first ex-date): 3; on last ex-date: 1
    assert calc.cumulative_ratios(splits, dates).tolist() == [6.0, 3.0, 1.0]


def test_empty_bars_give_empty_output():
    out = adjust(make_bars().iloc[0:0], FWD_AND_REV).frame
    assert len(out) == 0
