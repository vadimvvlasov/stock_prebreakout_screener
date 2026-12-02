from datetime import UTC, date, datetime

import pandas as pd
import pytest

from screener.data.classification import (
    COLUMNS,
    SCHEMA,
    ClassificationLookup,
    ClassificationRow,
    ClassificationStore,
    CurrentOnlyHistoryError,
    InvalidRangeError,
    LookupStatus,
    OverlappingRangeError,
    SchemaError,
    UnavailableReason,
    empty_table,
)

INGEST = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)


def row(ticker="AAA", start=date(2020, 1, 1), end=None, current_only=False):
    return ClassificationRow(
        ticker, "Energy", "Oil & Gas", start, end, current_only, "test", "v1"
    )


def test_empty_table_has_full_schema():
    table = empty_table()
    assert list(table.columns) == COLUMNS
    assert {c: str(t) for c, t in table.dtypes.items()}["ingested_at"] == str(
        pd.DatetimeTZDtype("us", "UTC")
    )
    assert COLUMNS == [
        "ticker", "gics_sector", "gics_industry", "valid_from", "valid_to",
        "current_only", "source", "version", "ingested_at",
    ]  # fmt: skip
    assert len(table) == 0 and set(SCHEMA) == set(COLUMNS)


def test_store_roundtrip_keeps_open_ended_valid_to_and_utc(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row()], INGEST)
    table = store.read()
    assert table["valid_to"].iloc[0] is None
    assert table["valid_from"].iloc[0] == date(2020, 1, 1)
    assert table["ingested_at"].iloc[0] == INGEST
    assert str(table["ingested_at"].dtype) == "datetime64[us, UTC]"


def test_append_naive_ingested_at_raises(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    with pytest.raises(ValueError, match="UTC"):
        store.append([row()], datetime(2026, 1, 10))


@pytest.mark.parametrize("end", [date(2020, 1, 1), date(2019, 12, 31)])
def test_append_from_not_before_to_raises(tmp_path, end):
    store = ClassificationStore(tmp_path / "c.parquet")
    with pytest.raises(InvalidRangeError, match="AAA"):
        store.append([row(end=end)], INGEST)


def test_append_overlapping_same_ticker_raises_naming_ticker(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row(end=date(2021, 1, 1))], INGEST)
    with pytest.raises(OverlappingRangeError, match="AAA"):
        store.append([row(start=date(2020, 12, 31))], INGEST)
    assert len(store.read()) == 1  # nothing written


def test_append_touching_ranges_accepted(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row(end=date(2021, 1, 1))], INGEST)
    store.append([row(start=date(2021, 1, 1))], INGEST)
    assert len(store.read()) == 2


def test_append_overlap_with_other_ticker_accepted(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row("AAA"), row("BBB")], INGEST)
    assert len(store.read()) == 2


def test_current_only_valid_from_before_ingest_date_raises(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    with pytest.raises(CurrentOnlyHistoryError, match="AAA"):
        store.append([row(start=date(2026, 1, 9), current_only=True)], INGEST)


def test_current_only_valid_from_on_ingest_date_accepted(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row(start=date(2026, 1, 10), current_only=True)], INGEST)
    assert bool(store.read()["current_only"].iloc[0]) is True


def test_read_missing_column_raises_naming_it(tmp_path):
    path = tmp_path / "c.parquet"
    ClassificationStore(path).append([row()], INGEST)
    pd.read_parquet(path).drop(columns=["version"]).to_parquet(path)
    with pytest.raises(SchemaError, match="version"):
        ClassificationStore(path).read()


def test_read_wrong_dtype_raises_naming_it(tmp_path):
    path = tmp_path / "c.parquet"
    ClassificationStore(path).append([row()], INGEST)
    frame = pd.read_parquet(path)
    frame["current_only"] = "yes"
    frame.to_parquet(path)
    with pytest.raises(SchemaError, match="current_only"):
        ClassificationStore(path).read()


def test_lookup_boundaries_from_inclusive_to_exclusive(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row(start=date(2020, 1, 10), end=date(2020, 2, 10))], INGEST)
    lookup = ClassificationLookup(store.read())
    cases = {
        date(2020, 1, 9): False,  # one day before from
        date(2020, 1, 10): True,  # from is inclusive
        date(2020, 2, 9): True,  # last covered day
        date(2020, 2, 10): False,  # to is exclusive
        date(2020, 2, 11): False,
    }
    for day, expected in cases.items():
        result = lookup.as_of("AAA", day)
        assert (result.status is LookupStatus.AVAILABLE) is expected, day


def test_lookup_no_covering_row_is_unavailable_not_nearest(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row(start=date(2020, 1, 10))], INGEST)
    result = ClassificationLookup(store.read()).as_of("AAA", date(2019, 1, 1))
    assert result.status is LookupStatus.UNAVAILABLE
    assert result.reason is UnavailableReason.NOT_VALID_ON_DATE
    assert result.gics_sector is None


def test_lookup_unknown_ticker_is_unavailable_unknown_name():
    result = ClassificationLookup(empty_table()).as_of("ZZZ", date(2020, 1, 1))
    assert result.reason is UnavailableReason.UNKNOWN_NAME


def test_lookup_available_returns_classification_and_version(tmp_path):
    store = ClassificationStore(tmp_path / "c.parquet")
    store.append([row()], INGEST)
    result = ClassificationLookup(store.read()).as_of("AAA", date(2024, 5, 5))
    assert (result.gics_sector, result.gics_industry, result.version) == (
        "Energy", "Oil & Gas", "v1",
    )  # fmt: skip
