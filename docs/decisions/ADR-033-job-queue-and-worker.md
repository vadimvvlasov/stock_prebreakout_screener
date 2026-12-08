# ADR-033: Job queue and worker

## Context

Task #67: long screener and backtest runs execute outside the HTTP request, in a
separate worker process, on a durable PostgreSQL job queue (backend plan
decisions 2, 3, 5). No Redis, no FastAPI BackgroundTasks. No open strategy
question is touched. Code lives in `screener.db` (connections, migration
runner), `screener.jobs` (model, ports, Postgres queue, policy) and
`screener.worker` (settings, runner, loop, console script `screener-worker`).
`psycopg` is imported only there; services and domain packages import none of
them.

## Decision

- **Statuses.** `queued`, `running`, `retrying`, `cancel_requested`,
  `succeeded`, `failed`, `cancelled`. `done` does not exist. Database CHECK
  constraints enforce the status set, `progress_total >= progress_completed`,
  `attempt <= max_attempts`, and a result link exactly when `succeeded`.
- **Defaults (all settable by `SCREENER_*` variables; empty or invalid values
  are rejected at startup).** Lease timeout 120 s, heartbeat interval 30 s,
  poll interval 2 s, `max_attempts` 3, shutdown grace 30 s, concurrency 1.
  Backoff after failed attempt `n`: `30 s * 2^(n-1)`, capped at 10 min
  (30 s, 60 s, 120 s, ... 600 s). Heartbeat must stay below the lease timeout.
- **Claim.** One statement: oldest `queued`, or `retrying` with
  `available_at <= now`, ordered by `created_at, id`, `FOR UPDATE SKIP LOCKED`.
  It sets `running`, `worker_id`, `attempt + 1`, `started_at` (first attempt
  only), `heartbeat_at`, and clears stage and progress of the previous attempt.
  It is committed before the handler starts; no transaction is open while the
  handler runs. Progress and stage are NULL until the handler reports them.
- **Fencing.** Every worker write (heartbeat, progress, stage, finish) is
  conditional on `id`, `worker_id`, `attempt` and a `running` or
  `cancel_requested` status. Zero matched rows means the job is lost: the
  context raises `JobLostError` at the next checkpoint and the worker writes
  nothing more (no status, no result link).
- **Stale recovery.** Any worker, at the start of each loop tick, recovers a
  `running`/`cancel_requested` job with `heartbeat_at < now - lease` (exactly
  at the timeout is not stale). `running` with attempts left becomes
  `retrying` with backoff and `error_code = LEASE_EXPIRED`; on the last attempt
  `failed` with `LEASE_EXPIRED`; `cancel_requested` becomes `cancelled`.
- **Transient vs terminal.** Transient: `TransientJobError` (code
  `TRANSIENT_ERROR`) and database connection loss (`psycopg.OperationalError`)
  raised by a handler. They retry with backoff while attempts remain; after
  `max_attempts` the job is `failed` keeping the last safe code (so
  `TRANSIENT_RETRIES_EXHAUSTED` is not written; the code of the last error is
  more useful). Terminal on the first attempt: every other `ServiceError`
  (`InvalidRunParamsError`, `SnapshotNotFoundError`, `SnapshotInvalidError`,
  `RuleVersionNotFoundError`, `ExecutionModelNotFoundError`,
  `RunHandlerNotAvailableError`, ...) with its `code`, and any other exception
  with `INTERNAL_ERROR`. A job type with no registered handler fails with
  `RUN_HANDLER_NOT_AVAILABLE`. A transient error on a `cancel_requested` job
  ends `cancelled`.
- **Safe errors.** `error_code` holds only a stable code. Messages, paths and
  params never reach a column or `get()`; the full error goes to the worker log.
- **Cancellation.** `queued`/`retrying` become `cancelled` at once; `running`
  becomes `cancel_requested`; terminal jobs are returned unchanged and reported
  as already terminal. `ctx.is_cancel_requested()` reads the database.
  **Late result rule:** if a handler returns a result after `cancel_requested`
  was set, the job ends `cancelled` and the result is not linked, because the
  user asked for the run to stop and a result they cancelled must not appear
  as published. The check and the write are one statement.
- **At-least-once and the handler contract.** A job can run more than once (crash,
  lease expiry, transient retry). Handlers must therefore (1) keep stage
  results in scratch space, (2) publish the final result once, at the end, and
  (3) key the published result by `ctx.job_id`, so a second attempt overwrites or
  reuses it instead of adding a second result. `ctx.attempt` is available for
  logging only.
- **Time.** Lease, backoff, heartbeat and `available_at` use an injected
  `Clock`, never `now()` in SQL, so tests move time without sleeping.
- **Migrations.** Numbered plain SQL in `screener/db/migrations/`; each file and
  its `schema_version` row share one transaction under an advisory lock, so a
  failure leaves nothing half-applied and a second run changes nothing.
  `screener-worker migrate` applies them.
- **Graceful stop.** SIGTERM/SIGINT set a stop flag: the loop stops claiming and
  waits for running jobs up to the grace period; a job still running is left to
  stale recovery.

## Alternatives

- Redis or Celery queue: a second service to operate, rejected by plan decision 2.
- `LISTEN/NOTIFY` instead of polling: lower latency, more moving parts; polling
  every 2 s is enough for runs that last minutes.
- An open transaction for the lifetime of the claim: breaks on long runs and
  hides the job state from pollers.

## Consequences

- No result is ever lost or duplicated by a worker crash, at the price of
  handlers following the idempotency contract.
- A handler that heartbeats forever is not stopped (follow-up #260); finished
  jobs are not cleaned up (follow-up #259).
- Concurrency above 1 needs one connection per running job plus the heartbeat
  thread; the production pool is sized `2 * concurrency + 2`.

## Status

`accepted`
