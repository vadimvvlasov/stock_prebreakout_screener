"""Base Detection Visualization Notebook.

This notebook visualizes base window detection using the base_windows module.
A base is a consolidation period (13-52 weeks) where the stock forms a price
pattern before a potential breakout.

Key concepts:
- **Base Window**: A period of 13-52 weeks analyzed for consolidation depth
- **Depth**: (Highest High - Lowest Low) / Highest High as a percentage
- **Eligible Base**: Valid window with depth ≤ 25%
- **30-week MA**: Trend indicator showing price direction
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

    # Import base detection modules
    try:
        from src.screener.features.base_windows import enumerate_base_windows

        base_windows_available = True
    except ImportError:
        base_windows_available = False
        enumerate_base_windows = None

    try:
        from src.screener.features.trend_ma import sma

        trend_ma_available = True
    except ImportError:
        trend_ma_available = False
        sma = None
    return (
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
        base_windows_available,
        date,
        enumerate_base_windows,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        np,
        plt,
        sma,
        timedelta,
        trend_ma_available,
        validate_ticker,
    )


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Base Detection Visualization

        Visualize base window detection and trend analysis using weekly data.

        **What is a base?**
        - **Base Window**: A consolidation period of 13-52 weeks
        - **Depth**: Price range (HH - LL) / HH expressed as percentage
        - **Eligible Base**: Window with depth ≤ 25% (not too volatile)
        - **Selected Base**: The base chosen for analysis (highlighted)

        **Trend Indicator:**
        - **30-week MA**: Simple moving average showing trend direction

        Enter a ticker symbol to see its base windows and trend.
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
        start_date = end_date - timedelta(days=2 * 365)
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
def _(base_windows_available, enumerate_base_windows, validation_error, weekly_df):
    """Enumerate base windows."""
    if (
        validation_error
        or weekly_df is None
        or weekly_df.empty
        or not base_windows_available
    ):
        base_windows = None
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
    return (base_windows,)


@app.cell
def _(sma, trend_ma_available, validation_error, weekly_df):
    """Calculate 30-week MA."""
    if (
        validation_error
        or weekly_df is None
        or weekly_df.empty
        or not trend_ma_available
    ):
        ma_30w = None
    else:
        # Prepare close array for MA calculation (shape: (1, n_weeks))
        _close_array = weekly_df["Close"].values.reshape(1, -1)

        # Calculate 30-week simple moving average
        ma_values = sma(_close_array, window=30)

        # Extract values for single ticker (remove ticker dimension)
        ma_30w = ma_values[0, :]
    return (ma_30w,)


@app.cell
def _(base_windows_available, mo, trend_ma_available, validation_error, weekly_df):
    """Check for insufficient data or missing modules."""
    _msg = None
    if not validation_error:
        if not base_windows_available:
            _msg = mo.callout(
                "Base windows module not available - cannot detect bases", kind="warn"
            )
        elif not trend_ma_available:
            _msg = mo.callout(
                "Trend MA module not available - cannot calculate 30-week MA",
                kind="warn",
            )
        elif weekly_df is None or len(weekly_df) < 13:
            _msg = mo.callout(
                "Insufficient data for base detection (need at least 13 weeks)",
                kind="warn",
            )
    _msg  # noqa: B018


@app.cell
def _(
    add_synthetic_watermark,
    base_windows,
    is_synthetic,
    ma_30w,
    np,
    plt,
    ticker,
    timedelta,
    validation_error,
    weekly_df,
):
    """Create weekly chart with base windows and 30-week MA."""
    _fig = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 13
        and base_windows is not None
        and ma_30w is not None
    ):
        _fig, ax = plt.subplots(figsize=(14, 10))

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

        # Plot 30-week MA as gray dashed line
        ma_valid = np.isfinite(ma_30w)
        if ma_valid.any():
            ax.plot(
                dates[ma_valid],
                ma_30w[ma_valid],
                color="gray",
                linestyle="--",
                linewidth=2,
                label="30-week MA",
                zorder=3,
            )

        # Get eligible base windows (single ticker, so row index is 0)
        _eligible_mask = base_windows.eligible[0, :]
        eligible_indices = np.where(_eligible_mask)[0]

        # Find the longest eligible base (selected base)
        selected_base_idx = None
        if len(eligible_indices) > 0:
            # Select longest eligible base
            selected_base_idx = eligible_indices[-1]

        # Plot all candidate base windows (blue shaded regions)
        _valid_mask = base_windows.valid[0, :]
        valid_indices = np.where(_valid_mask)[0]

        for idx in valid_indices:
            _start_idx = base_windows.start_idx[0, idx]
            _length = base_windows.lengths[idx]
            _depth = base_windows.depth[0, idx]
            _is_eligible = base_windows.eligible[0, idx]
            _is_selected = idx == selected_base_idx

            # Determine color
            if _is_selected:
                color = "gold"
                alpha = 0.4
                label = f"Selected Base ({_length}w, {_depth*100:.1f}% depth)"
            elif _is_eligible:
                color = "blue"
                alpha = 0.2
                label = None  # Don't add separate legend entries for each
            else:
                color = "lightgray"
                alpha = 0.15
                label = None

            # Shade the base window region
            _start_date = dates[_start_idx]
            _end_date = dates[-1]  # Decision week is the last week

            ax.axvspan(
                _start_date,
                _end_date,
                alpha=alpha,
                color=color,
                zorder=1,
            )

            # Add depth percentage annotation for eligible bases
            if _is_eligible:
                # Position annotation at the middle of the window
                _mid_date = _start_date + (_end_date - _start_date) / 2
                _mid_price = (highs[_start_idx:].max() + lows[_start_idx:].min()) / 2

                ax.annotate(
                    f"{_depth*100:.1f}%",
                    xy=(_mid_date, _mid_price),
                    fontsize=9,
                    ha="center",
                    va="center",
                    bbox=dict(boxstyle="round,pad=0.3", facecolor="white", alpha=0.7),
                    zorder=4,
                )

        # Add legend entries manually
        from matplotlib.patches import Patch

        legend_elements = [
            plt.Line2D(
                [0],
                [0],
                color="gray",
                linestyle="--",
                linewidth=2,
                label="30-week MA",
            ),
        ]

        if len(valid_indices) > 0:
            legend_elements.append(
                Patch(facecolor="blue", alpha=0.2, label="Candidate Base (eligible)")
            )
            legend_elements.append(
                Patch(
                    facecolor="lightgray",
                    alpha=0.15,
                    label="Candidate Base (too deep)",
                )
            )

        if selected_base_idx is not None:
            _sel_length = base_windows.lengths[selected_base_idx]
            _sel_depth = base_windows.depth[0, selected_base_idx]
            legend_elements.append(
                Patch(
                    facecolor="gold",
                    alpha=0.4,
                    label=f"Selected Base ({_sel_length}w, {_sel_depth*100:.1f}%)",
                )
            )

        ax.legend(handles=legend_elements, loc="upper left")

        ax.set_xlabel("Date", fontsize=12)
        ax.set_ylabel("Price", fontsize=12)
        ax.set_title(
            f"{ticker} - Base Detection (13-52 weeks, max 25% depth)",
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
def _(base_windows, mo, np, ticker, validation_error, weekly_df):
    """Display base window statistics."""
    _output = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 13
        and base_windows is not None
    ):
        # Count eligible and valid bases
        eligible_mask = base_windows.eligible[0, :]
        valid_mask = base_windows.valid[0, :]

        num_eligible = int(eligible_mask.sum())
        num_valid = int(valid_mask.sum())
        num_total = len(base_windows.lengths)

        stats_md = f"""
        ## Base Detection Statistics

        ### Window Analysis
        - **Ticker**: {ticker}
        - **Total weeks analyzed**: {len(weekly_df)}
        - **Candidate windows tested**: {num_total} (13-52 weeks)
        - **Valid windows**: {num_valid}
        - **Eligible bases** (depth ≤ 25%): {num_eligible}
        """

        if num_eligible == 0:
            stats_md += "\n\n**No valid base windows detected.** This could mean:\n"
            stats_md += (
                "- Price is too volatile (all bases exceed 25% depth threshold)\n"
            )
            stats_md += "- Insufficient price history (need at least 13 weeks)\n"
            stats_md += "- Price data contains gaps or invalid values\n"
        else:
            # Find selected base (longest eligible)
            _eligible_indices = np.where(eligible_mask)[0]
            _selected_idx = _eligible_indices[-1]

            _selected_length = base_windows.lengths[_selected_idx]
            _selected_depth = base_windows.depth[0, _selected_idx]
            _selected_hh = base_windows.highest_high[0, _selected_idx]
            _selected_ll = base_windows.lowest_low[0, _selected_idx]
            _selected_start = base_windows.start_idx[0, _selected_idx]

            stats_md += f"""
        ### Selected Base (Longest Eligible)
        - **Length**: {_selected_length} weeks
        - **Depth**: {_selected_depth*100:.2f}%
        - **Highest High**: ${_selected_hh:.2f}
        - **Lowest Low**: ${_selected_ll:.2f}
        - **Start week**: {_selected_start} (0-indexed from beginning)
        - **End week**: {len(weekly_df) - 1} (decision week)
            """

            # Show distribution of depths for all eligible bases
            if num_eligible > 1:
                _eligible_depths = base_windows.depth[0, eligible_mask] * 100
                _eligible_lengths = base_windows.lengths[eligible_mask]

                stats_md += "\n\n### All Eligible Bases\n"
                for _length, _depth in zip(_eligible_lengths, _eligible_depths):
                    _marker = " ← SELECTED" if _length == _selected_length else ""
                    stats_md += f"- **{_length} weeks**: {_depth:.2f}% depth{_marker}\n"

        _output = mo.md(stats_md)

    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
