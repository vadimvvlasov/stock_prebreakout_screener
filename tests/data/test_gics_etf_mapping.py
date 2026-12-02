from datetime import UTC, date, datetime

import pandas as pd
import pytest

from screener.data.classification import (
    LookupStatus,
    OverlappingRangeError,
    SchemaError,
    UnavailableReason,
)
from screener.data.gics_etf_mapping import (
    COLUMNS,
    SEED_PATH,
    EtfLookup,
    GicsLevel,
    InvalidMappingRowError,
    MappingRow,
    MappingSeedLoader,
    MappingStore,
    SeedVersionError,
    empty_table,
)

INGEST = datetime(2026, 1, 10, tzinfo=UTC)
SECTORS = {
    "Communication Services": "XLC", "Consumer Discretionary": "XLY",
    "Consumer Staples": "XLP", "Energy": "XLE", "Financials": "XLF",
    "Health Care": "XLV", "Industrials": "XLI", "Information Technology": "XLK",
    "Materials": "XLB", "Real Estate": "XLRE", "Utilities": "XLU",
}  # fmt: skip
HEADER = "gics_level,gics_name,etf_ticker,valid_from,valid_to,source,version\n"


def mrow(level=GicsLevel.SECTOR, name="Energy", etf="XLE", start=date(2000, 1, 1),
         end=None):  # fmt: skip
    return MappingRow(level, name, etf, start, end, "test", "v1")


def seeded(tmp_path):
    store = MappingStore(tmp_path / "m.parquet")
    store.append(MappingSeedLoader().load(), INGEST)
    return store


def test_seed_lists_exactly_the_eleven_sectors_with_etfs():
    rows = MappingSeedLoader().load()
    assert len(rows) == 11
    assert {r.gics_name: r.etf_ticker for r in rows} == SECTORS
    assert all(r.gics_level is GicsLevel.SECTOR for r in rows)
    assert all(r.etf_ticker for r in rows)
    assert SEED_PATH.exists()


def test_seed_rows_share_one_version_and_have_source():
    rows = MappingSeedLoader().load()
    assert len({r.version for r in rows}) == 1 and rows[0].version
    assert all(r.source for r in rows)


def test_seed_launch_dates_for_xlre_and_xlc():
    by_name = {r.gics_name: r for r in MappingSeedLoader().load()}
    assert by_name["Real Estate"].valid_from == date(2015, 10, 8)
    assert by_name["Communication Services"].valid_from == date(2018, 6, 18)


def test_sector_lookup_before_launch_is_unavailable_not_valid_on_date(tmp_path):
    lookup = EtfLookup(seeded(tmp_path).read())
    before = lookup.lookup(GicsLevel.SECTOR, "Real Estate", date(2015, 10, 7))
    on = lookup.lookup(GicsLevel.SECTOR, "Real Estate", date(2015, 10, 8))
    assert before.status is LookupStatus.UNAVAILABLE
    assert before.reason is UnavailableReason.NOT_VALID_ON_DATE
    assert (on.status, on.etf_ticker, on.version) == (
        LookupStatus.AVAILABLE, "XLRE", "seed-v1",
    )  # fmt: skip


def test_seed_empty_version_refused(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text(HEADER + "sector,Energy,XLE,2000-01-01,,src,\n")
    with pytest.raises(SeedVersionError):
        MappingSeedLoader().load(path)


def test_seed_mixed_version_refused(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text(
        HEADER
        + "sector,Energy,XLE,2000-01-01,,src,v1\n"
        + "sector,Materials,XLB,2000-01-01,,src,v2\n"
    )
    with pytest.raises(SeedVersionError):
        MappingSeedLoader().load(path)


def test_seed_empty_etf_ticker_refused(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text(HEADER + "sector,Energy,,2000-01-01,,src,v1\n")
    with pytest.raises(InvalidMappingRowError, match="etf_ticker"):
        MappingSeedLoader().load(path)


def test_seed_accepts_optional_industry_rows(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text(HEADER + "industry,Oil & Gas,XOP,2000-01-01,,src,v1\n")
    assert MappingSeedLoader().load(path)[0].gics_level is GicsLevel.INDUSTRY


def test_empty_table_has_full_schema():
    assert list(empty_table().columns) == COLUMNS == [
        "gics_level", "gics_name", "etf_ticker", "valid_from", "valid_to",
        "source", "version", "ingested_at",
    ]  # fmt: skip


def test_append_overlap_same_key_raises_naming_key(tmp_path):
    store = MappingStore(tmp_path / "m.parquet")
    store.append([mrow(end=date(2010, 1, 1))], INGEST)
    with pytest.raises(OverlappingRangeError, match="Energy"):
        store.append([mrow(start=date(2009, 12, 31))], INGEST)


def test_append_touching_ranges_accepted_and_boundary_lookup(tmp_path):
    store = MappingStore(tmp_path / "m.parquet")
    store.append([mrow(etf="OLD", end=date(2010, 1, 1))], INGEST)
    store.append([mrow(etf="NEW", start=date(2010, 1, 1))], INGEST)
    lookup = EtfLookup(store.read())
    get = lambda d: lookup.lookup(GicsLevel.SECTOR, "Energy", d).etf_ticker
    assert get(date(2009, 12, 31)) == "OLD"  # day before the switch
    assert get(date(2010, 1, 1)) == "NEW"  # valid_to exclusive, valid_from inclusive
    assert get(date(2010, 1, 2)) == "NEW"


def test_append_same_name_different_level_is_not_overlap(tmp_path):
    store = MappingStore(tmp_path / "m.parquet")
    store.append([mrow(), mrow(level=GicsLevel.INDUSTRY, etf="XOP")], INGEST)
    assert len(store.read()) == 2


def test_append_from_not_before_to_raises(tmp_path):
    store = MappingStore(tmp_path / "m.parquet")
    with pytest.raises(Exception, match="before"):
        store.append([mrow(start=date(2010, 1, 1), end=date(2010, 1, 1))], INGEST)


def test_roundtrip_null_valid_to_and_utc(tmp_path):
    table = seeded(tmp_path).read()
    assert table["valid_to"].isna().all()
    assert str(table["ingested_at"].dtype) == "datetime64[us, UTC]"


def test_read_missing_column_raises_naming_it(tmp_path):
    store = seeded(tmp_path)
    path = tmp_path / "m.parquet"
    pd.read_parquet(path).drop(columns=["etf_ticker"]).to_parquet(path)
    with pytest.raises(SchemaError, match="etf_ticker"):
        store.read()


def test_read_wrong_dtype_raises_naming_it(tmp_path):
    path = tmp_path / "m.parquet"
    seeded(tmp_path)
    frame = pd.read_parquet(path)
    frame["version"] = 1
    frame.to_parquet(path)
    with pytest.raises(SchemaError, match="version"):
        MappingStore(path).read()


def test_industry_without_etf_unavailable_while_sector_available(tmp_path):
    lookup = EtfLookup(seeded(tmp_path).read(), known_industries={"Oil & Gas"})
    day = date(2024, 1, 2)
    industry = lookup.lookup(GicsLevel.INDUSTRY, "Oil & Gas", day)
    sector = lookup.lookup(GicsLevel.SECTOR, "Energy", day)
    assert industry.status is LookupStatus.UNAVAILABLE
    assert industry.reason is UnavailableReason.NO_INDUSTRY_ETF
    assert sector.etf_ticker == "XLE"


@pytest.mark.parametrize(
    "name", ["", "energy", " Energy", "Energy ", "ENERGY", "Enrgy"]
)
def test_malformed_sector_name_is_unknown_name_without_fuzzy_match(tmp_path, name):
    lookup = EtfLookup(seeded(tmp_path).read())
    result = lookup.lookup(GicsLevel.SECTOR, name, date(2024, 1, 2))
    assert result.status is LookupStatus.UNAVAILABLE
    assert result.reason is UnavailableReason.UNKNOWN_NAME
    assert result.etf_ticker is None


def test_unknown_industry_name_does_not_fall_back_to_sector_etf(tmp_path):
    lookup = EtfLookup(seeded(tmp_path).read(), known_industries={"Oil & Gas"})
    result = lookup.lookup(GicsLevel.INDUSTRY, "Energy", date(2024, 1, 2))
    assert result.reason is UnavailableReason.UNKNOWN_NAME
    assert result.etf_ticker is None
