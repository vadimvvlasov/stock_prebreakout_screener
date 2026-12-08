"""In-sample data read through the OOS holdout guard (ADR-027).

Shared by the ablation (task 61) and sensitivity (task 62) runners. Data is
read once over the in-sample range (first train start to last validation end);
``final_evaluation`` is never passed.
"""

from __future__ import annotations

from typing import Any

from screener.domain.oos_guard import AuditSink, Clock, OosHoldoutGuard, RangeReader
from screener.domain.walk_forward import DateRange, WalkForwardSplit


class InSampleInputError(ValueError):
    """The split or its reader inputs are invalid; the message names the cause."""


def in_sample_range(split: WalkForwardSplit) -> DateRange:
    if not split.folds:
        raise InSampleInputError("the split has no folds")
    start = min(f.train.start for f in split.folds)
    end = max(f.validation.end for f in split.folds)
    return DateRange(start, end)


def read_in_sample(
    split: WalkForwardSplit | None,
    reader: RangeReader[Any] | None,
    audit_sink: AuditSink | None,
    clock: Clock | None,
) -> tuple[Any, DateRange | None]:
    """``(None, None)`` without a split, else the guarded read and its range."""
    if split is None:
        return None, None
    if reader is None or audit_sink is None or clock is None:
        raise InSampleInputError("a split needs reader, audit_sink and clock")
    guard = OosHoldoutGuard.from_split(split, reader, audit_sink, clock)
    rng = in_sample_range(split)
    return guard.read(rng), rng
