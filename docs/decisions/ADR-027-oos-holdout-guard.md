# ADR-027: OOS holdout guard

## Context

Q20 (spec section 18) covers the in-sample / out-of-sample split. ADR-026
decided the splitter: the final OOS range is `DateRange(oos_start, end)`,
inclusive at both ends. Task #59 adds the guard part: optimization code
(#60 Optuna study) must not be able to read the OOS period by accident, and
the one legitimate final evaluation must leave a trace.

## Decision

- **What counts as a read.** A read is one call `guard.read(requested)` where
  `requested` is a `DateRange`. The guard forwards that exact range to an
  injected reader callable `reader(DateRange) -> data` and returns the result
  unchanged. Optimization code gets data only from the guard; the guard is
  built from the OOS `DateRange` or from a `WalkForwardSplit` (`split.oos`).
- **No implicit range.** A missing or `None` range raises `ValueError`; a value
  that is not a `DateRange` raises `TypeError`; an inverted range cannot be
  built (`DateRange` raises). There is no "read everything" call.
- **Overlap rule.** The guard uses `DateRange.overlaps` (inclusive):
  `requested.start <= oos.end and oos.start <= requested.end`. One shared day
  is an overlap. A request ending on `oos_start - 1` passes. A request starting
  on `oos_start` or ending on `oos.end` is refused.
- **After the OOS end.** A request starting after `oos.end` does not overlap and
  passes. This is a deliberate consequence of the inclusive registered range:
  the guard protects exactly the registered OOS range, nothing later. Data
  beyond `end` is outside the study period and is not held out by this rule.
- **Refusal.** An overlapping request without the flag raises
  `OosHoldoutViolation` (a `ValueError` subclass). The message names the
  requested range and the OOS range. The reader is not called.
- **Final evaluation.** `final_evaluation` is keyword-only, defaults to
  `False`, and must be a real `bool`; any other value (`1`, `"yes"`) raises
  `TypeError`. With `final_evaluation=True`, a non-empty `purpose` string is
  required (else `ValueError`, nothing read), whether or not the range
  overlaps. An overlapping flagged request is read.
- **Audit record.** Every overlapping request writes exactly one record before
  anything else happens: `requested` range, `oos` range, `final_evaluation`
  flag, `purpose` (or null), `outcome` (`blocked` or `final_evaluation`) and a
  timezone-aware `timestamp` from an injected clock. Non-overlapping requests
  write nothing, flagged or not. The record for an allowed read is written
  before the read, so a reader failure still leaves the access attempt logged.
- **Fail closed.** If the audit sink raises, its error propagates and the
  reader is not called. A naive (timezone-less) clock value is rejected the
  same way.
- **JSONL sink.** `screener.data.oos_audit_log.JsonlAuditSink(path)` appends one
  UTF-8 JSON object per line, keys sorted: `requested_start`, `requested_end`,
  `oos_start`, `oos_end` (ISO dates), `final_evaluation`, `purpose`, `outcome`,
  `timestamp` (ISO, converted to UTC). The caller chooses the path. The sink is
  outside `screener.domain` because the domain package does no file I/O.
- **Immutable.** The guard is a frozen, slotted dataclass. `oos_range` is
  read-only and cannot be re-registered, widened or shrunk after construction.
- **Not security.** The guard is a software barrier against accidental
  look-ahead, not an access control. Code that reads the Parquet snapshot
  directly, builds a second guard with another range, or edits the log file is
  not stopped. Wiring the guard as the only data path for the study is #60.

## Alternatives

- Clip the request to the part before `oos_start` instead of refusing:
  rejected, silently returns less data than asked for and hides the bug.
- Log only allowed final-evaluation reads: rejected, blocked attempts to peek
  are the signal worth keeping.
- Also block everything after `oos.end`: rejected, the registered range is the
  contract (ADR-026); a wider holdout should be registered as a wider range.
- Truthy flag values: rejected, `final_evaluation=1` or a string from config
  must not open the holdout by accident.
- Write the audit record after the read: rejected, a crash during the read
  would leave no trace of the access.

## Consequences

The guard is pure and tested with a plain fake reader, list sink and fixed
clock. #60 must build its data access through the guard and keep the audit
log path in the run directory. Deliberate bypass stays possible and is a
documented limitation, not a tracked task.

## Status

`accepted`
