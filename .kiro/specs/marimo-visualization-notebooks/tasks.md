# Implementation Plan: marimo Visualization Notebooks

## Overview

Eight interactive marimo notebooks visualize the stock pre-breakout screener system (data quality, swing points, resistance, base detection, prior impulse, RS line, full screener, multi-stock comparison). Notebooks import existing production code from `src/screener/` read-only, use synthetic data fallback when real data unavailable, and are executed with `uv run marimo edit notebooks/<name>.py`.

## Tasks

- [x] 1. Create notebooks directory structure and configuration  
  Create `notebooks/` directory. Add `notebooks/` to `.gitignore` with explanatory comment. Add marimo, matplotlib, plotly to `[dependency-groups]` dev section of `pyproject.toml` (NOT in `[project]` dependencies). Run `uv sync`. Verify `uv run marimo --version` succeeds.

- [x] 2. Build notebook helper module with data loading utilities and demo data infrastructure
  - [x] 2.1. Create core helper functions  
    Create `notebooks/helpers.py` with three functions: `load_ticker_data(ticker, start_date, end_date)` (loads from `data/<ticker>.parquet` or falls back to synthetic with `attrs['synthetic']=True`, deterministic seed `hash(ticker) % (2**32)`), `validate_ticker(ticker)` (returns `None` for valid, error message for empty/invalid), `add_synthetic_watermark(fig)` (adds "SYNTHETIC DATA" text to matplotlib figure). Import `tests.support.synthetic_ohlcv` for synthetic generation. Write unit tests in `tests/notebooks/test_helpers.py` covering real data, synthetic fallback, deterministic seed, validation edge cases, watermark rendering. Aim for 90%+ coverage.
  - [x] 2.2. Create demo data download infrastructure  
    Create `notebooks/demo_data.py` with `DEMO_TICKERS = ["NVDA", "AAPL", "MSFT", "TSLA", "GOOGL"]` and `BENCHMARK_TICKERS = ["SPY", "XLK"]`. Implement `download_demo_data(output_dir="data/", years=3, show_progress=True)` that checks if parquet files exist for demo tickers, fetches missing data using existing `src/screener/data/yfinance_adapter`, shows progress (ticker name and status), logs errors for failed tickers but continues, returns list of successfully downloaded tickers. Add `load_demo_tickers()` helper that calls `load_ticker_data()` for each demo ticker with synthetic fallback. Update `helpers.py` to use demo tickers as default selections in widgets. Write tests covering: existing data skip, download success, download failure handling, progress display.

- [x] 3. Update README with visualization notebooks documentation  
  Add "Visualization Notebooks" section to `README.md` after project overview with: installation (`uv sync`), execution command (`uv run marimo edit notebooks/<name>.py`), list of all 8 notebooks with one-line descriptions, note about synthetic data fallback.

- [x] 4. Implement data quality explorer notebook (01)  
  Create `notebooks/01_data_quality_explorer.py` as marimo notebook. Cells: (1) imports and setup, (2) `mo.ui.text()` for ticker input, (3) data loading with `helpers.load_ticker_data()`, (4) coverage metrics (first/last date, session counts), (5) bar quality status table (valid, provisional, stale, missing, revised, invalid counts), (6) corporate action timeline (splits, dividends). Import from `src/screener/data/quality.py` if available. Display `mo.callout("Using synthetic data", kind="warn")` when `df.attrs['synthetic']` is True. Test: file exists, is valid Python, imports marimo and helpers.

- [x] 5. Implement swing points demonstration notebook (02)  
  Create `notebooks/02_swing_points_demo.py`. Widgets: `mo.ui.text()` for ticker, `mo.ui.slider()` for lookback (1-10, default 5). Import `detect_swing_highs()` and `detect_swing_lows()` from `src/screener/features/swing_points`. Display weekly candlestick chart with swing highs (red scatter points) and swing lows (green scatter points), each annotated with confirmation bar number. Handle insufficient data with `mo.callout(..., kind="warn")`. Use matplotlib.

- [x] 6. Implement resistance clustering visualization notebook (03)  
  Create `notebooks/03_resistance_clustering.py`. Widgets: `mo.ui.text()` for ticker, `mo.ui.slider()` for ATR multiplier (0.5-3.0, default 1.0). Import from `src/screener/features/atr` and `src/screener/features/resistance`. Display price chart with swing highs marked and clustered resistance zones as yellow horizontal bands (`ax.axhspan()`). Show ATR value and cluster membership (which swing highs belong to which cluster). Handle no swing highs case.

- [x] 7. Implement base detection visualization notebook (04)  
  Create `notebooks/04_base_detection.py`. Widget: `mo.ui.text()` for ticker. Import from `src/screener/features/base_windows` and `src/screener/features/trend_ma`. Display weekly chart with candidate base windows (13-52 weeks) as blue shaded regions, depth percentage for each, selected base highlighted (different color), 30-week MA as gray dashed line. Handle no valid base windows case.

- [x] 8. Implement prior impulse analysis notebook (05)  
  Create `notebooks/05_prior_impulse_analysis.py`. Widget: `mo.ui.text()` for ticker. Import from `src/screener/features/prior_impulse`. When no base detected, show message "No base detected for prior impulse analysis". When base exists, display chart with 13-26 week prior impulse window (orange shaded region), percentage gain metric, pass/fail status (pass = ≥30% gain).

- [x] 9. Implement RS line analysis notebook (06)  
  Create `notebooks/06_rs_line_analysis.py`. Widgets: `mo.ui.text()` for ticker, `mo.ui.dropdown()` for benchmark (at least SPY). Import from `src/screener/features/relative_strength_line`. Display two-panel chart: ticker price (top), RS line with 10-week MA (bottom). Show metrics: RS slope (degrees), distance from 52-week high (%), pass/fail for RS filter criteria. Handle missing benchmark data.

- [x] 10. Implement full screener demonstration notebook (07)  
  Create `notebooks/07_full_screener_demo.py`. Widget: `mo.ui.text()` for ticker. Import from `src/screener/filters/` and `src/screener/features/score`. Evaluate all five filters (price/liquidity, prior impulse, rising lows, benchmark outperformance, RS line). Display: (1) filter results table (Filter Name, Pass/Fail, Reason), (2) score breakdown table (Feature Group, Points, Max Points, Total out of 100), (3) annotated weekly chart with base window (shaded), resistance level (horizontal line), swing lows (green points), RS indicator. When filter fails, show which criterion failed.

- [x] 11. Implement multi-stock comparison notebook (08)  
  Create `notebooks/08_multi_stock_comparison.py`. Widget: `mo.ui.text()` for comma-separated ticker list (max 10, show warning if exceeded). Display: (1) comparison table with columns: Ticker, Prior Impulse, Rising Lows, Base Quality, RS Line, Proximity, Volume, Total Score, Status; sorted by Total Score descending; failed tickers show score 0 with "Failed" status. (2) Small multiple chart grid (one weekly chart per ticker, 2×5 or 3×4 layout) with ticker labels. Use matplotlib subplots.

- [x] 12. Write integration tests for notebook structure  
  Create `tests/notebooks/test_notebook_execution.py`. Verify: (1) all 8 notebook files exist, (2) each notebook parses as valid Python (`ast.parse()`), (3) each imports marimo, (4) notebooks import from `src/screener/` modules, (5) notebooks import from `notebooks/helpers`. Parameterize tests over all 8 filenames. Do NOT execute notebooks (requires marimo runtime), only verify structure.

- [~] 13. Complete manual testing checklist  
  Create `notebooks/TESTING_CHECKLIST.md` with checklist for each of 8 notebooks: (1) opens without errors (`uv run marimo edit`), (2) UI widgets respond within 3 seconds, (3) works with synthetic data (no network, no `data/`), (4) invalid inputs show user-friendly errors, (5) charts display correct data with labels/colors, (6) synthetic warning appears when applicable. Execute each item manually, document pass/fail/notes. All notebooks must pass execution, UI responsiveness, and synthetic data tests.

- [~] 14. Verify ruff linting compliance  
  Run `uv run ruff check notebooks/` and fix errors. Update `notebooks/helpers.py` and all 8 notebooks to pass ruff. Fix: unused imports, line length violations, import order. Exit status must be 0.

## Task Dependency Graph

```json
{
  "waves": [
    {
      "id": 0,
      "tasks": ["1"],
      "description": "Directory setup and configuration"
    },
    {
      "id": 1,
      "tasks": ["2.1", "2.2", "3"],
      "description": "Helper module, demo data infrastructure, and documentation"
    },
    {
      "id": 2,
      "tasks": ["4", "5", "6", "7", "8", "9", "10", "11"],
      "description": "Implement all 8 notebooks (parallelizable)"
    },
    {
      "id": 3,
      "tasks": ["12", "13", "14"],
      "description": "Testing and validation"
    }
  ]
}
```

**Critical path**: 1 → 2.1, 2.2 → (4-11 parallel) → 12, 13, 14  
**Parallelizable**: Tasks 2.1, 2.2, and 3 can run in parallel (all in wave 1). Tasks 4-11 (all notebook implementations) after Tasks 2.1 and 2.2 complete

## Notes

**Completion criteria**: All 14 tasks complete (including subtasks 2.1 and 2.2), all 8 notebooks execute successfully with demo data as default selection, automated tests pass, ruff passes, manual checklist 100% complete, README updated, git status clean (notebooks excluded).

**Demo data setup**: Task 2.2 creates infrastructure to download 5 demo tickers (NVDA, AAPL, MSFT, TSLA, GOOGL) and 2 benchmarks (SPY, XLK) with 3 years of history. Notebooks use demo tickers as default widget selections. Download happens on first notebook run if data missing, using existing yfinance adapter, with progress display and error handling.

**Synthetic data**: All notebooks use `helpers.load_ticker_data()` which checks for real parquet first, falls back to synthetic with deterministic seed per ticker. Synthetic data always marked with `attrs['synthetic']=True` and notebooks display warning callout.

**Marimo reactivity**: Widgets have `.value` property that triggers automatic cell re-execution when changed. No callbacks needed.

**Testing scope**: Helper functions get unit tests with 90%+ coverage. Notebooks get integration tests (structure/imports only, no execution). Manual testing required for visual correctness.

**SOLID compliance**: Helper functions are pure (no side effects), single responsibility (each function does one thing), testable (explicit inputs/outputs). Notebooks do not import into screener codebase (one-way dependency).

**Performance targets**: Notebooks open <10 seconds, widget changes update <3 seconds, long computations show progress indicators. Load only required date ranges (default: last 2 years), use `cache="memory"` for expensive cells.

**Error handling strategy**: Validate inputs before processing, display user-friendly messages via `mo.callout()`, handle missing data gracefully with synthetic fallback, never show Python stack traces for expected errors.
