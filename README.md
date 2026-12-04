# Stock Pre-Breakout Screener

Weekly pre-breakout stock screener and backtest engine. See `docs/` for the
specification, architecture and process.

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync               # install dependencies
uv run pytest         # run tests
uv run ruff check     # lint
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
