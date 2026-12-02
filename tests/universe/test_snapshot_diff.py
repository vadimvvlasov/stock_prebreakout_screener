import json

import pandas as pd
import pytest

from screener.universe import (
    Listing,
    ListingVenue,
    diff_snapshots,
    listings_to_frame,
    write_diff,
)


def L(symbol, name=None, **kw):
    values = {
        "symbol": symbol,
        "name": name or f"{symbol} Corp",
        "venue": ListingVenue.NASDAQ,
        "etf": False,
        "test_issue": False,
        "source_file": "nasdaqlisted.txt",
    }
    values.update(kw)
    return Listing(**values)


def frame(*listings):
    return listings_to_frame(tuple(listings))


def statuses(diff):
    return dict(zip(diff["symbol"], diff["status"], strict=True))


def count(diff, status):
    return int((diff["status"] == status).sum())


def test_diff_added_symbol_only_in_current_is_added():
    diff = diff_snapshots(frame(L("A")), frame(L("A"), L("B")))
    assert statuses(diff) == {"B": "added", "A": "unchanged"}


def test_diff_removed_symbol_only_in_previous_is_removed():
    diff = diff_snapshots(frame(L("A"), L("B")), frame(L("A")))
    assert statuses(diff) == {"B": "removed", "A": "unchanged"}


def test_diff_symbol_matching_keeps_case_and_punctuation():
    diff = diff_snapshots(frame(L("BRK.B")), frame(L("BRK-B"), L("brk.b")))
    assert statuses(diff) == {"BRK.B": "removed", "BRK-B": "added", "brk.b": "added"}


def test_diff_changed_lists_fields_and_old_new_values():
    prev = frame(L("A", financial_status=None))
    cur = frame(L("A", financial_status="D"))
    row = diff_snapshots(prev, cur).iloc[0]
    assert row["status"] == "changed"
    assert row["changed_fields"] == "financial_status"
    assert json.loads(row["old_values"]) == {"financial_status": None}
    assert json.loads(row["new_values"]) == {"financial_status": "D"}


def test_diff_name_and_venue_change_is_one_changed_row_with_both_fields():
    prev = frame(L("A", "Old"))
    cur = frame(L("A", "New", venue=ListingVenue.NYSE))
    diff = diff_snapshots(prev, cur)
    assert len(diff) == 1
    assert diff.iloc[0]["changed_fields"] == "name,venue"


def test_diff_none_to_none_is_unchanged():
    diff = diff_snapshots(frame(L("A")), frame(L("A")))
    assert statuses(diff) == {"A": "unchanged"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"round_lot_size": 200},
        {"next_shares": "Y"},
        {"exchange_code": "N"},
        {"cqs_symbol": "A.X"},
        {"nasdaq_symbol": "A.X"},
        {"source_file": "otherlisted.txt"},
    ],
)
def test_diff_ignored_fields_do_not_make_row_changed(overrides):
    diff = diff_snapshots(frame(L("A")), frame(L("A", **overrides)))
    assert statuses(diff) == {"A": "unchanged"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"etf": True},
        {"test_issue": True},
        {"market_category": "Q"},
        {"venue": ListingVenue.NYSE},
        {"name": "Other"},
    ],
)
def test_diff_compared_field_difference_makes_row_changed(overrides):
    diff = diff_snapshots(frame(L("A")), frame(L("A", **overrides)))
    assert diff.iloc[0]["status"] == "changed"
    assert diff.iloc[0]["changed_fields"] == next(iter(overrides))


def test_diff_rename_pairs_removed_and_added_with_same_name():
    diff = diff_snapshots(frame(L("OLD", "Acme")), frame(L("NEW", "Acme")))
    assert len(diff) == 1
    row = diff.iloc[0]
    assert (row["status"], row["old_symbol"], row["new_symbol"]) == (
        "renamed",
        "OLD",
        "NEW",
    )


def test_diff_rename_ambiguous_on_added_side_is_not_paired():
    prev = frame(L("OLD", "Acme"))
    cur = frame(L("N1", "Acme"), L("N2", "Acme"))
    assert statuses(diff_snapshots(prev, cur)) == {
        "N1": "added",
        "N2": "added",
        "OLD": "removed",
    }


def test_diff_rename_ambiguous_on_removed_side_is_not_paired():
    prev = frame(L("O1", "Acme"), L("O2", "Acme"))
    cur = frame(L("NEW", "Acme"))
    assert statuses(diff_snapshots(prev, cur)) == {
        "NEW": "added",
        "O1": "removed",
        "O2": "removed",
    }


def test_diff_row_counts_balance_on_both_sides():
    prev = frame(L("U"), L("C", "x"), L("OLD", "Acme"), L("R"))
    cur = frame(L("U"), L("C", "y"), L("NEW", "Acme"), L("ADD"))
    diff = diff_snapshots(prev, cur)
    # previous 4 = unchanged 1 + changed 1 + renamed 1 + removed 1
    # current 4 = unchanged 1 + changed 1 + renamed 1 + added 1
    assert len(diff) == 5
    assert {s: count(diff, s) for s in ("unchanged", "changed", "renamed")} == {
        "unchanged": 1,
        "changed": 1,
        "renamed": 1,
    }
    assert count(diff, "removed") == 1 and count(diff, "added") == 1


def test_diff_identical_snapshots_are_all_unchanged():
    snap = frame(L("A"), L("B"))
    diff = diff_snapshots(snap, snap.copy())
    assert list(diff["status"]) == ["unchanged", "unchanged"]


def test_diff_both_empty_gives_empty_diff():
    diff = diff_snapshots(frame(), frame())
    assert len(diff) == 0
    assert list(diff.columns)[:2] == ["symbol", "status"]


def test_diff_previous_empty_all_added():
    diff = diff_snapshots(frame(), frame(L("A"), L("B")))
    assert list(diff["status"]) == ["added", "added"]


def test_diff_current_empty_all_removed():
    diff = diff_snapshots(frame(L("A"), L("B")), frame())
    assert list(diff["status"]) == ["removed", "removed"]


def test_diff_input_row_order_does_not_change_result():
    prev = [L("A"), L("B", "x"), L("C"), L("OLD", "Acme")]
    cur = [L("D"), L("B", "y"), L("NEW", "Acme"), L("A")]
    first = diff_snapshots(frame(*prev), frame(*cur))
    second = diff_snapshots(frame(*prev[::-1]), frame(*cur[::-1]))
    pd.testing.assert_frame_equal(first, second)


def test_diff_sorted_by_status_order_then_symbol():
    prev = frame(L("Z"), L("U1"), L("C1", "x"), L("OLD", "Acme"), L("R2"), L("R1"))
    cur = frame(L("Z"), L("U1"), L("C1", "y"), L("NEW", "Acme"), L("A2"), L("A1"))
    diff = diff_snapshots(prev, cur)
    assert list(zip(diff["status"], diff["symbol"], strict=True)) == [
        ("added", "A1"),
        ("added", "A2"),
        ("removed", "R1"),
        ("removed", "R2"),
        ("renamed", "NEW"),
        ("changed", "C1"),
        ("unchanged", "U1"),
        ("unchanged", "Z"),
    ]


def test_diff_duplicate_symbol_raises_value_error():
    with pytest.raises(ValueError, match="duplicate symbols.*'A'"):
        diff_snapshots(frame(L("A"), L("A")), frame(L("A")))


@pytest.mark.parametrize("column", ["symbol", "name", "venue", "financial_status"])
def test_diff_missing_column_raises_value_error_naming_it(column):
    with pytest.raises(ValueError, match=column):
        diff_snapshots(frame(L("A")), frame(L("A")).drop(columns=[column]))


def sample_diff():
    prev = frame(L("U"), L("C", "x"), L("OLD", "Acme"), L("R"))
    cur = frame(L("U"), L("C", "y"), L("NEW", "Acme"), L("ADD"))
    return diff_snapshots(prev, cur)


def test_write_diff_creates_directory_and_both_files(tmp_path):
    out = tmp_path / "a" / "b"
    write_diff(sample_diff(), out, "t1", "t2")
    assert sorted(p.name for p in out.iterdir()) == ["diff.parquet", "summary.json"]


def test_write_diff_parquet_round_trips_rows_and_dtypes(tmp_path):
    diff = sample_diff()
    write_diff(diff, tmp_path, "t1", "t2")
    pd.testing.assert_frame_equal(pd.read_parquet(tmp_path / "diff.parquet"), diff)


def test_write_diff_empty_diff_round_trips(tmp_path):
    diff = diff_snapshots(frame(), frame())
    write_diff(diff, tmp_path, None, None)
    pd.testing.assert_frame_equal(pd.read_parquet(tmp_path / "diff.parquet"), diff)


def test_write_diff_summary_has_counts_and_times(tmp_path):
    write_diff(sample_diff(), tmp_path, "t1", "t2")
    summary = json.loads((tmp_path / "summary.json").read_text())
    # 4 previous rows (U, C, OLD, R) and 4 current rows (U, C, NEW, ADD)
    assert summary == {
        "added": 1,
        "removed": 1,
        "renamed": 1,
        "changed": 1,
        "unchanged": 1,
        "previous_row_count": 4,
        "current_row_count": 4,
        "previous_file_creation_time": "t1",
        "current_file_creation_time": "t2",
    }


def test_write_diff_same_inputs_give_byte_identical_summary(tmp_path):
    write_diff(sample_diff(), tmp_path / "one", "t1", "t2")
    write_diff(sample_diff(), tmp_path / "two", "t1", "t2")
    assert (tmp_path / "one" / "summary.json").read_bytes() == (
        tmp_path / "two" / "summary.json"
    ).read_bytes()


@pytest.mark.parametrize("existing", ["diff.parquet", "summary.json"])
def test_write_diff_existing_file_raises_and_keeps_it(tmp_path, existing):
    (tmp_path / existing).write_text("keep")
    with pytest.raises(FileExistsError):
        write_diff(sample_diff(), tmp_path, "t1", "t2")
    assert (tmp_path / existing).read_text() == "keep"
    assert len(list(tmp_path.iterdir())) == 1
