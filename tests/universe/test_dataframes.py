from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from screener.universe import (
    Listing,
    ListingVenue,
    ReviewRow,
    listings_to_frame,
    parse_nasdaq_listed,
    parse_other_listed,
    review_rows_to_frame,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "nasdaq_trader"

LISTING_COLUMNS = [
    "symbol",
    "name",
    "venue",
    "etf",
    "test_issue",
    "source_file",
    "round_lot_size",
    "market_category",
    "financial_status",
    "next_shares",
    "exchange_code",
    "cqs_symbol",
    "nasdaq_symbol",
]
LISTING_DTYPES = {
    "symbol": "string",
    "name": "string",
    "venue": "string",
    "etf": "boolean",
    "test_issue": "boolean",
    "source_file": "string",
    "round_lot_size": "Int64",
    "market_category": "string",
    "financial_status": "string",
    "next_shares": "string",
    "exchange_code": "string",
    "cqs_symbol": "string",
    "nasdaq_symbol": "string",
}
REVIEW_COLUMNS = ["line_number", "raw_line", "reason", "source_file"]
REVIEW_DTYPES = {
    "line_number": "Int64",
    "raw_line": "string",
    "reason": "string",
    "source_file": "string",
}


def make_listing(**overrides) -> Listing:
    values = {
        "symbol": "AAA",
        "name": "Alpha",
        "venue": ListingVenue.NASDAQ,
        "etf": False,
        "test_issue": False,
        "source_file": "nasdaqlisted",
        "round_lot_size": 100,
    }
    values.update(overrides)
    return Listing(**values)


def make_review(**overrides) -> ReviewRow:
    values = {
        "line_number": 2,
        "raw_line": "a|b",
        "reason": "bad",
        "source_file": "nasdaqlisted",
    }
    values.update(overrides)
    return ReviewRow(**values)


def dtypes_of(frame: pd.DataFrame) -> dict[str, str]:
    return {name: str(dtype) for name, dtype in frame.dtypes.items()}


# --- listings: shape ------------------------------------------------------


def test_listings_frame_columns_follow_field_declaration_order():
    frame = listings_to_frame((make_listing(),))

    assert list(frame.columns) == LISTING_COLUMNS


def test_listings_frame_rows_follow_input_order():
    frame = listings_to_frame(
        (make_listing(symbol="C"), make_listing(symbol="A"), make_listing(symbol="B"))
    )

    assert frame["symbol"].tolist() == ["C", "A", "B"]


def test_listings_frame_index_is_default_range_index():
    frame = listings_to_frame((make_listing(), make_listing(symbol="B")))

    pd.testing.assert_index_equal(frame.index, pd.RangeIndex(2))


def test_listings_frame_duplicate_symbols_are_kept():
    frame = listings_to_frame((make_listing(symbol="X"), make_listing(symbol="X")))

    assert len(frame) == 2
    assert frame["symbol"].tolist() == ["X", "X"]


# --- listings: dtypes and values -----------------------------------------


def test_listings_frame_dtypes_match_spec_for_full_row():
    frame = listings_to_frame(
        (
            make_listing(
                market_category="Q",
                financial_status="N",
                next_shares="N",
                exchange_code="A",
                cqs_symbol="AA",
                nasdaq_symbol="AA",
            ),
        )
    )

    assert dtypes_of(frame) == LISTING_DTYPES


def test_listings_frame_venue_holds_enum_value_text():
    frame = listings_to_frame((make_listing(venue=ListingVenue.NYSE_ARCA),))

    assert frame.loc[0, "venue"] == "NYSE_ARCA"
    assert type(frame.loc[0, "venue"]) is str


def test_listings_frame_none_round_lot_size_becomes_na():
    frame = listings_to_frame(
        (make_listing(round_lot_size=None), make_listing(round_lot_size=100))
    )

    assert frame["round_lot_size"].isna().tolist() == [True, False]
    assert frame.loc[0, "round_lot_size"] is pd.NA
    assert frame.loc[1, "round_lot_size"] == 100
    assert str(frame["round_lot_size"].dtype) == "Int64"


@pytest.mark.parametrize(
    "field",
    [
        "market_category",
        "financial_status",
        "next_shares",
        "exchange_code",
        "cqs_symbol",
        "nasdaq_symbol",
    ],
)
def test_listings_frame_none_optional_string_becomes_na_and_keeps_dtype(field):
    frame = listings_to_frame((make_listing(**{field: "Z"}), make_listing()))

    assert frame.loc[0, field] == "Z"
    assert frame.loc[1, field] is pd.NA
    assert str(frame[field].dtype) == "string"


def test_listings_frame_all_none_optional_columns_keep_dtype_and_na():
    frame = listings_to_frame((make_listing(),))

    assert dtypes_of(frame) == LISTING_DTYPES
    assert frame.loc[0, "next_shares"] is pd.NA


def test_listings_frame_empty_string_stays_empty_string():
    frame = listings_to_frame((make_listing(next_shares="", cqs_symbol=""),))

    assert frame.loc[0, "next_shares"] == ""
    assert frame.loc[0, "cqs_symbol"] == ""


def test_listings_frame_boolean_flags_are_kept():
    frame = listings_to_frame(
        (
            make_listing(etf=True, test_issue=False),
            make_listing(etf=False, test_issue=True),
        )
    )

    assert frame["etf"].tolist() == [True, False]
    assert frame["test_issue"].tolist() == [False, True]


# --- review rows ----------------------------------------------------------


def test_review_frame_columns_and_dtypes_match_spec():
    frame = review_rows_to_frame((make_review(),))

    assert list(frame.columns) == REVIEW_COLUMNS
    assert dtypes_of(frame) == REVIEW_DTYPES


def test_review_frame_rows_follow_input_order_with_range_index():
    frame = review_rows_to_frame(
        (make_review(line_number=9), make_review(line_number=3))
    )

    assert frame["line_number"].tolist() == [9, 3]
    pd.testing.assert_index_equal(frame.index, pd.RangeIndex(2))


def test_review_frame_raw_line_is_kept_verbatim():
    raw = "﻿  A|B||  \t|"
    frame = review_rows_to_frame((make_review(raw_line=raw),))

    assert frame.loc[0, "raw_line"] == raw


# --- both ----------------------------------------------------------------


def test_empty_listings_frame_has_zero_rows_and_same_columns_and_dtypes():
    frame = listings_to_frame(())

    assert len(frame) == 0
    assert list(frame.columns) == LISTING_COLUMNS
    assert dtypes_of(frame) == LISTING_DTYPES
    pd.testing.assert_index_equal(frame.index, pd.RangeIndex(0))


def test_empty_review_frame_has_zero_rows_and_same_columns_and_dtypes():
    frame = review_rows_to_frame(())

    assert len(frame) == 0
    assert list(frame.columns) == REVIEW_COLUMNS
    assert dtypes_of(frame) == REVIEW_DTYPES
    pd.testing.assert_index_equal(frame.index, pd.RangeIndex(0))


def test_listings_frame_called_twice_gives_equal_frames_and_input_is_unchanged():
    listings = (make_listing(), make_listing(symbol="B", round_lot_size=None))
    snapshot = tuple(replace(item) for item in listings)

    first = listings_to_frame(listings)
    second = listings_to_frame(listings)

    pd.testing.assert_frame_equal(first, second)
    assert listings == snapshot


def test_review_frame_called_twice_gives_equal_frames_and_input_is_unchanged():
    rows = (make_review(), make_review(line_number=5))
    snapshot = tuple(replace(item) for item in rows)

    first = review_rows_to_frame(rows)
    second = review_rows_to_frame(rows)

    pd.testing.assert_frame_equal(first, second)
    assert rows == snapshot


# --- real parse results ---------------------------------------------------


def test_nasdaq_fixture_parse_result_matches_hand_computed_frame():
    text = (FIXTURES / "nasdaqlisted_valid.txt").read_text()
    listings = parse_nasdaq_listed(text).listings
    # the parser rejects a missing round lot, so make one row None by hand
    listings = (listings[0], replace(listings[1], round_lot_size=None), listings[2])

    frame = listings_to_frame(listings)

    expected = pd.DataFrame(
        {
            "symbol": ["AAPL", "ZVZZT", "QQQX"],
            "name": [
                "Apple Inc. - Common Stock",
                "NASDAQ TEST STOCK",
                "Example Growth ETF",
            ],
            "venue": ["NASDAQ"] * 3,
            "etf": [False, False, True],
            "test_issue": [False, True, False],
            "source_file": ["nasdaqlisted"] * 3,
            "round_lot_size": [100, None, 100],
            "market_category": ["Q", "G", "S"],
            "financial_status": [None, "N", "D"],
            "next_shares": ["N", "N", "N"],
            "exchange_code": [None] * 3,
            "cqs_symbol": [None] * 3,
            "nasdaq_symbol": [None] * 3,
        }
    ).astype(LISTING_DTYPES)
    pd.testing.assert_frame_equal(frame, expected)


def test_other_fixture_parse_result_matches_hand_computed_frame():
    text = (FIXTURES / "otherlisted_valid.txt").read_text()

    frame = listings_to_frame(parse_other_listed(text).listings)

    expected = pd.DataFrame(
        {
            "symbol": ["AA", "BB", "CC", "DD", "EE"],
            "name": [
                "Alpha Corp. Common Stock",
                "Beta Inc. Common Stock",
                "Gamma Arca ETF",
                "Delta Bzx Corp",
                "Epsilon Iex Corp",
            ],
            "venue": ["NYSE_AMERICAN", "NYSE", "NYSE_ARCA", "CBOE_BZX", "IEX"],
            "etf": [False, False, True, False, False],
            "test_issue": [False, False, False, False, True],
            "source_file": ["otherlisted"] * 5,
            "round_lot_size": [100] * 5,
            "market_category": [None] * 5,
            "financial_status": [None] * 5,
            "next_shares": [None] * 5,
            "exchange_code": ["A", "N", "P", "Z", "V"],
            "cqs_symbol": ["AA", "BB", "CC", "DD", "EE"],
            "nasdaq_symbol": ["AA", "BB", "CC", "DD", "EE"],
        }
    ).astype(LISTING_DTYPES)
    pd.testing.assert_frame_equal(frame, expected)


def test_parse_result_review_rows_match_hand_computed_frame():
    text = (
        "Symbol|Security Name|Market Category|Test Issue|Financial Status"
        "|Round Lot Size|ETF|NextShares\n"
        "AAPL|Apple|Q|N||100|N|N\n"
        " BAD |x|Q|N||0|N|N\n"
        "File Creation Time: 1202202614:30|||||||\n"
    )

    result = parse_nasdaq_listed(text)
    frame = review_rows_to_frame(result.needs_review)

    assert frame["line_number"].tolist() == [3]
    assert frame["raw_line"].tolist() == [" BAD |x|Q|N||0|N|N"]
    assert frame["source_file"].tolist() == ["nasdaqlisted"]
    assert dtypes_of(frame) == REVIEW_DTYPES


def test_eligibility_frame_has_symbol_decision_reason_in_input_order():
    from screener.universe import (
        EligibilityDecision,
        EligibilityResult,
        eligibility_to_frame,
    )

    frame = eligibility_to_frame(
        (
            EligibilityResult("B", EligibilityDecision.EXCLUDE, "warrant"),
            EligibilityResult("A", EligibilityDecision.INCLUDE, "common"),
        )
    )
    assert list(frame.columns) == ["symbol", "decision", "reason"]
    assert frame["symbol"].tolist() == ["B", "A"]
    assert frame["decision"].tolist() == ["exclude", "include"]
    assert frame["reason"].tolist() == ["warrant", "common"]
