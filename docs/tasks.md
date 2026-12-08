# Backlog — Stock Pre-Breakout Screener

> The tasks below are tracked as GitHub issues (issue #N = task N, labels `phase-0` to `phase-5`). The issues are the working backlog; this file is the original source text and holds the shared conventions that every issue refers to.

Sources: `stock_prebreakout_screener_spec.md` (strategy concept v0.1) and the handoff package (`01_ARCHITECTURE_HANDOFF`, `02_DATA_STRATEGY_AND_PIT`).

Conventions that apply to every task:
- Python 3.12, `uv` for dependencies (`uv sync`, `uv add`, `uv run`), `pytest`, `ruff`. Commit to git regularly.
- Zero budget: no paid services or data providers. No mock data fallback on provider failure; synthetic data only in tests and always marked `synthetic`.
- Correctness over speed: no look-ahead, no silent gap filling, unknown or invalid input never passes a mandatory filter.
- Domain logic stays free of yfinance, FastAPI and React imports. Each task ships its own tests.
- Open strategy questions (spec section 18) are not guessed. A task that touches one writes a short decision record in `docs/decisions/` with the chosen deterministic rule.

---

# Phase 0 — Foundation and decisions

## 1. Empty project with a passing test
Goal: Create a runnable empty Python project with one passing test.
Description: Initialise a `uv` project (Python 3.12, `src/` layout, package name of your choice) with `pytest` and `ruff` as dev dependencies, a `.gitignore` that excludes `data/` and `.venv`, and a README with the three commands to sync, test and lint. Add a single trivial test (for example, importing the package and asserting its version string). `uv run pytest` and `uv run ruff check` must both pass on a clean checkout.

## 2. Decision log scaffold
Goal: Create the decision-record folder and template, and record the baseline stack decisions.
Description: Add `docs/decisions/` with a short ADR template (context, decision, alternatives, consequences, status). Write ADR-001 covering the chosen stack (Pandas, NumPy, Numba only where measured, Parquet/PyArrow, DuckDB, Optuna with SQLite, own execution engine, no VectorBT or Zipline, no Polars before a benchmark). No code.

## 3. Open-questions register
Goal: Turn the 20 open technical questions from spec section 18 into a tracked register.
Description: Create `docs/decisions/open-questions.md` as a table with one row per question: id, question text, which feature or module it blocks, status (`open`, `decided`), and a link to the decision record once one exists. Seed it from spec section 18 without answering any question.

## 4. CLI entrypoint skeleton
Goal: Provide a single `screener` command with a `version` subcommand and a place for later subcommands.
Description: Add a CLI built with Typer (or argparse) and register it in `pyproject.toml` as a console script. Implement only `version` and a `--help` that lists command groups (`data`, `screen`, `backtest`) as empty placeholders. Test it with the CLI test runner.

## 5. Synthetic OHLCV generator for tests
Goal: Build a helper that produces deterministic synthetic daily OHLCV series for tests.
Description: Write a test-support module that creates daily bars from a declarative description (trend segments, flat segments, gaps, a chosen start date, a seed). Every output carries a `synthetic=True` marker in its metadata, and the helper refuses to write to any real-data path. Cover it with tests that check determinism and valid OHLC geometry.

## 6. Core domain types and enums
Goal: Define the shared vocabulary types used by all data and screener code.
Description: Create a small module with enums and dataclasses for adjustment mode (`raw`, `split_adjusted`, `total_return`), bar quality status (`valid`, `provisional`, `stale`, `missing`, `revised`, `invalid`), fetch outcome (`ok`, `failed`), candidate state (`pre_breakout`, `breakout_watch`, `confirmed_breakout`), trade outcome (`target`, `stop`, `time_exit`) and PIT coverage labels (`PIT_COMPLETE`, `PIT_PARTIAL`, `SURVIVORSHIP_BIASED`, `DATA_COVERAGE_INCOMPLETE`, `GICS_HISTORICAL_UNAVAILABLE`). Include a rule that PIT labels can be combined as a set, with a test of the combination rules you choose.

---

# Phase 1 — Free data foundation

## 7. Data provider feasibility spike
Goal: Produce `data-provider-feasibility-report.md` on what yfinance can and cannot deliver.
Description: Fetch a small diverse sample (large NYSE and NASDAQ names, a small cap, SPY, a sector ETF, a delisted or bankrupt company, a ticker rename, a split and a reverse-split stock, a dividend payer, a short-history ticker). For each, record first and last date, OHLCV completeness, split and dividend handling, behaviour on re-fetch, delisted availability, and rate-limit behaviour. The report ends with which kinds of research the data is acceptable for. Scripts go in a `spikes/` folder and no market data is committed.

## 8. Trading calendar module
Goal: Provide a function that returns NYSE trading sessions for a date range.
Description: Wrap a free calendar source (for example `pandas_market_calendars` or `exchange_calendars`) behind a small interface: `sessions(start, end)`, `is_session(date)`, `next_session(date)`, `week_sessions(week)`. Record the calendar source and version so snapshots can store it. Test holidays, half days and a year boundary.

## 9. Nasdaq Trader file parser
Goal: Parse `nasdaqlisted.txt` and `otherlisted.txt` content into a clean table.
Description: Write a pure parser that takes the raw text (tests use small fixture files), handles the pipe-delimited format and the trailing "File Creation Time" line, and returns a table with symbol, name, listing venue, ETF flag, test-issue flag and the original security-type fields. Unrecognised or malformed rows are returned in a separate "needs review" table, not dropped and not included. Do not do any network access in this task.

## 10. Nasdaq Trader downloader with provenance
Goal: Download the two symbol-directory files and store them unchanged with metadata.
Description: Fetch both files into `data/raw/nasdaq_trader/<timestamp>/` byte-for-byte. Next to each file, write a JSON sidecar with URL, `downloaded_at` in UTC, HTTP status and headers, and SHA-256. Accept an injectable HTTP client so tests do not touch the network, and fail loudly on non-200 or empty bodies.

## 11. Universe snapshot diff
Goal: Compare two parsed symbol-directory snapshots and list additions, removals and changes.
Description: Given two parsed tables from the previous task's parser, produce added, removed, renamed-or-changed (same name, different symbol, or changed venue/type fields) and unchanged counts, and write the result as a Parquet diff plus a short JSON summary. This is the building block for a membership history built from daily snapshots. Tests use hand-made small tables.

## 12. Universe eligibility policy
Goal: Decide and implement which listed instruments count as individual common stocks.
Description: Write a decision record for ADRs, dual-class shares, preferred shares, SPACs, warrants, rights, units, ETFs and test issues (spec question 19), then implement a function that classifies each parsed directory row as `include`, `exclude` or `review` with a reason string. Unknown security types go to `review` and never get included automatically. Test with one fixture row per category.

## 13. Date-dependent price and liquidity filter
Goal: Compute for each ticker and date whether price > $5 and 20-day average dollar volume ≥ $10M.
Description: Given daily close and volume arrays (ticker × date), compute the trailing 20-session average dollar volume and the filter mask, using only data up to and including each date. Windows with missing or invalid bars produce `False`, not a pass. Test the boundaries (exactly $5, exactly $10M, 19 vs 20 sessions of history).

## 14. yfinance single-ticker adapter
Goal: Fetch full daily history for one symbol and save the raw response untouched.
Description: Implement the only module allowed to import yfinance. Call it with `auto_adjust=False` and `actions=True`, store the raw frame (Open, High, Low, Close, Adj Close, Volume, Dividends, Stock Splits) as Parquet plus a sidecar with provider version and fetch time, and raise explicit errors for rate limits and empty results. Tests mock the yfinance call.

## 15. Resumable batch fetcher with fetch log
Goal: Fetch many tickers with retry, pacing, resume and a per-ticker outcome log.
Description: Build a runner that takes a list of symbols and a fetch function, retries with backoff, pauses between requests, appends a line per ticker to `fetch_log.jsonl` with `ok` or `failed` and the reason, and skips tickers already marked `ok` when restarted. A run of consecutive rate-limit errors stops the batch instead of continuing or falling back to other data. Test with a fake fetcher that fails on a script.

## 16. Corporate actions store
Goal: Persist splits and dividends as their own table.
Description: From raw fetch output, extract split ratios and dividend amounts into a normalized corporate-actions Parquet table (instrument, ex-date, type, value, source, ingested_at). Cash mergers, stock mergers, ticker changes and delistings are modelled as event types but are only filled when the source says so; nothing is guessed. Test extraction on a fixture with a forward split, a reverse split and a dividend.

## 17. Split-adjusted daily bar normalizer
Goal: Turn raw bars plus split events into split-adjusted OHLCV with no dividend adjustment.
Description: Compute split-adjusted Open, High, Low, Close and volume deterministically from raw prices and the split table, keep raw columns alongside, and tag the output with adjustment mode `split_adjusted`. `Adj Close` from the provider is never used for the technical series. Compare against a hand-computed fixture with one forward and one reverse split.

## 18. Bar-level quality checks
Goal: Flag basic bad bars in a daily series.
Description: Implement checks for duplicate timestamps, out-of-order rows, off-calendar dates, missing sessions, stale prices (unchanged OHLC with zero volume over a defined run), invalid OHLC geometry, and zero or negative volume. Each bar gets a quality status from the shared enum. Nothing is interpolated or filled. Test each check with a minimal broken series.

## 19. Jump and revision quality checks
Goal: Detect suspicious price jumps and unexpected changes between two fetches.
Description: Flag close-to-close moves above a configurable threshold and mark them as explained when a split event matches. Separately, compare two fetches of the same ticker and report bars whose values changed, marking them `revised`. Tests cover an explained split jump, an unexplained jump and a revised bar.

## 20. Quality report builder
Goal: Aggregate per-bar statuses and fetch outcomes into a quality report JSON.
Description: Produce a report with per-ticker coverage (first date, last date, expected vs present sessions), counts per quality status, the list of failed tickers with reasons (failed tickers must never be dropped), and unresolved corporate-action warnings. Write it as `quality_report.json` and make the structure stable and documented in the module docstring.

## 21. Immutable snapshot freeze with manifest
Goal: Freeze a build directory into a new snapshot with a manifest and SHA-256 checksums.
Description: Copy build outputs into `data/snapshots/<snapshot_id>/` and write `manifest.json` with snapshot id and hash, UTC creation time, provider and version, source URLs and retrieval times, universe snapshot id, adjustment modes, calendar source, normalization version, coverage, failed symbols and per-file checksums. Refuse to overwrite an existing snapshot. Test creation and the overwrite refusal.

## 22. Snapshot verify command
Goal: Verify a snapshot's files against the manifest hashes.
Description: Implement `verify(snapshot_dir)` and a CLI subcommand that recompute SHA-256 for every listed file and the snapshot hash, and report missing, extra or modified files with a non-zero exit code on any mismatch. Test by corrupting one byte in a copied fixture snapshot.

## 23. Snapshot loader to ticker × date panel
Goal: Load a verified snapshot into NumPy arrays shaped ticker × date.
Description: Read the snapshot, refuse to load if verification fails, and build arrays for open, high, low, close, volume on the session calendar with NaN for unknown values. Different adjustment modes are never mixed in one panel. Test alignment of tickers with different start dates.

## 24. Completed-only weekly bar resampler
Goal: Build weekly bars from daily bars using only completed weeks.
Description: Aggregate daily panel data to weekly open, high, low, close and volume using the trading calendar, and drop the current incomplete week. A week missing a session that the calendar says should exist is marked incomplete rather than silently becoming a full candle. Test a holiday week, a missing-session week and an in-progress week.

## 25. PIT coverage run label
Goal: Compute the PIT coverage labels for a run from its inputs.
Description: Given metadata about the universe source (current list vs reconstructed history), price coverage and classification source, return the set of labels (`SURVIVORSHIP_BIASED`, `DATA_COVERAGE_INCOMPLETE`, `GICS_HISTORICAL_UNAVAILABLE`, `PIT_PARTIAL`, `PIT_COMPLETE`). `PIT_COMPLETE` is only returned when every flag is explicitly confirmed. Table-driven tests over the combinations.

## 26. Daily universe snapshot job
Goal: Provide one command that downloads, parses, stores and diffs the Nasdaq Trader files for today.
Description: Wire the downloader, parser, eligibility policy and diff together behind `screener data universe-snapshot`, suitable for cron. It writes the raw files, the parsed Parquet and the diff versus the previous snapshot, and exits non-zero on failure. Test with the injected fake HTTP client and a temporary data directory.

## 27. Classification and GICS-ETF mapping schema
Goal: Define tables for company classification and the fixed sector/industry ETF mapping.
Description: Create schemas and loaders for `company_classification` and `gics_etf_mapping` with `valid_from`, `valid_to`, `ingested_at`, source and version columns, and a `current_only` flag for classifications that are not historical. Add a seed mapping file for the 11 GICS sector ETFs with a version string, leaving industry ETFs optional. Test that a missing industry ETF returns "unavailable" instead of an error or a guess.

---

# Phase 2 — Features, screener and backtest engine

## 28. ATR calculator
Goal: Compute Wilder ATR(14) for daily and weekly bars.
Description: Implement a NumPy function over ticker × time arrays that returns ATR and ATR% (ATR divided by close), with NaN until enough history exists. Verify against a hand-computed small example. Daily and weekly use the same function with different inputs.

## 29. Weekly swing point detector
Goal: Detect five-bar swing highs and lows with their confirmation dates.
Description: A swing high (low) is a week whose High (Low) is above (below) the two previous and two following weeks. Return the extreme week index and the confirmation index (extreme week + 2), and expose a query "swing points known as of week t" that only returns confirmed ones. Test that the last two weeks never produce a swing point.

## 30. Thirty-week moving average trend check
Goal: Compute whether price is above a rising 30-week moving average.
Description: Calculate the 30-week SMA on weekly closes, define "rising" explicitly (for example, SMA now above SMA a fixed number of weeks ago; document the choice), and return a boolean series with NaN-safe handling. Insufficient history gives `False`.

## 31. Prior impulse detector
Goal: Decide whether a 13–26 week window before a given base start qualifies as an upward impulse.
Description: For a candidate impulse window, check rising swing highs and swing lows and price above a rising 30-week MA at the window end. When several windows qualify, choose one by a deterministic rule written up in a decision record (spec question 7). Returns the chosen window and the structure metrics.

## 32. Resistance clustering
Goal: Group confirmed swing highs into a resistance level using the 1 weekly ATR rule.
Description: Write a decision record for how clustering is defined (pairwise, relative to the median, or another way; spec question 1) and implement it. The level is the median of the clustered swing highs, and the touch count is returned (minimum 2 required, 3 or more flagged as a plus). Test overlapping-cluster and single-outlier cases.

## 33. Base window enumeration and depth
Goal: Enumerate 13–52 week base windows ending at the latest completed week and compute their depth.
Description: For each window length, compute highest high, lowest low and `Depth = (HH − LL) / HH`, and mark windows that exceed 25% depth as ineligible. The function takes only weekly bars up to the decision week. Test boundary depths and the minimum and maximum lengths.

## 34. Rising swing lows check
Goal: Test whether a base has at least 3 swing lows, at least 60% positive consecutive changes and a positive regression slope.
Description: Write a decision record for how ATR tolerance applies to "equal or slightly lower" lows (spec question 2) and implement the check with a regression slope over swing-low points. Return pass/fail with the underlying numbers. Test a clean uptrend, a mixed case just at 60%, and a falling case.

## 35. Benchmark outperformance (6 and 12 months)
Goal: Compute stock-versus-benchmark returns over 6 and 12 months and the pass flag.
Description: For each available benchmark (SPY, sector ETF, industry ETF if present), compute the stock return minus the benchmark return over both horizons using a fixed definition of months in trading sessions. The pass flag requires beating every available benchmark on both horizons; the margin is returned for scoring. A missing industry ETF is reported as unavailable and does not fail the stock.

## 36. Relative strength line features
Goal: Compute log(Stock/ETF) regression slope and distance from the 52-week high of the ratio.
Description: Write a decision record for weekly vs daily values, closes vs extremes, and the slope scale and tolerance (spec questions 3 and 4). Implement per-benchmark checks: ratio within 10% of its 52-week maximum (within 5% flagged as a bonus) and slope over the base window ≥ the chosen tolerance. Test with a flat, a rising and a falling ratio.

## 37. Price position and resistance proximity
Goal: Compute `Position = (DailyClose − LowestLow) / (HighestHigh − LowestLow)` and the distance to resistance.
Description: Implement the mandatory `Position ≥ 0.75` test using the last completed daily close and base extremes from weekly data. Write a decision record for the proximity-to-resistance formula and threshold (spec question 8) and return it as a bonus feature.

## 38. Volatility contraction feature
Goal: Compare average ATR% in the first and last third of a base.
Description: Define the thirds precisely (spec question 10), handle lengths not divisible by 3, and return the contraction ratio plus a flag for a decline of at least 20%. This is a score feature only, not a filter. Test with a base that has known first-third and last-third values.

## 39. Volume behaviour features
Goal: Compute up-week versus down-week volume and volume on pullbacks relative to the stock's own average.
Description: Write a decision record defining up and down moves, pullback volume and how gaps and outlier volume are treated (spec question 9), then implement the features normalized by the stock's own average volume. These are score features only. Test on a hand-built series where the expected values are known.

## 40. Pullback depth contraction feature
Goal: Measure whether successive pullbacks inside a base get shallower.
Description: Identify pullbacks from the previous local high using confirmed swing points, compute each depth, and return a consistency measure for decreasing depths. This is a score feature only. Test on shrinking, growing and mixed pullback sequences.

## 41. Benchmark correction detection and resilience
Goal: Detect benchmark corrections and test whether the stock fell at most 80% as much.
Description: A correction starts when the benchmark weekly close is at least 7.5% below the last confirmed swing high and ends at a confirmed swing low. Write a decision record for multiple, overlapping and late-confirmed corrections (spec question 11). For each correction compute `StockDrawdown ≤ 0.8 × BenchmarkDrawdown` over the same dates, and report "not testable" when no correction occurred, with no penalty.

## 42. Best-window selection
Goal: Pick one base window per stock from all eligible 13–52 week windows.
Description: Take a list of eligible windows with their quality scores and choose the highest; write a decision record for tie-breaking and for guarding against always preferring one length (spec question 5). Store the chosen duration. Test with ties and with a single eligible window.

## 43. Base boundary freezing
Goal: Make base boundaries and resistance stable once a daily close goes above resistance.
Description: Write a decision record for the freeze moment (spec question 6) and implement the rule so that a daily close above resistance does not move the window or level used for that candidate. Test that results for a candidate computed on day t are identical when later days are appended to the data.

## 44. Score formulas and weight redistribution
Goal: Compute the 100-point score from its six groups, including missing-group redistribution.
Description: Write a decision record with the points formula inside each group (spec question 12) using initial weights 30/25/15/15/10/5. If resilience was not testable, redistribute its weight proportionally over the other groups; if the industry ETF is missing, no penalty. Return per-group points and total. Test with full and missing inputs.

## 45. Mandatory filter pipeline
Goal: Combine all mandatory filters into one pass/fail with a reason list.
Description: Evaluate liquidity and price, prior impulse, depth ≤ 25%, resistance touches ≥ 2, swing-low structure, outperformance, RS line checks, price position ≥ 0.75 and conditional correction resilience. The result lists every failed or unknown check by name, and any unknown input means fail. Test one stock per failure reason.

## 46. Candidate state machine
Goal: Assign `pre_breakout`, `breakout_watch` or `confirmed_breakout` to each candidate on each date.
Description: Pre-breakout means filters passed and the close is below resistance. Breakout watch means the last completed daily close is above resistance without weekly confirmation. Confirmed breakout needs the completed weekly confirmation (next task). Test the transitions on a synthetic series across several weeks.

## 47. Breakout confirmation rule
Goal: Confirm a breakout at week close using the ATR buffer and the volume condition.
Description: Confirmed when weekly close ≥ resistance + 0.5 weekly ATR(14) and weekly volume ≥ 1.5 × the average of the previous 10 weeks, excluding the breakout week. Only completed weeks can confirm. Test exact boundary values and an incomplete week.

## 48. Trade entry, stop and target
Goal: Compute entry, stop, R and target from a confirmed signal.
Description: Entry is the next session open; stop is `Resistance − WeeklyATR(14)` frozen at signal time; `R = Entry − Stop`; `Target = Entry + 2R`. Write a decision record for the case where the next open is at or below stop, or the gap makes risk too large (spec question 13), and keep the signal close separately. Test a normal entry, a gap-up entry and a gap through stop.

## 49. Daily trade walk-forward simulator
Goal: Simulate a trade day by day using daily OHLC until stop, target or 12 weeks.
Description: Start checks on the session after entry, treat a stop and a target in the same daily bar as stop first, and use the actual open when it gaps beyond a level. Write a decision record for order priority on gaps (spec question 14). Return the outcome (`target`, `stop`, `time_exit`), exit date and price. Test each outcome plus the same-bar collision and gap cases.

## 50. Time exit, dividends and costs
Goal: Add time-exit pricing, dividends and cost assumptions to the trade result.
Description: Write a decision record for the time-exit price (for example, close of the last session of the horizon), dividend treatment over the holding period, and commission and slippage assumptions (spec questions 13 and 15), all versioned in a config object. Compute the realized P&L and R-multiple after costs. Test with and without a dividend inside the holding window.

## 51. Corporate action handling in simulation
Goal: Define and implement how a trade reacts to splits, delistings and missing bars.
Description: Write a decision record with explicit rules for splits, cash and stock mergers, delistings and missing quotes (spec question 16) and apply them in the simulator. When the data cannot support a safe decision, the trade is flagged `unresolved` and excluded from performance metrics but counted in coverage. Test a split during a trade and a delisting during a trade.

## 52. Backtest runner
Goal: Run the screener over history and produce a trades table.
Description: For each weekly decision date, evaluate candidates using only data available at that date, generate signals, simulate trades and write `trades.parquet`. Each trade row references the snapshot id, parameter set and rule version. Use a small synthetic panel to test the full path end to end.

## 53. No-look-ahead test harness
Goal: Add a reusable test that proves results for date t do not change when later data is added or altered.
Description: Write a helper that runs a feature or screener function on data truncated at t and on the full data, then asserts identical outputs for t, and a variant that randomizes all data after t. Apply it to swing points, ATR, resistance and the screener as examples. Intended to be reused by later tasks.

## 54. Golden fixtures for base detection
Goal: Create a set of hand-checked synthetic charts with expected screener outcomes.
Description: Build at least six synthetic series (clean base, too deep, one resistance touch, falling lows, RS deteriorating, price in lower half) and save the expected pass/fail and base metrics next to each. Add a test that runs the screener and compares results. All fixtures are marked `synthetic`.

## 55. Backtest metrics
Goal: Compute the standard result metrics from a trades table.
Description: Compute counts of signals and executed trades, share reaching +2R before stop, stop rate, time-exit rate, mean and median R, holding period, P&L after costs, maximum drawdown, exposure, MFE/MAE, profit concentration by ticker, and coverage including excluded tickers. Test with a small hand-made trades table.

## 56. Experiment manifest writer
Goal: Write a manifest for each run that makes it reproducible.
Description: Save `config.json` and `manifest.json` containing strategy and rule version, Git commit SHA, snapshot id and hash, universe snapshot id, classification mapping version, parameters, execution and cost assumptions, dependency lock hash, PIT coverage labels and output file hashes. Test that identical inputs give identical output hashes.

## 57. Daily scanner command
Goal: Provide a CLI command that runs the same screener on the latest snapshot and prints candidates.
Description: `screener screen run --snapshot <id>` loads the latest completed bars, runs filters and scoring, and writes the candidate list with state and all fields from spec section 17. It must call the same engine as the backtest, not a copy. Test on a synthetic snapshot.

---

# Phase 3 — Optimization and validation

## 58. Walk-forward splitter
Goal: Generate train, validation and out-of-sample date ranges.
Description: Implement a function that produces expanding or rolling walk-forward folds and one final untouched OOS range from configured dates, with checks that ranges do not overlap. Test fold boundaries.

## 59. OOS holdout guard
Goal: Prevent optimization code from reading the final holdout period.
Description: Add a data-access wrapper that raises when a requested date range overlaps the registered OOS range unless an explicit, logged `final_evaluation=True` flag is set. Test that a normal request is blocked and the flagged request is recorded.

## 60. Optuna study scaffolding
Goal: Run a small Optuna study over screener parameters with SQLite storage.
Description: Define a search-space config file, create a study backed by SQLite, run a limited number of trials against a fixture backtest, and save the trial table, the search space and the budget with the experiment manifest. All trials are kept. Test with a trivial objective function.

## 61. Feature ablation runner
Goal: Measure the effect of removing each score feature group.
Description: Re-run the backtest metrics with one group at a time disabled or zero-weighted and output a comparison table versus baseline. Reuse precomputed features rather than recomputing them. Test on a synthetic dataset where one feature is known to matter.

## 62. Parameter sensitivity runner
Goal: Show how metrics change when one threshold is varied around its baseline.
Description: Sweep a chosen parameter over a grid with the others fixed and write a table plus a stability summary (how much the metric changes for neighbouring values). Test with a deterministic fake backtest function.

## 63. Result breakdown reports
Goal: Break metrics down by year, market regime and ticker concentration.
Description: From a trades table, produce per-year and per-month results, a simple regime split (for example, SPY above or below its 200-day average), and top-ticker contribution shares. Write a Markdown report that shows the PIT coverage labels next to the numbers. Test on a small trades table.

## 64. Reproducibility check
Goal: Verify that the same snapshot and config give identical outputs.
Description: Add a command that re-runs an experiment from its manifest and compares output hashes to the stored ones, listing any differing files or explained non-deterministic fields. Test with a deterministic synthetic run and with one deliberately altered parameter.

---

# Phase 4 — Backend

## 65. FastAPI skeleton with health check
Goal: A FastAPI app starts locally with one `uv run` command, answers `GET /api/v1/health/live` and `/api/v1/health/ready`, returns every error as RFC 9457 `application/problem+json`, and has a committed OpenAPI file that a test keeps in sync.
Description: The app lives in `src/screener/api/` (app factory, `SCREENER_*` settings, request IDs, JSON logging, CORS). Routes import only application-service interfaces, never trading formulas. Design source: `docs/backend-api-plan.md` (step 1), contract in `docs/api.md`.

## 66. Application service layer
Goal: Add a plain-Python service layer that the API and the worker call instead of domain code.
Description: `src/screener/services/` holds snapshot listing, run creation and run lookup services, a `RunHandler` protocol with a progress/heartbeat/cancel context, and empty registries for rule-set and execution-model versions. Nothing in it knows about HTTP, Postgres or a queue. Test the services directly without the API.

## 67. Job model and worker process
Goal: Run long screener and backtest jobs outside the HTTP request, in a separate worker process, on a durable PostgreSQL-backed job queue.
Description: A job can be enqueued, polled, cancelled, retried and recovered after a worker crash, with no Redis and no FastAPI BackgroundTasks. Statuses are `queued`, `running`, `retrying`, `cancel_requested`, `succeeded`, `failed`, `cancelled` (ADR-033). Tests run against a real PostgreSQL.

## 68. Screener and backtest API endpoints
Goal: Expose the run and job endpoints under `/api/v1` so a client can start a screener run or a backtest, poll the job, cancel it, and read stored results with cursor pagination.
Description: Add endpoints to create a screener run or a backtest (returning a `job_id`), poll status, cancel, and fetch run summaries, candidates and trades, with request and response schemas. Creation only records the request; nothing is computed in the request. Test with a fake handler, never a real strategy. Paths follow the `/api/v1` catalogue in `docs/api.md`.

## 69. PostgreSQL schema and migrations
Goal: Define the PostgreSQL schema and a migration runner for application metadata.
Description: PostgreSQL is the metadata store from the start; there is nothing to migrate from. Add numbered plain SQL migration files and a small in-repo runner (no Alembic) with a schema-version table. Tables: jobs, screener runs, backtest runs, idempotency keys (owner, key, normalized request hash, created ids, expiry), strategy profiles with versions, artifact links with checksums, audit events. Job columns follow task 67. Large time series stay in Parquet. Test migrations against a throwaway PostgreSQL instance (compose test service); the tests are skipped locally if Docker is unavailable but are required in CI.

## 70. Backend Dockerfile and Compose
Goal: Package the API and worker as containers with a Compose file.
Description: Write Dockerfiles for `api` and `worker`, and a Compose file with `postgres` that mounts the data directory as a volume (data is not in the image). API, worker and PostgreSQL share a private Docker network; PostgreSQL and the worker are not published to the host. Add a compose service for throwaway test PostgreSQL. API and worker can be rebuilt and restarted independently, and the API still serves health and read requests with the worker stopped (readiness reports the worker as degraded). Provide a smoke test that starts the stack and calls `/api/v1/health/live` and `/api/v1/health/ready`.

---

# Phase 5 — Frontend and deployment

## 71. Frontend skeleton
Goal: Create an empty React + TypeScript + Vite app with one passing test.
Description: Add `frontend/` with Vite, TypeScript, a test runner (Vitest) and a trivial component test, plus a typed API client stub. No trading logic lives in the frontend.

## 72. Candidates table page
Goal: Show the daily candidate list from the API.
Description: Build a page that fetches the latest screener results and renders a sortable table with ticker, state, score, base duration, resistance, position and PIT coverage labels. Use mocked API responses in tests. The UI does not recompute any signal.

## 73. Backtest results page
Goal: Show a backtest run's metrics and trades.
Description: Add a page that starts a run, polls the job status, then shows metrics, a trades table and the run manifest including PIT labels. Test the loading, failure and success states with mocked responses.

## 74. Cloudflare static deployment
Goal: Deploy the built frontend to Cloudflare Workers Static Assets.
Description: Add the Wrangler configuration and a documented deploy command that publishes the Vite build output. Check the current free-tier terms first and note them in the docs. No backend connection is needed in this task.

## 75. Tunnel and Access protection
Goal: Make the local API reachable only through Cloudflare Tunnel with Access authentication.
Description: Add the `cloudflared` service and configuration to Compose. The API verifies the Cloudflare Access JWT (`Cf-Access-Jwt-Assertion`) on every protected route: signature against the Access JWKS (cached, refreshed once on an unknown `kid`, then fail closed), expected `iss` and `aud`, `exp`, `nbf` when present, an explicitly allowed algorithm, plus an optional email allowlist. Configuration comes from `CLOUDFLARE_ACCESS_TEAM_DOMAIN`, `CLOUDFLARE_ACCESS_AUD`, `CLOUDFLARE_ACCESS_JWKS_URL`, `ALLOWED_USER_EMAILS`. Never log the JWT. Decide explicitly whether the health endpoints are exempt (internal Docker healthcheck only) and record it. Document the setup steps and verify real token claims during deployment. Test with locally signed tokens: missing, bad signature, wrong issuer, wrong audience, expired, not yet valid, unknown key, allowlist denial. Dependency `PyJWT[crypto]` is approved for this task; the JWT verification module may land earlier together with task 65 if the PM splits it.

## 76. CI pipeline
Goal: Run tests and lint on every push and pull request.
Description: Add a GitHub Actions workflow that runs `uv sync`, `ruff`, `pytest` for the Python code and the frontend tests, with minimal permissions. It must not run untrusted pull request code on a self-hosted runner with secrets.

## 77. Image build and GHCR publish
Goal: Build container images and push them to private GHCR on main.
Description: Add a workflow job that builds the `api` and `worker` images, tags them with the commit SHA and release version, and pushes with `GITHUB_TOKEN` package permissions. No market data or secrets in images. Check the current GHCR free terms before enabling.

## 78. Deploy and rollback
Goal: Deploy a tagged image set to the local server with health check and rollback.
Description: Add a self-hosted runner workflow that pulls the tagged images with a read-only token, runs Compose, checks `/health`, and on failure restores the previously recorded tags. Write the runner isolation and secrets rules in the docs.
