import json
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from screener.data.corporate_actions import (
    COLUMNS,
    ActionExtractor,
    ConflictingValueError,
    CorporateActionsError,
    CorporateActionsIngester,
    CorporateActionsStore,
    DuplicateEventError,
    InvalidValueError,
    MissingColumnsError,
    NotDatetimeIndexError,
    RawSnapshotReader,
    empty_table,
)
from screener.domain.enums import CorporateActionType

FIXTURE = (
    Path(__file__).parent.parent / "fixtures" / "corporate_actions" / "actions_raw.csv"
)
NY = "America/New_York"
T1 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
T2 = datetime(2026, 2, 1, 12, 0, tzinfo=UTC)


def raw_frame(rows, tz=NY):
    """rows: list of (timestamp string, dividend, split)."""
    index = pd.DatetimeIndex([r[0] for r in rows], name="Date")
    if tz:
        index = index.tz_localize(tz)
    return pd.DataFrame(
        {"Dividends": [r[1] for r in rows], "Stock Splits": [r[2] for r in rows]},
        index=index,
    )


def fixture_frame():
    frame = pd.read_csv(FIXTURE, index_col="Date", parse_dates=True)
    frame.index = pd.to_datetime(frame.index, utc=True).tz_convert(NY)
    frame.index.name = "Date"
    return frame


def extract(frame, symbol="AAA"):
    return ActionExtractor().extract(symbol, frame)


def write_raw(directory, symbol, frame):
    path = directory / f"{symbol}.parquet"
    frame.to_parquet(path, engine="pyarrow")
    Path(f"{path}.json").write_text(
        json.dumps({"symbol": symbol, "provider": "yfinance"}), encoding="utf-8"
    )
    return path


def make_ingester(tmp_path, clock_value=T1):
    store = CorporateActionsStore(tmp_path / "out" / "actions.parquet")
    clock = {"now": clock_value}
    ingester = CorporateActionsIngester(
        RawSnapshotReader(), ActionExtractor(), store, lambda: clock["now"]
    )
    return ingester, store, clock


# --- extraction


def test_extract_forward_split_10_gives_one_split_row_value_10():
    actions = extract(fixture_frame())
    split = [a for a in actions if a.ex_date == date(2024, 1, 4)]
    assert [(a.type, a.value) for a in split] == [(CorporateActionType.SPLIT, 10.0)]


def test_extract_reverse_split_one_for_eight_gives_split_row_value_0125():
    actions = extract(fixture_frame())
    rows = [a for a in actions if a.ex_date == date(2024, 1, 5)]
    assert [(a.type, a.value) for a in rows] == [(CorporateActionType.SPLIT, 0.125)]


def test_extract_dividend_024_gives_one_dividend_row_value_024():
    actions = extract(fixture_frame())
    rows = [a for a in actions if a.ex_date == date(2024, 1, 3)]
    assert [(a.type, a.value) for a in rows] == [(CorporateActionType.DIVIDEND, 0.24)]


def test_extract_split_and_dividend_same_day_gives_two_rows():
    actions = extract(fixture_frame())
    rows = {(a.type, a.value) for a in actions if a.ex_date == date(2024, 1, 8)}
    assert rows == {
        (CorporateActionType.SPLIT, 2.0),
        (CorporateActionType.DIVIDEND, 0.5),
    }


def test_extract_zero_and_nan_rows_produce_no_event():
    # fixture: 6 days; events on 01-03 (1), 01-04 (1), 01-05 (1), 01-08 (2) = 5
    actions = extract(fixture_frame())
    assert len(actions) == 5
    assert {a.ex_date for a in actions}.isdisjoint({date(2024, 1, 2), date(2024, 1, 9)})


def test_extract_fixture_never_emits_merger_ticker_change_or_delisting():
    types = {a.type for a in extract(fixture_frame())}
    assert types == {CorporateActionType.SPLIT, CorporateActionType.DIVIDEND}


# --- edge cases


def test_extract_zero_row_frame_gives_no_actions():
    frame = raw_frame([]).astype(float)
    assert extract(frame) == []


def test_ingest_zero_row_frame_writes_empty_table_with_full_schema(tmp_path):
    ingester, store, _ = make_ingester(tmp_path)
    ingester.ingest(write_raw(tmp_path, "AAA", raw_frame([]).astype(float)))
    table = store.read()
    assert list(table.columns) == COLUMNS
    assert len(table) == 0
    assert table.dtypes.to_dict() == empty_table().dtypes.to_dict()


def test_ingest_rows_without_events_writes_empty_table_with_full_schema(tmp_path):
    ingester, store, _ = make_ingester(tmp_path)
    frame = raw_frame([("2024-01-02", 0.0, 0.0), ("2024-01-03", np.nan, np.nan)])
    ingester.ingest(write_raw(tmp_path, "AAA", frame))
    table = store.read()
    assert len(table) == 0
    assert table.dtypes.to_dict() == empty_table().dtypes.to_dict()


@pytest.mark.parametrize("missing", ["Dividends", "Stock Splits"])
def test_extract_missing_column_raises_naming_symbol_and_column(missing):
    frame = raw_frame([("2024-01-02", 0.0, 0.0)]).drop(columns=[missing])
    with pytest.raises(MissingColumnsError, match=f"AAA.*{missing}"):
        extract(frame)


def test_ingest_missing_column_writes_nothing(tmp_path):
    ingester, _, _ = make_ingester(tmp_path)
    frame = raw_frame([("2024-01-02", 0.0, 1.0)]).drop(columns=["Dividends"])
    with pytest.raises(MissingColumnsError):
        ingester.ingest(write_raw(tmp_path, "AAA", frame))
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    ("dividend", "split", "shown"),
    [
        (-0.1, 0.0, "-0.1"),
        (0.0, -2.0, "-2.0"),
        (np.inf, 0.0, "inf"),
        (0.0, -np.inf, "-inf"),
        ("abc", 0.0, "abc"),
    ],
)
def test_extract_invalid_value_raises_naming_symbol_date_value(dividend, split, shown):
    frame = raw_frame([("2024-03-04", dividend, split)])
    frame = frame.astype(object)
    with pytest.raises(InvalidValueError) as info:
        extract(frame, "AAA")
    assert "AAA" in str(info.value)
    assert "2024-03-04" in str(info.value)
    assert shown in str(info.value)


def test_ingest_invalid_value_writes_nothing(tmp_path):
    ingester, _, _ = make_ingester(tmp_path)
    frame = raw_frame([("2024-01-02", 0.2, 0.0), ("2024-01-03", -1.0, 0.0)])
    with pytest.raises(InvalidValueError):
        ingester.ingest(write_raw(tmp_path, "AAA", frame))
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "rows",
    [
        [("2024-01-02", 0.0, 2.0), ("2024-01-02", 0.0, 2.0)],
        [("2024-01-02", 0.1, 0.0), ("2024-01-02", 0.2, 0.0)],
    ],
    ids=["identical", "different"],
)
def test_extract_duplicate_dates_with_same_type_event_raises(rows):
    with pytest.raises(DuplicateEventError, match="AAA.*2024-01-02"):
        extract(raw_frame(rows))


def test_extract_duplicate_dates_without_events_do_not_raise():
    frame = raw_frame([("2024-01-02", 0.0, 0.0), ("2024-01-02", 0.0, 0.0)])
    assert extract(frame) == []


def test_extract_tz_aware_evening_timestamp_keeps_local_date():
    # 20:00 New York on 2024-01-02 is 01:00 UTC on 2024-01-03; ex-date stays 01-02
    frame = raw_frame([("2024-01-02 20:00", 0.0, 2.0)])
    assert extract(frame)[0].ex_date == date(2024, 1, 2)


def test_extract_tz_naive_index_reads_date_as_is():
    frame = raw_frame([("2024-01-02 20:00", 0.0, 2.0)], tz=None)
    assert extract(frame)[0].ex_date == date(2024, 1, 2)


def test_extract_non_datetime_index_raises():
    frame = pd.DataFrame({"Dividends": [0.1], "Stock Splits": [0.0]})
    with pytest.raises(NotDatetimeIndexError, match="AAA"):
        extract(frame)


# --- table schema and store


def ingest_fixture(tmp_path, symbol="AAA", clock=T1):
    ingester, store, _ = make_ingester(tmp_path, clock)
    ingester.ingest(write_raw(tmp_path, symbol, fixture_frame()))
    return store


def test_store_columns_are_in_specified_order(tmp_path):
    table = ingest_fixture(tmp_path).read()
    assert list(table.columns) == [
        "instrument",
        "ex_date",
        "type",
        "value",
        "source",
        "ingested_at",
    ]


def test_store_source_is_yfinance_and_ingested_at_comes_from_clock(tmp_path):
    table = ingest_fixture(tmp_path).read()
    assert set(table["source"]) == {"yfinance"}
    assert set(table["ingested_at"]) == {pd.Timestamp(T1)}


def test_store_ex_date_is_date_without_time(tmp_path):
    table = ingest_fixture(tmp_path).read()
    assert table["ex_date"].iloc[0] == date(2024, 1, 3)
    assert type(table["ex_date"].iloc[0]) is date


def test_store_rows_sorted_by_instrument_ex_date_type(tmp_path):
    # 2024-01-08 has dividend and split: "dividend" < "split"
    table = ingest_fixture(tmp_path).read()
    assert list(zip(table["ex_date"], table["type"], strict=True)) == [
        (date(2024, 1, 3), "dividend"),
        (date(2024, 1, 4), "split"),
        (date(2024, 1, 5), "split"),
        (date(2024, 1, 8), "dividend"),
        (date(2024, 1, 8), "split"),
    ]


def test_store_parquet_round_trips_to_same_dtypes(tmp_path):
    table = ingest_fixture(tmp_path).read()
    assert table.dtypes.to_dict() == empty_table().dtypes.to_dict()
    assert str(table["value"].dtype) == "float64"
    assert str(table["ingested_at"].dtype) == "datetime64[us, UTC]"


def test_store_reading_absent_file_returns_empty_table_with_schema(tmp_path):
    table = CorporateActionsStore(tmp_path / "none.parquet").read()
    assert len(table) == 0
    assert table.dtypes.to_dict() == empty_table().dtypes.to_dict()
    assert not (tmp_path / "none.parquet").exists()


def test_store_value_is_nullable_float64():
    assert empty_table()["value"].dtype == np.dtype("float64")


def test_ingest_same_frame_twice_keeps_table_and_original_ingested_at(tmp_path):
    ingester, store, clock = make_ingester(tmp_path, T1)
    path = write_raw(tmp_path, "AAA", fixture_frame())
    ingester.ingest(path)
    first = store.read()
    clock["now"] = T2
    ingester.ingest(path)
    pd.testing.assert_frame_equal(store.read(), first)
    assert set(store.read()["ingested_at"]) == {pd.Timestamp(T1)}


def test_ingest_second_symbol_appends_and_leaves_first_untouched(tmp_path):
    ingester, store, clock = make_ingester(tmp_path, T1)
    ingester.ingest(write_raw(tmp_path, "AAA", fixture_frame()))
    first = store.read()
    clock["now"] = T2
    ingester.ingest(write_raw(tmp_path, "BBB", fixture_frame()))
    table = store.read()
    assert len(table) == 10  # 5 events per symbol
    pd.testing.assert_frame_equal(
        table[table["instrument"] == "AAA"].reset_index(drop=True), first
    )
    assert set(table[table["instrument"] == "BBB"]["ingested_at"]) == {pd.Timestamp(T2)}


def test_ingest_new_event_added_later_adds_only_that_row(tmp_path):
    ingester, store, clock = make_ingester(tmp_path, T1)
    frame = raw_frame([("2024-01-02", 0.1, 0.0)])
    ingester.ingest(write_raw(tmp_path, "AAA", frame))
    clock["now"] = T2
    later = raw_frame([("2024-01-02", 0.1, 0.0), ("2024-01-03", 0.0, 2.0)])
    ingester.ingest(write_raw(tmp_path, "AAA", later))
    table = store.read()
    assert list(table["type"]) == ["dividend", "split"]
    assert list(table["ingested_at"]) == [pd.Timestamp(T1), pd.Timestamp(T2)]


def test_ingest_changed_value_raises_naming_key_and_both_values_file_unchanged(
    tmp_path,
):
    ingester, _, _ = make_ingester(tmp_path)
    ingester.ingest(write_raw(tmp_path, "AAA", raw_frame([("2024-01-02", 0.1, 0.0)])))
    before = (tmp_path / "out" / "actions.parquet").read_bytes()
    revised = raw_frame([("2024-01-02", 0.3, 0.0)])
    with pytest.raises(ConflictingValueError) as info:
        ingester.ingest(write_raw(tmp_path, "AAA", revised))
    message = str(info.value)
    assert "AAA" in message and "2024-01-02" in message and "dividend" in message
    assert "0.1" in message and "0.3" in message
    assert (tmp_path / "out" / "actions.parquet").read_bytes() == before


def test_store_write_failure_keeps_previous_file_and_leaves_no_temp(
    tmp_path, monkeypatch
):
    ingester, store, _ = make_ingester(tmp_path)
    ingester.ingest(write_raw(tmp_path, "AAA", raw_frame([("2024-01-02", 0.1, 0.0)])))
    target = tmp_path / "out" / "actions.parquet"
    before = target.read_bytes()

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", boom)
    with pytest.raises(OSError, match="disk full"):
        ingester.ingest(
            write_raw(tmp_path, "BBB", raw_frame([("2024-01-02", 0.2, 0.0)]))
        ) if False else store.upsert(
            extract(raw_frame([("2024-01-02", 0.2, 0.0)]), "BBB"), T2
        )
    assert target.read_bytes() == before
    assert [p.name for p in target.parent.iterdir()] == ["actions.parquet"]


def test_ingest_missing_sidecar_raises_explicit_error(tmp_path):
    ingester, _, _ = make_ingester(tmp_path)
    path = tmp_path / "AAA.parquet"
    raw_frame([("2024-01-02", 0.1, 0.0)]).to_parquet(path)
    with pytest.raises(CorporateActionsError, match="sidecar"):
        ingester.ingest(path)


def test_ingest_does_not_modify_raw_files(tmp_path):
    ingester, _, _ = make_ingester(tmp_path)
    path = write_raw(tmp_path, "AAA", fixture_frame())
    before = (path.read_bytes(), Path(f"{path}.json").read_bytes())
    ingester.ingest(path)
    assert (path.read_bytes(), Path(f"{path}.json").read_bytes()) == before
