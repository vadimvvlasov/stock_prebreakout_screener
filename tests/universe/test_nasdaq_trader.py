from pathlib import Path

import pytest

from screener.universe import (
    Listing,
    ListingVenue,
    NasdaqTraderParseError,
    parse_nasdaq_listed,
    parse_other_listed,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "nasdaq_trader"
NASDAQ_HEADER = (
    "Symbol|Security Name|Market Category|Test Issue|Financial Status"
    "|Round Lot Size|ETF|NextShares"
)
OTHER_HEADER = (
    "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size"
    "|Test Issue|NASDAQ Symbol"
)
FOOTER = "File Creation Time: 1202202614:30|||||||"
GOOD_NASDAQ = "AAPL|Apple Inc.|Q|N||100|N|N"
GOOD_OTHER = "AA|Alpha Corp|N|AA|N|100|N|AA"


def nasdaq_text(*rows: str, footer: str | None = FOOTER) -> str:
    lines = [NASDAQ_HEADER, *rows] + ([footer] if footer is not None else [])
    return "\n".join(lines) + "\n"


def other_text(*rows: str, footer: str | None = FOOTER) -> str:
    lines = [OTHER_HEADER, *rows] + ([footer] if footer is not None else [])
    return "\n".join(lines) + "\n"


def nasdaq_row(**overrides: str) -> str:
    fields = {
        "Symbol": "AAPL",
        "Name": "Apple Inc.",
        "Cat": "Q",
        "Test": "N",
        "Status": "",
        "Lot": "100",
        "ETF": "N",
        "Next": "N",
    }
    fields.update(overrides)
    return "|".join(fields.values())


def other_row(**overrides: str) -> str:
    fields = {
        "Symbol": "AA",
        "Name": "Alpha Corp",
        "Exch": "N",
        "CQS": "AA",
        "ETF": "N",
        "Lot": "100",
        "Test": "N",
        "Nasdaq": "AA",
    }
    fields.update(overrides)
    return "|".join(fields.values())


def assert_count_rule(text: str, result, expected_rows: int) -> None:
    assert len(result.listings) + len(result.needs_review) == expected_rows


# --- happy path -----------------------------------------------------------


def test_nasdaq_listed_three_valid_rows_returns_three_listings():
    result = parse_nasdaq_listed((FIXTURES / "nasdaqlisted_valid.txt").read_text())
    assert result.needs_review == ()
    assert result.listings == (
        Listing(
            "AAPL",
            "Apple Inc. - Common Stock",
            ListingVenue.NASDAQ,
            False,
            False,
            "nasdaqlisted",
            100,
            "Q",
            None,
            "N",
        ),
        Listing(
            "ZVZZT",
            "NASDAQ TEST STOCK",
            ListingVenue.NASDAQ,
            False,
            True,
            "nasdaqlisted",
            100,
            "G",
            "N",
            "N",
        ),
        Listing(
            "QQQX",
            "Example Growth ETF",
            ListingVenue.NASDAQ,
            True,
            False,
            "nasdaqlisted",
            100,
            "S",
            "D",
            "N",
        ),
    )


def test_other_listed_one_row_per_exchange_returns_matching_venues():
    result = parse_other_listed((FIXTURES / "otherlisted_valid.txt").read_text())
    assert result.needs_review == ()
    assert [(x.symbol, x.venue) for x in result.listings] == [
        ("AA", ListingVenue.NYSE_AMERICAN),
        ("BB", ListingVenue.NYSE),
        ("CC", ListingVenue.NYSE_ARCA),
        ("DD", ListingVenue.CBOE_BZX),
        ("EE", ListingVenue.IEX),
    ]
    first = result.listings[0]
    assert (first.exchange_code, first.cqs_symbol, first.nasdaq_symbol) == (
        "A",
        "AA",
        "AA",
    )
    assert first.market_category is None and first.next_shares is None


def test_footer_value_is_kept_and_footer_is_not_a_row():
    result = parse_nasdaq_listed(nasdaq_text(GOOD_NASDAQ))
    assert result.file_creation_time == "1202202614:30"
    assert len(result.listings) == 1 and result.needs_review == ()


def test_row_order_follows_input_order():
    text = nasdaq_text(
        nasdaq_row(Symbol="ZZ"),
        nasdaq_row(Symbol="", Name="bad1"),
        nasdaq_row(Symbol="AA"),
        nasdaq_row(Symbol="", Name="bad2"),
    )
    result = parse_nasdaq_listed(text)
    assert [x.symbol for x in result.listings] == ["ZZ", "AA"]
    assert [x.line_number for x in result.needs_review] == [3, 5]


# --- flags and fields -----------------------------------------------------


@pytest.mark.parametrize("value, expected", [("Y", True), ("N", False)])
def test_nasdaq_etf_flag_maps_y_n_in_etf_column(value, expected):
    # ETF is column 7; Test Issue stays "N" so only ETF can be responsible.
    listing = parse_nasdaq_listed(nasdaq_text(nasdaq_row(ETF=value))).listings[0]
    assert (listing.etf, listing.test_issue) == (expected, False)


@pytest.mark.parametrize("value, expected", [("Y", True), ("N", False)])
def test_nasdaq_test_issue_flag_maps_y_n_in_test_issue_column(value, expected):
    listing = parse_nasdaq_listed(nasdaq_text(nasdaq_row(Test=value))).listings[0]
    assert (listing.etf, listing.test_issue) == (False, expected)


@pytest.mark.parametrize("value, expected", [("Y", True), ("N", False)])
def test_other_etf_flag_maps_y_n_in_etf_column(value, expected):
    # ETF is column 5 here (column 7 in nasdaqlisted).
    listing = parse_other_listed(other_text(other_row(ETF=value))).listings[0]
    assert (listing.etf, listing.test_issue) == (expected, False)


@pytest.mark.parametrize("value, expected", [("Y", True), ("N", False)])
def test_other_test_issue_flag_maps_y_n_in_test_issue_column(value, expected):
    listing = parse_other_listed(other_text(other_row(Test=value))).listings[0]
    assert (listing.etf, listing.test_issue) == (False, expected)


def test_test_issue_and_etf_rows_stay_in_listings_with_flag_set():
    text = nasdaq_text(
        nasdaq_row(Symbol="ZVZZT", Test="Y"), nasdaq_row(Symbol="SPY", ETF="Y")
    )
    result = parse_nasdaq_listed(text)
    assert [(x.symbol, x.test_issue, x.etf) for x in result.listings] == [
        ("ZVZZT", True, False),
        ("SPY", False, True),
    ]
    assert result.needs_review == ()


def test_empty_financial_status_is_none_and_next_shares_is_raw():
    listing = parse_nasdaq_listed(nasdaq_text(nasdaq_row(Next="Y"))).listings[0]
    assert listing.financial_status is None
    assert listing.next_shares == "Y"


@pytest.mark.parametrize("code", list("DEQNGHJK"))
def test_nasdaq_financial_status_valid_code_is_accepted_raw(code):
    result = parse_nasdaq_listed(nasdaq_text(nasdaq_row(Status=code)))
    assert result.listings[0].financial_status == code
    assert result.needs_review == ()


@pytest.mark.parametrize("code", list("QGS"))
def test_nasdaq_market_category_valid_code_is_accepted_raw(code):
    result = parse_nasdaq_listed(nasdaq_text(nasdaq_row(Cat=code)))
    assert result.listings[0].market_category == code
    assert result.needs_review == ()


def test_other_cqs_and_nasdaq_symbol_are_kept_raw():
    listing = parse_other_listed(
        other_text(other_row(Symbol="BRK.B", CQS="BRK.B", Nasdaq="BRK-B"))
    ).listings[0]
    assert (listing.cqs_symbol, listing.nasdaq_symbol) == ("BRK.B", "BRK-B")


@pytest.mark.parametrize("symbol", ["BRK.B", "AAPL$", "BF-B", "abc"])
def test_symbol_with_special_chars_or_lowercase_is_kept_unchanged(symbol):
    listing = parse_nasdaq_listed(nasdaq_text(nasdaq_row(Symbol=symbol))).listings[0]
    assert listing.symbol == symbol


def test_surrounding_whitespace_on_fields_is_stripped():
    row = " AAPL | Apple Inc. | Q | N | | 100 | N | N "
    listing = parse_nasdaq_listed(nasdaq_text(row)).listings[0]
    assert (listing.symbol, listing.name, listing.round_lot_size) == (
        "AAPL",
        "Apple Inc.",
        100,
    )


def test_unicode_names_are_preserved_exactly():
    text = nasdaq_text(
        nasdaq_row(Symbol="SGE", Name="Société Générale"),
        nasdaq_row(Symbol="OMG", Name="Ωmega Corp"),
    )
    assert [x.name for x in parse_nasdaq_listed(text).listings] == [
        "Société Générale",
        "Ωmega Corp",
    ]


def test_bom_and_crlf_do_not_change_the_result():
    text = nasdaq_text(GOOD_NASDAQ, nasdaq_row(Symbol="MSFT"))
    messy = "﻿" + text.replace("\n", "\r\n")
    assert parse_nasdaq_listed(messy) == parse_nasdaq_listed(text)


def test_bom_and_crlf_in_review_row_keep_raw_line_without_cr():
    bad = nasdaq_row(Symbol="")
    messy = "﻿" + nasdaq_text(bad).replace("\n", "\r\n")
    assert parse_nasdaq_listed(messy).needs_review[0].raw_line == bad


# --- needs review ---------------------------------------------------------


@pytest.mark.parametrize("count", [7, 9])
def test_wrong_column_count_goes_to_review_naming_the_count(count):
    line = "|".join(["x"] * count)
    result = parse_nasdaq_listed(nasdaq_text(line))
    assert result.listings == ()
    (row,) = result.needs_review
    assert row.raw_line == line
    assert f"got {count}" in row.reason and "columns" in row.reason


@pytest.mark.parametrize(
    "overrides, fragment",
    [
        ({"Symbol": ""}, "empty Symbol"),
        ({"Name": ""}, "empty Security Name"),
        ({"Test": "X"}, "Test Issue must be Y or N"),
        ({"ETF": ""}, "ETF must be Y or N"),
        ({"Cat": "Z"}, "unknown Market Category"),
        ({"Status": "Z"}, "unknown Financial Status"),
        ({"Lot": "abc"}, "Round Lot Size"),
        ({"Lot": "0"}, "Round Lot Size"),
        ({"Lot": "-100"}, "Round Lot Size"),
    ],
)
def test_nasdaq_invalid_field_gives_one_review_row_with_reason(overrides, fragment):
    line = nasdaq_row(**overrides)
    result = parse_nasdaq_listed(nasdaq_text(GOOD_NASDAQ.replace("AAPL", "OK"), line))
    assert len(result.listings) == 1
    (row,) = result.needs_review
    assert row.raw_line == line and row.line_number == 3
    assert fragment in row.reason
    assert row.source_file == "nasdaqlisted"


def test_other_unknown_exchange_code_gives_review_row():
    result = parse_other_listed(other_text(other_row(Exch="X")))
    assert result.listings == ()
    assert "unknown Exchange" in result.needs_review[0].reason
    assert result.needs_review[0].source_file == "otherlisted"


def test_other_invalid_field_gives_review_row():
    result = parse_other_listed(other_text(other_row(Lot="0"), other_row(Test="X")))
    assert len(result.needs_review) == 2


def test_review_reasons_are_distinct_per_problem():
    cases = [
        {"Symbol": ""},
        {"Name": ""},
        {"Test": "X"},
        {"ETF": ""},
        {"Cat": "Z"},
        {"Status": "Z"},
        {"Lot": "abc"},
        {"Lot": "0"},
        {"Lot": "-100"},
    ]
    reasons = []
    for overrides in cases:
        result = parse_nasdaq_listed(nasdaq_text(nasdaq_row(**overrides)))
        reasons.append(result.needs_review[0].reason)
    # "Lot" reasons differ by the offending value, the others by field.
    assert len(set(reasons)) == len(cases)


def test_duplicate_symbol_in_file_sends_all_occurrences_to_review():
    text = nasdaq_text(
        nasdaq_row(Symbol="DUP"),
        nasdaq_row(Symbol="OK"),
        nasdaq_row(Symbol="DUP", Name="Other"),
    )
    result = parse_nasdaq_listed(text)
    assert [x.symbol for x in result.listings] == ["OK"]
    assert [x.line_number for x in result.needs_review] == [2, 4]
    assert all("duplicate" in x.reason for x in result.needs_review)


def test_duplicate_symbol_with_no_other_rows_leaves_listings_empty():
    result = parse_nasdaq_listed(
        nasdaq_text(nasdaq_row(Symbol="DUP"), nasdaq_row(Symbol="DUP"))
    )
    assert result.listings == ()
    assert len(result.needs_review) == 2


def test_same_symbol_in_nasdaq_and_other_file_is_not_a_duplicate():
    nasdaq = parse_nasdaq_listed(nasdaq_text(nasdaq_row(Symbol="XYZ")))
    other = parse_other_listed(other_text(other_row(Symbol="XYZ")))
    assert len(nasdaq.listings) == 1 and len(other.listings) == 1
    assert nasdaq.needs_review == () and other.needs_review == ()


def test_footer_line_before_the_end_is_review_row_not_footer():
    early = "File Creation Time: 1111111111:11|||||||"
    result = parse_nasdaq_listed(
        nasdaq_text(GOOD_NASDAQ, early, nasdaq_row(Symbol="B"))
    )
    assert result.file_creation_time == "1202202614:30"
    assert [x.symbol for x in result.listings] == ["AAPL", "B"]
    (row,) = result.needs_review
    assert row.raw_line == early and "not the last" in row.reason


def test_review_line_numbers_count_blank_lines_from_first_line():
    text = (
        "\n  \n"
        + NASDAQ_HEADER
        + "\n\n"
        + GOOD_NASDAQ
        + "\n \n"
        + nasdaq_row(Symbol="")
        + "\n"
        + FOOTER
        + "\n"
    )
    result = parse_nasdaq_listed(text)
    assert [x.line_number for x in result.needs_review] == [7]


def test_count_rule_holds_for_mixed_input():
    rows = [
        nasdaq_row(Symbol="A"),
        nasdaq_row(Symbol=""),
        "a|b",
        nasdaq_row(Symbol="D"),
        nasdaq_row(Symbol="D"),
    ]
    result = parse_nasdaq_listed(nasdaq_text(*rows))
    assert_count_rule("", result, len(rows))
    seen = [x.raw_line for x in result.needs_review]
    assert not set(seen) & {
        nasdaq_row(Symbol="A"),
    }
    assert len(result.listings) == 1


# --- structural errors ----------------------------------------------------


@pytest.mark.parametrize("parse", [parse_nasdaq_listed, parse_other_listed])
@pytest.mark.parametrize("text", ["", "   \n\t\n  "])
def test_empty_or_whitespace_text_raises(parse, text):
    with pytest.raises(NasdaqTraderParseError):
        parse(text)


def test_error_is_a_value_error():
    assert issubclass(NasdaqTraderParseError, ValueError)


def test_missing_header_raises():
    with pytest.raises(NasdaqTraderParseError):
        parse_nasdaq_listed(GOOD_NASDAQ + "\n" + FOOTER + "\n")


def test_wrong_header_text_raises():
    text = nasdaq_text(GOOD_NASDAQ).replace("Security Name", "Name")
    with pytest.raises(NasdaqTraderParseError):
        parse_nasdaq_listed(text)


def test_nasdaq_text_passed_to_other_parser_raises():
    with pytest.raises(NasdaqTraderParseError):
        parse_other_listed(nasdaq_text(GOOD_NASDAQ))


def test_other_text_passed_to_nasdaq_parser_raises():
    with pytest.raises(NasdaqTraderParseError):
        parse_nasdaq_listed(other_text(GOOD_OTHER))


@pytest.mark.parametrize(
    "parse, build",
    [
        (parse_nasdaq_listed, nasdaq_text),
        (parse_other_listed, other_text),
    ],
)
def test_missing_footer_raises(parse, build):
    with pytest.raises(NasdaqTraderParseError):
        parse(build(footer=None))


def test_missing_footer_with_rows_raises():
    with pytest.raises(NasdaqTraderParseError):
        parse_nasdaq_listed(nasdaq_text(GOOD_NASDAQ, footer=None))


@pytest.mark.parametrize(
    "footer",
    [
        "File Creation Time:|||||||",
        "File Creation Time:   |||||||",
    ],
)
def test_footer_with_empty_time_raises(footer):
    with pytest.raises(NasdaqTraderParseError):
        parse_nasdaq_listed(nasdaq_text(GOOD_NASDAQ, footer=footer))


def test_header_and_footer_only_returns_empty_result():
    result = parse_other_listed(other_text())
    assert result.listings == () and result.needs_review == ()
    assert result.file_creation_time == "1202202614:30"


# --- blank lines and purity ----------------------------------------------


def test_blank_lines_before_header_between_rows_and_after_footer_are_skipped():
    text = (
        "\n \n"
        + NASDAQ_HEADER
        + "\n\n"
        + GOOD_NASDAQ
        + "\n  \n"
        + nasdaq_row(Symbol="MSFT")
        + "\n\n"
        + FOOTER
        + "\n\n \n"
    )
    result = parse_nasdaq_listed(text)
    assert [x.symbol for x in result.listings] == ["AAPL", "MSFT"]
    assert result.needs_review == ()


def test_parsing_twice_gives_equal_results_and_input_is_unchanged():
    text = nasdaq_text(GOOD_NASDAQ, nasdaq_row(Symbol=""))
    original = str(text)
    assert parse_nasdaq_listed(text) == parse_nasdaq_listed(text)
    assert text == original
