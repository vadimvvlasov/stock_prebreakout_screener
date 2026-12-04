"""Relative Strength (RS) Line Analysis Notebook.

This notebook visualizes the Relative Strength (RS) line, which is calculated
as the ticker price divided by a benchmark (typically SPY or a sector ETF).
The RS line helps identify stocks that are outperforming or underperforming
the broader market or sector.

Key concepts:
- **RS Line**: Stock price / Benchmark price (ratio)
- **10-week MA**: Moving average of the RS line to identify trends
- **Distance from 52-week high**: How far the current RS is from its peak
- **RS Slope**: Rate of change of the RS line over the base period (in degrees)
- **Filter Criteria**: Distance <= 10% and slope >= tolerance threshold
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Relative Strength (RS) Line Analysis

        Visualize relative strength versus benchmarks to identify outperforming stocks.

        **What is the RS Line?**
        - **RS Line**: The ratio of stock price to benchmark price (Stock / Benchmark)
        - **10-week MA**: Smoothed trend line to identify RS direction
        - **Distance**: How far the current RS is from its 52-week maximum (closer = stronger)
        - **Slope**: Rate of change of log(RS) over the base period (positive = improving)

        **Filter Criteria:**
        - Distance from 52-week high <= 10% (bonus if <= 5%)
        - Slope >= -tolerance (default 0.0, meaning non-negative)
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

    # Setup path: add parent directory to allow src imports when running from notebooks/
    project_root = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    # Import helper functions
    from helpers import (
        DEFAULT_BENCHMARK,
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )

    # Import RS line calculation
    try:
        from src.screener.features.relative_strength_line import (
            relative_strength_line,
        )

        rs_line_available = True
    except ImportError:
        rs_line_available = False
        relative_strength_line = None
    return (
        DEFAULT_BENCHMARK,
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
        date,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        np,
        plt,
        relative_strength_line,
        rs_line_available,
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

    mo.md(f"**Select Ticker:** {ticker_input}")
    return (ticker_input,)


@app.cell
def _(DEFAULT_BENCHMARK, mo):
    """Create benchmark selection dropdown."""
    benchmark_dropdown = mo.ui.dropdown(
        options=["SPY", "XLK"],
        value=DEFAULT_BENCHMARK,
        label="Benchmark",
    )

    mo.md(f"**Select Benchmark:** {benchmark_dropdown}")
    return (benchmark_dropdown,)


@app.cell
def _(benchmark_dropdown, ticker_input, validate_ticker):
    """Validate ticker input and get parameters."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    benchmark = benchmark_dropdown.value
    return benchmark, ticker, validation_error


@app.cell
def _(mo, validation_error):
    """Show validation error if ticker is invalid."""
    _msg = None
    if validation_error:
        _msg = mo.callout(validation_error, kind="danger")
    _msg  # noqa: B018


@app.cell
def _(benchmark, date, load_ticker_data, ticker, timedelta, validation_error):
    """Load ticker and benchmark data with synthetic fallback."""
    if validation_error:
        ticker_df = None
        benchmark_df = None
        ticker_is_synthetic = False
        benchmark_is_synthetic = False
    else:
        # Load data for the last 3 years (need at least 52 weeks for RS calculation)
        end_date = date.today()
        start_date = end_date - timedelta(days=3 * 365)

        ticker_df = load_ticker_data(
            ticker=ticker,
            start_date=start_date,
            end_date=end_date,
        )

        benchmark_df = load_ticker_data(
            ticker=benchmark,
            start_date=start_date,
            end_date=end_date,
        )

        ticker_is_synthetic = (
            ticker_df.attrs.get("synthetic", False) if ticker_df is not None else False
        )
        benchmark_is_synthetic = (
            benchmark_df.attrs.get("synthetic", False)
            if benchmark_df is not None
            else False
        )
    return (
        benchmark_df,
        benchmark_is_synthetic,
        ticker_df,
        ticker_is_synthetic,
    )


@app.cell
def _(benchmark_is_synthetic, mo, ticker_is_synthetic, validation_error):
    """Display warning when using synthetic data."""
    _msg = None
    if not validation_error and (ticker_is_synthetic or benchmark_is_synthetic):
        _msg = mo.callout(
            "Using synthetic data - real market data not available", kind="warn"
        )
    _msg  # noqa: B018


@app.cell
def _(benchmark_df, ticker_df, validation_error):
    """Resample to weekly frequency."""
    if (
        validation_error
        or ticker_df is None
        or ticker_df.empty
        or benchmark_df is None
        or benchmark_df.empty
    ):
        ticker_weekly = None
        benchmark_weekly = None
    else:
        # Resample to weekly frequency (week-ending Friday)
        ticker_weekly = ticker_df.resample("W-FRI").agg(
            {
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            }
        )
        benchmark_weekly = benchmark_df.resample("W-FRI").agg(
            {
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            }
        )

        # Align the two dataframes to the same date index (intersection)
        common_dates = ticker_weekly.index.intersection(benchmark_weekly.index)
        ticker_weekly = ticker_weekly.loc[common_dates]
        benchmark_weekly = benchmark_weekly.loc[common_dates]

        # Drop any rows with missing data
        ticker_weekly = ticker_weekly.dropna()
        benchmark_weekly = benchmark_weekly.dropna()
    return benchmark_weekly, ticker_weekly


@app.cell
def _(benchmark_weekly, mo, ticker_weekly, validation_error):
    """Check for insufficient data."""
    _msg = None
    if not validation_error:
        if ticker_weekly is None or benchmark_weekly is None:
            _msg = mo.callout("Failed to load ticker or benchmark data", kind="warn")
        elif len(ticker_weekly) < 52 or len(benchmark_weekly) < 52:
            _msg = mo.callout(
                "Insufficient data for RS line calculation (need at least 52 weeks)",
                kind="warn",
            )
    _msg  # noqa: B018


@app.cell
def _(benchmark_weekly, ticker_weekly, validation_error):
    """Calculate RS line and moving average."""
    if (
        validation_error
        or ticker_weekly is None
        or benchmark_weekly is None
        or len(ticker_weekly) < 52
        or len(benchmark_weekly) < 52
    ):
        rs_line = None
        rs_ma_10 = None
    else:
        # Calculate RS line: Stock / Benchmark
        rs_line = ticker_weekly["Close"] / benchmark_weekly["Close"]

        # Calculate 10-week moving average
        rs_ma_10 = rs_line.rolling(window=10).mean()
    return rs_line, rs_ma_10


@app.cell
def _(
    benchmark,
    benchmark_weekly,
    relative_strength_line,
    rs_line_available,
    ticker_weekly,
    validation_error,
):
    """Calculate RS metrics using the screener module."""
    if (
        validation_error
        or ticker_weekly is None
        or benchmark_weekly is None
        or len(ticker_weekly) < 52
        or not rs_line_available
    ):
        rs_result = None
    else:
        # Determine base_weeks (assume 26 weeks, typical for base detection)
        base_weeks = min(26, len(ticker_weekly))

        # Call the RS line function
        benchmark_closes = {benchmark.lower(): benchmark_weekly["Close"].values}
        rs_result = relative_strength_line(
            stock_close=ticker_weekly["Close"].values,
            benchmark_closes=benchmark_closes,
            base_weeks=base_weeks,
            mandatory=(benchmark.lower(),),  # Set selected benchmark as mandatory
            optional=(),
        )
    return (rs_result,)


@app.cell
def _(benchmark, mo, np, rs_result, validation_error):
    """Display RS metrics."""
    _output = None
    if not validation_error and rs_result is not None:
        benchmark_key = benchmark.lower()
        if benchmark_key in rs_result.benchmarks:
            comp = rs_result.benchmarks[benchmark_key]

            # Convert slope from log units per week to degrees
            # Slope is in natural log units per week, convert to percentage per week
            # then to angle in degrees
            slope_pct_per_week = (
                comp.slope * 100 if comp.slope is not None else None
            )  # Convert to percentage
            slope_degrees = (
                np.degrees(np.arctan(comp.slope)) if comp.slope is not None else None
            )

            distance_pct = comp.distance * 100 if comp.distance is not None else None

            # Format metrics
            distance_str = f"{distance_pct:.2f}%" if distance_pct is not None else "N/A"
            slope_str = (
                f"{slope_degrees:.2f}° ({slope_pct_per_week:+.4f}% per week)"
                if slope_degrees is not None
                else "N/A"
            )

            # Status colors
            distance_status = "✅ PASS" if comp.distance_ok else "❌ FAIL"
            slope_status = "✅ PASS" if comp.slope_ok else "❌ FAIL"
            overall_status = "✅ PASS" if comp.passed else "❌ FAIL"
            bonus_indicator = " 🌟 BONUS" if comp.bonus else ""

            _output = mo.md(
                f"""
                ## RS Line Metrics

                **Distance from 52-week High:** {distance_str} {distance_status}{bonus_indicator}
                - Threshold: ≤ 10% (bonus if ≤ 5%)
                - Current: {distance_str}

                **RS Slope:** {slope_str} {slope_status}
                - Threshold: ≥ 0.0° (non-negative)
                - Current: {slope_str}

                **Overall Filter Result:** {overall_status}

                ---

                **Status:** {comp.status}
                """
            )
        else:
            _output = mo.callout(
                f"Benchmark {benchmark} not found in results", kind="warn"
            )
    _output  # noqa: B018


@app.cell
def _(
    add_synthetic_watermark,
    benchmark,
    benchmark_is_synthetic,
    benchmark_weekly,
    plt,
    rs_line,
    rs_ma_10,
    ticker,
    ticker_is_synthetic,
    ticker_weekly,
    validation_error,
):
    """Create two-panel chart: ticker price and RS line."""
    _fig = None
    if (
        not validation_error
        and ticker_weekly is not None
        and benchmark_weekly is not None
        and rs_line is not None
        and len(ticker_weekly) >= 52
    ):
        _fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10), sharex=True)

        # Top panel: Ticker price chart
        dates = ticker_weekly.index
        ax1.plot(
            dates,
            ticker_weekly["Close"],
            label=f"{ticker} Price",
            color="blue",
            linewidth=2,
        )
        ax1.set_ylabel("Price ($)", fontsize=12, fontweight="bold")
        ax1.set_title(f"{ticker} Price Chart", fontsize=14, weight="bold")
        ax1.grid(True, alpha=0.3)
        ax1.legend(loc="upper left")

        # Bottom panel: RS line with 10-week MA
        ax2.plot(
            dates,
            rs_line,
            label=f"RS Line ({ticker}/{benchmark})",
            color="purple",
            linewidth=2,
        )
        ax2.plot(
            dates,
            rs_ma_10,
            label="10-week MA",
            color="orange",
            linewidth=2.5,
            linestyle="--",
        )

        # Add horizontal line at 52-week high
        if len(rs_line) >= 52:
            _rs_52week_high = rs_line[-52:].max()
            ax2.axhline(
                y=_rs_52week_high,
                color="green",
                linestyle=":",
                linewidth=2,
                label="52-week High",
            )

        # Highlight current RS level
        ax2.plot(
            dates[-1],
            rs_line.iloc[-1],
            "ro",
            markersize=10,
            label="Current RS",
            zorder=5,
        )

        ax2.set_xlabel("Date", fontsize=12, fontweight="bold")
        ax2.set_ylabel("RS Ratio", fontsize=12, fontweight="bold")
        ax2.set_title(f"RS Line: {ticker} vs {benchmark}", fontsize=14, weight="bold")
        ax2.grid(True, alpha=0.3)
        ax2.legend(loc="upper left")

        plt.tight_layout()

        # Add synthetic data watermark if applicable
        if ticker_is_synthetic or benchmark_is_synthetic:
            add_synthetic_watermark(_fig)

    # Return figure for display
    _fig  # noqa: B018


@app.cell
def _(benchmark_weekly, mo, rs_line, ticker_weekly, validation_error):
    """Display summary statistics."""
    _output = None
    if (
        not validation_error
        and ticker_weekly is not None
        and benchmark_weekly is not None
        and rs_line is not None
        and len(ticker_weekly) >= 52
    ):
        total_weeks = len(ticker_weekly)
        rs_current = rs_line.iloc[-1]
        rs_52week_high = rs_line[-52:].max()
        rs_52week_low = rs_line[-52:].min()

        _output = mo.md(
            f"""
            ## Summary Statistics

            - **Total weeks analyzed**: {total_weeks}
            - **Current RS ratio**: {rs_current:.4f}
            - **52-week RS high**: {rs_52week_high:.4f}
            - **52-week RS low**: {rs_52week_low:.4f}
            - **RS range (52w)**: {rs_52week_low:.4f} - {rs_52week_high:.4f}

            *Note*: RS line above 1.0 means stock is outperforming the benchmark.
            RS line below 1.0 means stock is underperforming.
            """
        )
    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
