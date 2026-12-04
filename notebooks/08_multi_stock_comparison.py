"""Multi-Stock Comparison Notebook.

This notebook provides side-by-side comparison of multiple stocks using the
complete screener system. It evaluates all mandatory filters and calculates
the comprehensive 100-point score for each ticker, displaying results in a
sortable comparison table and small multiple chart grid.

Key features:
- **Multi-ticker input**: Comma-separated list with max 10 tickers
- **Comparison table**: Shows scores for all six feature groups and total score
- **Status indicators**: Clear pass/fail status for each ticker
- **Small multiple charts**: Grid of weekly charts for visual comparison
- **Smart sorting**: Table sorted by total score (descending)

This notebook is ideal for comparing multiple candidates to identify the
strongest setup patterns.
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Multi-Stock Comparison

        Compare multiple tickers side-by-side with complete screener analysis.

        **How it works:**
        1. Enter comma-separated ticker symbols (max 10)
        2. Each ticker is evaluated against all five mandatory filters
        3. Scores are calculated across six feature groups (100 points total)
        4. Results are displayed in a comparison table sorted by total score
        5. Weekly charts are shown in a small multiple grid for visual comparison

        **Score Groups (100 points total):**
        - Relative Strength (30 pts): Outperformance + RS line
        - Base Structure (25 pts): Depth + rising lows + resistance
        - Price Position (15 pts): Position in base range
        - Volume (15 pts): Up/down volume ratio
        - Volatility (10 pts): ATR contraction
        - Resilience (5 pts): Corrections performance

        **Status Indicators:**
        - ✅ **Pass**: All mandatory filters passed
        - ❌ **Failed**: One or more filters failed (score = 0)
        - ⚠️ **Partial**: Some features could not be calculated
        """
    )


@app.cell
def _():
    """Import required modules."""
    import sys
    from datetime import date, timedelta
    from pathlib import Path

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    # Setup path
    project_root = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    # Import helpers
    from helpers import (
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )

    return (
        date,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        np,
        pd,
        plt,
        timedelta,
        validate_ticker,
    )


@app.cell
def _(get_demo_ticker_suggestions, mo):
    """Create ticker input widget with max 10 warning."""
    ticker_list_input = mo.ui.text(
        value="NVDA,AAPL,MSFT,TSLA,GOOGL,ETH-USD,BTC-USD",
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label="Ticker Symbols (comma-separated, max 10)",
    )

    mo.md(f"**Enter Tickers:** {ticker_list_input}")
    return (ticker_list_input,)


@app.cell
def _(ticker_list_input, validate_ticker):
    """Parse and validate ticker list."""
    raw_input = ticker_list_input.value.strip()

    if not raw_input:
        ticker_list = []
        ticker_validation_errors = ["No tickers entered"]
    else:
        # Split by comma and clean up
        ticker_list = [t.strip().upper() for t in raw_input.split(",") if t.strip()]

        # Cap at 10 tickers
        ticker_list = ticker_list[:10]

        # Validate each ticker
        ticker_validation_errors = []
        for _t in ticker_list:
            error = validate_ticker(_t)
            if error:
                ticker_validation_errors.append(f"{_t}: {error}")
    return ticker_list, ticker_validation_errors


@app.cell
def _(mo, ticker_list, ticker_list_input):
    """Show warning if more than 10 tickers requested."""
    _msg = None

    # Count original tickers before capping
    _raw = ticker_list_input.value.strip()
    if _raw:
        _original_count = len([t for t in _raw.split(",") if t.strip()])
        if _original_count > 10:
            _msg = mo.callout(
                f"⚠️ Ticker limit exceeded: requested {_original_count}, showing first 10",
                kind="warn",
            )
        elif len(ticker_list) > 0:
            _msg = mo.callout(
                f"Analyzing {len(ticker_list)} ticker{'s' if len(ticker_list) > 1 else ''}",
                kind="info",
            )

    return (_msg,)


@app.cell
def _(mo, ticker_validation_errors):
    """Show validation errors."""
    _msg = None

    if ticker_validation_errors:
        _msg = mo.callout(
            "Validation errors:\n"
            + "\n".join(f"- {e}" for e in ticker_validation_errors),
            kind="danger",
        )

    return (_msg,)


@app.cell
def _(
    date,
    load_ticker_data,
    ticker_list,
    ticker_validation_errors,
    timedelta,
):
    """Load data for all tickers."""
    ticker_data_map = {}

    if not ticker_validation_errors and ticker_list:
        _end = date.today()
        _start = _end - timedelta(days=3 * 365)  # 3 years

        for _t in ticker_list:
            try:
                _d = load_ticker_data(_t, _start, _end)
                ticker_data_map[_t] = _d
            except (ImportError, ValueError, FileNotFoundError) as _e:
                # Skip tickers that fail to load
                print(f"Error loading {_t}: {_e}")
                ticker_data_map[_t] = None
    return (ticker_data_map,)


@app.cell
def _(mo, ticker_data_map):
    """Show synthetic data warning if any ticker uses synthetic data."""
    _msg = None

    _synthetic = [
        _t
        for _t, _d in ticker_data_map.items()
        if _d is not None and _d.attrs.get("synthetic", False)
    ]

    if _synthetic:
        _msg = mo.callout(
            f"Using synthetic data for: {', '.join(_synthetic)}",
            kind="warn",
        )

    return (_msg,)


@app.cell
def _(ticker_data_map):
    """Resample all tickers to weekly data."""
    weekly_data_map = {}

    for _t, _d in ticker_data_map.items():
        if _d is not None and len(_d) >= 100:
            # Resample to weekly (Friday close)
            _w = _d.resample("W-FRI").agg(
                {
                    "Open": "first",
                    "High": "max",
                    "Low": "min",
                    "Close": "last",
                    "Volume": "sum",
                }
            )
            # Remove any rows with NaN
            _w = _w.dropna()
            weekly_data_map[_t] = _w
        else:
            weekly_data_map[_t] = None
    return (weekly_data_map,)


@app.cell
def _():
    """Import all screener modules."""
    modules_available = {}

    # Filter modules
    try:
        from src.screener.filters.price_liquidity import price_liquidity_filter

        modules_available["price_liquidity"] = True
    except ImportError:
        price_liquidity_filter = None
        modules_available["price_liquidity"] = False

    try:
        from src.screener.features.prior_impulse import detect_prior_impulse

        modules_available["prior_impulse"] = True
    except ImportError:
        detect_prior_impulse = None
        modules_available["prior_impulse"] = False

    try:
        from src.screener.features.rising_lows import check_rising_lows

        modules_available["rising_lows"] = True
    except ImportError:
        check_rising_lows = None
        modules_available["rising_lows"] = False

    try:
        from src.screener.features.benchmark_outperformance import (
            benchmark_outperformance,
        )

        modules_available["benchmark_outperformance"] = True
    except ImportError:
        benchmark_outperformance = None
        modules_available["benchmark_outperformance"] = False

    try:
        from src.screener.features.relative_strength_line import relative_strength_line

        modules_available["rs_line"] = True
    except ImportError:
        relative_strength_line = None
        modules_available["rs_line"] = False

    # Feature modules
    try:
        from src.screener.features.base_windows import enumerate_base_windows

        modules_available["base_windows"] = True
    except ImportError:
        enumerate_base_windows = None
        modules_available["base_windows"] = False

    try:
        from src.screener.features.swing_points import (
            KIND_HIGH,
            KIND_LOW,
            detect_swing_points,
        )

        modules_available["swing_points"] = True
    except ImportError:
        detect_swing_points = None
        KIND_LOW = None
        KIND_HIGH = None
        modules_available["swing_points"] = False

    try:
        from src.screener.features.atr import atr

        modules_available["atr"] = True
    except ImportError:
        atr = None
        modules_available["atr"] = False

    # Score module
    try:
        from src.screener.features.score import ScoreInputs, score_candidate

        modules_available["score"] = True
    except ImportError:
        score_candidate = None
        ScoreInputs = None
        modules_available["score"] = False
    return (
        KIND_HIGH,
        KIND_LOW,
        ScoreInputs,
        atr,
        benchmark_outperformance,
        check_rising_lows,
        detect_prior_impulse,
        detect_swing_points,
        enumerate_base_windows,
        modules_available,
        price_liquidity_filter,
        relative_strength_line,
        score_candidate,
    )


@app.cell
def _(
    date,
    load_ticker_data,
    modules_available,
    ticker_validation_errors,
    timedelta,
):
    """Load benchmark data."""
    if not ticker_validation_errors and modules_available.get("rs_line", False):
        _end_bench = date.today()
        _start_bench = _end_bench - timedelta(days=3 * 365)

        spy_df = load_ticker_data("SPY", _start_bench, _end_bench)
        xlk_df = load_ticker_data("XLK", _start_bench, _end_bench)
    else:
        spy_df = None
        xlk_df = None
    return spy_df, xlk_df


@app.cell
def _(spy_df, xlk_df):
    """Resample benchmarks to weekly."""
    if spy_df is not None:
        spy_weekly = spy_df.resample("W-FRI").agg(
            {
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            }
        )
        spy_weekly = spy_weekly.dropna()
    else:
        spy_weekly = None

    if xlk_df is not None:
        xlk_weekly = xlk_df.resample("W-FRI").agg(
            {
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            }
        )
        xlk_weekly = xlk_weekly.dropna()
    else:
        xlk_weekly = None
    return spy_weekly, xlk_weekly


@app.cell
def _(
    KIND_LOW,
    ScoreInputs,
    atr,
    benchmark_outperformance,
    check_rising_lows,
    detect_prior_impulse,
    detect_swing_points,
    enumerate_base_windows,
    modules_available,
    np,
    pd,
    price_liquidity_filter,
    relative_strength_line,
    score_candidate,
    spy_weekly,
    ticker_data_map,
    ticker_validation_errors,
    weekly_data_map,
    xlk_weekly,
):
    """Evaluate all tickers and generate comparison data."""
    comparison_results = []
    chart_data = {}  # Store visualization data for charts

    if not ticker_validation_errors:
        for _ticker in ticker_data_map:
            # Initialize result dict
            _result = {
                "Ticker": _ticker,
                "RS": 0,  # Relative Strength (30 pts)
                "Base": 0,  # Base Structure (25 pts)
                "Position": 0,  # Price Position (15 pts)
                "Volume": 0,  # Volume Behavior (15 pts)
                "Volatility": 0,  # Volatility/Pullback (10 pts)
                "Resilience": 0,  # Resilience (5 pts)
                "Total Score": 0,
                "Status": "Failed",
                "Failed Filters": "",  # Track which filters failed
            }
            _failed_filters = []  # List of failed filter names

            # Check if data is available
            _ticker_df = ticker_data_map.get(_ticker)
            _weekly_df = weekly_data_map.get(_ticker)

            if _ticker_df is None or _weekly_df is None or len(_weekly_df) < 100:
                _result["Status"] = "Failed"
                _result["Failed Filters"] = "Insufficient data"
                comparison_results.append(_result)
                continue

            # Evaluate filters
            _all_passed = True

            # Filter 1: Price/Liquidity
            if modules_available.get("price_liquidity", False):
                _close_df = pd.DataFrame({"ticker": _ticker_df["Close"]})
                _volume_df = pd.DataFrame({"ticker": _ticker_df["Volume"]})
                _pl_result = price_liquidity_filter(_close_df, _volume_df)
                if len(_pl_result) > 0 and not bool(_pl_result.iloc[-1, 0]):
                    _all_passed = False
                    _failed_filters.append("Price/Liquidity")

            # Prepare arrays for feature calculation
            _high_arr = _weekly_df["High"].values.reshape(1, -1)
            _low_arr = _weekly_df["Low"].values.reshape(1, -1)
            _close_arr = _weekly_df["Close"].values.reshape(1, -1)

            # Detect base windows
            _base_start_idx = None
            _base_depth = None
            if modules_available.get("base_windows", False):
                _bases = enumerate_base_windows(_high_arr, _low_arr)
                if _bases.start_idx.size > 0:
                    # Select longest eligible base
                    _eligible_mask = _bases.eligible[0, :]
                    _eligible_indices = np.where(_eligible_mask)[0]
                    if len(_eligible_indices) > 0:
                        _selected_base_idx = _eligible_indices[-1]
                    else:
                        # Use longest valid base if no eligible
                        _valid_mask = _bases.valid[0, :]
                        _valid_indices = np.where(_valid_mask)[0]
                        _selected_base_idx = (
                            _valid_indices[-1] if len(_valid_indices) > 0 else 0
                        )

                    _base_start_idx = int(_bases.start_idx[0, _selected_base_idx])
                    _base_depth = (
                        float(_bases.depth[0, _selected_base_idx])
                        if _bases.depth[0, _selected_base_idx] > 0
                        else None
                    )

            # Filter 2: Prior Impulse
            _prior_impulse_result = None
            if _base_start_idx is not None and modules_available.get(
                "prior_impulse", False
            ):
                _prior_impulse_result = detect_prior_impulse(
                    _high_arr,
                    _low_arr,
                    _close_arr,
                    base_start=np.array([_base_start_idx]),
                    min_weeks=13,
                    max_weeks=26,
                )
                if not bool(_prior_impulse_result.qualified[0]):
                    _all_passed = False
                    _failed_filters.append("Prior Impulse")
            else:
                _all_passed = False
                _failed_filters.append("Prior Impulse (no base)")

            # Filter 3: Rising Lows
            _rising_lows_result = None
            if (
                _base_start_idx is not None
                and modules_available.get("rising_lows", False)
                and modules_available.get("swing_points", False)
                and modules_available.get("atr", False)
            ):
                _swings = detect_swing_points(_high_arr, _low_arr)
                _base_end_idx = len(_weekly_df) - 1

                _ticker_mask = _swings.ticker == 0
                _low_mask = _swings.kind == KIND_LOW
                _base_mask = (_swings.extreme_idx >= _base_start_idx) & (
                    _swings.extreme_idx <= _base_end_idx
                )
                _combined_mask = _ticker_mask & _low_mask & _base_mask

                _base_low_prices = _swings.price[_combined_mask]
                _base_low_weeks = _swings.extreme_idx[_combined_mask]

                if len(_base_low_prices) >= 3:
                    _atr_vals, _atr_pct = atr(
                        _high_arr, _low_arr, _close_arr, period=14
                    )
                    _base_atr = (
                        _atr_vals[0, _base_end_idx]
                        if np.isfinite(_atr_vals[0, _base_end_idx])
                        else None
                    )

                    _rising_lows_result = check_rising_lows(
                        _base_low_prices, _base_low_weeks, _base_atr
                    )
                    if not _rising_lows_result.passed:
                        _all_passed = False
                        _failed_filters.append("Rising Lows")
                else:
                    _all_passed = False
                    _failed_filters.append("Rising Lows (< 3 lows)")
            else:
                _all_passed = False
                _failed_filters.append("Rising Lows (data unavail)")

            # Filter 4: Benchmark Outperformance
            _outperformance_result = None
            if (
                modules_available.get("benchmark_outperformance", False)
                and spy_weekly is not None
            ):
                _common_idx = _weekly_df.index.intersection(spy_weekly.index)
                if len(_common_idx) >= 52:
                    _stock_close = _weekly_df.loc[_common_idx, "Close"].values
                    _spy_close = spy_weekly.loc[_common_idx, "Close"].values

                    _benchmark_closes = {"spy": _spy_close}
                    if xlk_weekly is not None:
                        _xlk_common = _common_idx.intersection(xlk_weekly.index)
                        if len(_xlk_common) >= 52 and len(_xlk_common) == len(
                            _common_idx
                        ):
                            _xlk_close = xlk_weekly.loc[_common_idx, "Close"].values
                            _benchmark_closes["xlk"] = _xlk_close

                    _outperformance_result = benchmark_outperformance(
                        _stock_close, _benchmark_closes, horizons=(13, 26, 52)
                    )
                    if not _outperformance_result.passed:
                        _all_passed = False
                        _failed_filters.append("Outperformance")
                else:
                    _all_passed = False
                    _failed_filters.append("Outperformance (data)")
            else:
                _all_passed = False
                _failed_filters.append("Outperformance (no SPY)")

            # Filter 5: RS Line
            _rs_line_result = None
            if (
                _base_start_idx is not None
                and modules_available.get("rs_line", False)
                and spy_weekly is not None
            ):
                _rs_common_idx = _weekly_df.index.intersection(spy_weekly.index)
                if len(_rs_common_idx) >= 52:
                    _rs_stock_close = _weekly_df.loc[_rs_common_idx, "Close"].values
                    _rs_spy_close = spy_weekly.loc[_rs_common_idx, "Close"].values

                    _rs_benchmark_closes = {"spy": _rs_spy_close}
                    if xlk_weekly is not None:
                        _rs_xlk_common = _rs_common_idx.intersection(xlk_weekly.index)
                        if len(_rs_xlk_common) >= 52 and len(_rs_xlk_common) == len(
                            _rs_common_idx
                        ):
                            _rs_xlk_close = xlk_weekly.loc[
                                _rs_common_idx, "Close"
                            ].values
                            _rs_benchmark_closes["xlk"] = _rs_xlk_close

                    _base_end_idx_rs = len(_weekly_df) - 1
                    _base_weeks = _base_end_idx_rs - _base_start_idx + 1

                    _rs_line_result = relative_strength_line(
                        stock_close=_rs_stock_close,
                        benchmark_closes=_rs_benchmark_closes,
                        base_weeks=_base_weeks,
                        tolerance=0.0,
                    )
                    if not _rs_line_result.passed:
                        _all_passed = False
                        _failed_filters.append("RS Line")
                else:
                    _all_passed = False
                    _failed_filters.append("RS Line (data)")
            else:
                _all_passed = False
                _failed_filters.append("RS Line (no base/SPY)")

            # Calculate score even if some filters failed (for diagnostic purposes)
            if modules_available.get("score", False):
                _score_inputs = ScoreInputs(
                    outperformance=_outperformance_result,
                    rs_line=_rs_line_result,
                    resistance=None,  # Not computed here
                    base_depth=_base_depth,
                    rising_lows=_rising_lows_result,
                    price_position=None,  # Not computed here
                    volume=None,  # Not computed here
                    volatility=None,  # Not computed here
                    pullback=None,  # Not computed here
                    corrections=None,  # Not computed here
                )

                _score_result = score_candidate(_score_inputs)

                # Map score groups directly from score result
                _result["RS"] = round(
                    _score_result.points.get("relative_strength", 0), 1
                )
                _result["Base"] = round(
                    _score_result.points.get("base_structure", 0), 1
                )
                _result["Position"] = round(
                    _score_result.points.get("price_position", 0), 1
                )
                _result["Volume"] = round(
                    _score_result.points.get("volume_behaviour", 0), 1
                )
                _result["Volatility"] = round(
                    _score_result.points.get("volatility_pullback", 0), 1
                )
                _result["Resilience"] = round(
                    _score_result.points.get("resilience", 0), 1
                )
                _result["Total Score"] = round(_score_result.total, 1)

                # Mark status based on whether all mandatory filters passed
                if _all_passed:
                    _result["Status"] = "✅ Pass"
                else:
                    _result["Status"] = "⚠️ Partial"
                    _result["Failed Filters"] = (
                        ", ".join(_failed_filters) if _failed_filters else "Unknown"
                    )
            else:
                _result["Status"] = "❌ Failed"
                _result["Total Score"] = 0
                _result["Failed Filters"] = (
                    ", ".join(_failed_filters) if _failed_filters else "Unknown"
                )

            # Store chart visualization data for this ticker
            chart_data[_ticker] = {
                "base_start_idx": _base_start_idx,
                "base_depth": _base_depth,
                "swings": detect_swing_points(_high_arr, _low_arr)
                if modules_available.get("swing_points", False)
                else None,
            }

            comparison_results.append(_result)
    return chart_data, comparison_results


@app.cell
def _(comparison_results, mo, pd):
    """Display comparison table sorted by total score."""
    _output = None

    if comparison_results:
        # Create DataFrame
        comparison_df = pd.DataFrame(comparison_results)

        # Sort by Total Score descending
        comparison_df = comparison_df.sort_values("Total Score", ascending=False)

        # Format status column
        def _format_status(_status):
            if _status == "Pass":
                return "✅ Pass"
            elif _status == "Failed":
                return "❌ Failed"
            else:
                return "⚠️ Partial"

        comparison_df["Status"] = comparison_df["Status"].apply(_format_status)

        # Display table
        _output = mo.ui.table(
            comparison_df,
            label="Multi-Stock Comparison (sorted by Total Score)",
        )

    return (_output,)


@app.cell
def _(mo):
    """Small multiple chart section header."""
    mo.md(
        """
        ---

        ## Weekly Charts Grid

        Visual comparison of all tickers on weekly charts.
        """
    )


@app.cell
def _(
    KIND_HIGH,
    KIND_LOW,
    chart_data,
    comparison_results,
    plt,
    ticker_data_map,
    weekly_data_map,
):
    """Create small multiple chart grid."""
    _fig = None

    if comparison_results and len(comparison_results) > 0:
        # Determine grid layout
        _n_tickers = len(comparison_results)

        if _n_tickers <= 2:
            _n_rows, _n_cols = 1, _n_tickers
        elif _n_tickers <= 4:
            _n_rows, _n_cols = 2, 2
        elif _n_tickers <= 6:
            _n_rows, _n_cols = 2, 3
        elif _n_tickers <= 9:
            _n_rows, _n_cols = 3, 3
        else:
            _n_rows, _n_cols = 2, 5

        # Create figure with subplots
        _fig, _axes = plt.subplots(_n_rows, _n_cols, figsize=(4 * _n_cols, 3 * _n_rows))

        # Flatten axes array for easier indexing
        if _n_tickers == 1:
            _axes = [_axes]
        elif _n_rows == 1 or _n_cols == 1:
            _axes = _axes.flatten()
        else:
            _axes = _axes.flatten()

        # Plot each ticker
        for _idx, _result in enumerate(comparison_results):
            if _idx >= len(_axes):
                break

            _ticker = _result["Ticker"]
            _ax = _axes[_idx]

            _weekly_df = weekly_data_map.get(_ticker)
            if _weekly_df is not None and len(_weekly_df) > 0:
                _dates = _weekly_df.index
                _highs = _weekly_df["High"].values
                _lows = _weekly_df["Low"].values
                _closes = _weekly_df["Close"].values

                # Plot OHLC as high-low lines
                for _i in range(len(_weekly_df)):
                    _ax.plot(
                        [_dates[_i], _dates[_i]],
                        [_lows[_i], _highs[_i]],
                        color="gray",
                        linewidth=0.5,
                        alpha=0.5,
                    )

                # Plot close prices
                _ax.plot(_dates, _closes, linewidth=1.5, color="blue")

                # Get chart data for this ticker
                _ticker_chart_data = chart_data.get(_ticker, {})
                _base_start_idx = _ticker_chart_data.get("base_start_idx")
                _base_depth = _ticker_chart_data.get("base_depth")
                _swings = _ticker_chart_data.get("swings")

                # Plot base window if available
                if (
                    _base_start_idx is not None
                    and _base_start_idx >= 0
                    and _base_start_idx < len(_dates)
                ):
                    _base_start_date = _dates[_base_start_idx]
                    _base_end_date = _dates[-1]
                    _ax.axvspan(
                        _base_start_date,
                        _base_end_date,
                        alpha=0.2,
                        color="gold",
                        zorder=1,
                    )

                    # Add depth annotation
                    if _base_depth is not None:
                        _mid_date = (
                            _base_start_date + (_base_end_date - _base_start_date) / 2
                        )
                        _mid_price = (
                            _highs[_base_start_idx:].max()
                            + _lows[_base_start_idx:].min()
                        ) / 2
                        _ax.annotate(
                            f"{_base_depth * 100:.1f}%",
                            xy=(_mid_date, _mid_price),
                            fontsize=7,
                            ha="center",
                            va="center",
                            bbox={
                                "boxstyle": "round,pad=0.2",
                                "facecolor": "white",
                                "alpha": 0.7,
                            },
                            zorder=4,
                        )

                # Plot swing points if available
                if _swings is not None:
                    _ticker_mask = _swings.ticker == 0

                    # Plot swing highs (red triangles down)
                    _high_mask = _swings.kind == KIND_HIGH
                    _swing_high_indices = _swings.extreme_idx[_ticker_mask & _high_mask]
                    _swing_high_prices = _swings.price[_ticker_mask & _high_mask]
                    for _sh_idx, _sh_price in zip(
                        _swing_high_indices, _swing_high_prices
                    ):
                        if 0 <= _sh_idx < len(_dates):
                            _ax.plot(
                                _dates[_sh_idx],
                                _sh_price,
                                "rv",
                                markersize=4,
                                alpha=0.6,
                            )

                    # Plot swing lows (green triangles up)
                    _low_mask = _swings.kind == KIND_LOW
                    _swing_low_indices = _swings.extreme_idx[_ticker_mask & _low_mask]
                    _swing_low_prices = _swings.price[_ticker_mask & _low_mask]
                    for _sl_idx, _sl_price in zip(
                        _swing_low_indices, _swing_low_prices
                    ):
                        if 0 <= _sl_idx < len(_dates):
                            _ax.plot(
                                _dates[_sl_idx],
                                _sl_price,
                                "g^",
                                markersize=4,
                                alpha=0.6,
                            )

                # Add title with ticker and score
                _total_score = _result["Total Score"]
                _status = (
                    _result["Status"]
                    .replace("✅ ", "")
                    .replace("❌ ", "")
                    .replace("⚠️ ", "")
                )
                _ax.set_title(
                    f"{_ticker} - Score: {_total_score} ({_status})",
                    fontsize=10,
                    fontweight="bold",
                )

                # Format
                _ax.set_xlabel("")
                _ax.set_ylabel("Price ($)", fontsize=8)
                _ax.tick_params(labelsize=7)
                _ax.grid(True, alpha=0.3)

                # Check if synthetic
                _ticker_df = ticker_data_map.get(_ticker)
                if _ticker_df is not None and _ticker_df.attrs.get("synthetic", False):
                    _ax.text(
                        0.98,
                        0.98,
                        "SYNTHETIC",
                        transform=_ax.transAxes,
                        ha="right",
                        va="top",
                        fontsize=8,
                        alpha=0.3,
                        color="red",
                        weight="bold",
                    )
            else:
                _ax.text(
                    0.5,
                    0.5,
                    f"{_ticker}\nNo Data",
                    ha="center",
                    va="center",
                    fontsize=10,
                )
                _ax.set_xticks([])
                _ax.set_yticks([])

        # Hide unused subplots
        for _idx in range(len(comparison_results), len(_axes)):
            _axes[_idx].axis("off")

        plt.tight_layout()

    return (_fig,)


@app.cell
def _(mo):
    """Footer with instructions."""
    mo.md(
        """
        ---

        **Tip:** Click on the table headers to sort by different columns. Failed tickers show a score of 0.
        """
    )


if __name__ == "__main__":
    app.run()
