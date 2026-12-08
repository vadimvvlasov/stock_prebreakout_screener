# Stock Pre-Breakout Screener

Weekly pre-breakout stock screener and backtest engine. See `docs/` for the
specification, architecture and process.

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync               # install dependencies
uv run pytest         # run tests
uv run ruff check     # lint
```

## API

FastAPI app under `src/screener/api/`.

```bash
uv run screener-api                  # serve on 127.0.0.1:8000
curl localhost:8000/api/v1/health/live
uv run screener-api export-openapi   # regenerate docs/openapi.json
```

Settings come from environment variables: `SCREENER_HOST`, `SCREENER_PORT`,
`SCREENER_LOG_LEVEL`, `SCREENER_CORS_ORIGINS` (comma-separated; empty means no
origin is allowed). An invalid value stops startup with a message naming the
variable. Errors are `application/problem+json` (RFC 9457).

Do not expose the app beyond localhost until Cloudflare Access verification
(#75) is in place: the health routes are unauthenticated.

## Docker

`compose.yaml` runs PostgreSQL 16, a one-shot `migrate` job, the API and the
worker on a private network. Only the API publishes a port, bound to
`127.0.0.1`. Needs Docker with Compose v2.

First start:

```bash
cp .env.example .env        # then set POSTGRES_PASSWORD and the password in SCREENER_DATABASE_URL
export SCREENER_ALGORITHM_COMMIT=$(git rev-parse HEAD)   # optional, build provenance
docker compose up -d --build
docker compose ps           # postgres, api, worker healthy; migrate exited 0
curl localhost:8000/api/v1/health/live
```

`.env` is git-ignored; Compose refuses to start when the password or database
URL is unset. The database URL must use the service name `postgres` as host.

`/api/v1/health/ready` reports `database` and `worker`. With the worker
stopped, `worker` becomes `degraded` (overall `degraded`, still HTTP 200) after
`SCREENER_WORKER_STALE_AFTER_SECONDS` (default 30); `/health/live` and read
endpoints keep working. `SCREENER_HEALTH_PROBE_TIMEOUT_SECONDS` (default 3)
bounds the database probe.

Rebuild and restart one service without touching the others:

```bash
docker compose build worker && docker compose up -d --no-deps worker
docker compose build api    && docker compose up -d --no-deps api
```

Where data lives:

- `SCREENER_DATA_DIR` (default `./data`) on the host is bind-mounted at `/data`
  in the worker, and `snapshots/` read-only in the API. Data is never baked
  into an image (`.dockerignore`).
- PostgreSQL data is the named volume `screener_pgdata`. It survives
  `docker compose down`; only `docker compose down -v` removes it.

Test database (not started by a plain `up`; needs `.env` present because
Compose validates the whole file):

```bash
docker compose -p screener-test-a --profile test up -d postgres-test
port=$(docker compose -p screener-test-a port postgres-test 5432 | sed 's/.*://')
export SCREENER_TEST_DATABASE_URL=postgresql://test:test@127.0.0.1:$port/test
docker compose -p screener-test-a --profile test down      # tmpfs, nothing to clean
```

The port is ephemeral and the project name is yours, so parallel runs with
different names do not collide.

Smoke test (own project name, temporary data dir, own env file; builds the
images, checks `/health/live` and `/health/ready`, tears down including
volumes, prints `docker compose logs` on failure):

```bash
scripts/smoke_compose.sh
SMOKE_TIMEOUT_SECONDS=60 scripts/smoke_compose.sh
```

## Visualization Notebooks

Interactive [marimo](https://marimo.io) notebooks for exploring screener features:

```bash
# Install dev dependencies (includes marimo)
uv sync

# Open a notebook
uv run marimo edit notebooks/<name>.py
```

**Available notebooks:**
1. `01_data_quality_explorer.py` - Data quality metrics and coverage
2. `02_swing_points_demo.py` - Swing high/low detection visualization
3. `03_resistance_clustering.py` - Resistance zone clustering
4. `04_base_detection.py` - Base window identification
5. `05_prior_impulse_analysis.py` - Prior impulse calculation
6. `06_rs_line_analysis.py` - Relative strength line analysis
7. `07_full_screener_demo.py` - Full run on one ticker: 9 mandatory checks, 6-group score, candidate state
8. `08_multi_stock_comparison.py` - Same run for up to 10 tickers, candidates first

**Data**: Open `01_data_quality_explorer.py` first. On first run it downloads real
daily bars (yfinance) for the demo tickers and SPY/XLK into `data/`; the
"Refresh real data" button re-downloads them. The other notebooks read that
cache and fall back to clearly marked synthetic data for any missing ticker.
Set `SCREENER_NOTEBOOKS_OFFLINE=1` to forbid downloads (tests do this).
