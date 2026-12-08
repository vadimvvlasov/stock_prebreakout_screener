import pytest

from screener.api.enum_mapping import (
    ADJUSTMENT_MODE,
    DATA_KIND,
    PitStatus,
    UnmappedValueError,
    map_value,
    pit_labels,
    pit_status,
)
from screener.domain.enums import AdjustmentMode, PitLabel
from screener.services.models import DataKind

P = PitLabel


def test_adjustment_mode_table():
    assert {k.value: v.value for k, v in ADJUSTMENT_MODE.items()} == {
        "raw": "provider_native",
        "split_adjusted": "split_adjusted",
        "total_return": "split_and_dividend_adjusted",
    }


def test_data_kind_table():
    assert {k.value: v.value for k, v in DATA_KIND.items()} == {
        "real": "market",
        "synthetic": "synthetic",
    }


@pytest.mark.parametrize(("table", "enum"), [(ADJUSTMENT_MODE, AdjustmentMode), (DATA_KIND, DataKind)])
def test_every_domain_member_is_mapped(table, enum):
    assert set(table) == set(enum)


def test_none_stays_none():
    assert map_value(ADJUSTMENT_MODE, None) is None


@pytest.mark.parametrize("value", ["dividend_adjusted", 3, DataKind.REAL])
def test_unknown_value_raises_instead_of_passing_through(value):
    with pytest.raises(UnmappedValueError):
        map_value(ADJUSTMENT_MODE, value)


def test_pit_labels_are_domain_values_as_given():
    labels = (P.SURVIVORSHIP_BIASED, P.GICS_HISTORICAL_UNAVAILABLE)
    assert pit_labels(labels) == [P.SURVIVORSHIP_BIASED, P.GICS_HISTORICAL_UNAVAILABLE]
    assert pit_labels(None) is None


def test_unknown_pit_label_raises():
    with pytest.raises(UnmappedValueError):
        pit_labels(("POINT_IN_TIME",))


@pytest.mark.parametrize(
    ("labels", "limitations", "status"),
    [
        (None, None, PitStatus.UNVERIFIED),
        ((P.PIT_COMPLETE,), None, PitStatus.POINT_IN_TIME_COMPLETE),
        ((P.PIT_COMPLETE,), (), PitStatus.POINT_IN_TIME_COMPLETE),
        ((P.SURVIVORSHIP_BIASED,), None, PitStatus.SURVIVORSHIP_BIASED),
        ((P.SURVIVORSHIP_BIASED, P.DATA_COVERAGE_INCOMPLETE), ("x",), PitStatus.SURVIVORSHIP_BIASED),
        ((P.PIT_PARTIAL,), None, PitStatus.POINT_IN_TIME_PARTIAL),
        ((P.PIT_PARTIAL, P.GICS_HISTORICAL_UNAVAILABLE), None, PitStatus.POINT_IN_TIME_PARTIAL),
        ((P.GICS_HISTORICAL_UNAVAILABLE,), None, PitStatus.UNVERIFIED),
        ((P.DATA_COVERAGE_INCOMPLETE,), None, PitStatus.UNVERIFIED),
    ],
)
def test_pit_status_derivation(labels, limitations, status):
    assert pit_status(labels, limitations) is status


@pytest.mark.parametrize(
    ("labels", "limitations"),
    [
        ((P.PIT_COMPLETE, P.DATA_COVERAGE_INCOMPLETE), None),
        ((P.PIT_COMPLETE,), ("Delisted names missing",)),
    ],
)
def test_pit_complete_is_never_shown_next_to_another_flag_or_limitation(labels, limitations):
    with pytest.raises(UnmappedValueError):
        pit_status(labels, limitations)


def test_unmapped_value_in_a_response_is_a_500_without_detail(db, clock):
    from dataclasses import replace

    from tests.support.runs import SCREENER_BODY, SNAPSHOT, harness

    h = harness(db, clock, snapshots=[replace(SNAPSHOT, pit_labels=("NOT_A_LABEL",))])
    run_id = h.client.post("/api/v1/screener-runs", json=SCREENER_BODY).json()["run_id"]
    response = h.client.get(f"/api/v1/screener-runs/{run_id}")
    assert (response.status_code, response.json()["code"]) == (500, "INTERNAL_ERROR")
    assert "NOT_A_LABEL" not in response.text
