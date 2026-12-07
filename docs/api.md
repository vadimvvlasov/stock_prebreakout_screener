# API

Status: planned. Endpoint paths are fixed by task 68, this file records the rules they follow.

## Principles

- The API is thin: HTTP -> application services (task 66) -> domain code. Routes contain no trading formulas and import no yfinance
- Long operations run as jobs. A `POST` returns a `job_id`, nothing is computed inside the request
- Every request verifies the Cloudflare Access JWT (task 75). The tunnel alone is not authorization

## Endpoints

| Method | Path | Purpose | Status |
|---|---|---|---|
| GET | `/health` | Liveness check | planned (65) |
| POST | screener run | Start a screener job, returns `job_id` | planned (68) |
| POST | backtest run | Start a backtest job, returns `job_id` | planned (68) |
| GET | job status | Poll a job | planned (68) |
| GET | results, trades | Read finished results | planned (68) |
| GET | snapshots | List data snapshots | planned (66) |
| GET | bars and overlays | Bars of a ticker from a snapshot plus the annotations of a candidate or trade, for the chart view | planned (follow-up) |

Update the row with the real path, request and response schema when the task lands.

## Jobs

- Fields: id, type, status, params, result link, timestamps
- Statuses: `queued`, `running`, `done`, `failed`
- The client polls the status

## Errors

- One shape: `{"error": {"code": "...", "message": "..."}}`
- Status codes: 400, 401, 404, 409, 422
- Unknown or invalid input is an error, never an empty success

## Data in responses

- Every result carries `snapshot_id`, the rule version and the PIT coverage labels
- Bars state their adjustment mode (`raw`, `split_adjusted`, `total_return`) and the `synthetic` marker where it applies
- Dates are UTC ISO-8601, numbers are unformatted. Unknown values are `null`, never 0
- Overlays (base window, resistance, swing points, entry, stop, target) are computed by the backend and returned as data
- Screener run, candidate, overlay and data-status fields: [ADR-016](decisions/ADR-016-screener-candidate-schema.md)

## Versioning

- No version prefix for now. Breaking changes are written in this file
