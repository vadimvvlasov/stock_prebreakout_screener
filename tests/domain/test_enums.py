import pytest

import screener.domain.enums as enums_module
from screener.domain import (
    AdjustmentMode,
    BarQuality,
    CandidateState,
    CheckStatus,
    CorporateActionType,
    EntryStatus,
    FetchOutcome,
    MandatoryCheckId,
    PitLabel,
    SimulationStatus,
    TradeOutcome,
)

EXPECTED_VALUES = [
    (AdjustmentMode, ["raw", "split_adjusted", "total_return"]),
    (
        BarQuality,
        ["valid", "provisional", "stale", "missing", "revised", "invalid"],
    ),
    (
        CorporateActionType,
        [
            "split",
            "dividend",
            "cash_merger",
            "stock_merger",
            "ticker_change",
            "delisting",
        ],
    ),
    (FetchOutcome, ["ok", "failed"]),
    (CandidateState, ["pre_breakout", "breakout_watch", "confirmed_breakout"]),
    (TradeOutcome, ["target", "stop", "time_exit"]),
    (
        EntryStatus,
        [
            "entered",
            "gap_through_stop",
            "risk_too_large",
            "entry_unavailable",
            "invalid_levels",
        ],
    ),
    (SimulationStatus, ["closed", "open", "missing_bar", "not_entered"]),
    (
        PitLabel,
        [
            "PIT_COMPLETE",
            "PIT_PARTIAL",
            "SURVIVORSHIP_BIASED",
            "DATA_COVERAGE_INCOMPLETE",
            "GICS_HISTORICAL_UNAVAILABLE",
        ],
    ),
    (CheckStatus, ["passed", "failed", "unknown", "not_applicable"]),
    (
        MandatoryCheckId,
        [
            "price_liquidity",
            "prior_impulse",
            "base_window",
            "resistance",
            "rising_lows",
            "price_position",
            "outperformance",
            "rs_line",
            "correction_resilience",
        ],
    ),
]


@pytest.mark.parametrize(("enum_cls", "values"), EXPECTED_VALUES)
def test_enum_values_listed_in_order_match_spec_exactly(enum_cls, values):
    assert [member.value for member in enum_cls] == values


@pytest.mark.parametrize(("enum_cls", "values"), EXPECTED_VALUES)
def test_enum_is_str_enum(enum_cls, values):
    import enum

    assert issubclass(enum_cls, enum.StrEnum)


@pytest.mark.parametrize(("enum_cls", "values"), EXPECTED_VALUES)
def test_enum_member_names_are_upper_case(enum_cls, values):
    assert all(member.name == member.name.upper() for member in enum_cls)


def test_bar_quality_lookup_by_value_returns_member():
    assert BarQuality("stale") is BarQuality.STALE


@pytest.mark.parametrize("bad", ["bogus", "Stale", "STALE", "", None], ids=repr)
def test_bar_quality_bad_value_raises_value_error(bad):
    with pytest.raises(ValueError):
        BarQuality(bad)


@pytest.mark.parametrize("bad", ["pit_complete", "Pit_Complete", "", None, "X"])
def test_pit_label_bad_value_raises_value_error(bad):
    with pytest.raises(ValueError):
        PitLabel(bad)


@pytest.mark.parametrize(
    "enum_cls", [AdjustmentMode, FetchOutcome, CandidateState, TradeOutcome]
)
def test_enum_has_no_unknown_member(enum_cls):
    assert "UNKNOWN" not in enum_cls.__members__


@pytest.mark.parametrize("bad", ["Split", "SPLIT", "reverse_split", "", None], ids=repr)
def test_corporate_action_type_bad_value_raises_value_error(bad):
    with pytest.raises(ValueError):
        CorporateActionType(bad)


@pytest.mark.parametrize(
    ("exported", "defined"),
    [
        (CheckStatus, enums_module.CheckStatus),
        (MandatoryCheckId, enums_module.MandatoryCheckId),
        (EntryStatus, enums_module.EntryStatus),
        (SimulationStatus, enums_module.SimulationStatus),
    ],
    ids=["CheckStatus", "MandatoryCheckId", "EntryStatus", "SimulationStatus"],
)
def test_domain_package_reexports_check_enum_from_enums_module(exported, defined):
    assert exported is defined
