"""Swing Points Demonstration Notebook.

This notebook visualizes swing highs and swing lows detected using the five-bar
pattern detection algorithm. Swing points are marked on weekly candlestick charts
with their confirmation bar numbers.

Key concepts:
- **Swing High**: A high that is strictly greater than the highs of two weeks
  before and after it
- **Swing Low**: A low that is strictly lower than the lows of two weeks
  before and after it
- **Confirmation**: Each swing point is confirmed two bars after its occurrence
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Swing Points Demonstration

        Visualize swing highs and swing lows using the five-bar pattern detection.

        **What are swing points?**
        - **Swing High**: A weekly high that exceeds all four neighboring weeks (2 before, 2 after)
        - **Swing Low**: A weekly low that is lower than all four neighboring weeks
        - **Confirmation**: Points are confirmed 2 weeks after they occur (no look-ahead)

        Adjust the lookback parameter to see how many recent swing points to highlight.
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

    # Import swing points detection
    try:
        from src.screener.features.swing_points import detect_swing_points

        swing_points_available = True
    except ImportError:
        swing_points_available = False
        detect_swing_points = None
    return (
        DEFAULT_DEMO_TICKER,
        add_synthetic_watermark,
        date,
        detect_swing_points,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        plt,
        swing_points_available,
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
def _(mo):
    """Create lookback slider widget."""
    lookback_slider = mo.ui.slider(
        start=1,
        stop=10,
        value=5,
        step=1,
        label="Number of recent swing points to highlight",
        show_value=True,
    )

    mo.md(f"**Lookback Parameter:** {lookback_slider}")
    return (lookback_slider,)


@app.cell
def _(lookback_slider, ticker_input, validate_ticker):
    """Validate ticker input and get parameters."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    lookback = lookback_slider.value
    return lookback, ticker, validation_error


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
        start_date = end_date - timedelta(days=2 * 365)

        df = load_ticker_data(
            ticker=ticker,
            start_date=start_date,
            end_date=end_date,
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
    detect_swing_points,
    swing_points_available,
    validation_error,
    weekly_df,
):
    """Detect swing points."""
    if (
        validation_error
        or weekly_df is None
        or weekly_df.empty
        or not swing_points_available
    ):
        swing_points = None
        swing_highs = None
        swing_lows = None
    else:
        # Prepare arrays for detection (single ticker, so shape is (1, n_weeks))
        high_array = weekly_df["High"].values.reshape(1, -1)
        low_array = weekly_df["Low"].values.reshape(1, -1)

        # Detect swing points
        swing_points = detect_swing_points(high_array, low_array)

        # Extract highs and lows (ticker index is 0 since we have only one ticker)
        high_mask = swing_points.kind == 0  # KIND_HIGH
        low_mask = swing_points.kind == 1  # KIND_LOW

        swing_highs = {
            "extreme_idx": swing_points.extreme_idx[high_mask],
            "confirm_idx": swing_points.confirm_idx[high_mask],
            "price": swing_points.price[high_mask],
        }

        swing_lows = {
            "extreme_idx": swing_points.extreme_idx[low_mask],
            "confirm_idx": swing_points.confirm_idx[low_mask],
            "price": swing_points.price[low_mask],
        }
    return swing_highs, swing_lows


@app.cell
def _(mo, swing_points_available, validation_error, weekly_df):
    """Check for insufficient data or missing module."""
    _msg = None
    if not validation_error:
        if not swing_points_available:
            _msg = mo.callout(
                "Swing points module not available - cannot detect swing points",
                kind="warn",
            )
        elif weekly_df is None or len(weekly_df) < 5:
            _msg = mo.callout(
                "Insufficient data for swing point detection (need at least 5 weeks)",
                kind="warn",
            )
    _msg  # noqa: B018


@app.cell
def _(
    add_synthetic_watermark,
    is_synthetic,
    lookback,
    plt,
    swing_highs,
    swing_lows,
    ticker,
    timedelta,
    validation_error,
    weekly_df,
):
    """Create weekly candlestick chart with swing points."""
    _fig = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 5
        and swing_highs is not None
        and swing_lows is not None
    ):
        _fig, ax = plt.subplots(figsize=(14, 8))

        # Plot candlesticks
        dates = weekly_df.index
        opens = weekly_df["Open"].values
        highs = weekly_df["High"].values
        lows = weekly_df["Low"].values
        closes = weekly_df["Close"].values

        # Create candlestick chart manually
        for i, (d, o, h, l, c) in enumerate(zip(dates, opens, highs, lows, closes)):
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

        # Determine which swing points to highlight (most recent N based on lookback)
        # Get indices of recent swing points
        if len(swing_highs["extreme_idx"]) > 0:
            recent_high_indices = swing_highs["extreme_idx"][-lookback:]
            recent_high_prices = swing_highs["price"][-lookback:]
            recent_high_confirms = swing_highs["confirm_idx"][-lookback:]

            # Plot swing highs
            for idx, price, confirm_idx in zip(
                recent_high_indices, recent_high_prices, recent_high_confirms
            ):
                ax.scatter(
                    dates[idx],
                    price,
                    color="red",
                    s=100,
                    marker="v",
                    zorder=5,
                    edgecolors="darkred",
                    linewidths=1.5,
                )
                # Annotate with confirmation bar number
                ax.annotate(
                    f"C: {confirm_idx}",
                    xy=(dates[idx], price),
                    xytext=(0, 10),
                    textcoords="offset points",
                    ha="center",
                    fontsize=8,
                    color="darkred",
                    weight="bold",
                )

        if len(swing_lows["extreme_idx"]) > 0:
            recent_low_indices = swing_lows["extreme_idx"][-lookback:]
            recent_low_prices = swing_lows["price"][-lookback:]
            recent_low_confirms = swing_lows["confirm_idx"][-lookback:]

            # Plot swing lows
            for idx, price, confirm_idx in zip(
                recent_low_indices, recent_low_prices, recent_low_confirms
            ):
                ax.scatter(
                    dates[idx],
                    price,
                    color="green",
                    s=100,
                    marker="^",
                    zorder=5,
                    edgecolors="darkgreen",
                    linewidths=1.5,
                )
                # Annotate with confirmation bar number
                ax.annotate(
                    f"C: {confirm_idx}",
                    xy=(dates[idx], price),
                    xytext=(0, -15),
                    textcoords="offset points",
                    ha="center",
                    fontsize=8,
                    color="darkgreen",
                    weight="bold",
                )

        ax.set_xlabel("Date", fontsize=12)
        ax.set_ylabel("Price", fontsize=12)
        ax.set_title(
            f"{ticker} - Weekly Candlestick Chart with Swing Points (Last {lookback} Points)",
            fontsize=14,
            weight="bold",
        )
        ax.grid(True, alpha=0.3)

        # Add legend
        from matplotlib.lines import Line2D

        legend_elements = [
            Line2D(
                [0],
                [0],
                marker="v",
                color="w",
                markerfacecolor="red",
                markersize=10,
                label="Swing High",
                markeredgecolor="darkred",
            ),
            Line2D(
                [0],
                [0],
                marker="^",
                color="w",
                markerfacecolor="green",
                markersize=10,
                label="Swing Low",
                markeredgecolor="darkgreen",
            ),
        ]
        ax.legend(handles=legend_elements, loc="upper left")

        plt.tight_layout()

        # Add synthetic data watermark if applicable
        if is_synthetic:
            add_synthetic_watermark(_fig)

    # Return figure for display
    _fig  # noqa: B018


@app.cell
def _(mo, swing_highs, swing_lows, validation_error, weekly_df):
    """Display swing point statistics."""
    _output = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 5
        and swing_highs is not None
        and swing_lows is not None
    ):
        num_highs = len(swing_highs["extreme_idx"])
        num_lows = len(swing_lows["extreme_idx"])
        total_weeks = len(weekly_df)

        _output = mo.md(
            f"""
            ## Swing Point Statistics

            - **Total weeks analyzed**: {total_weeks}
            - **Swing highs detected**: {num_highs}
            - **Swing lows detected**: {num_lows}
            - **Total swing points**: {num_highs + num_lows}

            *Note*: Swing points require 2 weeks before and after for confirmation,
            so the first 2 and last 2 weeks cannot have swing points.
            """
        )
    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
