"""Resistance Clustering Demonstration Notebook.

This notebook visualizes how swing highs are clustered into resistance zones
using the ATR-based clustering algorithm. Resistance zones are identified by
grouping swing highs that are within one ATR of each other.

Key concepts:
- **Swing High**: A weekly high that exceeds the highs of its neighbors
- **ATR (Average True Range)**: Measures volatility (default: 14-week ATR)
- **Resistance Zone**: A cluster of swing highs within one ATR of each other
- **Winning Cluster**: The cluster with the most touches (swing highs)
- **Resistance Level**: The median price of the winning cluster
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

    # Import feature detection modules
    try:
        from src.screener.features.atr import atr

        atr_available = True
    except ImportError:
        atr_available = False
        atr = None

    try:
        from src.screener.features.resistance import SpanClusterRule, find_resistance

        resistance_available = True
    except ImportError:
        resistance_available = False
        find_resistance = None
        SpanClusterRule = None

    try:
        from src.screener.features.swing_points import detect_swing_points

        swing_points_available = True
    except ImportError:
        swing_points_available = False
        detect_swing_points = None
    return (
        DEFAULT_DEMO_TICKER,
        SpanClusterRule,
        add_synthetic_watermark,
        atr,
        atr_available,
        date,
        detect_swing_points,
        find_resistance,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        np,
        plt,
        resistance_available,
        swing_points_available,
        timedelta,
        validate_ticker,
    )


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Resistance Clustering Demonstration

        Visualize how swing highs are grouped into resistance zones using ATR-based clustering.

        **How it works:**
        1. Detect all swing highs on weekly data
        2. Calculate ATR(14) to measure volatility
        3. Group swing highs that are within 1 ATR of each other
        4. The cluster with the most touches becomes the resistance zone
        5. The resistance level is the median price of that cluster

        **What you'll see:**
        - Weekly candlestick chart
        - All swing highs marked as points
        - Swing highs color-coded by which cluster they belong to
        - Yellow bands showing identified resistance zones
        - Metrics on ATR, number of touches, and resistance level

        Adjust the ATR multiplier to see how different threshold values affect clustering.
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
def _(mo):
    """Create ATR multiplier slider widget."""
    atr_multiplier_slider = mo.ui.slider(
        start=0.5,
        stop=3.0,
        value=1.0,
        step=0.1,
        label="ATR Multiplier (clustering threshold)",
        show_value=True,
    )

    mo.md(
        f"""
        **ATR Multiplier:** {atr_multiplier_slider}

        *Controls the clustering threshold. Higher values group more swing highs together.*
        """
    )
    return (atr_multiplier_slider,)


@app.cell
def _(atr_multiplier_slider, ticker_input, validate_ticker):
    """Validate ticker input and get parameters."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    atr_multiplier = atr_multiplier_slider.value
    return atr_multiplier, ticker, validation_error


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
def _(atr, atr_available, atr_multiplier, np, validation_error, weekly_df):
    """Calculate ATR on weekly data."""
    if validation_error or weekly_df is None or weekly_df.empty or not atr_available:
        atr_value = None
        atr_with_multiplier = None
    else:
        # Prepare arrays for ATR calculation (shape: (1, n_weeks) for single ticker)
        _high_array = weekly_df["High"].values.reshape(1, -1)
        _low_array = weekly_df["Low"].values.reshape(1, -1)
        _close_array = weekly_df["Close"].values.reshape(1, -1)

        # Calculate ATR(14)
        atr_values, _ = atr(_high_array, _low_array, _close_array, period=14)

        # Get the most recent ATR value (last bar)
        last_atr = atr_values[0, -1]

        if np.isfinite(last_atr) and last_atr > 0:
            atr_value = float(last_atr)
            atr_with_multiplier = atr_value * atr_multiplier
        else:
            atr_value = None
            atr_with_multiplier = None
    return atr_value, atr_with_multiplier


@app.cell
def _(
    detect_swing_points,
    swing_points_available,
    validation_error,
    weekly_df,
):
    """Detect swing highs."""
    if (
        validation_error
        or weekly_df is None
        or weekly_df.empty
        or not swing_points_available
    ):
        swing_highs_data = None
    else:
        # Prepare arrays for detection (single ticker, so shape is (1, n_weeks))
        _high_array = weekly_df["High"].values.reshape(1, -1)
        _low_array = weekly_df["Low"].values.reshape(1, -1)

        # Detect swing points
        swing_points = detect_swing_points(_high_array, _low_array)

        # Extract only swing highs (ticker index is 0 since we have only one ticker)
        high_mask = swing_points.kind == 0  # KIND_HIGH

        swing_highs_data = {
            "extreme_idx": swing_points.extreme_idx[high_mask],
            "confirm_idx": swing_points.confirm_idx[high_mask],
            "price": swing_points.price[high_mask],
        }
    return (swing_highs_data,)


@app.cell
def _(
    SpanClusterRule,
    atr_with_multiplier,
    find_resistance,
    resistance_available,
    swing_highs_data,
    validation_error,
):
    """Find resistance zones using clustering."""
    if (
        validation_error
        or swing_highs_data is None
        or not resistance_available
        or atr_with_multiplier is None
    ):
        resistance_result = None
        all_clusters = None
    else:
        # Get swing high prices
        swing_high_prices = swing_highs_data["price"]

        if len(swing_high_prices) == 0:
            resistance_result = None
            all_clusters = None
        else:
            # Find resistance using the clustering algorithm
            resistance_result = find_resistance(swing_high_prices, atr_with_multiplier)

            # Also get all clusters for visualization
            # We'll manually run the clustering to show all groups
            rule = SpanClusterRule()
            all_clusters = rule.candidates(swing_high_prices, atr_with_multiplier)
    return all_clusters, resistance_result


@app.cell
def _(
    atr_available,
    mo,
    resistance_available,
    swing_points_available,
    validation_error,
    weekly_df,
):
    """Check for insufficient data or missing modules."""
    _msg = None
    if not validation_error:
        if not swing_points_available:
            _msg = mo.callout(
                "Swing points module not available - cannot detect swing points",
                kind="warn",
            )
        elif not atr_available:
            _msg = mo.callout(
                "ATR module not available - cannot calculate volatility", kind="warn"
            )
        elif not resistance_available:
            _msg = mo.callout(
                "Resistance module not available - cannot cluster swing highs",
                kind="warn",
            )
        elif weekly_df is None or len(weekly_df) < 5:
            _msg = mo.callout(
                "Insufficient data for analysis (need at least 5 weeks)", kind="warn"
            )
    _msg  # noqa: B018


@app.cell
def _(
    add_synthetic_watermark,
    all_clusters,
    atr_multiplier,
    atr_with_multiplier,
    is_synthetic,
    np,
    plt,
    resistance_result,
    swing_highs_data,
    ticker,
    timedelta,
    validation_error,
    weekly_df,
):
    """Create weekly candlestick chart with resistance zones."""
    _fig = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 5
        and swing_highs_data is not None
        and atr_with_multiplier is not None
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

        # Prepare cluster membership coloring
        _swing_high_prices = swing_highs_data["price"]
        _swing_high_indices = swing_highs_data["extreme_idx"]

        # Create cluster membership mapping
        _cluster_membership = np.full(len(_swing_high_prices), -1, dtype=np.int64)
        if all_clusters:
            for _cluster_id, _cluster_indices in enumerate(all_clusters):
                _cluster_membership[_cluster_indices] = _cluster_id

        # Define colors for clusters (cycle through if more than 10)
        _cluster_colors = [
            "blue",
            "purple",
            "orange",
            "cyan",
            "magenta",
            "brown",
            "pink",
            "gray",
            "olive",
            "navy",
        ]

        # Plot all swing highs color-coded by cluster
        for _i, (idx, price) in enumerate(zip(_swing_high_indices, _swing_high_prices)):
            _cluster_id = _cluster_membership[_i]
            if _cluster_id >= 0:
                color = _cluster_colors[_cluster_id % len(_cluster_colors)]
            else:
                color = "lightgray"  # Unclustered points

            ax.scatter(
                dates[idx],
                price,
                color=color,
                s=100,
                marker="o",
                zorder=5,
                edgecolors="black",
                linewidths=1.5,
                alpha=0.8,
            )

        # Draw resistance zones as horizontal bands
        if all_clusters:
            for _cluster_id, _cluster_indices in enumerate(all_clusters):
                _cluster_prices = _swing_high_prices[_cluster_indices]
                _min_price = float(_cluster_prices.min())
                _max_price = float(_cluster_prices.max())

                # Draw the band
                ax.axhspan(
                    _min_price,
                    _max_price,
                    alpha=0.2,
                    color="yellow",
                    zorder=1,
                )

                # Draw median line for this cluster
                _median_price = float(np.median(_cluster_prices))
            
                # Check if this is the winning cluster
                _is_winner = False
                if (
                    resistance_result
                    and resistance_result.level is not None
                    and len(resistance_result.indices) > 0
                ):
                    _winning_prices = _swing_high_prices[resistance_result.indices]
                    if np.array_equal(np.sort(_cluster_prices), np.sort(_winning_prices)):
                        _is_winner = True
            
                # Draw median line for each cluster
                if _is_winner:
                    # Winning cluster: thick solid line
                    ax.axhline(
                        _median_price,
                        color="darkgoldenrod",
                        linewidth=2.5,
                        linestyle="-",
                        label=f"Resistance Level: ${_median_price:.2f} ({len(_cluster_indices)} touches)",
                        zorder=4,
                    )
                else:
                    # Other clusters: thin dashed line
                    ax.axhline(
                        _median_price,
                        color="gray",
                        linewidth=1,
                        linestyle=":",
                        alpha=0.6,
                        zorder=3,
                    )

        ax.set_xlabel("Date", fontsize=12)
        ax.set_ylabel("Price", fontsize=12)
        ax.set_title(
            f"{ticker} - Resistance Clustering (ATR Multiplier: {atr_multiplier:.1f}x)",
            fontsize=14,
            weight="bold",
        )
        ax.grid(True, alpha=0.3)
    
        # Add a legend entry for other cluster medians if there are multiple clusters
        if all_clusters and len(all_clusters) > 1:
            from matplotlib.lines import Line2D
            handles, labels = ax.get_legend_handles_labels()
            # Add explanation for gray dotted lines
            handles.append(Line2D([0], [0], color='gray', linewidth=1, 
                                  linestyle=':', alpha=0.6))
            labels.append('Other cluster medians')
            ax.legend(handles=handles, labels=labels, loc="upper left")
        else:
            ax.legend(loc="upper left")

        plt.tight_layout()

        # Add synthetic data watermark if applicable
        if is_synthetic:
            add_synthetic_watermark(_fig)

    # Return figure for display
    _fig  # noqa: B018


@app.cell
def _(
    all_clusters,
    atr_multiplier,
    atr_value,
    atr_with_multiplier,
    mo,
    np,
    resistance_result,
    swing_highs_data,
    validation_error,
    weekly_df,
):
    """Display resistance clustering statistics."""
    _output = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 5
        and swing_highs_data is not None
        and atr_value is not None
    ):
        num_swing_highs = len(swing_highs_data["price"])

        # Build statistics
        stats_md = f"""
        ## Resistance Clustering Statistics

        ### ATR Metrics
        - **ATR(14) value**: ${atr_value:.2f}
        - **ATR multiplier**: {atr_multiplier:.1f}x
        - **Clustering threshold**: ${atr_with_multiplier:.2f}
          *(Swing highs within this distance are grouped together)*

        ### Swing High Detection
        - **Total swing highs detected**: {num_swing_highs}
        """

        if num_swing_highs == 0:
            stats_md += "\n*No swing highs detected - cannot identify resistance zones*"
        elif all_clusters is None or len(all_clusters) == 0:
            stats_md += "\n*No valid resistance zones found with current parameters*"
        else:
            stats_md += f"\n- **Number of clusters found**: {len(all_clusters)}\n"

            if resistance_result and resistance_result.level is not None:
                stats_md += f"""
        ### Resistance Zone (Winning Cluster)
        - **Resistance level**: ${resistance_result.level:.2f} *(median of cluster)*
        - **Number of touches**: {resistance_result.touches}
        - **Meets minimum threshold**: {"✓ Yes" if resistance_result.meets_minimum else "✗ No"}
        - **Is R+ (3+ touches)**: {"✓ Yes" if resistance_result.is_plus else "✗ No"}
                """
            else:
                stats_md += "\n*No winning cluster found (insufficient touches)*\n"

            # Show cluster details
            stats_md += "\n### Cluster Breakdown\n"
            for i, cluster_indices in enumerate(all_clusters):
                cluster_prices = swing_highs_data["price"][cluster_indices]
                min_price = float(cluster_prices.min())
                max_price = float(cluster_prices.max())
                median_price = float(np.median(cluster_prices))
                num_touches = len(cluster_indices)

                is_winner = False
                if (
                    resistance_result
                    and resistance_result.level is not None
                    and len(resistance_result.indices) > 0
                ):
                    winning_prices = swing_highs_data["price"][
                        resistance_result.indices
                    ]
                    if np.array_equal(np.sort(cluster_prices), np.sort(winning_prices)):
                        is_winner = True

                winner_marker = " **← WINNING CLUSTER**" if is_winner else ""

                stats_md += f"""
    - **Cluster {i + 1}**: {num_touches} touches, range ${min_price:.2f} - ${max_price:.2f}, median ${median_price:.2f}{winner_marker}
                    """

        _output = mo.md(stats_md)

    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
