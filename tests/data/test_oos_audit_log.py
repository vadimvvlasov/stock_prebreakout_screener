import json
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from screener.data.oos_audit_log import JsonlAuditSink
from screener.domain.oos_guard import (
    OosAccessOutcome,
    OosAuditRecord,
    OosHoldoutGuard,
    OosHoldoutViolation,
)
from screener.domain.walk_forward import DateRange

# Registered OOS range: 2024-07-01..2024-12-31, both inclusive.
OOS = DateRange(date(2024, 7, 1), date(2024, 12, 31))
# Fixed injected clock value (UTC).
T0 = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)


class FakeReader:
    def __init__(self) -> None:
        self.calls: list[DateRange] = []

    def __call__(self, requested: DateRange) -> str:
        self.calls.append(requested)
        return "bars"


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


def test_jsonl_sink_writes_one_json_line_with_iso_fields(tmp_path):
    path = tmp_path / "oos_audit.jsonl"
    JsonlAuditSink(path)(_record())
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "requested_start": "2024-06-30",
        "requested_end": "2024-07-01",
        "oos_start": "2024-07-01",
        "oos_end": "2024-12-31",
        "final_evaluation": True,
        "purpose": "final run",
        "outcome": "final_evaluation",
        "timestamp": "2025-03-04T05:06:07+00:00",
    }


def test_jsonl_sink_line_ends_with_single_newline(tmp_path):
    path = tmp_path / "oos_audit.jsonl"
    JsonlAuditSink(path)(_record())
    text = path.read_text(encoding="utf-8")
    assert (text.count("\n"), text.endswith("\n")) == (1, True)


def test_jsonl_sink_converts_timestamp_to_utc(tmp_path):
    path = tmp_path / "oos_audit.jsonl"
    # 07:06:07 at +02:00 is 05:06:07 UTC
    plus_two = datetime(2025, 3, 4, 7, 6, 7, tzinfo=timezone(timedelta(hours=2)))
    JsonlAuditSink(path)(_record(timestamp=plus_two))
    line = json.loads(path.read_text(encoding="utf-8"))
    assert line["timestamp"] == "2025-03-04T05:06:07+00:00"


def test_jsonl_sink_appends_to_existing_file(tmp_path):
    path = tmp_path / "oos_audit.jsonl"
    path.write_text('{"existing": 1}\n', encoding="utf-8")
    sink = JsonlAuditSink(path)
    sink(_record(purpose="first"))
    sink(_record(purpose="second"))
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(x).get("purpose", "existing") for x in lines] == [
        "existing",
        "first",
        "second",
    ]


def test_jsonl_sink_writes_utf8_text(tmp_path):
    path = tmp_path / "oos_audit.jsonl"
    JsonlAuditSink(path)(_record(purpose="Prüfung"))
    # "ü" is stored as UTF-8 bytes c3 bc, not as a \u escape
    assert "Prüfung".encode() in path.read_bytes()


def test_jsonl_sink_records_blocked_guard_attempt(tmp_path):
    path = tmp_path / "oos_audit.jsonl"
    guard = OosHoldoutGuard(OOS, FakeReader(), JsonlAuditSink(path), lambda: T0)
    with pytest.raises(OosHoldoutViolation):
        guard.read(OOS)
    line = json.loads(path.read_text(encoding="utf-8"))
    assert (line["outcome"], line["final_evaluation"]) == ("blocked", False)


def test_jsonl_sink_missing_directory_fails_closed(tmp_path):
    reader = FakeReader()
    sink = JsonlAuditSink(tmp_path / "missing" / "oos_audit.jsonl")
    guard = OosHoldoutGuard(OOS, reader, sink, lambda: T0)
    with pytest.raises(FileNotFoundError):
        guard.read(OOS, final_evaluation=True, purpose="final")
    assert reader.calls == []
