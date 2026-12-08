# ADR-035: Run endpoints: storage, publishing, cursors, idempotency and result schemas

## Context

Task #68 exposes `/api/v1/screener-runs`, `/api/v1/backtest-runs` and
`/api/v1/jobs` (spec sections 6 to 11, [ADR-016](ADR-016-screener-candidate-schema.md),
[ADR-033](ADR-033-job-queue-and-worker.md), [ADR-034](ADR-034-api-spec-v1.md)).
#67 shipped only the `jobs` table; #69 (full schema) comes later. The list
endpoints need server-side filter, sort and cursor paging over every evaluated
instrument and every trade. `duckdb` is not approved (backend plan decision 1).
ADR-016 asks for a separate record of the backtest and trade schemas. No open
strategy question (Q12-Q15, all decided) is touched.

## Decision

### Storage (migration `0002_runs.sql`)

- `runs`: `id` (uuid), `type` (`screener`/`backtest`), `job_id` (unique, FK
  `jobs`), `created_at`, `request` (normalized request JSON), `provenance`
  (JSON, written once at creation, never updated), `summary` (JSON, `NULL`
  until published), `published_at`.
- `screener_candidates`: one row per evaluated instrument, `not_candidate`
  included. Sort and filter values are columns (`state`, `score`,
  `distance_to_resistance`, `base_weeks`, `base_depth`, `position`,
  `dollar_volume_20d`, `ticker`, `name`, `sector_key`, `instrument_id`); the
  full ADR-016 detail is `detail` JSON. Primary key `(run_id, candidate_id)`,
  unique `(run_id, instrument_id)`.
- `backtest_trades`: one row per `trades.parquet` row; sort columns
  `signal_date`, `entry_date`, `exit_date`, `net_r`, `ticker`; the row as JSON.
  Primary key `(run_id, trade_id)`.
- `idempotency_keys`: `owner`, `key` (primary key together), `run_type`,
  `request_hash`, `run_id`, `job_id`, `created_at`, `expires_at`.
- Results live in PostgreSQL, not in Parquet read per request: filtering,
  sorting and keyset paging need SQL, and `duckdb` is not approved. Parquet
  artifacts (with checksums) stay #69's concern.
- Postgres adapters live in `screener.storage`; the API composition root is
  `screener.server` (console script `screener-api`). Both may import `psycopg`;
  `screener.api` and `screener.services` do not.

### Creation

- Run, job and key record are inserted in one transaction
  (`PostgresJobQueue.enqueue_in` takes the caller's connection). Nothing is
  computed in the request; the response is `202` with `Location` (the job URL).
- Check order: body (Pydantic), handler registered (else `503`, no database
  access), idempotent replay, snapshot exists and is valid, rule version,
  execution model, `as_of_date` (or backtest `end_date`) not after the
  snapshot's `data_through`. A rejected request writes nothing.
- Provenance is copied at creation from the snapshot manifest, the request and
  the build: `snapshot_id`, `snapshot_hash`, `provider_id`/`provider_version`
  (manifest `provider`), `universe_snapshot_id`, `rule_set_version_id`,
  `rule_version` (the version id until #157 names versions),
  `execution_model_version_id`, `algorithm_commit` (`SCREENER_ALGORITHM_COMMIT`),
  dates, `data_through` (optional manifest key), `adjustment_mode` (only when
  the manifest lists exactly one mode), `data_kind`, PIT labels and
  limitations (optional manifest keys `pit_labels`, `pit_limitations`), and a
  data quality summary (counts from manifest `coverage` and `failed_symbols`).
  Anything the manifest or build does not state is `null`. A manifest with an
  invalid PIT label combination, or `PIT_COMPLETE` next to a limitation, makes
  the snapshot invalid.

### Publishing a result

A handler calls `ResultPublisher.publish_screener(ctx.job_id, details)` or
`publish_backtest(ctx.job_id, trades, metrics)` once, at the end of
`execute`, and returns the `ResultRef` it gets. The publisher finds the run
created with that job (the run id assigned at creation), derives the summary
from the rows, assigns deterministic run-scoped ids (UUIDv5 of run id and
instrument id, or run id, ticker and signal date) and replaces any earlier
rows and summary of the run in one transaction. A retried job therefore
overwrites, never adds (ADR-033 at-least-once). Results are readable only while
the job is `succeeded`; a late result of a cancelled job stays stored but is
never served. The result dataclasses check the ADR-016 invariants (nine checks
in order, six score groups, three relative strength roles,
`mandatory_passed`/`failed_check_ids` agree with the checks, failed checks mean
`not_candidate`, `score_total` equals `score.total`).

Sector facets: every sector label among the evaluated rows, key = lower-case
label with runs of other characters replaced by `_`, `count` = rows of that
sector whose state is not `not_candidate`, ordered by key. A row without a
sector has no facet and cannot be filtered by sector. The `sector` filter
accepts only a facet key of that run (else `422`).

### Cursor

`base64url(payload) + "." + checksum`, payload canonical JSON
`{"v": 1, "c": <context fingerprint>, "k": [<sort value>, <row id>]}`, checksum
the first 16 hex characters of the payload's SHA-256. The fingerprint is the
SHA-256 of the canonical query context: resource, run id, states, `q`,
`sector`, `min_score`, `sort_by`, `sort_order` (runs: type and status filter).
A cursor from another context, or a cut or edited one, is `400
INVALID_CURSOR`. The cursor holds no SQL, no column name and no filter value.
The checksum detects damage; it is not a signature (a forged cursor can only
point at another position in a query the caller may run anyway).

Keyset order: `<column> <dir> NULLS LAST, <id> ASC` (`instrument_id` for
candidates, `trade_id` for trades); text compares `COLLATE "C"`. Runs list
`created_at DESC, run_id ASC`. Sort columns come from a fixed map keyed by the
allowlist enums; values are bound parameters. `limit` 1 to 100 (default 50).

### Idempotency-Key

- Optional header on both creation endpoints: 1 to 255 printable ASCII
  characters, else `422`.
- Scope: `(owner, key)`. The owner comes from an injectable dependency
  (`current_owner`, constant `local` until Access JWTs land in #75).
- Same key, same run type and same normalized request (sorted keys, ISO dates;
  JSON whitespace and key order do not matter): `202` with the original
  `job_id`, `run_id`, `Location`, `created_at` and the current job `status`.
  Same key with another payload, or used on the other creation endpoint:
  `409 IDEMPOTENCY_CONFLICT`. No header: a new run each time.
- Concurrency: the transaction takes `pg_advisory_xact_lock` on the key; the
  second request waits, then replays or conflicts.
- Expiry: `expires_at = created_at + SCREENER_IDEMPOTENCY_TTL_SECONDS`
  (default 24 hours). At or after `expires_at` a record is unknown and is
  overwritten by the next request with that key. Deleting old records: #264.

### Error mapping (one table, `screener.api.errors`)

| Situation | Status | `code` |
|---|---|---|
| body or query validation, `start_date > end_date`, date after `data_through`, unknown `sector` | 422 | `VALIDATION_ERROR` |
| malformed JSON body | 400 | `BAD_REQUEST` |
| unknown or non-UUID run, job, candidate, trade; candidate or trade of another run | 404 | `RESOURCE_NOT_FOUND` |
| unknown / invalid snapshot | 422 | `SNAPSHOT_NOT_FOUND` / `SNAPSHOT_INVALID` |
| unknown rule version / execution model | 422 | `RULE_VERSION_NOT_FOUND` / `EXECUTION_MODEL_NOT_FOUND` |
| no handler for the run type | 503 | `RUN_HANDLER_NOT_AVAILABLE` |
| idempotency key reused with another payload or endpoint | 409 | `IDEMPOTENCY_CONFLICT` |
| cancel on `succeeded`, `failed`, `cancelled` | 409 | `JOB_NOT_CANCELLABLE` |
| candidates or trades of a run whose job is not `succeeded` | 409 | `RUN_NOT_COMPLETED` |
| cursor not valid for this query | 400 | `INVALID_CURSOR` |
| database unreachable, or no database configured | 503 | `JOB_QUEUE_UNAVAILABLE` |
| a stored value with no API value, any other error | 500 | `INTERNAL_ERROR` |

Messages are fixed texts; they never contain paths, SQL, params or exception
text. Cancel on `queued`/`retrying` returns `200` with `cancelled`, on
`running` or `cancel_requested` `200` with `cancel_requested`.

### Enum mapping (one table, `screener.api.enum_mapping`)

| Concept | Service/domain | API |
|---|---|---|
| `adjustment_mode` | `raw` | `provider_native` |
| `adjustment_mode` | `split_adjusted` | `split_adjusted` |
| `adjustment_mode` | `total_return` | `split_and_dividend_adjusted` |
| `data_kind` | `DataKind.REAL` | `market` |
| `data_kind` | `DataKind.SYNTHETIC` | `synthetic` |
| `pit.labels` | `PitLabel` values | the same values (ADR-016) |
| `pit.status` | labels `null` | `unverified` |
| `pit.status` | contains `SURVIVORSHIP_BIASED` | `survivorship_biased` |
| `pit.status` | contains `PIT_PARTIAL` | `point_in_time_partial` |
| `pit.status` | exactly `PIT_COMPLETE`, no limitation | `point_in_time_complete` |
| `pit.status` | any other label set | `unverified` |

`PIT_COMPLETE` next to another label or a limitation is a contradiction: the
mapping raises (`500`), so it is never shown. A value missing from a table
raises too; nothing passes through unmapped. `synthetic` is `true`/`false`
from `data_kind`, `null` when the kind is unknown.

This amends ADR-034 decision 8 on two points, as the groomed #68 requires:
`total_return` now maps to `split_and_dividend_adjusted` (ADR-016 enum), and a
derived `pit.status` (spec 11.2 value) is returned next to the unchanged
`pit.labels`. The labels stay the source; `status` is a summary for display and
never replaces them. `current_universe_only` is not produced (no domain label
maps to it).

### Unit kinds added to the ADR-016 table

| Kind | Fields |
|---|---|
| fraction | job `progress.fraction_done`; trade `net_return`; metrics `target_rate`, `stop_rate`, `time_exit_rate`, `net_return_mean`, `exposure`, `top1_share`, `top5_share` |
| multiple (in R, the initial risk per share) | trade `gross_r`, `net_r`; metrics `net_r_mean`, `net_r_median`, `gross_r_mean`, `gross_r_median`, `max_drawdown_r` |
| count of trading sessions | metrics `holding_days_mean`, `holding_days_median` |

Prices and per-share costs are numbers in the instrument's currency.
`fraction_done` is `completed / total`, `null` while `total` is unknown or 0.

### Backtest summary: `GET /backtest-runs/{run_id}`

`run_id`, `job_id`, `status`, `start_date`, `end_date`, `data_through`,
`rule_set_version_id`, `execution_model_version_id`, `created_at`,
`provenance`, and, `null` until `succeeded`: `trade_count` (rows of
`trades.parquet`), `counts` (`executed`, `open`, `unresolved`, `pending`,
`not_entered`, by the ADR-024 row label), `outcome_counts` (`target`, `stop`,
`time_exit` of closed trades), `metrics` (ADR-024, closed trades only, `null`
when there is none): `target_rate`, `stop_rate`, `time_exit_rate`,
`net_r_mean`, `net_r_median`, `gross_r_mean`, `gross_r_median`,
`net_return_mean`, `holding_days_mean`, `holding_days_median`,
`max_drawdown_r`, `exposure`, `top1_share`, `top5_share`. `net_pnl_sum` is
left out (a sum of per-share amounts across instruments has no unit) and so
are MFE/MAE (absent from the table, #210).

### Trades: `GET /backtest-runs/{run_id}/trades[/{trade_id}]`

Only `trades.parquet` columns (`screener.execution.trades_table`). List item:
`trade_id`, `ticker`, `signal_date`, `entry_date`, `entry`, `stop`, `target`,
`exit_date`, `exit_price`, `entry_status` (`EntryStatus` values plus
`pending`), `simulation_status`, `outcome` (the exit reason), `gross_r`,
`net_r`, `net_return`. Detail: every list field plus `signal_close`,
`resistance`, `weekly_atr`, `risk`, `entry_fill`, `exit_fill`, `commission`,
`dividends`, `gross_pnl`, `net_pnl`, `score`, `snapshot_id`,
`parameter_set_id`, `rule_version`, `execution_model_version`,
`dividends_checked`, `events_checked` and the run `provenance`. Unknown values
are `null`. `sort_by` allowlist: `signal_date` (default, `asc`), `ticker`,
`r_multiple` (sorts by `net_r`), `entry_date`, `exit_date`; tie-break
`trade_id` ascending; same paging and cursor rules as candidates.

### Provenance block

ADR-016 fields plus `snapshot_hash`, `provider_version`,
`universe_snapshot_id`, `rule_set_version_id`, `execution_model_version_id`,
`start_date`, `end_date` and `data_quality_summary` (`symbols`,
`failed_symbols`, `expected_sessions`, `present_sessions`); `pit` gains
`status`. Fields that do not apply to the run type are `null`.

## Alternatives

- Read results from Parquet per request: no SQL filter/sort/keyset without
  `duckdb`, which is not approved; loading whole files per page does not scale.
- Offset pagination: unstable under concurrent publishing and slow at depth.
- An HMAC-signed cursor: needs a managed secret for no gain, since the cursor
  only points into a query the caller may run anyway.
- Run id equal to job id: simpler, but spec 7.3 returns both and a run may in
  future outlive or reuse a job.
- `SELECT ... FOR UPDATE` on the key row for concurrency: does not lock a row
  that does not exist yet; the advisory lock covers the first insert too.
- Keep `total_return` without an API value (ADR-034): contradicts the groomed
  #68 acceptance criteria and the ADR-016 enum.

## Consequences

- The frontend can read every list and detail with server-side paging; the
  run summary carries totals and facets.
- #69 builds on these tables (strategy profiles, artifact links, audit) and
  must not redefine them. Old idempotency records accumulate until #264.
- Real handlers (#254) must call `ResultPublisher` with `ctx.job_id`; the
  registries stay empty in production, so the production app creates no run.
- Contract tests read ADR-016 directly: changing a candidate field means
  changing ADR-016 first.

## Status

`accepted`
