"""Reads the ``calendar`` object of a build directory's ``quality_report.json``.

Returns a ``CalendarSource``. A missing, unreadable or malformed report, or a
``calendar`` object without string ``name``, ``version`` and ``calendar``,
raises ``QualityReportError``. Nothing is guessed or defaulted.
"""

import json
from pathlib import Path

from screener.calendars.protocol import CalendarSource
from screener.data.snapshot_freeze import QUALITY_REPORT_NAME, QualityReportError

CALENDAR_KEYS = ("name", "version", "calendar")


def read_calendar_source(build_dir: Path) -> CalendarSource:
    try:
        report = json.loads((build_dir / QUALITY_REPORT_NAME).read_text("utf-8"))
        calendar = report["calendar"]
        values = {key: calendar[key] for key in CALENDAR_KEYS}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise QualityReportError(
            f"{QUALITY_REPORT_NAME} has no valid calendar object: {error!r}"
        ) from error
    if not all(isinstance(v, str) and v.strip() for v in values.values()):
        raise QualityReportError(
            f"{QUALITY_REPORT_NAME} calendar values must be non-empty strings"
        )
    return CalendarSource(**values)
