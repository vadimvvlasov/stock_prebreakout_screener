from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from screener.domain.oos_guard import (
    OosAccessOutcome,
    OosAuditRecord,
    OosHoldoutGuard,
    OosHoldoutViolation,
)
from screener.domain.walk_forward import (
    DateRange,
    WalkForwardConfig,
    WalkForwardMode,
    split_walk_forward,
)

# Registered OOS range for every test: 2024-07-01..2024-12-31, both inclusive.
OOS = DateRange(date(2024, 7, 1), date(2024, 12, 31))
# Fixed injected clock value (UTC).
T0 = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)


class FakeReader:
    """Plain fake: records each requested range, returns one fixed object."""

    def __init__(self) -> None:
        self.calls: list[DateRange] = []
        self.result = object()

    def __call__(self, requested: DateRange) -> object:
        self.calls.append(requested)
        return self.result


class ListSink:
    def __init__(self) -> None:
        self.records: list[OosAuditRecord] = []

    def __call__(self, record: OosAuditRecord) -> None:
        self.records.append(record)


class BrokenSink:
    def __call__(self, record: OosAuditRecord) -> None:
        raise OSError("disk full")


def make_guard(sink=None):
    reader = FakeReader()
    sink = ListSink() if sink is None else sink
    return OosHoldoutGuard(OOS, reader, sink, lambda: T0), reader, sink


def r(start: date, end: date) -> DateRange:
    return DateRange(start, end)


# --- passing requests --------------------------------------------------------

PASSING = {
    # far before OOS
    "well_before": r(date(2020, 1, 1), date(2023, 12, 31)),
    # ends 2024-06-30, the day before oos_start 2024-07-01: one below the boundary
    "ends_day_before_oos_start": r(date(2024, 1, 1), date(2024, 6, 30)),
    # single day, the day before oos_start
    "single_day_before": r(date(2024, 6, 30), date(2024, 6, 30)),
    # starts 2025-01-01, the day after OOS end 2024-12-31: no overlap (ADR-027)
    "starts_day_after_oos_end": r(date(2025, 1, 1), date(2025, 3, 31)),
}


@pytest.mark.parametrize("requested", PASSING.values(), ids=PASSING.keys())
def test_non_overlapping_request_returns_reader_result_unchanged(requested):
    guard, reader, _ = make_guard()
    assert guard.read(requested) is reader.result


@pytest.mark.parametrize("requested", PASSING.values(), ids=PASSING.keys())
def test_non_overlapping_request_forwards_exact_range_to_reader(requested):
    guard, reader, _ = make_guard()
    guard.read(requested)
    assert reader.calls == [requested]


@pytest.mark.parametrize("requested", PASSING.values(), ids=PASSING.keys())
def test_non_overlapping_request_writes_no_audit_record(requested):
    guard, _, sink = make_guard()
    guard.read(requested)
    assert sink.records == []


# --- blocked requests --------------------------------------------------------

BLOCKED = {
    # 2024-06-30..2024-07-01 contains oos_start: one day of overlap
    "one_day_over_oos_start": r(date(2024, 6, 30), date(2024, 7, 1)),
    # starts exactly on oos_start
    "starts_on_oos_start": r(date(2024, 7, 1), date(2024, 7, 1)),
    # fully inside OOS
    "inside": r(date(2024, 8, 1), date(2024, 9, 30)),
    # ends exactly on OOS end
    "ends_on_oos_end": r(date(2024, 10, 1), date(2024, 12, 31)),
    # starts on OOS end and runs past it: one day of overlap at the far edge
    "starts_on_oos_end": r(date(2024, 12, 31), date(2025, 1, 15)),
    # exactly the OOS range
    "equals_oos": OOS,
    # covers OOS and more on both sides
    "spans_oos": r(date(2024, 1, 1), date(2025, 6, 30)),
}


@pytest.mark.parametrize("requested", BLOCKED.values(), ids=BLOCKED.keys())
def test_overlapping_request_raises_holdout_violation(requested):
    guard, _, _ = make_guard()
    with pytest.raises(OosHoldoutViolation):
        guard.read(requested)


@pytest.mark.parametrize("requested", BLOCKED.values(), ids=BLOCKED.keys())
def test_overlapping_request_does_not_call_reader(requested):
    guard, reader, _ = make_guard()
    with pytest.raises(OosHoldoutViolation):
        guard.read(requested)
    assert reader.calls == []


def test_violation_is_a_value_error():
    assert issubclass(OosHoldoutViolation, ValueError)


def test_violation_message_names_requested_and_oos_ranges():
    guard, _, _ = make_guard()
    with pytest.raises(OosHoldoutViolation) as exc:
        guard.read(r(date(2024, 6, 30), date(2024, 7, 1)))
    # DateRange.__str__ renders "[start..end]"
    assert "[2024-06-30..2024-07-01]" in str(exc.value)
    assert "[2024-07-01..2024-12-31]" in str(exc.value)


@pytest.mark.parametrize("requested", BLOCKED.values(), ids=BLOCKED.keys())
def test_blocked_request_writes_one_blocked_record(requested):
    guard, _, sink = make_guard()
    with pytest.raises(OosHoldoutViolation):
        guard.read(requested)
    assert sink.records == [
        OosAuditRecord(
            requested=requested,
            oos=OOS,
            final_evaluation=False,
            purpose=None,
            outcome=OosAccessOutcome.BLOCKED,
            timestamp=T0,
        )
    ]


def test_blocked_record_keeps_purpose_when_given_without_flag():
    guard, _, sink = make_guard()
    with pytest.raises(OosHoldoutViolation):
        guard.read(OOS, purpose="peek")
    assert sink.records[0].purpose == "peek"


# --- final evaluation --------------------------------------------------------


@pytest.mark.parametrize("requested", BLOCKED.values(), ids=BLOCKED.keys())
def test_final_evaluation_returns_reader_result(requested):
    guard, reader, _ = make_guard()
    result = guard.read(requested, final_evaluation=True, purpose="final run")
    assert result is reader.result
    assert reader.calls == [requested]


def test_final_evaluation_writes_exactly_one_full_record():
    guard, _, sink = make_guard()
    guard.read(OOS, final_evaluation=True, purpose="final run v1")
    assert sink.records == [
        OosAuditRecord(
            requested=OOS,
            oos=OOS,
            final_evaluation=True,
            purpose="final run v1",
            outcome=OosAccessOutcome.FINAL_EVALUATION,
            timestamp=T0,
        )
    ]


def test_final_evaluation_record_is_written_before_read():
    events: list[str] = []

    class OrderSink:
        def __call__(self, record):
            events.append("audit")

    def reader(requested):
        events.append("read")

    guard = OosHoldoutGuard(OOS, reader, OrderSink(), lambda: T0)
    guard.read(OOS, final_evaluation=True, purpose="final")
    assert events == ["audit", "read"]


def test_final_evaluation_on_non_overlapping_request_writes_no_record():
    guard, reader, sink = make_guard()
    result = guard.read(PASSING["well_before"], final_evaluation=True, purpose="x")
    assert result is reader.result
    assert sink.records == []


@pytest.mark.parametrize("purpose", [None, "", "   "])
def test_final_evaluation_without_purpose_raises_value_error(purpose):
    guard, _, _ = make_guard()
    with pytest.raises(ValueError, match="purpose"):
        guard.read(OOS, final_evaluation=True, purpose=purpose)


@pytest.mark.parametrize("purpose", [None, "", "   "])
def test_final_evaluation_without_purpose_reads_and_audits_nothing(purpose):
    guard, reader, sink = make_guard()
    with pytest.raises(ValueError):
        guard.read(OOS, final_evaluation=True, purpose=purpose)
    assert (reader.calls, sink.records) == ([], [])


def test_final_evaluation_without_purpose_on_safe_range_also_raises():
    guard, reader, _ = make_guard()
    with pytest.raises(ValueError, match="purpose"):
        guard.read(PASSING["well_before"], final_evaluation=True)
    assert reader.calls == []


def test_non_string_purpose_raises_type_error():
    guard, reader, _ = make_guard()
    with pytest.raises(TypeError):
        guard.read(OOS, final_evaluation=True, purpose=42)
    assert reader.calls == []


# --- flag strictness ---------------------------------------------------------


def test_final_evaluation_defaults_to_false_and_blocks():
    guard, _, _ = make_guard()
    with pytest.raises(OosHoldoutViolation):
        guard.read(OOS)


def test_final_evaluation_is_keyword_only():
    guard, reader, _ = make_guard()
    with pytest.raises(TypeError):
        guard.read(OOS, True)  # positional flag must not be accepted
    assert reader.calls == []


@pytest.mark.parametrize("flag", [1, "yes", "True", 1.0, [True], None, 0])
def test_non_bool_flag_raises_type_error_without_reading(flag):
    guard, reader, sink = make_guard()
    with pytest.raises(TypeError, match="final_evaluation"):
        guard.read(OOS, final_evaluation=flag, purpose="final")
    assert (reader.calls, sink.records) == ([], [])


# --- invalid ranges ----------------------------------------------------------


def test_missing_range_raises_value_error():
    guard, reader, _ = make_guard()
    with pytest.raises(ValueError, match="required"):
        guard.read()
    assert reader.calls == []


def test_none_range_raises_value_error_even_with_flag():
    guard, reader, _ = make_guard()
    with pytest.raises(ValueError, match="required"):
        guard.read(None, final_evaluation=True, purpose="final")
    assert reader.calls == []


@pytest.mark.parametrize(
    "requested", [(date(2020, 1, 1), date(2020, 2, 1)), "2020-01-01..2020-02-01"]
)
def test_non_date_range_request_raises_type_error(requested):
    guard, reader, _ = make_guard()
    with pytest.raises(TypeError):
        guard.read(requested)
    assert reader.calls == []


def test_inverted_request_range_cannot_be_built():
    with pytest.raises(ValueError, match="inverted"):
        DateRange(date(2024, 1, 2), date(2024, 1, 1))


# --- audit sink failure ------------------------------------------------------


def test_sink_failure_on_final_evaluation_propagates_and_skips_read():
    guard, reader, _ = make_guard(BrokenSink())
    with pytest.raises(OSError, match="disk full"):
        guard.read(OOS, final_evaluation=True, purpose="final")
    assert reader.calls == []


def test_sink_failure_on_blocked_request_propagates_and_skips_read():
    guard, reader, _ = make_guard(BrokenSink())
    with pytest.raises(OSError, match="disk full"):
        guard.read(OOS)
    assert reader.calls == []


def test_naive_clock_timestamp_fails_closed():
    reader = FakeReader()
    guard = OosHoldoutGuard(OOS, reader, ListSink(), lambda: datetime(2025, 1, 1))
    with pytest.raises(ValueError, match="timezone-aware"):
        guard.read(OOS, final_evaluation=True, purpose="final")
    assert reader.calls == []


# --- construction and immutability -------------------------------------------


def test_guard_from_split_registers_split_oos_range():
    # OOS of the split is [oos_start, end] = [2020-07-09..2020-12-31] (ADR-026).
    split = split_walk_forward(
        WalkForwardConfig(
            start=date(2020, 1, 1),
            end=date(2020, 12, 31),
            oos_start=date(2020, 7, 9),
            fold_count=3,
            step_days=30,
            train_days=100,
            validation_days=30,
            gap_days=0,
            mode=WalkForwardMode.EXPANDING,
        )
    )
    guard = OosHoldoutGuard.from_split(split, FakeReader(), ListSink(), lambda: T0)
    assert guard.oos_range == DateRange(date(2020, 7, 9), date(2020, 12, 31))


def test_guard_from_split_blocks_last_validation_neighbour_day():
    split = split_walk_forward(
        WalkForwardConfig(
            start=date(2020, 1, 1),
            end=date(2020, 12, 31),
            oos_start=date(2020, 7, 9),
            fold_count=3,
            step_days=30,
            train_days=100,
            validation_days=30,
            gap_days=0,
            mode=WalkForwardMode.EXPANDING,
        )
    )
    reader = FakeReader()
    guard = OosHoldoutGuard.from_split(split, reader, ListSink(), lambda: T0)
    # last validation is ..2020-07-08 and passes; one more day hits oos_start.
    last_val = split.folds[-1].validation
    assert guard.read(last_val) is reader.result
    with pytest.raises(OosHoldoutViolation):
        guard.read(DateRange(last_val.start, date(2020, 7, 9)))


def test_guard_requires_oos_range():
    with pytest.raises(ValueError, match="oos_range"):
        OosHoldoutGuard(None, FakeReader(), ListSink(), lambda: T0)


def test_guard_rejects_non_date_range_oos():
    with pytest.raises(TypeError, match="oos_range"):
        OosHoldoutGuard(
            (date(2024, 7, 1), date(2024, 12, 31)), FakeReader(), ListSink(), lambda: T0
        )


def test_oos_range_cannot_be_reassigned():
    guard, _, _ = make_guard()
    with pytest.raises(FrozenInstanceError):
        guard.oos_range = DateRange(date(2030, 1, 1), date(2030, 12, 31))


def test_oos_range_bounds_cannot_be_widened():
    guard, _, _ = make_guard()
    with pytest.raises(FrozenInstanceError):
        guard.oos_range.start = date(2025, 1, 1)


def test_guard_rejects_new_attributes():
    guard, _, _ = make_guard()
    with pytest.raises((AttributeError, TypeError)):
        guard.extra_range = OOS


def _record(**overrides) -> OosAuditRecord:
    fields = {
        "requested": DateRange(date(2024, 6, 30), date(2024, 7, 1)),
        "oos": OOS,
        "final_evaluation": True,
        "purpose": "final run",
        "outcome": OosAccessOutcome.FINAL_EVALUATION,
        "timestamp": T0,
    }
    fields.update(overrides)
    return OosAuditRecord(**fields)


def test_naive_record_timestamp_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        _record(timestamp=datetime(2025, 1, 1))


def test_domain_module_imports_no_io_frameworks():
    import screener.domain.oos_guard as mod

    source = Path(mod.__file__).read_text(encoding="utf-8")
    for banned in ("yfinance", "fastapi", "pandas"):
        assert f"import {banned}" not in source
        assert f"from {banned}" not in source


def test_domain_module_never_reads_the_wall_clock():
    import screener.domain.oos_guard as mod

    source = Path(mod.__file__).read_text(encoding="utf-8")
    assert "now(" not in source
    assert "today(" not in source
