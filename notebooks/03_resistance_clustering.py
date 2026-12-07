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
    from datetime import date, timedelta

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd
    from _support.helpers import (
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.price_chart import draw_candles, first_visible, format_price_axes
    from _support.style import (
        CATEGORICAL,
        FAINT,
        FIG_PRICE,
        MUTED,
        RESISTANCE,
        finish_figure,
    )
    from _support.ui import data_table, header, with_data_label
    from matplotlib.lines import Line2D

    from screener.features.atr import atr
    from screener.features.resistance import SpanClusterRule, find_resistance
    from screener.features.swing_points import KIND_HIGH, detect_swing_points

    return (
        data_table,
        CATEGORICAL,
        DEFAULT_DEMO_TICKER,
        FAINT,
        FIG_PRICE,
        KIND_HIGH,
        Line2D,
        MUTED,
        RESISTANCE,
        SpanClusterRule,
        atr,
        date,
        detect_swing_points,
        draw_candles,
        find_resistance,
        finish_figure,
        first_visible,
        format_price_axes,
        get_demo_ticker_suggestions,
        header,
        load_ticker_data,
        mo,
        np,
        pd,
        plt,
        timedelta,
        validate_ticker,
        with_data_label,
    )


@app.cell
def _(header):
    """Display notebook title and description."""
    header(
        "Resistance Clustering Demonstration",
        "How weekly swing highs are grouped into resistance zones with an "
        "ATR-based threshold.",
        """
        1. Detect all swing highs on completed weekly bars
        2. Compute ATR(14) on the same weekly bars to measure volatility
        3. Group swing highs whose price span is at most one ATR
           (times the multiplier below)
        4. The cluster with the most touches wins; ties go to the higher median
        5. The resistance level is the median price of the winning cluster.
           Two touches are the minimum, three or more make it **R+**

        On the chart each cluster has its own colour and a shaded band from
        its lowest to its highest swing high. The winning level is the solid
        line; other cluster medians are dotted. Grey points belong to no
        cluster.

        The screener uses a multiplier of 1.0. Other values are for
        exploration only.
        """,
    )


@app.cell
def _(DEFAULT_DEMO_TICKER, get_demo_ticker_suggestions, mo):
    """Create ticker input widget."""
    ticker_input = mo.ui.text(
        value=DEFAULT_DEMO_TICKER,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label="Ticker symbol",
    )

    ticker_input  # noqa: B018
    return (ticker_input,)


@app.cell
def _(mo):
    """Create ATR multiplier slider widget."""
    atr_multiplier_slider = mo.ui.slider(
        start=0.5,
        stop=3.0,
        value=1.0,
        step=0.1,
        label="ATR multiplier (clustering threshold)",
        show_value=True,
    )

    mo.vstack(
        [
            atr_multiplier_slider,
            mo.md("*Higher values group more swing highs together.*"),
        ]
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
        # Two years of daily bars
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
def _(df, validation_error):
    """Resample to weekly frequency."""
    from _support.weekly import to_weekly as _to_weekly

    if validation_error or df is None or df.empty:
        weekly_df = None
    else:
        # Completed NYSE weeks only (same weeks as the screener)
        weekly_df = _to_weekly(df)
    return (weekly_df,)


@app.cell
def _(atr, atr_multiplier, np, validation_error, weekly_df):
    """Calculate ATR on weekly data."""
    if validation_error or weekly_df is None or weekly_df.empty:
        atr_value = None
        atr_with_multiplier = None
    else:
        # Single ticker, so the arrays have shape (1, n_weeks)
        atr_values, _ = atr(
            weekly_df["High"].values.reshape(1, -1),
            weekly_df["Low"].values.reshape(1, -1),
            weekly_df["Close"].values.reshape(1, -1),
            period=14,
        )
        last_atr = atr_values[0, -1]

        if np.isfinite(last_atr) and last_atr > 0:
            atr_value = float(last_atr)
            atr_with_multiplier = atr_value * atr_multiplier
        else:
            atr_value = None
            atr_with_multiplier = None
    return atr_value, atr_with_multiplier


@app.cell
def _(KIND_HIGH, detect_swing_points, validation_error, weekly_df):
    """Detect swing highs."""
    if validation_error or weekly_df is None or weekly_df.empty:
        swing_highs_data = None
    else:
        swing_points = detect_swing_points(
            weekly_df["High"].values.reshape(1, -1),
            weekly_df["Low"].values.reshape(1, -1),
        )
        high_mask = swing_points.kind == KIND_HIGH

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
    np,
    swing_highs_data,
    validation_error,
):
    """Find resistance zones using clustering."""
    if (
        validation_error
        or swing_highs_data is None
        or atr_with_multiplier is None
        or len(swing_highs_data["price"]) == 0
    ):
        resistance_result = None
        all_clusters = None
        winner_id = None
    else:
        _prices = swing_highs_data["price"]
        resistance_result = find_resistance(_prices, atr_with_multiplier)
        # Every candidate cluster, so the losing ones can be shown too
        all_clusters = SpanClusterRule().candidates(_prices, atr_with_multiplier)

        # Index of the winning cluster in all_clusters, matched by members
        winner_id = None
        if resistance_result.level is not None:
            _winner = set(resistance_result.indices.tolist())
            for _cid, _members in enumerate(all_clusters):
                if set(np.asarray(_members).tolist()) == _winner:
                    winner_id = _cid
                    break
    return all_clusters, resistance_result, winner_id


@app.cell
def _(mo, validation_error, weekly_df):
    """Check for insufficient data."""
    _msg = None
    if not validation_error and (weekly_df is None or len(weekly_df) < 5):
        _msg = mo.callout(
            "Insufficient data for analysis (need at least 5 weeks)", kind="warn"
        )
    _msg  # noqa: B018


@app.cell
def _(
    CATEGORICAL,
    FAINT,
    FIG_PRICE,
    Line2D,
    MUTED,
    RESISTANCE,
    all_clusters,
    atr_multiplier,
    draw_candles,
    finish_figure,
    first_visible,
    format_price_axes,
    is_synthetic,
    np,
    plt,
    swing_highs_data,
    ticker,
    validation_error,
    weekly_df,
    winner_id,
    with_data_label,
):
    """Create weekly candlestick chart with resistance zones."""
    _output = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 5
        and swing_highs_data is not None
        and all_clusters is not None
    ):
        _fig, _ax = plt.subplots(figsize=FIG_PRICE)
        draw_candles(_ax, weekly_df)
        _prices = swing_highs_data["price"]
        _weeks = swing_highs_data["extreme_idx"]

        # Unclustered swing highs first, in grey
        _clustered = np.zeros(len(_prices), dtype=bool)
        for _members in all_clusters:
            _clustered[_members] = True
        _ax.scatter(
            _weeks[~_clustered],
            _prices[~_clustered],
            s=60,
            color=FAINT,
            edgecolor=MUTED,
            zorder=5,
        )

        for _cid, _members in enumerate(all_clusters):
            _color = CATEGORICAL[_cid % len(CATEGORICAL)]
            _cluster_prices = _prices[_members]
            _ax.axhspan(
                float(_cluster_prices.min()),
                float(_cluster_prices.max()),
                color=_color,
                alpha=0.12,
                zorder=1,
            )
            _ax.scatter(
                _weeks[_members],
                _cluster_prices,
                s=70,
                color=_color,
                edgecolor="white",
                zorder=6,
            )
            _median = float(np.median(_cluster_prices))
            if _cid == winner_id:
                _ax.axhline(
                    _median,
                    color=RESISTANCE,
                    linewidth=2.2,
                    zorder=4,
                    label=f"Resistance {_median:,.2f} ({len(_members)} touches)",
                )
            else:
                _ax.axhline(_median, color=MUTED, linewidth=1, linestyle=":", zorder=3)

        format_price_axes(_ax, weekly_df, first_visible(len(weekly_df)))
        _ax.set_ylabel("Price ($)")
        _ax.set_title(
            f"{ticker} — resistance clustering (ATR multiplier {atr_multiplier:.1f}×)"
        )
        _handles, _labels = _ax.get_legend_handles_labels()
        _handles += [
            Line2D(
                [],
                [],
                marker="o",
                ls="",
                color=CATEGORICAL[0],
                label="Clustered (colour = cluster)",
            ),
            Line2D([], [], marker="o", ls="", color=FAINT, label="Not clustered"),
            Line2D([], [], color=MUTED, ls=":", label="Other cluster medians"),
        ]
        _ax.legend(handles=_handles, loc="upper left")
        _output = with_data_label(
            finish_figure(_fig, synthetic=is_synthetic), synthetic=is_synthetic
        )
    _output  # noqa: B018


@app.cell
def _(
    all_clusters,
    atr_multiplier,
    atr_value,
    atr_with_multiplier,
    data_table,
    is_synthetic,
    mo,
    np,
    pd,
    resistance_result,
    swing_highs_data,
    validation_error,
    weekly_df,
    winner_id,
    with_data_label,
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
        _n_highs = len(swing_highs_data["price"])
        _summary = f"""
        ## Resistance Clustering Statistics

        - **ATR(14)**: {atr_value:,.2f}
        - **ATR multiplier**: {atr_multiplier:.1f}×
        - **Clustering threshold**: {atr_with_multiplier:,.2f}
          (largest price span inside one cluster)
        - **Swing highs detected**: {_n_highs}
        """

        _parts = []
        if _n_highs == 0:
            _summary += "\nNo swing highs, so no resistance zone."
        elif not all_clusters:
            _summary += "\nNo cluster found with the current threshold."
        elif resistance_result is None or resistance_result.level is None:
            _summary += "\nNo cluster reaches the minimum of two touches."
        else:
            _summary += f"""
        - **Resistance level**: {resistance_result.level:,.2f}
          (median of the winning cluster)
        - **Touches**: {resistance_result.touches}
        - **R+ (3 or more touches)**:
          {"✓ Yes" if resistance_result.is_plus else "✗ No"}
        """

        if all_clusters:
            _rows = []
            for _cid, _members in enumerate(all_clusters):
                _cp = swing_highs_data["price"][_members]
                _rows.append(
                    {
                        "Cluster": _cid + 1,
                        "Touches": len(_members),
                        "Low": f"{float(_cp.min()):,.2f}",
                        "High": f"{float(_cp.max()):,.2f}",
                        "Median": f"{float(np.median(_cp)):,.2f}",
                        "Winner": "✓ Winner" if _cid == winner_id else "",
                    }
                )
            _parts = [
                mo.md("### Cluster Breakdown"),
                data_table(pd.DataFrame(_rows), numeric=["Low", "High", "Median"]),
            ]

        _output = with_data_label(
            mo.vstack([mo.md(_summary), *_parts]), synthetic=is_synthetic
        )
    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
