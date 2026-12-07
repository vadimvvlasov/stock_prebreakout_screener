"""Tests for the benchmark resolver (ticker + date -> SPY, sector, industry ETF)."""

from datetime import date

import pandas as pd
import pytest

from screener.data.classification import COLUMNS as CLASS_COLUMNS
from screener.data.classification import ClassificationLookup
from screener.data.gics_etf_mapping import COLUMNS as MAP_COLUMNS
from screener.data.gics_etf_mapping import EtfLookup
from screener.features.benchmark_resolver import (
    BENCHMARK_NAMES,
    BenchmarkResolver,
    ReasonSource,
    ResolvedBenchmark,
)

DAY = date(2024, 1, 2)


def class_table(*rows):
    """rows: (ticker, sector, industry, valid_from, valid_to)."""
    return pd.DataFrame(
        [(*r, False, "test", "v1", pd.Timestamp("2026-01-01", tz="UTC")) for r in rows],
        columns=CLASS_COLUMNS,
    )


def map_table(*rows):
    """rows: (level, name, etf, valid_from, valid_to)."""
    return pd.DataFrame(
        [(*r, "test", "v1", pd.Timestamp("2026-01-01", tz="UTC")) for r in rows],
        columns=MAP_COLUMNS,
    )


MAPPING = map_table(
    ("sector", "Information Technology", "XLK", date(1998, 12, 22), None),
    ("sector", "Communication Services", "XLC", date(2018, 6, 18), None),
    ("industry", "Semiconductors", "SMH", date(2000, 5, 5), None),
)


def resolver(*class_rows, mapping=MAPPING, known=("Semiconductors", "Software"), **kw):
    return BenchmarkResolver(
        ClassificationLookup(class_table(*class_rows)),
        EtfLookup(mapping, known_industries=known),
        **kw,
    )


def test_resolve_sector_and_industry_mapped_names_three_etfs():
    r = resolver(
        ("NVDA", "Information Technology", "Semiconductors", date(2000, 1, 1), None)
    )
    out = r.resolve("NVDA", DAY).benchmarks
    assert tuple(out) == BENCHMARK_NAMES
    assert out["spy"] == ResolvedBenchmark("spy", "SPY")
    assert out["sector"] == ResolvedBenchmark("sector", "XLK")
    assert out["industry"] == ResolvedBenchmark("industry", "SMH")
    assert all(b.available for b in out.values())


def test_resolve_spy_ticker_is_injectable_not_from_mapping():
    r = resolver(
        ("NVDA", "Information Technology", "Semiconductors", date(2000, 1, 1), None),
        spy_ticker="IVV",
    )
    assert r.resolve("NVDA", DAY).benchmarks["spy"].etf_ticker == "IVV"


def test_resolve_industry_without_etf_unavailable_no_industry_etf():
    r = resolver(("MSFT", "Information Technology", "Software", date(2000, 1, 1), None))
    out = r.resolve("MSFT", DAY).benchmarks
    assert out["sector"].etf_ticker == "XLK"
    assert out["industry"] == ResolvedBenchmark(
        "industry", None, "no_industry_etf", ReasonSource.MAPPING
    )


def test_resolve_sector_etf_not_yet_launched_not_valid_on_date():
    # XLC valid_from 2018-06-18: one day earlier it does not exist yet.
    r = resolver(
        ("META", "Communication Services", "Interactive", date(2000, 1, 1), None)
    )
    before = r.resolve("META", date(2018, 6, 17)).benchmarks["sector"]
    on = r.resolve("META", date(2018, 6, 18)).benchmarks["sector"]
    assert before == ResolvedBenchmark(
        "sector", None, "not_valid_on_date", ReasonSource.MAPPING
    )
    assert on.etf_ticker == "XLC"


@pytest.mark.parametrize(
    ("class_rows", "reason"),
    [
        ((), "unknown_name"),  # ticker never classified
        ((("NVDA", "Energy", "Oil", date(2025, 1, 1), None),), "not_valid_on_date"),
    ],
)
def test_resolve_missing_classification_sector_and_industry_unavailable(
    class_rows, reason
):
    out = resolver(*class_rows).resolve("NVDA", DAY).benchmarks
    assert out["spy"].etf_ticker == "SPY"
    for name in ("sector", "industry"):
        assert out[name] == ResolvedBenchmark(
            name, None, reason, ReasonSource.CLASSIFICATION
        )


def test_resolve_classification_valid_later_is_not_used():
    # Old row ends 2024-06-01, new row (Semiconductors) starts then.
    r = resolver(
        (
            "AAA",
            "Information Technology",
            "Software",
            date(2000, 1, 1),
            date(2024, 6, 1),
        ),
        ("AAA", "Information Technology", "Semiconductors", date(2024, 6, 1), None),
    )
    assert r.resolve("AAA", date(2024, 5, 31)).benchmarks["industry"].etf_ticker is None
    assert r.resolve("AAA", date(2024, 6, 1)).benchmarks["industry"].etf_ticker == "SMH"


def test_resolve_mapping_row_valid_later_is_not_used():
    mapping = map_table(
        ("sector", "Information Technology", "XLK", date(1998, 12, 22), None),
        ("industry", "Software", "IGV", date(2024, 3, 1), None),
    )
    r = resolver(
        ("MSFT", "Information Technology", "Software", date(2000, 1, 1), None),
        mapping=mapping,
    )
    before = r.resolve("MSFT", date(2024, 2, 29)).benchmarks["industry"]
    assert (before.etf_ticker, before.reason) == (None, "not_valid_on_date")
    assert (
        r.resolve("MSFT", date(2024, 3, 1)).benchmarks["industry"].etf_ticker == "IGV"
    )


def test_resolve_same_etf_for_sector_and_industry_named_for_both():
    mapping = map_table(
        ("sector", "Information Technology", "XLK", date(1998, 12, 22), None),
        ("industry", "Software", "XLK", date(1998, 12, 22), None),
    )
    r = resolver(
        ("MSFT", "Information Technology", "Software", date(2000, 1, 1), None),
        mapping=mapping,
    )
    out = r.resolve("MSFT", DAY).benchmarks
    assert (out["sector"].etf_ticker, out["industry"].etf_ticker) == ("XLK", "XLK")
