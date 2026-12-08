# ADR-034: API spec v1

## Context

Issue #155 replaces `docs/api.md` with the v1.0 API specification (the former
`api.md` v1.0-draft). The draft was written before #65, #66 and #67 were
merged and before [ADR-016](ADR-016-screener-candidate-schema.md) fixed the
frontend contract. It differs from earlier documents and from the merged code
in the places below. Sources: `docs/backend-api-plan.md`, ADR-016,
[ADR-033](ADR-033-job-queue-and-worker.md), `src/screener/api/health.py`,
`src/screener/api/errors.py`.

## Decision

The spec in `docs/api.md` is the contract. Each difference is decided as
follows (old value, new value, reason).

1. **Path prefix.** Old: task 68 "fixes the paths", the draft catalogue is a
   proposal to reconcile. New: `/api/v1` with the section 6 catalogue, no
   aliases. Reason: task 68 fixes no paths, and one catalogue avoids duplicate
   routes.
2. **Job statuses.** Old: `queued`, `running`, `done`, `failed`. New: `queued`,
   `running`, `retrying`, `cancel_requested`, `succeeded`, `failed`,
   `cancelled`. Reason: `done` hides the difference between success,
   failure and cancellation; ADR-033 enforces the seven values in the database.
3. **Error format.** Old: `{"error": {"code", "message"}}`. New: RFC 9457
   `application/problem+json` with `code` and `request_id`. Reason: a
   standard shape, already implemented in #65. The target code list in
   spec 10.3 is larger than the `ErrorCode` enum in `errors.py`; the enum grows
   with each endpoint that needs a code.
4. **Health.** Old: `GET /health`. New: `GET /api/v1/health/live` and
   `/health/ready`. Reason: liveness and readiness answer different questions;
   readiness reports component states. The spec follows `health.py`: live
   returns `{"status": "ok"}`, ready returns `status` and `components` and
   answers 503 when unavailable. The draft's `timestamp` field is dropped
   because the code does not return it.
5. **Metadata store.** Old: SQLite job store for now, PostgreSQL later (tasks
   67 then 69). New: PostgreSQL from the start, no SQLite phase; tasks 67 and
   69 share one schema (ADR-033). Reason: a throwaway store would be migrated
   immediately, and concurrency and recovery must be tested on the real
   database.
6. **Package layout.** Old: a `backend/` package. New: `src/screener/api`
   with `services`, `jobs`, `worker` and `db` beside it. Reason: one package,
   one lockfile; dependency direction `api -> services -> domain`.
7. **Time.** Old: "dates are UTC ISO-8601". New: `session_date` is an
   exchange-local `YYYY-MM-DD` string, instants are UTC with a `Z` suffix.
   Reason: converting a session date to UTC can change the calendar day.
8. **Enum mapping (API layer only).**

   | Concept | Domain | API |
   |---|---|---|
   | adjustment | `raw` | `provider_native` |
   | adjustment | `split_adjusted` | `split_adjusted` |
   | adjustment | `total_return` | no API value: it is a return convention (spec 11.4), not a price-series adjustment |
   | adjustment | no domain mode in v1 | `split_and_dividend_adjusted`, kept in the enum because ADR-016 lists it |
   | PIT | set of `PitLabel` values | `pit: {labels, limitations}`, labels verbatim |
   | candidate state | `pre_breakout`, `breakout_watch`, `confirmed_breakout` | the same three, plus `not_candidate` (ADR-016) |

   PIT: the draft's single `pit_assessment` value (`point_in_time_complete`,
   `point_in_time_partial`, `current_universe_only`, `survivorship_biased`,
   `unverified`) is rejected. The domain has a set that combines, the draft has
   one value, so no one-to-one mapping exists, and `current_universe_only` and
   `unverified` have no domain label. ADR-016 (accepted) already returns the
   domain labels. The draft's coverage fields (`universe_coverage` and the
   rest) are kept next to `pit`.
9. **Unitless numbers.** Old: `_pct` suffix and percent numbers (`return_pct`,
   `atr_pct`). New: fractions, multiples and slopes per the ADR-016 unit table;
   no percent numbers. Reason: two conventions in one payload misread ratios.
   The same rule applies to job progress: the draft's `progress.percent`
   (0 to 100) becomes `progress.fraction_done` (0 to 1), derived by the API as
   `completed / total` and `null` when the total is unknown. ADR-033 stores only
   `completed`, `total` and `unit`, so the spec promises no stored percentage.

### Job behaviour that follows ADR-033, not the draft

- Lease timeout 120 s, heartbeat 30 s, `max_attempts` 3, backoff
  `30 s * 2^(n-1)` capped at 10 minutes (the draft named no values).
- The public `error` is a stable code only; the draft promised a "safe detail".
- Cancelling a terminal job returns it unchanged and reports it as already
  terminal (the draft said it "cannot be cancelled"); the HTTP mapping is #68's.
- Late result rule: a result returned after `cancel_requested` is not linked
  and the job ends `cancelled`.
- Stale `cancel_requested` jobs become `cancelled`, `running` jobs become
  `retrying` or `failed` with `LEASE_EXPIRED`.

### Not changed

The domain enums `AdjustmentMode` and `PitLabel` in `src/screener/domain` stay
as they are. The mapping above lives in the API layer only. No code,
`docs/openapi.json` or dependency changes in this decision.

## Alternatives

- Map `PIT_*` labels to the draft's `point_in_time_*` values: lossy, since a
  label set cannot become one value, and it contradicts accepted ADR-016.
- Keep `progress.percent` as a named exception to the fractions rule: simpler
  to read, but a second convention for no gain; the field is derivable.
- Keep the draft's `{"error": ...}` shape: non-standard, and #65 already
  ships RFC 9457.
- Keep a SQLite phase for jobs: rejected in the backend plan (decision 2).

## Consequences

- `docs/api.md` is the single contract; #68, #156, #157, #158 and #75 each
  update their rows and section 18 items when they land.
- The `ErrorCode` enum must grow in later issues (for example
  `SNAPSHOT_NOT_FOUND`, `JOB_NOT_CANCELLABLE`, `IDEMPOTENCY_CONFLICT`); #68
  picks up the codes it needs. `/health/ready` has no `timestamp`; add one
  later only through a spec change.
- `docs/tasks.md` entries 65 to 70 and 75 are rewritten to match, so they no
  longer mention `backend/`, SQLite, `/health` or `done`.
- Section 18 items 3 to 14 stay open, each owned by an issue where one exists.

## Amendment (2026-12-08, #68)

[ADR-035](ADR-035-run-endpoints-storage.md) changes two points of decision 8,
confirmed by the user:

1. `total_return` maps to the API value `split_and_dividend_adjusted`
   (ADR-016 enum) instead of having no API value.
2. The API returns a derived `pit.status` (spec 11.2 value) next to the
   unchanged `pit.labels`: `survivorship_biased`, `point_in_time_partial`,
   `point_in_time_complete` (only `PIT_COMPLETE` alone with no limitation), and
   `unverified` when the labels are unknown or match no rule. The labels stay the
   source; `status` never replaces them.

Every other decision here stands.

## Status

`accepted`
