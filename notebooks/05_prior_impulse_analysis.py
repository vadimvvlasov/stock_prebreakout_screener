"""Prior Impulse Analysis Notebook.

This notebook visualizes prior impulse analysis before a detected base window.
Prior impulse is a momentum check in the 13-26 weeks immediately before the
base formation, requiring rising swing highs and rising swing lows to qualify.

Key concepts:
- **Prior Impulse Window**: 13-26 weeks BEFORE the base window start
- **Rising Swing Points**: Both swing highs and swing lows must increase over time
- **Qualification**: At least 2 rising swing highs AND 2 rising swing lows
- **Percentage Gain**: Price increase from first swing low to last swing high
- **Filter Pass**: Traditionally requires ≥30% gain (this notebook shows actual gain)
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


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
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )

    # Import feature modules
    try:
        from src.screener.features.base_windows import enumerate_base_windows

        base_windows_available = True
    except ImportError:
        base_windows_available = False
        enumerate_base_windows = None

    try:
        from src.screener.features.prior_impulse import detect_prior_impulse

        prior_impulse_available = True
    except ImportError:
        prior_impulse_available = False
        detect_prior_impulse = None
    return (
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
        base_windows_available,
        date,
        detect_prior_impulse,
        enumerate_base_windows,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        np,
        plt,
        prior_impulse_available,
        timedelta,
        validate_ticker,
    )


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Prior Impulse Analysis

        Visualize prior impulse detection before a base window formation.

        **What is prior impulse?**
        - **Window**: 13-26 weeks BEFORE the base starts
        - **Qualification**: Requires both:
          - At least 2 rising swing highs (each higher than the previous)
          - At least 2 rising swing lows (each higher than the previous)
        - **Momentum**: Shows the stock had upward momentum before consolidating
        - **Percentage Gain**: Calculated from first swing low to last swing high

        **Traditional Filter**: Stocks typically need ≥30% gain to pass the prior impulse filter.

        Enter a ticker to see if it has a prior impulse before its base.
        """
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
        df = None
        is_synthetic = False
    else:
        # Load data for the last 2 years
        end_date = date.today()
        _end_date = end_date
        start_date = end_date - timedelta(days=10 * 365)
        _start_date = start_date

        df = load_ticker_data(
            ticker=ticker,
            start_date=_start_date,
            end_date=_end_date,
        )

        is_synthetic = df.attrs.get("synthetic", False) if df is not None else False
    return df, is_synthetic


@app.cell
def _(is_synthetic, mo, validation_error):
    """Display warning when using synthetic data."""
    _msg = None
    if not validation_error and is_synthetic:
        _msg = mo.callout(
            "Using synthetic data - real market data not available", kind="warn"
        )
    _msg  # noqa: B018


@app.cell
def _(df, validation_error):
    """Resample to weekly frequency."""
    if validation_error or df is None or df.empty:
        weekly_df = None
    else:
        # Resample to weekly frequency (week-ending Friday)
        weekly_df = df.resample("W-FRI").agg(
            {
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            }
        )
        # Drop any rows with missing data
        weekly_df = weekly_df.dropna()
    return (weekly_df,)


@app.cell
def _(
    base_windows_available,
    enumerate_base_windows,
    np,
    validation_error,
    weekly_df,
):
    """Enumerate base windows to find base start."""
    if (
        validation_error
        or weekly_df is None
        or weekly_df.empty
        or not base_windows_available
    ):
        base_windows = None
        base_start_idx = None
    else:
        # Prepare arrays for base window detection (single ticker, shape: (1, n_weeks))
        _high_array = weekly_df["High"].values.reshape(1, -1)
        _low_array = weekly_df["Low"].values.reshape(1, -1)

        # Enumerate base windows (13-52 weeks, max depth 25%)
        base_windows = enumerate_base_windows(
            _high_array,
            _low_array,
            min_weeks=13,
            max_weeks=52,
            max_depth=0.25,
        )

        # Find selected base (longest eligible, or None if no eligible bases)
        _eligible_mask = base_windows.eligible[0, :]
        eligible_indices = np.where(_eligible_mask)[0]

        if len(eligible_indices) > 0:
            # Select longest eligible base
            selected_base_idx = eligible_indices[-1]
            base_start_idx = int(base_windows.start_idx[0, selected_base_idx])
        else:
            base_start_idx = None
    return (base_start_idx,)


@app.cell
def _(
    base_start_idx,
    detect_prior_impulse,
    np,
    prior_impulse_available,
    validation_error,
    weekly_df,
):
    """Detect prior impulse before the base."""
    if (
        validation_error
        or weekly_df is None
        or weekly_df.empty
        or not prior_impulse_available
        or base_start_idx is None
    ):
        prior_impulse = None
    else:
        # Prepare arrays for prior impulse detection (single ticker, shape: (1, n_weeks))
        _high_array = weekly_df["High"].values.reshape(1, -1)
        _low_array = weekly_df["Low"].values.reshape(1, -1)
        _close_array = weekly_df["Close"].values.reshape(1, -1)
        _base_start_array = np.array([base_start_idx], dtype=np.int64)

        # Detect prior impulse (13-26 weeks before base)
        prior_impulse = detect_prior_impulse(
            _high_array,
            _low_array,
            _close_array,
            _base_start_array,
            min_weeks=13,
            max_weeks=26,
        )
    return (prior_impulse,)


@app.cell
def _(base_start_idx, mo, validation_error):
    """Show message if no base detected."""
    _msg = None
    if not validation_error and base_start_idx is None:
        _msg = mo.callout(
            "No base detected for prior impulse analysis", kind="warn"
        )
    _msg  # noqa: B018


@app.cell
def _(
    base_windows_available,
    mo,
    prior_impulse_available,
    validation_error,
    weekly_df,
):
    """Check for insufficient data or missing modules."""
    _msg = None
    if not validation_error:
        if not base_windows_available:
            _msg = mo.callout(
                "Base windows module not available - cannot detect bases", kind="warn"
            )
        elif not prior_impulse_available:
            _msg = mo.callout(
                "Prior impulse module not available - cannot analyze prior impulse",
                kind="warn",
            )
        elif weekly_df is None or len(weekly_df) < 39:  # Need at least 13 + 26 weeks
            _msg = mo.callout(
                "Insufficient data for prior impulse analysis (need at least 39 weeks)",
                kind="warn",
            )
    _msg  # noqa: B018


@app.cell
def _(
    add_synthetic_watermark,
    base_start_idx,
    is_synthetic,
    np,
    plt,
    prior_impulse,
    ticker,
    timedelta,
    validation_error,
    weekly_df,
):
    """Create weekly chart with prior impulse window highlighted."""
    _fig = None
    if (
        not validation_error
        and weekly_df is not None
        and base_start_idx is not None
        and prior_impulse is not None
    ):
        _fig, ax = plt.subplots(figsize=(14, 8))

        # Plot candlesticks
        dates = weekly_df.index
        opens = weekly_df["Open"].values
        highs = weekly_df["High"].values
        lows = weekly_df["Low"].values
        closes = weekly_df["Close"].values

        # Create candlestick chart manually
        for _i, (d, o, h, l, c) in enumerate(zip(dates, opens, highs, lows, closes)):
            color = "green" if c >= o else "red"
            # Draw high-low line
            ax.plot([d, d], [l, h], color="black", linewidth=0.5)
            # Draw open-close box
            height = abs(c - o)
            bottom = min(o, c)
            ax.add_patch(
                plt.Rectangle(
                    (d, bottom),
                    timedelta(days=5),  # Width of candlestick
                    height,
                    facecolor=color,
                    edgecolor="black",
                    linewidth=0.5,
                    alpha=0.7,
                )
            )

        # Check if prior impulse qualified
        _is_qualified = bool(prior_impulse.qualified[0])

        if _is_qualified:
            # Highlight prior impulse window (orange shaded region)
            pi_start_idx = int(prior_impulse.start_idx[0])
            pi_end_idx = int(prior_impulse.end_idx[0])

            pi_start_date = dates[pi_start_idx]
            pi_end_date = dates[pi_end_idx]

            ax.axvspan(
                pi_start_date,
                pi_end_date,
                alpha=0.3,
                color="orange",
                label="Prior Impulse Window",
                zorder=1,
            )

            # Mark swing highs with red triangles
            _n_highs = int(prior_impulse.n_swing_highs[0])
            if _n_highs >= 2:
                # We don't have exact indices, but we can mark first and last
                _first_high = prior_impulse.first_swing_high[0]
                _last_high = prior_impulse.last_swing_high[0]

                # Find approximate dates by matching prices
                high_prices = highs[pi_start_idx : pi_end_idx + 1]
                high_dates = dates[pi_start_idx : pi_end_idx + 1]

                # Mark first high
                first_matches = np.where(np.isclose(high_prices, _first_high, rtol=0.001))[0]
                if len(first_matches) > 0:
                    first_date = high_dates[first_matches[0]]
                    ax.scatter(
                        [first_date],
                        [_first_high],
                        marker="v",
                        color="red",
                        s=100,
                        zorder=5,
                        label="Swing Highs",
                    )

                # Mark last high
                last_matches = np.where(np.isclose(high_prices, _last_high, rtol=0.001))[0]
                if len(last_matches) > 0:
                    last_date = high_dates[last_matches[-1]]
                    ax.scatter(
                        [last_date],
                        [_last_high],
                        marker="v",
                        color="red",
                        s=100,
                        zorder=5,
                    )

            # Mark swing lows with green triangles
            _n_lows = int(prior_impulse.n_swing_lows[0])
            if _n_lows >= 2:
                _first_low = prior_impulse.first_swing_low[0]
                _last_low = prior_impulse.last_swing_low[0]

                # Find approximate dates by matching prices
                low_prices = lows[pi_start_idx : pi_end_idx + 1]
                low_dates = dates[pi_start_idx : pi_end_idx + 1]

                # Mark first low
                first_matches = np.where(np.isclose(low_prices, _first_low, rtol=0.001))[0]
                if len(first_matches) > 0:
                    first_date = low_dates[first_matches[0]]
                    ax.scatter(
                        [first_date],
                        [_first_low],
                        marker="^",
                        color="green",
                        s=100,
                        zorder=5,
                        label="Swing Lows",
                    )

                # Mark last low
                last_matches = np.where(np.isclose(low_prices, _last_low, rtol=0.001))[0]
                if len(last_matches) > 0:
                    last_date = low_dates[last_matches[-1]]
                    ax.scatter(
                        [last_date],
                        [_last_low],
                        marker="^",
                        color="green",
                        s=100,
                        zorder=5,
                    )

        # Mark base window start with vertical line
        base_start_date = dates[base_start_idx]
        ax.axvline(
            base_start_date,
            color="blue",
            linestyle="--",
            linewidth=2,
            label="Base Start",
            zorder=2,
        )

        ax.legend(loc="upper left")
        ax.set_xlabel("Date", fontsize=12)
        ax.set_ylabel("Price", fontsize=12)

        if _is_qualified:
            _pi_length = int(prior_impulse.length[0])
            ax.set_title(
                f"{ticker} - Prior Impulse Analysis ({_pi_length} weeks before base)",
                fontsize=14,
                weight="bold",
            )
        else:
            ax.set_title(
                f"{ticker} - Prior Impulse Analysis (Not Qualified)",
                fontsize=14,
                weight="bold",
            )

        ax.grid(True, alpha=0.3)

        plt.tight_layout()

        # Add synthetic data watermark if applicable
        if is_synthetic:
            add_synthetic_watermark(_fig)

    # Return figure for display
    _fig  # noqa: B018


@app.cell
def _(base_start_idx, mo, prior_impulse, ticker, validation_error):
    """Display prior impulse statistics."""
    _output = None
    if (
        not validation_error
        and base_start_idx is not None
        and prior_impulse is not None
    ):
        is_qualified = bool(prior_impulse.qualified[0])

        stats_md = f"""
        ## Prior Impulse Analysis Results

        ### Ticker: {ticker}
        """

        if is_qualified:
            pi_length = int(prior_impulse.length[0])
            pi_start = int(prior_impulse.start_idx[0])
            pi_end = int(prior_impulse.end_idx[0])
            n_highs = int(prior_impulse.n_swing_highs[0])
            n_lows = int(prior_impulse.n_swing_lows[0])

            first_high = prior_impulse.first_swing_high[0]
            last_high = prior_impulse.last_swing_high[0]
            first_low = prior_impulse.first_swing_low[0]
            last_low = prior_impulse.last_swing_low[0]

            # Calculate percentage gain (first swing low to last swing high)
            gain_pct = ((last_high - first_low) / first_low) * 100

            # Determine pass/fail based on 30% threshold
            passes_filter = gain_pct >= 30.0
            status_emoji = "✅" if passes_filter else "❌"

            stats_md += f"""
        ### ✅ Prior Impulse Qualified

        **Window Details:**
        - **Length**: {pi_length} weeks
        - **Start week**: {pi_start} (0-indexed)
        - **End week**: {pi_end} (1 week before base)
        - **Base start week**: {base_start_idx}

        **Swing Point Analysis:**
        - **Swing Highs**: {n_highs} rising swing highs detected
          - First swing high: ${first_high:.2f}
          - Last swing high: ${last_high:.2f}
          - Gain: {((last_high - first_high) / first_high * 100):.1f}%
    
        - **Swing Lows**: {n_lows} rising swing lows detected
          - First swing low: ${first_low:.2f}
          - Last swing low: ${last_low:.2f}
          - Gain: {((last_low - first_low) / first_low * 100):.1f}%

        **Percentage Gain (First Low → Last High):**
        - **Gain**: {gain_pct:.1f}%
        - **Traditional Filter Threshold**: ≥30%
        - **Status**: {status_emoji} {'PASS' if passes_filter else 'FAIL'}

        **Interpretation:**
        """

            if passes_filter:
                stats_md += (
                    "This stock showed strong momentum before forming its base, "
                    "with both swing highs and swing lows rising consistently. "
                    "The percentage gain exceeds the 30% threshold, indicating "
                    "institutional accumulation and demand."
                )
            else:
                stats_md += (
                    "While the stock had rising swing points before the base, "
                    "the percentage gain is below the 30% threshold. This suggests "
                    "weaker momentum leading into the consolidation."
                )

        else:
            stats_md += """
        ### ❌ Prior Impulse Not Qualified

        **Reason:** The stock did not meet the prior impulse requirements in the 13-26 weeks before the base.

        **Possible causes:**
        - Fewer than 2 rising swing highs
        - Fewer than 2 rising swing lows
        - Price was not above a rising 30-week MA
        - Invalid price data in the window

        **What this means:**
        The stock did not show consistent momentum before forming its base. 
        This may indicate weaker institutional interest or a less reliable setup.
            """

        _output = mo.md(stats_md)

    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
