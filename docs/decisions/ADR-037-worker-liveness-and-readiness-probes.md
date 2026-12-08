# ADR-037: Worker liveness and readiness probes

## Context

Task #271: `GET /api/v1/health/ready` reported `unknown` for both `database`
and `worker`, so a stopped worker never made readiness `degraded`. The job
heartbeat from [ADR-033](ADR-033-job-queue-and-worker.md) (`jobs.heartbeat_at`)
only exists while a job runs, so an idle worker leaves no trace in it. The API
and the worker are separate processes that share only PostgreSQL. No new
dependencies; probes implement the `HealthProbe` protocol in
`screener.api.health`.

## Decision

- **Liveness table.** Migration `0006_worker_heartbeats.sql` adds
  `worker_heartbeats (worker_id PK, started_at, beat_at)`. The worker loop
  (`screener.worker.loop.Worker.tick`) upserts its row at the start of every
  tick, which runs every poll interval (default 2 s) even when all job slots
  are busy. A graceful stop (SIGTERM/SIGINT) deletes the row, so readiness
  turns `degraded` at once. Times come from the injected `Clock`, never `now()`
  in SQL. A failed beat is logged and does not stop the loop. Writer and reader
  live in `screener.worker.liveness.PostgresWorkerLiveness`.
- **Worker state.** The probe reads `max(beat_at)` over all rows:
  - no row (no worker ever started, or all stopped gracefully): `degraded`;
  - newest beat older than the threshold: `degraded`;
  - otherwise `ready`. Exactly at the threshold is still `ready`, as with the
    job lease.
  - the table cannot be read (database down): `unknown`; the database probe
    reports the outage.
- **Staleness threshold.** `SCREENER_WORKER_STALE_AFTER_SECONDS`, default
  **30 s** (15 poll intervals at the default 2 s). It is read by the API
  process; keep it well above the worker's `SCREENER_WORKER_POLL_INTERVAL_SECONDS`.
- **Database state.** A `SELECT 1` round trip on a fresh connection: `ready`
  on success, `unavailable` on any error (overall `unavailable`, HTTP 503 with
  the same body). Without `SCREENER_DATABASE_URL` both components stay
  `unknown`.
- **Bounded probes.** `SCREENER_HEALTH_PROBE_TIMEOUT_SECONDS`, default **3 s**.
  Each probe opens its own connection (not the API pool, which can wait for a
  free slot or hand out a dead connection) with `connect_timeout` (libpq
  minimum 2 s) and `statement_timeout` set from it, and runs under
  `BoundedProbe`, which stops waiting after the timeout and reports
  `unavailable`. The router runs probes concurrently, so `/health/ready`
  answers within about one timeout. `/health/live` runs no probe.
- **No leaks.** The body holds only states. The log line of a failed probe
  names the probe and the exception class only (for example
  `health probe database failed: OperationalError`), never the message, host,
  URL or path.
- **Code.** Probes and their wiring live in the composition root
  (`screener.server.probes`); `screener.api` keeps only the protocol and the
  router.

## Alternatives

- Derive liveness from `jobs.heartbeat_at`: empty while the worker is idle, so
  an idle healthy worker would look stopped.
- A worker HTTP endpoint polled by the API: a second listener to deploy and
  secure, and the API would need the worker's address.
- PostgreSQL `pg_stat_activity` (application name of worker connections): ties
  readiness to connection pooling details and needs extra privileges.
- Probing through the API connection pool: an exhausted pool would make the
  probe wait up to the pool timeout (30 s).

## Consequences

- A crashed worker leaves its row behind; it only matters while it is the
  newest, and turns stale after the threshold. Rows of crashed workers are not
  cleaned up (a handful per crash, harmless to `max()`).
- With several workers, readiness is `ready` while any one of them beats.
- Each readiness request opens up to two short connections. The probes are
  meant for container health checks every few seconds, not for high traffic.
- A worker whose tick is blocked longer than the threshold (for example a hung
  database call) is reported `degraded`, which is the intended signal.

## Status

`accepted`
