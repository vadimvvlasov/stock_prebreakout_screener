"""Pure parsers for the Nasdaq Trader symbol directory files.

Both ``nasdaqlisted.txt`` and ``otherlisted.txt`` are pipe-delimited text with
one header line and one ``File Creation Time:`` footer line. The parsers take
already decoded text and do no I/O. Rows that cannot be trusted are returned in
``needs_review``; structural problems raise ``NasdaqTraderParseError``.

Each file layout is a ``FileSpec`` (data), so a new file format is added by
defining another spec, not by changing the parsing engine.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

_FOOTER_PREFIX = "File Creation Time:"
_BOM = "﻿"
_POSITIVE_INT = re.compile(r"[0-9]+")


class NasdaqTraderParseError(ValueError):
    """The text is structurally broken, so no row in it can be trusted."""


class ListingVenue(StrEnum):
    NASDAQ = "NASDAQ"
    NYSE = "NYSE"
    NYSE_AMERICAN = "NYSE_AMERICAN"
    NYSE_ARCA = "NYSE_ARCA"
    CBOE_BZX = "CBOE_BZX"
    IEX = "IEX"


@dataclass(frozen=True)
class Listing:
    symbol: str
    name: str
    venue: ListingVenue
    etf: bool
    test_issue: bool
    source_file: str
    round_lot_size: int | None = None
    market_category: str | None = None
    financial_status: str | None = None
    next_shares: str | None = None
    exchange_code: str | None = None
    cqs_symbol: str | None = None
    nasdaq_symbol: str | None = None


@dataclass(frozen=True)
class ReviewRow:
    line_number: int
    raw_line: str
    reason: str
    source_file: str


@dataclass(frozen=True)
class ParseResult:
    listings: tuple[Listing, ...]
    needs_review: tuple[ReviewRow, ...]
    file_creation_time: str


class _RowError(Exception):
    """A single row is malformed; the message becomes the review reason."""


RowBuilder = Callable[[Mapping[str, str]], Listing]


@dataclass(frozen=True)
class FileSpec:
    source_file: str
    header: str
    build_row: RowBuilder

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(self.header.split("|"))


# --- field helpers -------------------------------------------------------


def _required(row: Mapping[str, str], column: str) -> str:
    value = row[column]
    if not value:
        raise _RowError(f"empty {column}")
    return value


def _flag(row: Mapping[str, str], column: str) -> bool:
    value = row[column]
    if value == "Y":
        return True
    if value == "N":
        return False
    raise _RowError(f"{column} must be Y or N, got {value!r}")


def _code(row: Mapping[str, str], column: str, allowed: frozenset[str]) -> str:
    value = row[column]
    if value not in allowed:
        raise _RowError(f"unknown {column} {value!r}")
    return value


def _round_lot(row: Mapping[str, str]) -> int:
    value = row["Round Lot Size"]
    if _POSITIVE_INT.fullmatch(value) and int(value) > 0:
        return int(value)
    raise _RowError(f"Round Lot Size must be a positive integer, got {value!r}")


# --- file layouts --------------------------------------------------------

_MARKET_CATEGORIES = frozenset("QGS")
_FINANCIAL_STATUSES = frozenset("DEQNGHJK")
_EXCHANGE_VENUES: Mapping[str, ListingVenue] = {
    "A": ListingVenue.NYSE_AMERICAN,
    "N": ListingVenue.NYSE,
    "P": ListingVenue.NYSE_ARCA,
    "Z": ListingVenue.CBOE_BZX,
    "V": ListingVenue.IEX,
}


def _build_nasdaq_listed(row: Mapping[str, str]) -> Listing:
    symbol = _required(row, "Symbol")
    name = _required(row, "Security Name")
    status = row["Financial Status"]
    if status:
        _code(row, "Financial Status", _FINANCIAL_STATUSES)
    return Listing(
        symbol=symbol,
        name=name,
        venue=ListingVenue.NASDAQ,
        etf=_flag(row, "ETF"),
        test_issue=_flag(row, "Test Issue"),
        source_file="nasdaqlisted",
        round_lot_size=_round_lot(row),
        market_category=_code(row, "Market Category", _MARKET_CATEGORIES),
        financial_status=status or None,
        next_shares=row["NextShares"],
    )


def _build_other_listed(row: Mapping[str, str]) -> Listing:
    symbol = _required(row, "ACT Symbol")
    name = _required(row, "Security Name")
    exchange = _code(row, "Exchange", frozenset(_EXCHANGE_VENUES))
    return Listing(
        symbol=symbol,
        name=name,
        venue=_EXCHANGE_VENUES[exchange],
        etf=_flag(row, "ETF"),
        test_issue=_flag(row, "Test Issue"),
        source_file="otherlisted",
        round_lot_size=_round_lot(row),
        exchange_code=exchange,
        cqs_symbol=row["CQS Symbol"],
        nasdaq_symbol=row["NASDAQ Symbol"],
    )


NASDAQ_LISTED = FileSpec(
    source_file="nasdaqlisted",
    header=(
        "Symbol|Security Name|Market Category|Test Issue|Financial Status"
        "|Round Lot Size|ETF|NextShares"
    ),
    build_row=_build_nasdaq_listed,
)

OTHER_LISTED = FileSpec(
    source_file="otherlisted",
    header=(
        "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size"
        "|Test Issue|NASDAQ Symbol"
    ),
    build_row=_build_other_listed,
)


# --- engine --------------------------------------------------------------


def _numbered_lines(text: str) -> list[tuple[int, str]]:
    """Non-blank lines with their 1-based line numbers (BOM and CR removed)."""
    if text.startswith(_BOM):
        text = text[1:]
    numbered = []
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.removesuffix("\r")
        if line.strip():
            numbered.append((number, line))
    return numbered


def _footer_value(line: str) -> str:
    value = line.strip().split("|")[0].removeprefix(_FOOTER_PREFIX).strip()
    return value


def _split_structure(
    spec: FileSpec, text: str
) -> tuple[list[tuple[int, str]], str]:
    lines = _numbered_lines(text)
    if not lines:
        raise NasdaqTraderParseError("input is empty")
    if lines[0][1].strip() != spec.header:
        raise NasdaqTraderParseError(
            f"unexpected header for {spec.source_file}: {lines[0][1].strip()!r}"
        )
    footer = lines[-1][1] if len(lines) > 1 else ""
    if not footer.strip().startswith(_FOOTER_PREFIX):
        raise NasdaqTraderParseError("footer line is missing")
    value = _footer_value(footer)
    if not value:
        raise NasdaqTraderParseError("footer has an empty creation time")
    return lines[1:-1], value


def _parse_row(spec: FileSpec, number: int, line: str) -> Listing | ReviewRow:
    def review(reason: str) -> ReviewRow:
        return ReviewRow(number, line, reason, spec.source_file)

    if line.strip().startswith(_FOOTER_PREFIX):
        return review("File Creation Time line is not the last line")
    fields = [field.strip() for field in line.split("|")]
    columns = spec.columns
    if len(fields) != len(columns):
        return review(f"expected {len(columns)} columns, got {len(fields)}")
    try:
        return spec.build_row(dict(zip(columns, fields, strict=True)))
    except _RowError as error:
        return review(str(error))


def _parse(spec: FileSpec, text: str) -> ParseResult:
    body, creation_time = _split_structure(spec, text)
    parsed = [(n, line, _parse_row(spec, n, line)) for n, line in body]
    counts: dict[str, int] = {}
    for _, _, item in parsed:
        if isinstance(item, Listing):
            counts[item.symbol] = counts.get(item.symbol, 0) + 1
    listings: list[Listing] = []
    review: list[ReviewRow] = []
    for number, line, item in parsed:
        if isinstance(item, ReviewRow):
            review.append(item)
        elif counts[item.symbol] > 1:
            reason = f"duplicate symbol {item.symbol!r} in file"
            review.append(ReviewRow(number, line, reason, spec.source_file))
        else:
            listings.append(item)
    return ParseResult(tuple(listings), tuple(review), creation_time)


def parse_nasdaq_listed(text: str) -> ParseResult:
    """Parse the text of ``nasdaqlisted.txt``."""
    return _parse(NASDAQ_LISTED, text)


def parse_other_listed(text: str) -> ParseResult:
    """Parse the text of ``otherlisted.txt``."""
    return _parse(OTHER_LISTED, text)
