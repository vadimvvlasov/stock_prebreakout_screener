"""OOS holdout guard (ADR-027). Pure: no I/O, no wall clock.

Optimization code reads market data only through ``OosHoldoutGuard.read``.
A request whose inclusive ``DateRange`` overlaps the registered final
out-of-sample (OOS) range is refused with ``OosHoldoutViolation`` unless the
caller passes ``final_evaluation=True`` and a non-empty ``purpose``. Every
overlapping request, allowed or blocked, writes one audit record before
anything else happens; if that write fails, nothing is read (fail closed).

The guard is a barrier against accidents, not a security boundary: code that
reads the Parquet files directly or edits the audit log is not stopped.

Collaborators are injected (dependency inversion), each a plain callable:

- ``RangeReader[T]``: ``reader(requested: DateRange) -> T``, the data access.
- ``AuditSink``: ``sink(record: OosAuditRecord) -> None``; must raise if the
  record was not stored. The JSONL file sink lives in
  ``screener.data.oos_audit_log``.
- ``Clock``: ``clock() -> datetime``, timezone-aware.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from screener.domain.walk_forward import DateRange, WalkForwardSplit


class OosHoldoutViolation(ValueError):
    """A read overlapping the OOS range was attempted without the flag."""


class OosAccessOutcome(StrEnum):
    BLOCKED = "blocked"
    FINAL_EVALUATION = "final_evaluation"


@dataclass(frozen=True, slots=True)
class OosAuditRecord:
    """One overlapping request: what was asked for, and what happened."""

    requested: DateRange
    oos: DateRange
    final_evaluation: bool
    purpose: str | None
    outcome: OosAccessOutcome
    timestamp: datetime

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError(
                f"audit timestamp must be timezone-aware: {self.timestamp}"
            )


type RangeReader[T] = Callable[[DateRange], T]
type AuditSink = Callable[[OosAuditRecord], None]
type Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class OosHoldoutGuard[T]:
    """Data-access wrapper that refuses reads overlapping ``oos_range``."""

    oos_range: DateRange
    reader: RangeReader[T]
    audit_sink: AuditSink
    clock: Clock

    def __post_init__(self) -> None:
        if self.oos_range is None:
            raise ValueError(
                "oos_range is required: a guard without OOS guards nothing"
            )
        if not isinstance(self.oos_range, DateRange):
            raise TypeError(f"oos_range must be a DateRange, got {self.oos_range!r}")

    @classmethod
    def from_split(
        cls,
        split: WalkForwardSplit,
        reader: RangeReader[T],
        audit_sink: AuditSink,
        clock: Clock,
    ) -> "OosHoldoutGuard[T]":
        return cls(split.oos, reader, audit_sink, clock)

    def read(
        self,
        requested: DateRange | None = None,
        *,
        final_evaluation: bool = False,
        purpose: str | None = None,
    ) -> T:
        """Return ``reader(requested)`` unless the request touches OOS.

        Raises ``ValueError`` for a missing range or a flagged request without
        a purpose, ``TypeError`` for a non-bool flag or wrong argument types,
        and ``OosHoldoutViolation`` for an unflagged overlapping request.
        """
        _check_range(requested)
        _check_flag(final_evaluation)
        _check_purpose(purpose, final_evaluation)
        if not requested.overlaps(self.oos_range):
            return self.reader(requested)
        outcome = (
            OosAccessOutcome.FINAL_EVALUATION
            if final_evaluation
            else OosAccessOutcome.BLOCKED
        )
        self.audit_sink(
            OosAuditRecord(
                requested=requested,
                oos=self.oos_range,
                final_evaluation=final_evaluation,
                purpose=purpose,
                outcome=outcome,
                timestamp=self.clock(),
            )
        )
        if outcome is OosAccessOutcome.BLOCKED:
            raise OosHoldoutViolation(
                f"requested range {requested} overlaps OOS range {self.oos_range}; "
                "pass final_evaluation=True with a purpose only for the final run"
            )
        return self.reader(requested)


def _check_range(requested: object) -> None:
    if requested is None:
        raise ValueError(
            "requested range is required; there is no read-everything call"
        )
    if not isinstance(requested, DateRange):
        raise TypeError(f"requested must be a DateRange, got {requested!r}")


def _check_flag(final_evaluation: object) -> None:
    if type(final_evaluation) is not bool:
        raise TypeError(
            f"final_evaluation must be the literal True or False, got {final_evaluation!r}"
        )


def _check_purpose(purpose: object, final_evaluation: bool) -> None:
    if purpose is not None and not isinstance(purpose, str):
        raise TypeError(f"purpose must be a str, got {purpose!r}")
    if final_evaluation and (purpose is None or not purpose.strip()):
        raise ValueError("final_evaluation=True requires a non-empty purpose")
