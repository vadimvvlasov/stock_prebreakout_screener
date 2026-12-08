# API Specification

**Version:** 1.0  
**Status:** v1 contract, adopted by [ADR-034](decisions/ADR-034-api-spec-v1.md). Implemented so far: `/api/v1/health/live` and `/api/v1/health/ready` (#65, real probes #271), the service layer (#66), the job queue and worker (#67), and the screener-run, backtest-run and job endpoints (#68, [ADR-035](decisions/ADR-035-run-endpoints-storage.md)). Everything else is planned; the Status column in section 6 and the phases in section 17 name the owning issue  
**Scope:** Stock Pre-breakout Screener, backtesting, market-data charts, and background jobs  
**Architecture:** Single FastAPI application + separate Python worker + PostgreSQL-backed job queue  
**Cost constraint:** Zero-budget-first. Use the existing local server and free/open-source services; no paid queue, hosted database, API gateway, monitoring platform, or authentication provider is required.

> This document defines the API contract and implementation rules. It does not define trading formulas; those belong to the domain and research specifications. The UI must display API results and must not independently calculate trading signals, scores, base geometry, or trade outcomes.

---

## 1. Goals and non-goals

### 1.1 Goals

- Provide a stable HTTP interface for the React/TypeScript frontend.
- Keep HTTP routes thin: HTTP validation and serialization → application services → domain/research code.
- Run all long-running screener, backtest, and optimization operations as durable background jobs.
- Preserve reproducibility: every analytical result must identify the exact data snapshot, universe snapshot, rule version, execution model, and algorithm revision used.
- Expose chart bars and annotations generated from the same data and calculation context as the result being inspected.
- Secure externally reachable API routes through Cloudflare Access JWT verification.
- Run entirely on the existing local Docker server, using free/open-source components.
- Generate and validate an OpenAPI contract for frontend integration.

### 1.2 Non-goals for v1

The API does not provide:

- brokerage connectivity, order placement, or live trading;
- market-data redistribution to third parties;
- public anonymous access;
- a multi-tenant SaaS platform;
- GraphQL, gRPC, Kafka, microservices, Kubernetes, or a separate API gateway;
- real-time tick streaming;
- WebSocket or Server-Sent Events updates in the first release;
- user-defined Python code or arbitrary formula execution;
- silent fallback to synthetic, cached, or alternate-provider data after a provider failure.

### 1.3 Source of truth

- Domain and trading rules are owned by the domain/research layer.
- Application services coordinate use cases.
- PostgreSQL stores application metadata, jobs, and queryable result summaries.
- Parquet files on persistent local storage hold large analytical datasets and artifacts.
- The API returns normalized, versioned data. It does not expose provider-specific response structures.
- The frontend is a presentation and interaction layer, not a second implementation of financial logic.

---

## 2. Zero-budget technology constraints

### 2.1 Required baseline

| Concern | Selected technology | Rule |
|---|---|---|
| HTTP API | FastAPI | Python API; no trading calculations inside route handlers |
| Request/response validation | Pydantic | Explicit schemas for every endpoint |
| Application database | PostgreSQL | Metadata, jobs, run records, result summaries |
| Background execution | Separate Python worker | Runs independently from API process |
| Job queue | PostgreSQL-backed queue | Use row locking and leases; no Redis required initially |
| Historical data/artifacts | Parquet + PyArrow | Stored on persistent local disk, not inside images |
| Analytical access | DuckDB where useful | Reads Parquet without requiring another database service |
| Research engine | Existing Python domain/research stack | Pandas, NumPy, Numba, Optuna as appropriate to the approved architecture |
| Containers | Docker Compose | Single-server deployment |
| Edge/authentication | Cloudflare Tunnel + Cloudflare Access | No public inbound origin port; JWT verified by backend |
| Frontend | React + TypeScript + Vite | Calls the versioned REST API |
| API schema | FastAPI-generated OpenAPI | Committed/validated contract; no paid schema hosting |
| CI/CD | GitHub Actions self-hosted runner | Run CI/deployment on the local server where appropriate |
| Image registry | Private GitHub Container Registry (GHCR) | Store application images only, not market datasets |

### 2.2 Explicitly deferred

Do not add these components in v1 without a measured need and an explicit architecture decision:

- Redis;
- Celery, RabbitMQ, or hosted message queues;
- Kafka;
- Kubernetes;
- managed PostgreSQL;
- paid authentication or observability services;
- API Gateway;
- a separate cache server;
- WebSockets/SSE;
- GraphQL or gRPC.

PostgreSQL is already required, so using it for a modest single-server job queue avoids another container and another recovery/monitoring surface. Redis may be considered later if profiling demonstrates a queue or coordination bottleneck.

### 2.3 Free-service assumptions

- Market data is obtained through the project's approved free data-source adapters (initially yfinance/Yahoo Finance, with instrument lists sourced from Nasdaq Trader as separately specified in the data strategy).
- Free data access does not imply guaranteed availability, completeness, historical point-in-time coverage, or redistribution rights.
- Provider terms and permitted use must be reviewed before exposing data outside the private application.
- No paid third-party service may become a runtime dependency without explicit approval.
- Electricity, local server hardware, storage, internet access, and any domain-registration cost are outside the software-service budget.

---

## 3. Architecture and responsibilities

### 3.1 Request path

```text
React / TypeScript
        |
        | HTTPS through Cloudflare Access
        v
Cloudflare Tunnel
        |
        v
FastAPI (Docker)
        |
        v
Application Services
        |                         \
        |                          \ create durable job
        v                           v
Domain / Research Code       PostgreSQL Job Queue
                                    |
                                    v
                              Python Worker
                                    |
                        +-----------+-----------+
                        |                       |
                        v                       v
                   PostgreSQL             Parquet / artifacts
```

### 3.2 API responsibilities

The API is responsible for:

- authentication assertion validation;
- request validation and normalization;
- authorization checks;
- calling application services;
- creating and querying job/run records;
- pagination, filtering, and sorting of stored results;
- serializing typed responses;
- returning consistent HTTP errors;
- adding request IDs and safe operational logs.

The API must not:

- import or call yfinance directly from route handlers;
- implement ATR, Relative Strength, Swing High/Low, base detection, ranking, stop, target, or trade simulation formulas;
- launch long computations inside a request handler;
- read arbitrary filesystem paths supplied by the client;
- silently fabricate missing results or fallback data.

### 3.3 Application services

Application services coordinate use cases such as:

- create screener run;
- create backtest run;
- request job cancellation;
- retrieve a run and its results;
- retrieve a snapshot and data-quality metadata;
- retrieve chart bars and overlays;
- validate whether a requested snapshot/rule version is available.

Application services may depend on repositories and domain interfaces, but domain calculations must remain independent of FastAPI, HTTP, and browser concerns.

### 3.4 Worker responsibilities

The worker:

- claims a queued job from PostgreSQL;
- validates that the referenced snapshot and rule versions exist;
- executes the approved domain/research use case;
- writes intermediate/final artifacts to persistent storage;
- updates progress and heartbeat;
- stores result metadata and checksums;
- handles cooperative cancellation;
- records safe, structured errors;
- makes recovery after process/container restart possible.

A worker must not be required for the API process to start and serve read-only requests. The readiness response should report worker availability separately from API/database readiness.

---

## 4. API conventions and versioning

### 4.1 Base path

Proposed v1 base path:

```text
/api/v1
```

All endpoints in this document are shown relative to this base path.

Task 68 fixes no paths of its own: the `/api/v1` catalogue in section 6 applies without aliases ([ADR-034](decisions/ADR-034-api-spec-v1.md)). Do not implement duplicate aliases for the same operation.

### 4.2 Versioning rules

- Version the API by major path prefix (`/api/v1`).
- Additive optional response fields are non-breaking.
- Removing/renaming fields, changing meanings, or changing enum semantics is breaking.
- Breaking changes require a new major API prefix or an explicitly approved migration plan.
- Do not version every endpoint or expose internal domain version numbers as URL versions.
- `rule_version`, `execution_model_version`, and `algorithm_commit` are analytical provenance, not API versions.

### 4.3 Content types

- Requests with JSON bodies: `Content-Type: application/json`.
- Normal responses: `Content-Type: application/json`.
- Errors: `Content-Type: application/problem+json`.
- OpenAPI JSON: `application/json`.

### 4.4 Naming and serialization

- JSON field names use `snake_case`.
- Enum values use lowercase `snake_case` strings.
- Dates representing exchange sessions use `YYYY-MM-DD` strings.
- Timestamps representing instants use UTC ISO-8601 with `Z` suffix.
- Numeric response values are unformatted JSON numbers; do not include currency symbols, percent signs, thousands separators, or localized strings.
- Unitless numbers are fractions (`0.25` = 25%), multiples (`1.4` = 1.4 times) or slopes with a stated unit, fixed per field in the unit table of [ADR-016](decisions/ADR-016-screener-candidate-schema.md). There are no percent numbers (`25.0`) and no `_pct` suffix; the UI formats by kind. Job progress follows the same rule: `progress.fraction_done` is a fraction, not a percentage (see 7.7).
- Unknown numeric values are `null`, never `0` or an omitted field when the field is part of the schema.
- Prices and ratios must include field names/metadata that make units unambiguous (for example `close` in the instrument's currency, `return_6m` as a fraction, `up_down_ratio` as a multiple). The field-by-field table is in [ADR-016](decisions/ADR-016-screener-candidate-schema.md).
- Volume is an integer where the source supports an integer value.
- Persisted monetary/accounting values must use decimal-safe storage. API representation must be fixed consistently in Pydantic schemas; do not silently round through binary floating-point during accounting calculations.

### 4.5 Time and trading calendars

Distinguish:

- `session_date`: exchange-local trading session date (`YYYY-MM-DD`), not a UTC timestamp;
- `timestamp`: UTC instant when an event occurred or was recorded;
- `exchange_timezone`: IANA timezone identifier where relevant;
- `data_through`: last completed market-data session included in a dataset.

Daily and weekly bars must represent completed sessions/bars only when used for confirmed signals. Do not interpret exchange holidays as missing sessions. The API must not convert session dates into UTC dates in a way that changes the calendar day.

---

## 5. Authentication, authorization, and network security

### 5.1 Cloudflare Access

All externally reachable API routes must be protected by Cloudflare Access. Cloudflare Tunnel is a network path, not an authorization mechanism.

The backend must validate the Cloudflare Access JWT assertion received from the trusted Cloudflare edge (commonly supplied in `Cf-Access-Jwt-Assertion`). Do not trust an arbitrary JWT from a browser-controlled custom header.

Validation must include:

- cryptographic signature against the official Cloudflare Access public keys/JWKS;
- expected issuer (`iss`) for the configured Cloudflare Access team;
- expected audience (`aud`) for this API application;
- expiration (`exp`);
- not-before (`nbf`) when present;
- an explicitly configured allowed signing algorithm;
- key rotation support.

Cache public keys for a bounded period. If a token references an unknown key ID (`kid`), refresh the key set once before rejecting it. Do not pin a single public key indefinitely.

Configuration belongs in environment variables/secrets, not source code:

- `CLOUDFLARE_ACCESS_TEAM_DOMAIN`;
- `CLOUDFLARE_ACCESS_AUD`;
- `CLOUDFLARE_ACCESS_JWKS_URL` (default may be derived from the official team domain);
- `ALLOWED_USER_EMAILS` or an equivalent explicit allowlist when the deployment is intended for a single owner/small private group.

The exact claims used for user identity must be verified against a real token from the configured Access application during deployment testing. Never log the full JWT.

### 5.2 Authorization

For the initial private application:

- Cloudflare Access policy controls who can reach the application/API.
- Backend verifies the JWT independently.
- Optionally enforce a backend email/subject allowlist as defense in depth.
- Do not add a role/permission framework until multiple user roles or distinct permissions actually exist.
- If multi-user access is introduced, add explicit ownership checks to run/job/result resources before enabling it.

Authentication is not authorization: possession of a valid token must not permit reading another user's resources if the application later becomes multi-user.

### 5.3 Network boundaries

- `cloudflared` establishes the outbound tunnel.
- Do not publish PostgreSQL or worker ports to the public host interface.
- Expose only the required API origin through the tunnel.
- Keep API, worker, and PostgreSQL on a private Docker network.
- The backend must not trust `X-Forwarded-*` or identity headers from untrusted network sources; configure trusted proxy handling deliberately.
- Restrict CORS to the exact production frontend origin(s) and local development origin(s).
- Do not use wildcard CORS with credentials.
- Handle browser `OPTIONS` preflight requests correctly and test the Cloudflare Access + cross-origin browser flow end-to-end.
- Provider credentials, if any are added in the future, remain server-side only.

### 5.4 Health endpoints

Health endpoints must not expose secrets, detailed stack traces, database connection strings, or filesystem paths.

- Liveness reports whether the API process is alive.
- Readiness reports whether the API can serve requests (for example, required database connectivity and completed startup checks).
- Worker health is reported as a separate status; an unavailable worker must not be disguised as a healthy job-processing system.
- Docker internal health checks may use a private/internal route. Externally reachable health endpoints remain protected by Access unless an explicit safe exception is approved.

---

## 6. Endpoint catalogue

The paths below are the v1 contract, relative to `/api/v1` (section 4.1). The Status column names the issue that implements or owns each row.

| Method | Path | Purpose | Priority | Status |
|---|---|---|---|---|
| GET | `/health/live` | API liveness | P0 | implemented (#65) |
| GET | `/health/ready` | API readiness and dependency status | P0 | implemented (#65) |
| GET | `/data/status` | Current data freshness and quality overview | P0 | planned (#158) |
| GET | `/data/snapshots` | List frozen data snapshots | P0 | planned (#158) |
| GET | `/data/snapshots/{snapshot_id}` | Snapshot manifest and quality summary | P0 | planned (#158) |
| GET | `/instruments` | Search/list known instruments | P1 | planned (#156) |
| POST | `/screener-runs` | Create asynchronous screener run | P0 | implemented (#68) |
| GET | `/screener-runs` | List prior screener runs | P1 | implemented (#68) |
| GET | `/screener-runs/{run_id}` | Screener run metadata/status/summary | P0 | implemented (#68) |
| GET | `/screener-runs/{run_id}/candidates` | Paginated candidate results | P0 | implemented (#68) |
| GET | `/screener-runs/{run_id}/candidates/{candidate_id}` | Candidate detail and evidence | P0 | implemented (#68) |
| POST | `/backtest-runs` | Create asynchronous backtest run | P0 | implemented (#68) |
| GET | `/backtest-runs` | List prior backtest runs | P1 | implemented (#68) |
| GET | `/backtest-runs/{run_id}` | Backtest metadata and metrics | P0 | implemented (#68) |
| GET | `/backtest-runs/{run_id}/trades` | Paginated trades | P0 | implemented (#68) |
| GET | `/backtest-runs/{run_id}/trades/{trade_id}` | Trade detail | P1 | implemented (#68) |
| GET | `/jobs/{job_id}` | Job status and progress | P0 | implemented (#68) |
| POST | `/jobs/{job_id}/cancel` | Request cooperative cancellation | P0 | implemented (#68) |
| GET | `/instruments/{instrument_id}/bars` | Historical chart bars from a specific snapshot | P0 | planned (#158) |
| GET | `/screener-runs/{run_id}/candidates/{candidate_id}/overlays` | Backend-computed candidate chart annotations | P0 | planned (#158) |
| GET | `/backtest-runs/{run_id}/trades/{trade_id}/overlays` | Backend-computed trade chart annotations | P1 | planned (#158) |
| POST | `/optimization-runs` | Create optimization experiment | P1 — later phase | later |
| GET | `/optimization-runs/{run_id}` | Optimization summary | P1 — later phase | later |
| GET | `/optimization-runs/{run_id}/trials` | Paginated optimization trials | P1 — later phase | later |

### 6.1 Health

`GET /health/live`

Returns a minimal response indicating that the API process is alive.

`GET /health/ready`

Returns readiness for API operations and separate component states. Do not report the whole system as ready for new compute jobs if the worker is unavailable.

Example shape:

`/health/live` returns `{"status": "ok"}`. `/health/ready` returns the overall `status` and the state of each component; it answers `503` with the same body when the overall state is `unavailable`.

```json
{
  "status": "degraded",
  "components": {
    "database": "ready",
    "worker": "degraded"
  }
}
```

Allowed component states: `ready`, `degraded`, `unavailable`, `unknown`. The overall `status` is the worst component state (`src/screener/api/health.py`). Implemented by #271 ([ADR-037](decisions/ADR-037-worker-liveness-and-readiness-probes.md)): `database` is `ready` when a `SELECT 1` round trip succeeds and `unavailable` otherwise; `worker` is `ready` when the newest worker liveness beat is at most `SCREENER_WORKER_STALE_AFTER_SECONDS` (default 30 s) old, `degraded` when it is older or no worker ever beat, and `unknown` when the database cannot be read. Without `SCREENER_DATABASE_URL` both components are `unknown`. Each probe is bounded by `SCREENER_HEALTH_PROBE_TIMEOUT_SECONDS` (default 3 s) and probes run concurrently, so an unresponsive database still gets an answer (`unavailable`, 503) within about that time; `/health/live` runs no probe. The body and logs never contain a connection string, host name, error text or path.

### 6.2 Data status and snapshots

`GET /data/status` returns the provenance block and the data-status fields defined in [ADR-016](decisions/ADR-016-screener-candidate-schema.md) (section "Provenance and data status"; implemented by #158). They are not repeated here. In short: the latest snapshot's provenance (including `pit.labels` and `pit.limitations`), latest ingestion time, universe size, bar-quality counts, benchmark availability and current data warnings.

`GET /data/snapshots` supports pagination and optional filters such as `provider_id`, `from`, and `to`.

`GET /data/snapshots/{snapshot_id}` returns the immutable snapshot manifest summary and its integrity/quality status. It must not expose arbitrary local filesystem paths.

### 6.3 Instruments

`GET /instruments` supports search by ticker/name and filters by exchange and instrument status where the underlying reference dataset contains those fields.

Use a stable `instrument_id` as the API identity. Ticker is a display/search attribute and may change or be reused. Where historical ticker mapping is not known, return that limitation rather than assuming permanent ticker identity.

### 6.4 Screener runs

`POST /screener-runs` creates a background job and a screener-run resource.

Implemented by #68. Request and response schemas are the `ScreenerRunCreate`, `RunCreatedOut`, `ScreenerRunOut`, `ScreenerRunPageOut`, `CandidatePageOut` and `CandidateDetailOut` components of `docs/openapi.json`; storage, cursor, idempotency and error rules are in [ADR-035](decisions/ADR-035-run-endpoints-storage.md). The body is exactly `snapshot_id`, `as_of_date`, `rule_set_version_id`; unknown fields are `422`. `GET /screener-runs` lists runs newest first (`created_at` desc, `run_id` tie-break) with an optional `status` filter, so the latest finished run is `GET /screener-runs?status=succeeded&limit=1`. While the job has not succeeded, `counts_by_state`, `evaluated` and `facets` are `null`, and the candidate endpoints answer `409 RUN_NOT_COMPLETED`.

The run summary, candidate list, candidate detail and overlay shapes are defined in [ADR-016](decisions/ADR-016-screener-candidate-schema.md) and are not repeated here.

The request must identify:

- `snapshot_id`;
- `as_of_date` (completed exchange session date);
- immutable `rule_set_version_id`;
- optional approved run-level options, if supported by the signed-off screener contract.

Do not accept arbitrary formula definitions or unapproved hidden thresholds from the frontend. User-facing table filters are applied to stored candidates after the screener has completed; they must not silently change the strategy rules.

The response is `202 Accepted` and includes `run_id`, `job_id`, current job status, and resource/status URLs.

`GET /screener-runs/{run_id}` returns run metadata, provenance, summary counts, and job status.

`GET /screener-runs/{run_id}/candidates` supports server-side pagination, sorting, and approved filters (section 8).

`GET /screener-runs/{run_id}/candidates/{candidate_id}` returns the candidate's metrics, status, score breakdown, and evidence. It must distinguish mandatory filter results from optional ranking factors and must not label a score as a probability of success.

### 6.5 Backtest runs

`POST /backtest-runs` creates a background job and a backtest-run resource.

Implemented by #68. The body is exactly `snapshot_id`, `start_date`, `end_date`, `rule_set_version_id`, `execution_model_version_id` (no cost overrides; the execution model version names the cost model). The summary, metrics and trade schemas (`BacktestRunOut`, `TradePageOut`, `TradeDetailOut`) are fixed in [ADR-035](decisions/ADR-035-run-endpoints-storage.md): trade fields are the `trades.parquet` columns, `sort_by` is `signal_date` (default), `ticker`, `r_multiple` (by `net_r`), `entry_date` or `exit_date`, tie-break `trade_id`. Artifact references and checksums are stored in `artifact_links` ([ADR-036](decisions/ADR-036-profiles-artifacts-audit-schema.md), written by #268).

The request must identify:

- `snapshot_id`;
- `start_date` and `end_date`;
- immutable `rule_set_version_id`;
- immutable `execution_model_version_id`;
- approved cost/slippage model identifier or an explicit declared no-cost research mode;
- optional approved universe snapshot identifier if the universe is not already bound to the data snapshot.

Validate that the date range is covered by the requested snapshot. Reject requests that rely on unavailable history, unsupported adjustment modes, or an unapproved execution model.

`GET /backtest-runs/{run_id}` returns:

- run status;
- snapshot and universe provenance;
- rule and execution model versions;
- date range;
- performance summary;
- trade count and outcome counts;
- data/PIT limitations;
- artifact references and checksums where applicable.

`GET /backtest-runs/{run_id}/trades` returns paginated trades. Trade results must include the actual simulated entry/exit semantics, not just an abstract return value.

`GET /backtest-runs/{run_id}/trades/{trade_id}` returns a full trade record, including signal date, actual entry date/price, stop/target, exit date/price, exit reason, R result, costs, and relevant provenance.

### 6.6 Chart data and overlays

Historical chart requests must identify the exact `snapshot_id` used by the screener/backtest result being inspected.

`GET /instruments/{instrument_id}/bars` query parameters:

- `snapshot_id` — required for historical result inspection;
- `timeframe` — `1d` or `1w`;
- `from` and `to` — exchange session dates;
- `adjustment_mode` — requested supported adjustment mode.

The response includes:

- stable instrument ID and display ticker;
- exchange and timezone when known;
- snapshot ID/hash;
- timeframe;
- adjustment mode;
- session dates;
- OHLCV values;
- per-bar data-quality state;
- synthetic marker when applicable.

Overlays are retrieved in the context of a candidate or trade. Return the exact annotation date/price and annotation type. For Swing Points, include both the date of the central candle and the date the point became confirmed/available. Never draw a confirmed historical signal at a time before it was knowable.

The candidate overlay shape is defined in [ADR-016](decisions/ADR-016-screener-candidate-schema.md). The API must return overlays; the frontend must not calculate base boundaries, resistance, swing points, entry, stop, or target.

---

## 7. Asynchronous jobs

### 7.1 Job resource

A job is a durable resource persisted in PostgreSQL.

Required fields:

| Field | Type/meaning |
|---|---|
| `id` | Stable job ID |
| `type` | `screener`, `backtest`, `optimization`, or another approved type |
| `status` | Job lifecycle status |
| `params_hash` | Hash of normalized request parameters |
| `created_at` | UTC timestamp |
| `started_at` | UTC timestamp or null |
| `updated_at` | UTC timestamp |
| `finished_at` | UTC timestamp or null |
| `current_stage` | Machine-readable stage name or null |
| `progress` | `completed`, `total` and `unit`, all null until the handler reports them; `fraction_done` (0 to 1) only when the total is known (see 7.7) |
| `heartbeat_at` | Last worker heartbeat or null (UTC) |
| `attempt` | Current execution attempt |
| `max_attempts` | Configured retry limit |
| `result` | Resource type, resource ID, and result URL when `succeeded`, otherwise null; the result link exists only for a `succeeded` job |
| `error` | `{"code": ...}` with a stable error code (for example `LEASE_EXPIRED`, `INTERNAL_ERROR`) when `failed`, otherwise null (#68). Messages, paths and params are never stored or returned; the full error goes to the worker log (ADR-033) |
| `cancellation_requested_at` | UTC timestamp or null |

Never expose internal worker hostnames, process IDs (`worker_id` is internal), stack traces, or filesystem paths in the public job resource. Lifecycle, retry, lease and cancel behaviour in 7.2 and 7.4 to 7.6 follows [ADR-033](decisions/ADR-033-job-queue-and-worker.md); where this draft differed, the difference is listed in [ADR-034](decisions/ADR-034-api-spec-v1.md).

### 7.2 Statuses

Use these statuses:

- `queued` — waiting for a worker;
- `running` — currently executing;
- `retrying` — a retryable failure occurred and a retry is scheduled;
- `cancel_requested` — cancellation requested, worker has not yet reached a safe cancellation point;
- `succeeded` — completed successfully;
- `failed` — terminal failure;
- `cancelled` — cancellation completed.

`done` must not be used because it does not distinguish success from cancellation or failure. The database enforces this status set with a CHECK constraint (ADR-033).

### 7.3 Job creation and HTTP semantics

A successful job-creation request returns:

- HTTP `202 Accepted`;
- a `Location` header pointing to the job resource;
- `job_id`;
- `run_id` where a screener/backtest/optimization run was created;
- `status`;
- `status_url`;
- `created_at`.

Example response:

```json
{
  "job_id": "job_01J...",
  "run_id": "bt_01J...",
  "status": "queued",
  "status_url": "/api/v1/jobs/job_01J...",
  "created_at": "2026-12-02T10:00:00Z"
}
```

The HTTP request must not wait for the calculation to complete.

### 7.4 PostgreSQL-backed queue

Use PostgreSQL as the initial queue:

- create the run/job record in one database transaction;
- workers claim jobs atomically in one statement with `FOR UPDATE SKIP LOCKED`: the oldest `queued` job, or `retrying` job whose `available_at` has passed, ordered by `created_at`, `id`;
- record a lease and heartbeat (defaults: lease timeout 120 s, heartbeat every 30 s, poll every 2 s, concurrency 1, all configurable);
- commit the claim before doing long calculations;
- update progress/heartbeat in short transactions;
- persist final run metadata and artifact references atomically;
- fence every worker write by job `id`, `worker_id` and `attempt`: a worker whose write matches no row has lost the job and writes nothing more;
- recover stale jobs when a worker disappears: any worker does it at the start of each loop tick, for a job whose heartbeat is older than the lease timeout.

Do not hold a database transaction open for the duration of a backtest or optimization.

Execution semantics are **at-least-once**, not exactly-once. A worker may restart after performing part of a computation. Handlers and artifact publication must therefore be idempotent: stage results go to scratch space, the final result is published once at the end and keyed by the job ID, so a second attempt overwrites or reuses it. Do not claim exactly-once execution.

### 7.5 Retries and recovery

- Retry only errors explicitly classified as transient: `TransientJobError` (code `TRANSIENT_ERROR`) and loss of the database connection.
- Use a finite retry limit and bounded backoff: `max_attempts` 3 by default; after failed attempt `n` the delay is `30 s * 2^(n-1)`, capped at 10 minutes. After the last attempt the job is `failed` and keeps the code of the last error.
- Validation errors, missing snapshots, invalid rules, and unsupported instruments are terminal and must not be retried.
- A stale `running` or `cancel_requested` job is recovered only after its lease/heartbeat timeout (exactly at the timeout is not stale). `running` with attempts left becomes `retrying` with error code `LEASE_EXPIRED`; on the last attempt it becomes `failed` with `LEASE_EXPIRED`; `cancel_requested` becomes `cancelled`.
- Partial files must be written to a temporary run-specific location and published atomically only after successful completion.
- Never overwrite an immutable completed artifact.

### 7.6 Cancellation

`POST /jobs/{job_id}/cancel` requests cooperative cancellation.

- A `queued` or `retrying` job becomes `cancelled` at once, without starting.
- A `running` job transitions to `cancel_requested` and stops at safe checkpoints.
- A job in a terminal state (`succeeded`, `failed`, `cancelled`) is left unchanged and the request answers `409 JOB_NOT_CANCELLABLE` (#68, ADR-035). `queued`/`retrying` answer `200` with `cancelled`; `running` and `cancel_requested` answer `200` with `cancel_requested`. No request body.
- Late result rule: if a handler returns a result after `cancel_requested` was set, the job ends `cancelled` and the result is not linked, because a result the user cancelled must not appear as published.
- Cancellation must not leave a partially written artifact marked as a completed result.
- Return the current job state; do not promise instantaneous cancellation.

### 7.7 Progress reporting

Progress fields are optional when meaningful progress cannot be measured. Prefer:

```json
{
  "current_stage": "simulate_trades",
  "progress": {
    "completed": 420,
    "total": 1000,
    "unit": "instruments",
    "fraction_done": 0.42
  }
}
```

The job row stores only `completed`, `total` and `unit` (ADR-033). `fraction_done` is derived by the API as `completed / total` (0 to 1, a fraction like every other unitless number, section 4.4) and is `null` when the total is unknown. Before the handler reports anything, `current_stage` and all progress fields are `null`, never `0`. Do not invent a fraction for an operation with unknown total work. The UI should show an indeterminate progress state when necessary.

### 7.8 Polling

Use ordinary HTTP polling in v1; do not add WebSockets or SSE.

- The frontend stops polling on terminal job states.
- Use a modest polling interval while running (for example, 2–3 seconds) and back off for long jobs (up to approximately 10 seconds).
- Respect `Retry-After` if the server provides it.
- Avoid polling every job in a list continuously; poll the selected/active jobs.
- The GET job-status endpoint must be inexpensive and must not trigger computation.

### 7.9 Local resource limits

The worker must have configurable concurrency limits. Initially run a conservative number of CPU-/memory-intensive research jobs concurrently (one heavy optimization/backtest at a time is a reasonable starting configuration) and adjust only after measuring server CPU and RAM usage.

A heavy job must not starve API health/status/read endpoints. API and worker run as separate containers/processes.

---

## 8. Pagination, sorting, and filtering

### 8.1 General rules

Large candidate and trade result collections must be paginated server-side.

Prefer opaque cursor pagination for stable traversal of result sets. Offset pagination may be used for small administrative/history lists if justified.

Proposed parameters:

- `limit` — default 50, maximum 100 unless a measured use case justifies another value;
- `cursor` — opaque cursor returned by the prior response;
- `sort_by` — allowlisted field;
- `sort_order` — `asc` or `desc`.

Do not allow arbitrary SQL field names or arbitrary expressions through query parameters.

### 8.2 Stable ordering

Every sort must include a deterministic tie-breaker, such as `instrument_id` or the stable result ID. The same snapshot, filter set, and sort order must produce stable page boundaries.

A cursor must be bound to the run/snapshot, filters, and sort definition. Reject or invalidate a cursor used with a different query context.

### 8.3 Screener candidate filters

Expose only explicitly implemented and documented filters. The filters defined by [ADR-016](decisions/ADR-016-screener-candidate-schema.md) are:

- `state` (repeatable; `pre_breakout`, `breakout_watch`, `confirmed_breakout`, `not_candidate`; the default is `pre_breakout` and `breakout_watch`). `not_candidate` is an API value with no member in the domain `CandidateState`: it stands for "mandatory checks not passed" and is returned only when the filter asks for it;
- `q` (ticker or name prefix);
- `sector`;
- `min_score`.

`sort_by` is limited to the ADR-016 allowlist (`score`, `ticker`, `distance_to_resistance`, `base_weeks`, `base_depth`, `position`, `dollar_volume_20d`).

The following draft filters are not defined by ADR-016. Each stays marked "only when its metric has a signed-off definition": exchange; industry; maximum quality score; minimum/maximum price; minimum 20-day average dollar volume; minimum/maximum base duration; minimum base position; minimum/maximum base depth; minimum number of resistance touches; minimum/maximum distance to resistance. Their values are fractions or multiples per section 4.4, never percent numbers.

The exact filter field names and units must be reflected in the OpenAPI schema. A filter must not exist in the API merely because the source specification mentions a metric; implement it only when the metric has a signed-off deterministic definition.

### 8.4 Response envelope for collections

Use a consistent shape:

```json
{
  "items": [],
  "page": {
    "limit": 50,
    "next_cursor": null,
    "has_more": false
  }
}
```

If an exact total count is expensive, omit it or return an explicitly named estimate. Do not imply that an approximate count is exact.

### 8.5 Sorting and filtering ownership

- Filtering/sorting stored candidates is an API query operation, not a change to the strategy's calculations.
- The frontend may manage UI state, but it must not download every candidate and filter locally.
- Strategy parameters are immutable/versioned inputs to a run; display filters are not strategy parameters.

---

## 9. Request idempotency

### 9.1 Idempotency-Key

Long-running creation endpoints (`POST /screener-runs`, `POST /backtest-runs`, and later `POST /optimization-runs`) must support an `Idempotency-Key` header.

The server stores:

- the key;
- authenticated owner/subject;
- normalized request hash;
- created resource/job IDs;
- creation timestamp and expiration/retention policy.

Rules:

- same key + same normalized payload returns the original job/run response;
- same key + different payload returns HTTP `409 Conflict`;
- different key creates a new run;
- the idempotency record and job creation must be committed atomically.

Do not use idempotency keys as a substitute for domain-level duplicate detection where that is required.

Implemented by #68 ([ADR-035](decisions/ADR-035-run-endpoints-storage.md)): the key is 1 to 255 printable ASCII characters (else `422`); records are scoped to the owner (a constant until #75) and expire after `SCREENER_IDEMPOTENCY_TTL_SECONDS` (default 24 hours), after which the key is unknown; a replay returns the original `job_id`, `run_id`, `Location` and `created_at` with the current job `status`; the same key on the other creation endpoint is `409 IDEMPOTENCY_CONFLICT`; same-key requests are serialized by a database lock.

---

## 10. Standard error contract

### 10.1 Format

Use RFC 9457 Problem Details with `Content-Type: application/problem+json`.

Example:

```json
{
  "type": "about:blank",
  "title": "Invalid request",
  "status": 422,
  "detail": "The requested snapshot is unavailable.",
  "instance": "/api/v1/backtest-runs",
  "code": "SNAPSHOT_NOT_FOUND",
  "request_id": "req_01J..."
}
```

For field validation errors, include a safe `errors` array with field paths and machine-readable validation codes. Do not expose Pydantic internals or Python exception text directly.

### 10.2 HTTP status codes

| Status | Meaning |
|---|---|
| 200 | Successful read/update with response body |
| 201 | Synchronous resource created, if such endpoint is added |
| 202 | Asynchronous job accepted |
| 204 | Successful operation with no response body |
| 400 | Malformed request or invalid query syntax |
| 401 | Missing/invalid authentication |
| 403 | Authenticated but not authorized |
| 404 | Resource not found |
| 409 | State conflict or idempotency-key conflict |
| 422 | Valid JSON but invalid field values/combination |
| 429 | Rate/concurrency limit reached |
| 500 | Unexpected internal error |
| 503 | Required service/data temporarily unavailable |

### 10.3 Stable error codes

This is the target list. The code enum in `src/screener/api/errors.py` holds `BAD_REQUEST`, `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `VALIDATION_ERROR`, `INTERNAL_ERROR` and, since #68, `RESOURCE_NOT_FOUND`, `SNAPSHOT_NOT_FOUND`, `SNAPSHOT_INVALID`, `RULE_VERSION_NOT_FOUND`, `EXECUTION_MODEL_NOT_FOUND`, `RUN_HANDLER_NOT_AVAILABLE`, `IDEMPOTENCY_CONFLICT`, `JOB_NOT_CANCELLABLE`, `RUN_NOT_COMPLETED`, `INVALID_CURSOR` and `JOB_QUEUE_UNAVAILABLE` (mapping table: [ADR-035](decisions/ADR-035-run-endpoints-storage.md)). It grows with each endpoint that needs a new code. At minimum, define codes for:

- `AUTHENTICATION_REQUIRED`;
- `ACCESS_TOKEN_INVALID`;
- `ACCESS_DENIED`;
- `VALIDATION_ERROR`;
- `RESOURCE_NOT_FOUND`;
- `SNAPSHOT_NOT_FOUND`;
- `SNAPSHOT_INCOMPLETE`;
- `INSUFFICIENT_HISTORY`;
- `STALE_DATA`;
- `MISSING_BAR`;
- `PROVIDER_UNAVAILABLE`;
- `UNSUPPORTED_INSTRUMENT`;
- `RULE_VERSION_NOT_FOUND`;
- `EXECUTION_MODEL_NOT_FOUND`;
- `PIT_REQUIREMENT_NOT_MET`;
- `JOB_NOT_CANCELLABLE`;
- `JOB_QUEUE_UNAVAILABLE`;
- `IDEMPOTENCY_CONFLICT`;
- `CONCURRENCY_LIMIT_REACHED`;
- `INTERNAL_ERROR`.

### 10.4 Fail closed

- Unknown/invalid input is an error, never an empty success.
- Provider failures must be explicit.
- Incomplete data must be marked incomplete.
- No silent synthetic/mock fallback.
- A run requiring a full point-in-time universe must be rejected or explicitly downgraded only through an approved run mode; it must never be labelled fully PIT when coverage is partial.

---

## 11. Data provenance, quality, and point-in-time metadata

### 11.1 Required provenance for analytical runs

Every screener/backtest/optimization result must include or reference:

- `snapshot_id`;
- `snapshot_hash`;
- `provider_id`;
- `provider_adapter_version`;
- `universe_snapshot_id`;
- `universe_definition`;
- `rule_set_version_id` and readable `rule_version`;
- `execution_model_version_id` for backtests;
- `algorithm_commit` (Git SHA);
- `as_of_date` or backtest date range;
- `data_through`;
- `adjustment_mode`;
- `pit` (`labels` and `limitations`, see 11.2);
- `data_quality_summary`;
- relevant cost/slippage model ID.

The field shapes of the provenance block are defined in [ADR-016](decisions/ADR-016-screener-candidate-schema.md) and are not repeated here. Values should be stored when the run is created, not reconstructed later from mutable current settings.

### 11.2 PIT labels

Point-in-time status is a set of labels, not one value. The API returns `pit: {labels, limitations}` ([ADR-016](decisions/ADR-016-screener-candidate-schema.md)):

- `labels`: the domain `PitLabel` values verbatim (for example `SURVIVORSHIP_BIASED`, `GICS_HISTORICAL_UNAVAILABLE`, `PIT_COMPLETE`). Labels combine; the UI renders them from data and hard-codes nothing about PIT;
- `limitations`: array of clear limitation texts or codes.

- `status`: a summary derived from the labels for display (#68, [ADR-035](decisions/ADR-035-run-endpoints-storage.md)): `unverified` when the labels are unknown, `survivorship_biased` when `SURVIVORSHIP_BIASED` is present, `point_in_time_partial` when `PIT_PARTIAL` is present, `point_in_time_complete` only for `PIT_COMPLETE` alone with no limitation, otherwise `unverified`. The labels stay the source; `status` never replaces them.

The draft's single `pit_assessment` value as the only PIT field is not used ([ADR-034](decisions/ADR-034-api-spec-v1.md)); ADR-035 brings back its values only as the derived `pit.status` above. `current_universe_only` is not produced.

Where known, the response also carries coverage fields:

- `universe_coverage`: known counts/fractions where available;
- `delisted_instrument_coverage`: status/coverage where known;
- `historical_classification_coverage`: status/coverage where known;
- `corporate_action_coverage`: status/coverage where known.

Do not add the `PIT_COMPLETE` label merely because the data has a historical date range. The historical universe, delisted instruments, classifications, and data availability must meet the approved research standard.

### 11.3 Data quality states

Where applicable, bars/fields may have one of these states:

- `valid`;
- `missing`;
- `stale`;
- `revised`;
- `invalid`;
- `provisional`;
- `unknown`.

The absence of a value must not be converted to zero or interpolated silently. The API should return `null` plus a quality state/reason when the field is unavailable.

### 11.4 Adjustment modes

Use unambiguous values:

- `provider_native`;
- `split_adjusted`;
- `split_and_dividend_adjusted`.

These are API values. The domain `AdjustmentMode` maps `raw` to `provider_native`, `split_adjusted` to `split_adjusted` and `total_return` to `split_and_dividend_adjusted`. The mapping lives in the API layer only, in one table (`screener.api.enum_mapping`); ADR-035 amends ADR-034 on `total_return` as the groomed #68 requires.

Do not use `total_return` as a generic synonym for an adjusted OHLC series. Total-return performance is a return-calculation convention and must be documented separately from the price-series adjustment mode.

The stock pre-breakout screener's technical analysis uses split-adjusted OHLC without dividend adjustment, while dividends are considered separately in investor return accounting. The API must preserve that distinction.

### 11.5 Synthetic data

Synthetic fixtures/test data must be explicitly marked:

```json
{
  "data_kind": "synthetic",
  "synthetic": true
}
```

Real market data uses `data_kind: "market"` and `synthetic: false` where the field is required. Synthetic results must never be presented as real historical performance evidence.

### 11.6 Reproducibility

A completed run must be reproducible from the exact same immutable input versions. If an artifact is missing or its checksum fails, return a clear integrity error rather than serving a reconstructed or silently modified result.

---

## 12. Caching and freshness

### 12.1 No extra cache service in v1

Do not add Redis solely for caching. Use HTTP caching semantics and frontend query caching where appropriate.

### 12.2 Immutable resources

Snapshot metadata and completed artifacts are immutable. They may use `ETag` based on a stable hash. The client can send `If-None-Match` and receive `304 Not Modified` where appropriate.

### 12.3 Mutable resources

Job status and latest data status are mutable. Use short/no-cache semantics and never let a stale browser cache make a running job look completed or vice versa.

### 12.4 Freshness metadata

Responses that depend on market data should expose `data_through` and snapshot identity. Do not imply data is real-time if the provider only supplies delayed or end-of-day values.

---

## 13. Logging and operational observability

Use structured JSON logs through standard Python logging. No paid monitoring platform is required for v1.

Every request log should carry:

- `request_id`;
- HTTP method and route template;
- response status;
- duration;
- authenticated subject identifier in a privacy-conscious form;
- job/run ID where applicable.

Worker logs should also carry:

- `job_id`;
- `run_id`;
- job type;
- stage;
- attempt number;
- elapsed time.

Rules:

- Never log JWTs, cookies, secrets, or provider credentials.
- Avoid logging full large request/response bodies.
- Do not log full market-data arrays.
- Return `request_id` in error responses and optionally a response header.
- Keep logs on the local server with rotation and a documented retention limit.
- Health checks must not reveal internal details to unauthorized callers.

---

## 14. OpenAPI and frontend integration

### 14.1 OpenAPI source of truth

FastAPI/Pydantic schemas are the source of truth for request and response contracts. Generate OpenAPI from the running application code; do not maintain a contradictory hand-written OpenAPI file.

Expose OpenAPI/Swagger documentation in development. In production, protect it with Cloudflare Access or disable interactive docs if not needed.

### 14.2 Contract in Git

- Export the generated OpenAPI document during CI.
- Compare it with the committed contract to detect accidental breaking changes.
- Commit intentional contract changes with the corresponding code and tests.
- Do not commit generated snapshots containing secrets, local paths, or real user credentials.

### 14.3 TypeScript types

Frontend types should be generated from the OpenAPI contract when the selected generator is approved. Any additional generator dependency must follow the project's dependency-approval rule.

Until generation is in place, keep manually authored frontend DTOs in one API module and test them against representative responses. Do not duplicate API schemas across unrelated components.

### 14.4 Client behavior

- Centralize API base URL, headers, error parsing, and request ID handling.
- Handle `401` by allowing the Cloudflare Access flow to re-authenticate; do not implement a second password system in the frontend.
- Handle `403` separately from `401`.
- Use abort/cancellation for obsolete read requests when navigating between instruments.
- Do not cancel a server-side job merely because the user navigates away from the page.
- Preserve selected filters and view state during background refreshes.
- Do not clear the last valid table/chart data during a harmless refresh; show a refreshing state instead.

---

## 15. Rate limits and resource protection

No paid API rate-limiting service is required.

Implement modest application-level controls:

- cap request body size;
- cap pagination `limit`;
- validate date-range length for expensive operations;
- limit concurrent heavy jobs;
- reject duplicate jobs through idempotency keys;
- apply a configurable limit to repeated job-creation requests;
- prevent arbitrary path/file access;
- set provider fetch concurrency and retry behavior in the data-ingestion layer, not the HTTP route.

Return HTTP `429` or `409` with a stable error code when a configured limit is reached. The limit values must be configuration, not hidden constants in route handlers.

---

## 16. Testing and acceptance criteria

The API is not complete merely because endpoints return JSON. The following tests are release requirements.

### 16.1 Contract tests

- Every endpoint has a documented method, path, request schema, response schema, and status codes.
- OpenAPI generation succeeds.
- The committed OpenAPI contract matches the implementation.
- Invalid request fields produce stable `application/problem+json` responses.
- Unknown fields are rejected or handled according to one documented Pydantic policy; behavior must be consistent.

### 16.2 Security tests

- Missing Access JWT is rejected.
- Invalid signature is rejected.
- Wrong issuer is rejected.
- Wrong audience is rejected.
- Expired token is rejected.
- Not-yet-valid token is rejected when `nbf` is present.
- Unknown signing key triggers one JWKS refresh and then fails closed if still unknown.
- Unauthorized users cannot access protected resources.
- CORS permits only configured origins.
- Secrets and JWTs never appear in logs or API errors.

### 16.3 Job tests

- A POST creates a job and returns `202` without waiting for computation.
- Repeated requests with the same idempotency key and payload return the same job/run.
- Same idempotency key with a different payload returns `409`.
- Two workers cannot claim the same active lease concurrently.
- Worker restart does not leave a job permanently `running`.
- Stale-job recovery respects lease/heartbeat timeout.
- Cancellation transitions correctly and does not publish partial results as successful.
- Terminal jobs are no longer polled continuously by the frontend.
- A long job does not block health/status/read endpoints.

### 16.4 Data/provenance tests

- Every analytical run references a known immutable snapshot.
- Every run references an immutable rule version.
- Backtests reference an execution model version.
- PIT labels are present and limitations are preserved.
- Missing/stale/invalid values do not become zero.
- Adjustment mode is explicit and cannot be mixed silently.
- Session dates remain exchange-local dates.
- Synthetic data is explicitly labelled.
- Same snapshot + same rule/execution versions + same parameters produces reproducible output within the approved deterministic tolerance.

### 16.5 Pagination and chart tests

- Candidate/trade results are paginated server-side.
- Sorting is deterministic, including tie-breakers.
- Cursor cannot be reused with a different filter/sort context.
- Bars returned for a chart belong to the requested snapshot.
- Overlays belong to the same candidate/trade context and snapshot.
- Swing confirmation date is distinct from the central candle date.
- No overlay is exposed before its information-availability date.

### 16.6 Operational tests

- API starts and serves health/read-only requests when the worker is stopped, while readiness reports worker degradation.
- Database unavailability produces a safe `503`/not-ready response.
- Worker and API can be rebuilt/restarted independently.
- Large artifacts are stored outside the container image and survive container replacement.
- Logs include request/job IDs and exclude secrets.

---

## 17. Implementation phases

### Phase A — API foundation (partly done by #65)

- Apply the `/api/v1` catalogue of section 6 without aliases (section 4.1). Done in #65.
- Set up FastAPI, Pydantic schemas, error handling, request IDs, CORS (done in #65) and Cloudflare Access JWT verification (planned, #75).
- Add health (done in #65) and data-status endpoints (planned, #158).
- Generate OpenAPI (done in #65).

### Phase B — durable jobs (done by #66 and #67)

- Create PostgreSQL job/run tables and migrations.
- Implement the worker process and claim/lease/heartbeat behavior.
- Implement idempotent job creation, status polling, retries, and cancellation.
- Add tests for restart recovery and duplicate prevention.

### Phase C — screener and backtest API (done by #68)

- Implement screener run creation and candidate queries.
- Implement backtest run creation, summaries, and trades.
- Attach required snapshot, PIT, algorithm, and rule provenance.

### Phase D — chart/data endpoints (planned, #158)

- Implement snapshot metadata, instrument bars, and overlays.
- Verify exact data alignment with historical runs.
- Implement cursor pagination and conditional caching.

### Phase E — frontend integration and hardening (planned, after #71 and #75)

- Generate/validate TypeScript API types from OpenAPI if approved.
- Integrate job polling and error handling.
- Test Cloudflare Access + cross-origin browser access.
- Run full API, security, and recovery test suites.

Optimization endpoints are implemented when the Optimization Lab phase is ready; they must reuse the same job mechanism and provenance model.

---

## 18. Decisions and unresolved items

The coding agent must not silently invent answers to these items. Resolve them against existing tasks/specifications and record decisions in the project's decision log.

1. **Task 68 endpoint paths:** resolved. Task 68 fixes no paths; the `/api/v1` catalogue in section 6 applies without aliases ([ADR-034](decisions/ADR-034-api-spec-v1.md)).
2. **Task 66 application services:** resolved by #66 (`src/screener/services`; routes call these services rather than domain internals directly).
3. **Task 75 Cloudflare Access:** open, resolved by #75. Confirm actual Access team domain, audience, JWT claims, allowed users, and browser CORS behavior using a real deployment token.
4. **Canonical instrument ID:** open, resolved by #156. Choose/confirm the stable identifier strategy, including ticker changes and ticker reuse. Until then `instrument_id` equals the ticker string (ADR-016).
5. **Rule version registry:** open, resolved by #157. Confirm how immutable `rule_set_version_id` values are created and exposed.
6. **Execution model registry:** open, resolved by #157. Confirm immutable execution model versioning and approved cost/slippage presets.
7. **PIT policy:** open. Define when the `PIT_COMPLETE` label can be awarded; until approved, leave it out and return the labels that describe the missing coverage (ADR-016, section 11.2).
8. **Snapshot artifact format:** agree on manifest fields, checksum scheme, and local artifact directory layout with the data specification. Snapshot endpoints: #158.
9. **Job retention:** choose retention periods for successful, failed, and cancelled jobs; large artifacts may have a separate retention policy. Cleanup of finished jobs is follow-up #259.
10. **Worker heartbeat/lease timeout:** ADR-033 sets defaults (lease 120 s, heartbeat 30 s); tune them from measured job duration and deployment behavior.
11. **Retry policy:** ADR-033 sets the transient categories and `max_attempts` 3; revisit when real handlers exist.
12. **Cost model:** define whether a no-cost research run is allowed and how commissions/slippage are represented.
13. **Optimization API:** finalize request/response schema only when experiment parameter schemas and trial retention are approved.
14. **Data-provider rights:** verify terms for storing, displaying, and exposing provider-derived data within the private application.

---

## 19. Official technical references

Use official documentation and verify the current version when implementing:

- FastAPI: <https://fastapi.tiangolo.com/>
- FastAPI response models: <https://fastapi.tiangolo.com/tutorial/response-model/>
- Pydantic: <https://docs.pydantic.dev/>
- PostgreSQL row locking / `SKIP LOCKED`: <https://www.postgresql.org/docs/current/sql-select.html>
- PostgreSQL transactions: <https://www.postgresql.org/docs/current/tutorial-transactions.html>
- RFC 9457 Problem Details: <https://www.rfc-editor.org/rfc/rfc9457.html>
- OpenAPI Specification: <https://spec.openapis.org/oas/latest.html>
- Cloudflare Access JWT validation: <https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/>
- Cloudflare Tunnel: <https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/>
- GitHub Container Registry: <https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry>

---

## 20. Summary of binding decisions

1. Keep a modular monolith; do not introduce microservices.
2. FastAPI is a thin HTTP adapter over application services and domain code.
3. Long-running operations always run as durable jobs in a separate worker.
4. Use PostgreSQL as the initial job queue; Redis is deferred.
5. Use HTTP polling; WebSockets/SSE are deferred.
6. Protect all external API access with Cloudflare Access and verify JWTs at the backend.
7. Use explicit `/api/v1` versioning; the section 6 catalogue applies without aliases.
8. Use RFC 9457 Problem Details for API errors.
9. Use cursor pagination and allowlisted sorting/filtering for large result sets.
10. Every analytical result carries complete provenance and explicit PIT/data-quality limitations.
11. Historical chart bars and overlays must reference the exact snapshot and result context.
12. OpenAPI is generated from FastAPI/Pydantic and validated in CI.
13. No paid runtime services are required; local Docker Compose, Cloudflare free capabilities, GitHub self-hosted runner, and private GHCR form the deployment baseline.
