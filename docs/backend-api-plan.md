# Backend API implementation plan

Status: reference only. Decisions approved by the user on 2026-12-02, work not started. Execution order follows the GitHub backlog (`docs/process.md`: lowest-numbered open issue first), so backend work begins at task 65 after tasks 41-64 are done; do not start it earlier unless the user reprioritizes. Source contract: new `api.md` v1.0-draft (kept in `~/Downloads/api.md`, to be copied over `docs/api.md` in step 0).

## Approved decisions

1. Dependencies: `fastapi`, `uvicorn`, `psycopg[binary,pool]` (v3), `PyJWT[crypto]`, `httpx` (dev). Pydantic comes with FastAPI. Migrations: a small in-repo runner over numbered plain SQL files, no Alembic. `duckdb` is added only when Phase D needs it, with a separate approval.
2. Postgres from the start. No SQLite job store: tasks 67 and 69 merge into one Postgres schema (ADR needed, edit the task texts).
3. Layout: `src/screener/{api,services,jobs,worker,db}`, one package, one lockfile. Replaces the `backend/` package from task 65. Dependency direction `api -> services -> domain`, enforced by an import test.
4. Process: `docs/process.md` lifecycle (branch per task, PM, engineer, QA, PR).
5. Postgres tests need Docker (compose test service). Check `docker --version` before Phase B. Concurrency and recovery tests are never mocked.

## Conflicts to record in the ADR (step 0)

- `docs/api.md` is replaced: `/api/v1` prefix, 7 job statuses instead of `done`, RFC 9457 errors, `/health/live` + `/health/ready`, `session_date` vs UTC timestamps.
- Domain `AdjustmentMode` (`raw`, `split_adjusted`, `total_return`) and PIT labels (`PIT_COMPLETE`, ...) stay unchanged. The API layer maps them explicitly (`raw` -> `provider_native`; `total_return` has no API value).
- Task 68 fixes no paths, so the `/api/v1` catalogue applies without aliases.

## Risk: the research engine does not exist yet

Missing: filter pipeline, state machine, breakout rule, scores (#44-47), simulator and backtest runner (#48-52), metrics (#55), manifest (#56), rule and execution-model registries, instrument ID strategy. Mitigation, in force for all phases:

1. `RunHandler` protocol in `services` (`execute(params, ctx)`, ctx gives progress, heartbeat, cancel check). Queue, API and worker know only this interface.
2. Registries start empty. Creating a run with an unknown rule or execution model returns `422 RULE_VERSION_NOT_FOUND` / `EXECUTION_MODEL_NOT_FOUND`. No built-in default rules in the API.
3. Fake handlers live only in `tests/support`, marked `synthetic: true`. A test checks they cannot be registered in production config. A test checks an app with no handlers does not create jobs.
4. Result schemas contain only what api.md and existing features define. Fields depending on open questions (Q5, Q6, Q12-Q15) stay optional or are added after their ADR.
5. One contract test suite runs against the fake and, later, the real handler. OpenAPI export is diffed in CI.

## Sequence

| Step | Work | Depends on |
|---|---|---|
| 0 | ADR for the conflicts above, copy api.md to `docs/api.md`, edit tasks 65, 67, 68, 69 texts | approval (done) |
| 1 | Task 65: app factory, settings, request IDs, RFC 9457 errors, JSON logging, CORS, `/health/live`, `/health/ready`, OpenAPI export + contract test | step 0 |
| 2 | Task 66: services layer (`list_snapshots`, run/get services, `RunHandler` protocol, empty registries) | 65 |
| 3 | JWT part of task 75: Access JWT verification (JWKS cache, refresh once on unknown `kid`, iss/aud/exp/nbf, email allowlist), tested with locally signed tokens. Compose and `cloudflared` stay in task 75 | 65 |
| 4 | Tasks 67 + 69 merged: SQL migrations (`jobs`, runs, `idempotency_keys`), `SKIP LOCKED` queue, lease, heartbeat, retry with backoff, stale recovery, cooperative cancel, worker entrypoint, restart and concurrency tests on real Postgres | 66, Docker check |
| 5 | Task 70: Dockerfiles and Compose (postgres private network, data volume) | 69 |
| 6 | Task 68: `screener-runs`, `backtest-runs`, `jobs/{id}`, `jobs/{id}/cancel`, `Idempotency-Key`, cursor pagination, allowlisted sort/filter, provenance and PIT stored at creation. Fake handler only | 4 |
| 7 | Decision point (after step 6): take the vertical slice #45 -> #46 -> real `run_screener` handler, so the screener works end to end before the frontend. Needs ADRs for open Q12 first. Backtest handler waits for #52, #55, #56 | 6 |
| 8 | Follow-up issue: Phase D, snapshots/data status, `instruments/{id}/bars`, overlays served from stored run artifacts only. Adds `duckdb` after approval | 6, #43, #48 |
| 9 | Phase E: TypeScript types and API client, job polling, integration tests. After #71, Cloudflare Tunnel (#75) | 6, #71 |

Optimization endpoints: later, with the Optimization Lab (#60+), on the same job mechanism.

## Per-phase report (required)

What was implemented, files, architectural decisions, tests run with actual results, known limitations, remaining work.

## Open before step 4

- Confirm Docker is available (`docker --version`).
- api.md section 18 items 3-14 (Access team domain/audience, instrument ID, rule and execution registries, PIT policy, snapshot manifest layout, retention, lease timeout, retry policy, cost model, provider rights): each needs a decision record when its step is reached.

## GitHub backlog changes (2026-12-02)

- Issues #65, #66, #67, #68, #69, #70, #75 rewritten to match this plan; each has a `grooming` comment.
- New follow-ups (labels `follow-up`, `phase-4`): #155 docs/api.md replacement and ADR (step 0), #156 instrument ID ADR, #157 rule-set and execution-model registries, #158 data status, bars and overlays (Phase D).
- `docs/process.md` picks `follow-up` issues last, but #155 and #156 should be done before task 65 and #68 respectively; the user decides when to pull them forward.

## Frontend contract (2026-12-07)

The frontend lives in a separate repository, `vadimvvlasov/breakout-stock-screener` (Lovable, TanStack Start, mock services layer). A review on 2026-12-07 found that its mock computes the screen in the browser and that its states, checks, score and fields diverge from the ADRs. The fields it needs are now fixed in [ADR-016](decisions/ADR-016-screener-candidate-schema.md) (status `accepted`). What this adds to the plan:

1. Run summary with `counts_by_state`, `evaluated` and `facets.sectors` (step 6, #68). The UI reads totals from here, not from the paginated list.
2. Candidate list filters `state`, `q`, `sector`, `min_score` and the `sort_by` allowlist of ADR-016 (step 6, #68). Cursor pagination stays.
3. `candidate_state` includes `not_candidate`; every evaluated instrument is stored with its nine checks (#45, #46, step 7).
4. Candidate detail, overlays and `GET /data/status` follow ADR-016 (#68, #158). Overlays carry dates, swing points carry `extreme_date` and `confirmed_date`.
5. Unitless numbers are fractions, multiples or slopes per the ADR-016 unit table, never percent numbers. #155 must apply this when it replaces `docs/api.md`, instead of the draft's `_pct` suffix.
6. A contract test checks the OpenAPI export against ADR-016 (step 1 sets up the export, step 6 adds the candidate schemas).

Until #68, the frontend mock uses static fixtures in ADR-016 shapes, marked `data_kind: "synthetic"`.
