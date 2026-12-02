import pytest

from screener.universe import (
    DEFAULT_RULES,
    EligibilityDecision,
    Listing,
    ListingVenue,
    classify_listing,
    classify_listings,
    name_rule,
)

INCLUDE = EligibilityDecision.INCLUDE
EXCLUDE = EligibilityDecision.EXCLUDE
REVIEW = EligibilityDecision.REVIEW


def make_listing(name: str, symbol: str = "AAA", **overrides) -> Listing:
    fields: dict = {
        "symbol": symbol,
        "name": name,
        "venue": ListingVenue.NASDAQ,
        "etf": False,
        "test_issue": False,
        "source_file": "nasdaqlisted.txt",
    }
    fields.update(overrides)
    return Listing(**fields)


def test_test_issue_flag_excludes_even_if_name_is_common_stock():
    result = classify_listing(make_listing("Acme Inc. Common Stock", test_issue=True))
    assert result.decision == EXCLUDE
    assert "test issue" in result.reason


def test_etf_flag_excludes_even_if_name_is_common_stock():
    result = classify_listing(make_listing("Acme Inc. Common Stock", etf=True))
    assert result.decision == EXCLUDE
    assert "ETF" in result.reason


@pytest.mark.parametrize(
    "name",
    [
        "Acme Corp. Warrants",
        "Acme Corp. Warrant",
        "Acme Corp. Rights",
        "Acme Corp. Right",
        "Acme Corp. Units",
        "Acme Corp. Unit",
        "Acme Corp. Preferred Stock",
        "Acme 6.5% Pfd Series A",
        "Acme Depositary Shares each representing 1/100 Preferred",
        "Acme Corp. 5.25% Senior Notes due 2030",
        "Acme Corp. Bonds",
        "Acme Corp. Debentures",
        "Acme Royalty Trust Units",
        "Acme Partners Limited Partnership Interests",
    ],
)
def test_non_common_instruments_are_excluded(name):
    assert classify_listing(make_listing(name)).decision == EXCLUDE


@pytest.mark.parametrize(
    "name",
    [
        "Acme Acquisition Corp. Class A Ordinary Shares",
        "Acme Acquisition Co Common Stock",
        "Acme Acquisition Holdings Common Stock",
        "Acme Blank Check Common Stock",
    ],
)
def test_spac_name_is_excluded_with_heuristic_reason(name):
    result = classify_listing(make_listing(name))
    assert result.decision == EXCLUDE
    assert "heuristic" in result.reason


@pytest.mark.parametrize(
    "name",
    [
        "Acme Ltd American Depositary Shares, each representing eight Ordinary Shares",
        "Acme plc ADS",
        "Acme plc ADR",
    ],
)
def test_adr_is_excluded_even_when_name_says_ordinary_shares(name):
    result = classify_listing(make_listing(name))
    assert result.decision == EXCLUDE
    assert "ADR" in result.reason


@pytest.mark.parametrize("cls", ["A", "B"])
def test_dual_class_common_is_included_per_class(cls):
    result = classify_listing(make_listing(f"Acme Inc. Class {cls} Common Stock"))
    assert result.decision == INCLUDE
    assert "common stock class" in result.reason


@pytest.mark.parametrize(
    "name", ["Acme Inc. Common Stock", "Acme Ltd. Ordinary Shares"]
)
def test_plain_common_stock_is_included(name):
    assert classify_listing(make_listing(name)).decision == INCLUDE


def test_unknown_name_is_review_never_include():
    result = classify_listing(make_listing("Acme Holdings Trust Certificates"))
    assert result.decision == REVIEW
    assert result.reason


def test_bare_depositary_shares_are_review():
    result = classify_listing(make_listing("Acme Depositary Shares"))
    assert result.decision == REVIEW


def test_conflicting_exclude_and_include_rules_exclude_wins():
    result = classify_listing(make_listing("Acme Common Stock Warrants"))
    assert result.decision == EXCLUDE


def test_conflicting_adr_and_ordinary_shares_adr_exclusion_wins():
    result = classify_listing(make_listing("Acme ADS representing Ordinary Shares"))
    assert result.decision == EXCLUDE


def test_matching_ignores_case_and_extra_whitespace():
    result = classify_listing(
        make_listing("  ACME   inc.   CLASS  a   COMMON   STOCK ")
    )
    assert result.decision == INCLUDE


@pytest.mark.parametrize("name", ["...", "- - -", "&"])
def test_punctuation_only_name_is_review(name):
    assert classify_listing(make_listing(name)).decision == REVIEW


def test_word_boundary_prevents_false_matches():
    # "Bright" contains "right", "Unity" contains "unit"
    result = classify_listing(make_listing("Bright Unity Inc. Common Stock"))
    assert result.decision == INCLUDE


def test_classify_listings_keeps_input_order_and_count():
    listings = (
        make_listing("Zed Common Stock", symbol="ZED"),
        make_listing("Abc Warrants", symbol="ABC"),
        make_listing("???", symbol="QQQ"),
    )
    results = classify_listings(listings)
    assert [r.symbol for r in results] == ["ZED", "ABC", "QQQ"]
    assert [r.decision for r in results] == [INCLUDE, EXCLUDE, REVIEW]


def test_classify_listings_empty_input_returns_empty_tuple():
    assert classify_listings(()) == ()


def test_new_category_is_added_as_rule_data_without_engine_change():
    custom = (
        name_rule("reit", r"\breit\b", EXCLUDE, "REIT (custom)"),
        *DEFAULT_RULES,
    )
    listing = make_listing("Acme REIT Common Stock")
    assert classify_listing(listing).decision == INCLUDE
    result = classify_listing(listing, custom)
    assert (result.decision, result.reason) == (EXCLUDE, "REIT (custom)")
