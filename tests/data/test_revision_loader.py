from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from screener.data.revision_check import RevisionConfig
from screener.data.revision_loader import (
    FetchNotFoundError,
    FetchOrderError,
    NaiveDatetimeError,
    UnreadableFetchError,
    load_revisions,
)
from screener.data.yfinance_adapter import InvalidSymbolError
from screener.domain.enums import BarQuality

# Synthetic data (synthetic=True): hand-made bars, not from any provider.
EARLIER = datetime(2026, 12, 1, 14, 30, tzinfo=UTC)
LATER = datetime(2026, 12, 2, 14, 30, tzinfo=UTC)
DAYS = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])


def make_bars(close=(100.0, 101.0, 102.0), index=DAYS):
    return pd.DataFrame(
        {
            "Open": 99.0,
            "High": 103.0,
            "Low": 98.0,
            "Close": list(close),
            "Volume": 1000.0,
            "Adj Close": 50.0,
        },
        index=index,
    )


def write(root: Path, moment: datetime, frame, symbol="AAA"):
    directory = root / moment.strftime("%Y%m%dT%H%M%SZ")
    directory.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(directory / f"{symbol}.parquet", engine="pyarrow")


def test_identical_fetches_return_empty_list(tmp_path):
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars())
    assert load_revisions("AAA", EARLIER, LATER, tmp_path) == []


def test_one_changed_close_returns_one_revised_bar(tmp_path):
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars(close=(100.0, 105.0, 102.0)))
    [bar] = load_revisions("AAA", EARLIER, LATER, tmp_path)
    assert bar.day == pd.Timestamp("2024-01-03").date()
    assert bar.status is BarQuality.REVISED
    assert (bar.changes[0].old, bar.changes[0].new) == (101.0, 105.0)


def test_adj_close_difference_is_ignored(tmp_path):
    later = make_bars()
    later["Adj Close"] = 49.0
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, later)
    assert load_revisions("AAA", EARLIER, LATER, tmp_path) == []


def test_new_bars_only_in_later_fetch_are_not_reported(tmp_path):
    newer = DAYS.append(pd.to_datetime(["2024-01-05"]))
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars(close=(100.0, 101.0, 102.0, 103.0), index=newer))
    assert load_revisions("AAA", EARLIER, LATER, tmp_path) == []


def test_split_between_fetches_does_not_mark_raw_history_revised(tmp_path):
    # Raw prices: old dates identical; new bars after the 2:1 ex-date halve.
    days = DAYS.append(pd.to_datetime(["2024-01-05", "2024-01-08"]))
    write(tmp_path, EARLIER, make_bars())
    write(
        tmp_path,
        LATER,
        make_bars(close=(100.0, 101.0, 102.0, 51.0, 52.0), index=days),
    )
    assert load_revisions("AAA", EARLIER, LATER, tmp_path) == []


def test_tz_aware_stored_index_is_compared_by_calendar_date(tmp_path):
    aware = make_bars(index=DAYS.tz_localize("America/New_York"))
    write(tmp_path, EARLIER, aware)
    write(tmp_path, LATER, make_bars())
    assert load_revisions("AAA", EARLIER, LATER, tmp_path) == []


def test_config_is_passed_to_checker(tmp_path):
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars(close=(100.0, 101.5, 102.0)))
    config = RevisionConfig(revision_tolerance=0.02)  # 1.5/101 < 2%
    assert load_revisions("AAA", EARLIER, LATER, tmp_path, config) == []


@pytest.mark.parametrize("missing", ["earlier", "later"])
def test_missing_timestamp_directory_raises_named_error(tmp_path, missing):
    write(tmp_path, LATER if missing == "earlier" else EARLIER, make_bars())
    moment = EARLIER if missing == "earlier" else LATER
    with pytest.raises(FetchNotFoundError) as info:
        load_revisions("AAA", EARLIER, LATER, tmp_path)
    message = str(info.value)
    assert "AAA" in message
    assert moment.strftime("%Y%m%dT%H%M%SZ") in message
    assert str(tmp_path) in message


@pytest.mark.parametrize("missing", ["earlier", "later"])
def test_missing_symbol_file_raises_named_error(tmp_path, missing):
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars())
    moment = EARLIER if missing == "earlier" else LATER
    (tmp_path / moment.strftime("%Y%m%dT%H%M%SZ") / "AAA.parquet").unlink()
    write(tmp_path, moment, make_bars(), symbol="BBB")
    with pytest.raises(FetchNotFoundError, match=r"AAA.*AAA\.parquet"):
        load_revisions("AAA", EARLIER, LATER, tmp_path)


def test_file_that_is_not_parquet_raises_named_error(tmp_path):
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars())
    path = tmp_path / LATER.strftime("%Y%m%dT%H%M%SZ") / "AAA.parquet"
    path.write_text("not parquet")
    with pytest.raises(UnreadableFetchError, match=r"AAA.*AAA\.parquet"):
        load_revisions("AAA", EARLIER, LATER, tmp_path)


def test_missing_ohlcv_column_raises_named_error(tmp_path):
    write(tmp_path, EARLIER, make_bars().drop(columns=["Volume"]))
    write(tmp_path, LATER, make_bars())
    with pytest.raises(UnreadableFetchError, match=r"AAA.*Volume"):
        load_revisions("AAA", EARLIER, LATER, tmp_path)


def test_non_datetime_index_raises_named_error(tmp_path):
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars().reset_index(drop=True))
    with pytest.raises(UnreadableFetchError, match="AAA"):
        load_revisions("AAA", EARLIER, LATER, tmp_path)


def test_duplicate_index_raises_named_error(tmp_path):
    dup = pd.to_datetime(["2024-01-02", "2024-01-02", "2024-01-04"])
    write(tmp_path, EARLIER, make_bars(index=dup))
    write(tmp_path, LATER, make_bars())
    with pytest.raises(UnreadableFetchError, match=r"AAA.*duplicate"):
        load_revisions("AAA", EARLIER, LATER, tmp_path)


@pytest.mark.parametrize("later", [EARLIER, EARLIER - timedelta(hours=1)])
def test_earlier_not_before_later_raises_order_error(tmp_path, later):
    with pytest.raises(FetchOrderError):
        load_revisions("AAA", EARLIER, later, tmp_path)


@pytest.mark.parametrize("which", ["earlier", "later"])
def test_naive_datetime_raises_named_error(tmp_path, which):
    naive = datetime(2026, 12, 3, 10, 0)
    args = (naive, LATER) if which == "earlier" else (EARLIER, naive)
    with pytest.raises(NaiveDatetimeError, match=which):
        load_revisions("AAA", *args, tmp_path)


def test_non_utc_offsets_resolve_to_the_utc_directory(tmp_path):
    write(tmp_path, EARLIER, make_bars())
    write(tmp_path, LATER, make_bars(close=(100.0, 105.0, 102.0)))
    plus3 = timezone(timedelta(hours=3))
    bars = load_revisions(
        "AAA", EARLIER.astimezone(plus3), LATER.astimezone(plus3), tmp_path
    )
    assert len(bars) == 1


@pytest.mark.parametrize("symbol", ["", " ", "A/B", "A\\B", ".."])
def test_unsafe_symbol_raises_before_disk_access(tmp_path, symbol):
    missing_root = tmp_path / "nope"
    with pytest.raises(InvalidSymbolError):
        load_revisions(symbol, LATER, EARLIER, missing_root)
