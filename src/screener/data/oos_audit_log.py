"""JSONL audit sink for the OOS holdout guard (ADR-027).

Kept outside ``screener.domain`` because it writes files. The caller passes
the path; nothing here picks a default location.

Line shape (one UTF-8 JSON object per line, keys sorted)::

    {"final_evaluation": true, "oos_end": "2024-12-31",
     "oos_start": "2024-07-01", "outcome": "final_evaluation",
     "purpose": "final run", "requested_end": "2024-07-01",
     "requested_start": "2024-06-30", "timestamp": "2025-03-04T05:06:07+00:00"}

Dates are ISO ``YYYY-MM-DD``; the timestamp is converted to UTC.
"""

import json
from datetime import UTC
from pathlib import Path
from typing import Any

from screener.domain.oos_guard import OosAuditRecord


def record_to_json(record: OosAuditRecord) -> dict[str, Any]:
    return {
        "requested_start": record.requested.start.isoformat(),
        "requested_end": record.requested.end.isoformat(),
        "oos_start": record.oos.start.isoformat(),
        "oos_end": record.oos.end.isoformat(),
        "final_evaluation": record.final_evaluation,
        "purpose": record.purpose,
        "outcome": record.outcome.value,
        "timestamp": record.timestamp.astimezone(UTC).isoformat(),
    }


class JsonlAuditSink:
    """Appends one JSON line per record; raises if the write fails."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def __call__(self, record: OosAuditRecord) -> None:
        line = json.dumps(record_to_json(record), ensure_ascii=False, sort_keys=True)
        with self._path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
            fh.flush()
