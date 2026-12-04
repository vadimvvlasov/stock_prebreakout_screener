"""Full Screener Demonstration Notebook.

This notebook provides a complete demonstration of the stock pre-breakout
screener system. It evaluates all five mandatory filters and computes the
comprehensive 100-point score across six feature groups.

Key components:
- **Five Filters**: Price/liquidity, prior impulse, rising lows, benchmark outperformance, RS line
- **Score Breakdown**: Six feature groups with individual points and total out of 100
- **Visual Analysis**: Annotated weekly chart showing key technical features
- **Filter Diagnostics**: Clear pass/fail status with detailed reasons for each filter

This is the most comprehensive notebook, bringing together all screener
components to evaluate a single ticker.
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Full Screener Demonstration

        Complete analysis of a stock using all filters and scoring features.

        **Five Mandatory Filters:**
        1. **Price/Liquidity**: Minimum price (\\$5) and trading volume (\\$10M avg)
        2. **Prior Impulse**: Strong upward move (≥30% gain) in 13-26 weeks before base
        3. **Rising Lows**: Pattern of higher swing lows within the base
        4. **Benchmark Outperformance**: Outperforms market/sector over multiple horizons
        5. **RS Line**: Relative strength near 52-week high with positive slope

        **Six Score Groups (100 points total):**
        - Relative Strength (30 pts): Outperformance + RS line
        - Base Structure (25 pts): Depth + rising lows + resistance
        - Price Position (15 pts): Position in base range
        - Volume (15 pts): Up/down volume ratio
        - Volatility (10 pts): ATR contraction
        - Resilience (5 pts): Corrections performance

        **Output:**
        - Filter results table (pass/fail with reasons)
        - Score breakdown table (points per group)
        - Annotated weekly chart with key features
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
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )

    return (
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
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
def _(DEFAULT_DEMO_TICKER, get_demo_ticker_suggestions, mo):
    """Create ticker input widget."""
    ticker_input = mo.ui.text(
        value=DEFAULT_DEMO_TICKER,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label="Ticker Symbol",
    )

    mo.md(f"**Enter Ticker:** {ticker_input}")
    return (ticker_input,)


@app.cell
def _(ticker_input, validate_ticker):
    """Validate ticker input."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    return ticker, validation_error


@app.cell
def _(mo, validation_error):
    """Show validation error if ticker is invalid."""
    _msg = None
    if validation_error:
        _msg = mo.callout(validation_error, kind="danger")
    _msg  # noqa: B018


@app.cell
def _(date, load_ticker_data, ticker, timedelta, validation_error):
    """Load ticker data with synthetic fallback."""
    if validation_error:
        ticker_df = None
        is_synthetic = False
    else:
        end_date = date.today()
        start_date = end_date - timedelta(days=3 * 365)  # 3 years

        ticker_df = load_ticker_data(ticker, start_date, end_date)
        is_synthetic = ticker_df.attrs.get("synthetic", False)
    return is_synthetic, ticker_df


@app.cell
def _(is_synthetic, mo):
    """Display synthetic data warning."""
    _msg = None
    if is_synthetic:
        _msg = mo.callout("Using synthetic data for demonstration", kind="warn")
    _msg  # noqa: B018


@app.cell
def _(mo, ticker_df, validation_error):
    """Check if we have enough data."""
    _msg = None
    if not validation_error and (ticker_df is None or len(ticker_df) < 100):
        _msg = mo.callout(
            "Insufficient data for screener analysis (need at least 100 bars)",
            kind="warn",
        )
    _msg  # noqa: B018


@app.cell
def _(ticker_df, validation_error):
    """Resample to weekly data."""
    if validation_error or ticker_df is None or len(ticker_df) < 100:
        weekly_df = None
    else:
        # Resample to weekly (Friday close)
        weekly_df = ticker_df.resample("W-FRI").agg(
            {
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            }
        )
        # Remove any rows with NaN
        weekly_df = weekly_df.dropna()
    return (weekly_df,)


@app.cell
def _():
    """Import filter and feature modules."""
    # Try importing all required modules
    modules_available = {}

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
        from src.screener.features.relative_strength_line import (
            relative_strength_line,
        )

        modules_available["rs_line"] = True
    except ImportError:
        relative_strength_line = None
        modules_available["rs_line"] = False

    try:
        from src.screener.features.base_windows import enumerate_base_windows

        modules_available["base_windows"] = True
    except ImportError:
        enumerate_base_windows = None
        modules_available["base_windows"] = False

    try:
        from src.screener.features.swing_points import (
            detect_swing_points,
            KIND_LOW,
            KIND_HIGH,
        )

        modules_available["swing_points"] = True
    except ImportError:
        detect_swing_points = None
        modules_available["swing_points"] = False

    try:
        from src.screener.features.atr import atr

        modules_available["atr"] = True
    except ImportError:
        atr = None
        modules_available["atr"] = False

    try:
        from src.screener.features.resistance import find_resistance

        modules_available["resistance"] = True
    except ImportError:
        find_resistance = None
        modules_available["resistance"] = False
    return (
        KIND_HIGH,
        KIND_LOW,
        atr,
        benchmark_outperformance,
        check_rising_lows,
        detect_prior_impulse,
        detect_swing_points,
        enumerate_base_windows,
        find_resistance,
        modules_available,
        price_liquidity_filter,
        relative_strength_line,
    )


@app.cell
def _(mo, modules_available):
    """Display module availability status."""
    unavailable = [k for k, v in modules_available.items() if not v]

    _msg = None
    if unavailable:
        _msg = mo.callout(
            f"Some modules unavailable: {', '.join(unavailable)}. "
            "Some filters may not be evaluated.",
            kind="warn",
        )
    _msg  # noqa: B018


@app.cell
def _(date, load_ticker_data, modules_available, timedelta, validation_error):
    """Load benchmark data for RS line and outperformance."""
    if validation_error or not modules_available.get("rs_line", False):
        spy_df = None
        xlk_df = None
    else:
        end_date_bench = date.today()
        start_date_bench = end_date_bench - timedelta(days=3 * 365)

        spy_df = load_ticker_data("SPY", start_date_bench, end_date_bench)
        xlk_df = load_ticker_data("XLK", start_date_bench, end_date_bench)
    return spy_df, xlk_df


@app.cell
def _(spy_df, validation_error, xlk_df):
    """Resample benchmarks to weekly."""
    if validation_error or spy_df is None:
        spy_weekly = None
        xlk_weekly = None
    else:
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
    return spy_weekly, xlk_weekly


@app.cell
def _(
    modules_available,
    pd,
    price_liquidity_filter,
    ticker_df,
    validation_error,
):
    """Evaluate Filter 1: Price/Liquidity."""
    filter_results = []

    if validation_error or ticker_df is None or len(ticker_df) < 100:
        price_liq_pass = None
        price_liq_reason = "Insufficient data"
    elif not modules_available.get("price_liquidity", False):
        price_liq_pass = None
        price_liq_reason = "Module not available"
    else:
        # price_liquidity_filter already imported above

        # Create single-column DataFrames
        close_df = pd.DataFrame({"ticker": ticker_df["Close"]})
        volume_df = pd.DataFrame({"ticker": ticker_df["Volume"]})

        # Evaluate filter
        result = price_liquidity_filter(close_df, volume_df)

        # Check last bar
        if len(result) > 0:
            price_liq_pass = bool(result.iloc[-1, 0])
            if price_liq_pass:
                price_liq_reason = "Price ≥ $5 and avg volume ≥ $10M"
            else:
                last_price = ticker_df["Close"].iloc[-1]
                # Calculate average dollar volume (approximate)
                recent_dv = (
                    ticker_df["Close"][-20:] * ticker_df["Volume"][-20:]
                ).mean()
                if last_price < 5.0:
                    price_liq_reason = f"Price ${last_price:.2f} < $5.00"
                else:
                    price_liq_reason = (
                        f"Avg volume ${recent_dv / 1e6:.1f}M < $10M threshold"
                    )
        else:
            price_liq_pass = None
            price_liq_reason = "No result from filter"

    filter_results.append(
        {
            "Filter": "1. Price/Liquidity",
            "Pass": price_liq_pass,
            "Reason": price_liq_reason,
        }
    )
    return (filter_results,)


@app.cell
def _(
    detect_prior_impulse,
    enumerate_base_windows,
    filter_results,
    modules_available,
    np,
    validation_error,
    weekly_df,
):
    """Evaluate Filter 2: Prior Impulse."""
    if (
        validation_error
        or weekly_df is None
        or not modules_available.get("prior_impulse", False)
        or not modules_available.get("base_windows", False)
    ):
        prior_impulse_pass = None
        prior_impulse_reason = "Module not available or insufficient data"
        prior_impulse_result = None
        base_start_idx = None
    else:
        # Detect base windows
        high_arr = weekly_df["High"].values.reshape(1, -1)
        low_arr = weekly_df["Low"].values.reshape(1, -1)
        close_arr = weekly_df["Close"].values.reshape(1, -1)

        bases = enumerate_base_windows(high_arr, low_arr)

        if bases.start_idx.size == 0:
            prior_impulse_pass = False
            prior_impulse_reason = "No valid base window detected"
            prior_impulse_result = None
            base_start_idx = None
        else:
            # Select longest eligible base
            eligible_mask = bases.eligible[0, :]
            eligible_indices = np.where(eligible_mask)[0]
            if len(eligible_indices) > 0:
                selected_base_idx = eligible_indices[-1]
            else:
                # Use longest valid base if no eligible
                valid_mask = bases.valid[0, :]
                valid_indices = np.where(valid_mask)[0]
                selected_base_idx = valid_indices[-1] if len(valid_indices) > 0 else 0
            base_start_idx = int(bases.start_idx[0, selected_base_idx])
            base_length = int(bases.lengths[selected_base_idx])

            # Detect prior impulse
            prior_impulse_result = detect_prior_impulse(
                high_arr,
                low_arr,
                close_arr,
                base_start=np.array([base_start_idx]),
                min_weeks=13,
                max_weeks=26,
            )

            # Check if qualified (≥30% gain)
            is_qualified = bool(prior_impulse_result.qualified[0])
            prior_impulse_pass = is_qualified

            if is_qualified:
                # Calculate gain from first low to last high
                first_low = prior_impulse_result.first_swing_low[0]
                last_high = prior_impulse_result.last_swing_high[0]
                gain_pct = ((last_high - first_low) / first_low) * 100
                prior_impulse_reason = f"Gain {gain_pct:.1f}% ≥ 30% threshold"
            else:
                # Not qualified - calculate what the gain was
                if (
                    prior_impulse_result.n_swing_lows[0] >= 1
                    and prior_impulse_result.n_swing_highs[0] >= 1
                ):
                    first_low = prior_impulse_result.first_swing_low[0]
                    last_high = prior_impulse_result.last_swing_high[0]
                    gain_pct = ((last_high - first_low) / first_low) * 100
                    prior_impulse_reason = f"Gain {gain_pct:.1f}% < 30% threshold"
                else:
                    prior_impulse_reason = "Insufficient swing points in prior window"

    filter_results.append(
        {
            "Filter": "2. Prior Impulse",
            "Pass": prior_impulse_pass,
            "Reason": prior_impulse_reason,
        }
    )
    return (
        base_start_idx,
        bases,
        close_arr,
        eligible_indices,
        eligible_mask,
        high_arr,
        low_arr,
        selected_base_idx,
    )


@app.cell
def _(
    KIND_LOW,
    atr,
    base_start_idx,
    check_rising_lows,
    close_arr,
    detect_swing_points,
    filter_results,
    high_arr,
    low_arr,
    modules_available,
    np,
    validation_error,
    weekly_df,
):
    """Evaluate Filter 3: Rising Lows."""
    if (
        validation_error
        or weekly_df is None
        or base_start_idx is None
        or not modules_available.get("rising_lows", False)
        or not modules_available.get("swing_points", False)
        or not modules_available.get("atr", False)
    ):
        rising_lows_pass = None
        rising_lows_reason = "Module not available or no base detected"
        rising_lows_result = None
    else:
        # Detect swing points
        swings = detect_swing_points(high_arr, low_arr)

        # Filter swing lows within the base window
        # Calculate end index: base windows end at last week
        base_end_idx = len(weekly_df) - 1

        # Get swing lows for ticker 0
        ticker_mask = swings.ticker == 0
        low_mask = swings.kind == KIND_LOW
        base_mask = (swings.extreme_idx >= base_start_idx) & (
            swings.extreme_idx <= base_end_idx
        )

        combined_mask = ticker_mask & low_mask & base_mask
        base_low_prices = swings.price[combined_mask]
        base_low_weeks = swings.extreme_idx[combined_mask]

        if len(base_low_prices) < 3:
            rising_lows_pass = False
            rising_lows_reason = (
                f"Only {len(base_low_prices)} swing lows in base (need ≥3)"
            )
            rising_lows_result = None
        else:
            # Calculate ATR for the base period
            atr_vals, _atr_pct = atr(high_arr, low_arr, close_arr, period=14)
            # Use ATR at base end
            base_atr = (
                atr_vals[0, base_end_idx]
                if np.isfinite(atr_vals[0, base_end_idx])
                else None
            )

            # Check rising lows
            rising_lows_result = check_rising_lows(
                base_low_prices, base_low_weeks, base_atr
            )

            rising_lows_pass = rising_lows_result.passed

            if rising_lows_pass:
                pos_share = rising_lows_result.positive_share or 0.0
                rising_lows_reason = (
                    f"{rising_lows_result.n_lows} lows, "
                    f"{pos_share:.1%} positive share ≥ 50%, positive slope"
                )
            else:
                pos_share = rising_lows_result.positive_share or 0.0
                slope_atr = rising_lows_result.slope_atr or 0.0
                if pos_share < 0.5:
                    rising_lows_reason = (
                        f"{rising_lows_result.n_lows} lows, "
                        f"positive share {pos_share:.1%} < 50%"
                    )
                else:
                    rising_lows_reason = (
                        f"{rising_lows_result.n_lows} lows, "
                        f"slope/ATR {slope_atr:.3f} ≤ 0"
                    )

    filter_results.append(
        {
            "Filter": "3. Rising Lows",
            "Pass": rising_lows_pass,
            "Reason": rising_lows_reason,
        }
    )
    return (
        base_end_idx,
        base_low_prices,
        base_low_weeks,
        rising_lows_result,
        swings,
    )


@app.cell
def _(
    benchmark_outperformance,
    filter_results,
    modules_available,
    np,
    spy_weekly,
    validation_error,
    weekly_df,
    xlk_weekly,
):
    """Evaluate Filter 4: Benchmark Outperformance."""
    if (
        validation_error
        or weekly_df is None
        or spy_weekly is None
        or not modules_available.get("benchmark_outperformance", False)
    ):
        outperformance_pass = None
        outperformance_reason = "Module not available or insufficient data"
        outperformance_result = None
    else:
        # Align indices
        common_idx = weekly_df.index.intersection(spy_weekly.index)
        if len(common_idx) < 52:
            outperformance_pass = None
            outperformance_reason = "Insufficient aligned data (need ≥52 weeks)"
            outperformance_result = None
        else:
            stock_close = weekly_df.loc[common_idx, "Close"].values
            spy_close = spy_weekly.loc[common_idx, "Close"].values

            # Include XLK if available
            benchmark_closes = {"spy": spy_close}
            if xlk_weekly is not None:
                xlk_common = common_idx.intersection(xlk_weekly.index)
                if len(xlk_common) >= 52:
                    xlk_close = xlk_weekly.loc[xlk_common, "Close"].values
                    # Align to common_idx
                    if len(xlk_common) == len(common_idx):
                        benchmark_closes["xlk"] = xlk_close

            # Evaluate outperformance
            outperformance_result = benchmark_outperformance(
                stock_close, benchmark_closes, horizons=(13, 26, 52)
            )

            # Check if passed
            outperformance_pass = outperformance_result.passed

            if outperformance_pass:
                # Count how many benchmarks passed
                passed_benchmarks = []
                for _name, _cmp in outperformance_result.benchmarks.items():
                    if _cmp.status == "ok" and all(_cmp.passed_by_horizon.values()):
                        passed_benchmarks.append(_name.upper())

                outperformance_reason = f"Outperformed {', '.join(passed_benchmarks)}"
            else:
                # Find which benchmarks failed
                _failed = []
                for _name, _cmp in outperformance_result.benchmarks.items():
                    if _cmp.status == "ok" and not all(_cmp.passed_by_horizon.values()):
                        # Find which horizons failed
                        margins = _cmp.margins or []
                        failing_horizons = [
                            str(h)
                            for h, m in zip(outperformance_result.horizons, margins)
                            if not np.isfinite(m) or m < 0.0
                        ]
                        if failing_horizons:
                            _failed.append(
                                f"{_name.upper()}({','.join(failing_horizons)}w)"
                            )

                if _failed:
                    outperformance_reason = f"Failed: {', '.join(_failed)}"
                else:
                    outperformance_reason = "Did not meet outperformance criteria"

    filter_results.append(
        {
            "Filter": "4. Benchmark Outperformance",
            "Pass": outperformance_pass,
            "Reason": outperformance_reason,
        }
    )
    return (outperformance_result,)


@app.cell
def _(
    base_start_idx,
    filter_results,
    modules_available,
    relative_strength_line,
    spy_weekly,
    validation_error,
    weekly_df,
    xlk_weekly,
):
    """Evaluate Filter 5: RS Line."""
    if (
        validation_error
        or weekly_df is None
        or spy_weekly is None
        or base_start_idx is None
        or not modules_available.get("rs_line", False)
    ):
        rs_line_pass = None
        rs_line_reason = "Module not available or insufficient data"
        rs_line_result = None
    else:
        # Align indices
        rs_common_idx = weekly_df.index.intersection(spy_weekly.index)
        if len(rs_common_idx) < 52:
            rs_line_pass = None
            rs_line_reason = "Insufficient aligned data (need ≥52 weeks)"
            rs_line_result = None
        else:
            rs_stock_close = weekly_df.loc[rs_common_idx, "Close"].values
            rs_spy_close = spy_weekly.loc[rs_common_idx, "Close"].values

            # Include XLK if available
            rs_benchmark_closes = {"spy": rs_spy_close}
            if xlk_weekly is not None:
                rs_xlk_common = rs_common_idx.intersection(xlk_weekly.index)
                if len(rs_xlk_common) >= 52 and len(rs_xlk_common) == len(
                    rs_common_idx
                ):
                    rs_xlk_close = xlk_weekly.loc[rs_common_idx, "Close"].values
                    rs_benchmark_closes["xlk"] = rs_xlk_close

            # Calculate base weeks for RS slope
            # Calculate end index: base windows end at last week
            base_end_idx_rs = len(weekly_df) - 1
            base_weeks = base_end_idx_rs - base_start_idx + 1

            # Evaluate RS line
            rs_line_result = relative_strength_line(
                stock_close=rs_stock_close,
                benchmark_closes=rs_benchmark_closes,
                base_weeks=base_weeks,
                tolerance=0.0,
            )

            # Check if passed
            rs_line_pass = rs_line_result.passed

            if rs_line_pass:
                # Find which benchmarks passed
                passed_rs = []
                for _name, _cmp in rs_line_result.benchmarks.items():
                    if _cmp.status == "ok" and _cmp.passed:
                        passed_rs.append(_name.upper())

                rs_line_reason = f"RS criteria met for {', '.join(passed_rs)}"
            else:
                # Find which benchmarks/criteria failed
                failed_rs = []
                for _name, _cmp in rs_line_result.benchmarks.items():
                    if _cmp.status == "ok" and not _cmp.passed:
                        reasons = []
                        if not _cmp.distance_ok:
                            dist = _cmp.distance or 0.0
                            reasons.append(f"dist {dist:.1%}")
                        if not _cmp.slope_ok:
                            slope = _cmp.slope or 0.0
                            reasons.append(f"slope {slope:.3f}")
                        if reasons:
                            failed_rs.append(f"{_name.upper()}({', '.join(reasons)})")

                if failed_rs:
                    rs_line_reason = f"Failed: {', '.join(failed_rs)}"
                else:
                    rs_line_reason = "Did not meet RS criteria"

    filter_results.append(
        {
            "Filter": "5. RS Line",
            "Pass": rs_line_pass,
            "Reason": rs_line_reason,
        }
    )
    return (rs_line_result,)


@app.cell
def _(filter_results, mo, pd, validation_error):
    """Display filter results table."""
    _output = None

    if not validation_error and filter_results:
        # Create DataFrame
        filters_df = pd.DataFrame(filter_results)

        # Format Pass/Fail column
        def format_pass(val):
            if val is None:
                return "⚠️ N/A"
            elif val:
                return "✅ Pass"
            else:
                return "❌ Fail"

        filters_df["Status"] = filters_df["Pass"].apply(format_pass)

        # Display table
        _output = mo.ui.table(
            filters_df[["Filter", "Status", "Reason"]],
            label="Filter Results",
        )

    _output


@app.cell
def _(filter_results, mo):
    """Display overall filter status."""
    _msg = None

    if filter_results:
        # Count passes and fails
        passed = sum(1 for f in filter_results if f["Pass"] is True)
        failed = sum(1 for f in filter_results if f["Pass"] is False)
        na = sum(1 for f in filter_results if f["Pass"] is None)

        total = len(filter_results)

        if failed > 0:
            _msg = mo.callout(
                f"**Failed {failed} of {total} filters.** Stock does not pass screener.",
                kind="danger",
            )
        elif na > 0:
            _msg = mo.callout(
                f"**{passed} filters passed, {na} could not be evaluated.**",
                kind="warn",
            )
        else:
            _msg = mo.callout(
                f"**All {total} filters passed!** Stock meets basic criteria.",
                kind="success",
            )

    _msg


@app.cell
def _(mo):
    """Score breakdown section header."""
    mo.md(
        """
        ---
    
        ## Score Breakdown
    
        Even if filters fail, we can compute a score to understand the stock's characteristics.
        The score is based on six feature groups with different weights.
        """
    )


@app.cell
def _(
    base_start_idx,
    bases,
    eligible_indices,
    eligible_mask,
    modules_available,
    np,
    outperformance_result,
    rising_lows_result,
    rs_line_result,
    selected_base_idx,
    validation_error,
    weekly_df,
):
    """Calculate score using score_candidate."""
    # Import score module
    try:
        from src.screener.features.score import score_candidate, ScoreInputs

        score_available = True
    except ImportError:
        score_candidate = None
        ScoreInputs = None
        score_available = False

    score_result = None
    score_breakdown = []

    if (
        not validation_error
        and score_available
        and weekly_df is not None
        and base_start_idx is not None
    ):
        # Get selected base depth
        _eligible_mask = bases.eligible[0, :]
        _eligible_indices = np.where(eligible_mask)[0]
        _selected_base_idx = eligible_indices[-1] if len(eligible_indices) > 0 else 0
        base_depth = (
            float(bases.depth[0, selected_base_idx])
            if bases.depth[0, selected_base_idx] > 0
            else None
        )

        # Build ScoreInputs
        score_inputs = ScoreInputs(
            outperformance=outperformance_result
            if modules_available.get("benchmark_outperformance")
            else None,
            rs_line=rs_line_result if modules_available.get("rs_line") else None,
            resistance=None,  # Not computed in this notebook
            base_depth=base_depth,
            rising_lows=rising_lows_result
            if modules_available.get("rising_lows")
            else None,
            price_position=None,  # Not computed in this notebook
            volume=None,  # Not computed in this notebook
            volatility=None,  # Not computed in this notebook
            pullback=None,  # Not computed in this notebook
            corrections=None,  # Not computed in this notebook
        )

        # Calculate score
        score_result = score_candidate(score_inputs)

        # Build breakdown table
        group_names = {
            "relative_strength": "Relative Strength",
            "base_structure": "Base Structure",
            "price_position": "Price Position",
            "volume_behaviour": "Volume Behavior",
            "volatility_pullback": "Volatility/Pullback",
            "resilience": "Resilience",
        }

        for group_key in score_result.points.keys():
            points = score_result.points[group_key]
            max_points = score_result.weights[group_key]
            group_display = group_names.get(group_key, group_key)

            score_breakdown.append(
                {
                    "Feature Group": f"{group_display} ({max_points:.0f} pts)",
                    "Points": f"{points:.1f}",
                    "Max": f"{max_points:.0f}",
                }
            )
    else:
        # Fallback structure when score not available
        score_breakdown = [
            {
                "Feature Group": "Relative Strength (30 pts)",
                "Points": "N/A",
                "Max": "30",
            },
            {"Feature Group": "Base Structure (25 pts)", "Points": "N/A", "Max": "25"},
            {"Feature Group": "Price Position (15 pts)", "Points": "N/A", "Max": "15"},
            {"Feature Group": "Volume Behavior (15 pts)", "Points": "N/A", "Max": "15"},
            {
                "Feature Group": "Volatility/Pullback (10 pts)",
                "Points": "N/A",
                "Max": "10",
            },
            {"Feature Group": "Resilience (5 pts)", "Points": "N/A", "Max": "5"},
        ]

    return score_breakdown, score_result


@app.cell
def _(mo, pd, score_breakdown, score_result):
    """Display score breakdown table."""
    _output = None

    if score_breakdown:
        score_df = pd.DataFrame(score_breakdown)

        # Show total score if available
        if score_result is not None:
            total_score = score_result.total
            _output = mo.vstack(
                [
                    mo.md(f"**Total Score: {total_score:.1f} / 100**"),
                    mo.ui.table(score_df, label="Score Breakdown"),
                ]
            )

            # Show notes if any
            if score_result.no_input:
                _output = mo.vstack(
                    [
                        _output,
                        mo.callout(
                            f"⚠ Missing inputs for: {', '.join(score_result.no_input)}",
                            kind="warn",
                        ),
                    ]
                )
        else:
            _output = mo.vstack(
                [
                    mo.callout(
                        "**Note:** Score calculation requires additional features. "
                        "This shows the score structure.",
                        kind="info",
                    ),
                    mo.ui.table(score_df, label="Score Structure"),
                ]
            )

    _output


@app.cell
def _(mo):
    """Chart section header."""
    mo.md(
        """
        ---
    
        ## Annotated Weekly Chart
    
        Visual representation of key technical features.
        """
    )


@app.cell
def _(
    KIND_HIGH,
    add_synthetic_watermark,
    base_end_idx,
    base_low_prices,
    base_low_weeks,
    base_start_idx,
    bases,
    find_resistance,
    is_synthetic,
    modules_available,
    np,
    plt,
    swings,
    ticker,
    validation_error,
    weekly_df,
):
    """Generate annotated weekly chart."""
    _fig = None

    if not validation_error and weekly_df is not None and len(weekly_df) >= 52:
        _fig, ax = plt.subplots(figsize=(14, 8))

        dates = weekly_df.index
        closes = weekly_df["Close"].values
        highs = weekly_df["High"].values
        lows = weekly_df["Low"].values

        # Plot OHLC bars (candlesticks)
        from matplotlib.patches import Rectangle

        opens = weekly_df["Open"].values

        # Calculate bar width (80% of time between bars)
        if len(dates) > 1:
            time_delta = (dates[1] - dates[0]).total_seconds() / 86400  # days
            bar_width = time_delta * 0.8
        else:
            bar_width = 5  # default 5 days

        # Track if we've added legend items
        _up_added = False
        _down_added = False

        for i in range(len(dates)):
            o, h, l, c = opens[i], highs[i], lows[i], closes[i]
            is_up = c >= o
            color = "green" if is_up else "red"

            # Draw high-low line
            ax.plot([dates[i], dates[i]], [l, h], color="black", linewidth=1, zorder=1)

            # Draw open-close body
            body_height = abs(c - o)
            body_bottom = min(o, c)

            # Add label for legend (only once per color)
            label = None
            if is_up and not _up_added:
                label = "Up Week"
                _up_added = True
            elif not is_up and not _down_added:
                label = "Down Week"
                _down_added = True

            rect = Rectangle(
                (dates[i] - pd.Timedelta(days=bar_width / 2), body_bottom),
                pd.Timedelta(days=bar_width),
                body_height,
                facecolor=color,
                edgecolor="black",
                linewidth=0.5,
                alpha=0.8,
                zorder=2,
                label=label,
            )
            ax.add_patch(rect)

        # Highlight base window if detected
        if base_start_idx is not None and modules_available.get("base_windows", False):
            base_start_date = dates[base_start_idx]
            base_end_date = dates[base_end_idx]

            ax.axvspan(
                base_start_date,
                base_end_date,
                alpha=0.2,
                color="blue",
                label="Base Window",
            )

            # Mark base high and low
            # Find selected base index
            _eligible_mask_chart = bases.eligible[0, :]
            _eligible_indices_chart = np.where(_eligible_mask_chart)[0]
            if len(_eligible_indices_chart) > 0:
                _selected_base_idx_chart = _eligible_indices_chart[-1]
            else:
                _valid_mask_chart = bases.valid[0, :]
                _valid_indices_chart = np.where(_valid_mask_chart)[0]
                _selected_base_idx_chart = (
                    _valid_indices_chart[-1] if len(_valid_indices_chart) > 0 else 0
                )

            base_high = float(bases.highest_high[0, _selected_base_idx_chart])
            base_low = float(bases.lowest_low[0, _selected_base_idx_chart])

            ax.axhline(
                y=base_high,
                xmin=0,
                xmax=1,
                color="red",
                linestyle="--",
                linewidth=1,
                alpha=0.5,
            )
            ax.axhline(
                y=base_low,
                xmin=0,
                xmax=1,
                color="green",
                linestyle="--",
                linewidth=1,
                alpha=0.5,
            )

        # Mark swing lows in green
        if (
            base_start_idx is not None
            and len(base_low_weeks) > 0
            and modules_available.get("swing_points", False)
        ):
            for idx, price in zip(base_low_weeks, base_low_prices):
                if 0 <= idx < len(dates):
                    ax.scatter(
                        dates[idx],
                        price,
                        color="green",
                        marker="^",
                        s=100,
                        zorder=5,
                        label="Swing Low" if idx == base_low_weeks[0] else "",
                    )

        # Mark resistance level
        if (
            base_start_idx is not None
            and modules_available.get("resistance", False)
            and modules_available.get("swing_points", False)
        ):
            # Get swing highs in base window
            ticker_mask_res = swings.ticker == 0
            high_mask_res = swings.kind == KIND_HIGH
            base_mask_res = (swings.extreme_idx >= base_start_idx) & (
                swings.extreme_idx <= base_end_idx
            )
            combined_mask_res = ticker_mask_res & high_mask_res & base_mask_res

            if np.any(combined_mask_res):
                swing_high_prices = swings.price[combined_mask_res]

                # Find resistance
                from src.screener.features.atr import atr as atr_func

                high_arr_res = weekly_df["High"].values.reshape(1, -1)
                low_arr_res = weekly_df["Low"].values.reshape(1, -1)
                close_arr_res = weekly_df["Close"].values.reshape(1, -1)
                atr_vals_res, _ = atr_func(
                    high_arr_res, low_arr_res, close_arr_res, period=14
                )
                base_atr_res = (
                    atr_vals_res[0, base_end_idx]
                    if np.isfinite(atr_vals_res[0, base_end_idx])
                    else None
                )

                resistance = find_resistance(swing_high_prices, base_atr_res)

                if resistance.level is not None:
                    ax.axhline(
                        y=resistance.level,
                        color="orange",
                        linestyle="-",
                        linewidth=2,
                        label=f"Resistance ({resistance.touches} touches)",
                    )

        ax.set_xlabel("Date")
        ax.set_ylabel("Price ($)")
        ax.set_title(f"{ticker} - Weekly Chart with Screener Features")
        ax.legend(loc="best")
        ax.grid(True, alpha=0.3)

        if is_synthetic:
            add_synthetic_watermark(_fig)

    _fig


@app.cell
def _(mo):
    """Footer with explanation."""
    mo.md(
        """
        ---
    
        ### Interpretation Guide
    
        **Filter Results:**
        - All filters must pass for a stock to be screened in
        - Each filter has specific quantitative criteria
        - Failed filters show which criterion was not met
    
        **Score Breakdown:**
        - Total score out of 100 points
        - Higher scores indicate stronger technical characteristics
        - Weighted toward relative strength (30%) and base structure (25%)
    
        **Chart Features:**
        - **Blue shaded region**: Base window (13-52 weeks)
        - **Green triangles**: Swing lows (should be rising)
        - **Orange line**: Resistance level from clustered swing highs
        - **Red/Green dashed**: Base high and low boundaries
    
        **Next Steps:**
        - Try different tickers to compare results
        - Look for stocks that pass all filters
        - Compare scores between candidates
        """
    )


if __name__ == "__main__":
    app.run()
