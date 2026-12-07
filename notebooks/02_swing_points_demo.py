"""Swing Points Demonstration Notebook.

This notebook visualizes swing highs and swing lows detected using the five-bar
pattern detection algorithm. Swing points are marked on weekly candlestick charts
with the week in which each one is confirmed.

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
def _():
    """Import required modules."""
    from datetime import date, timedelta

    import marimo as mo
    import matplotlib.pyplot as plt
    from _support.helpers import (
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.price_chart import draw_candles, first_visible, format_price_axes
    from _support.style import DOWN, FIG_PRICE, UP, finish_figure
    from _support.ui import header, with_data_label
    from matplotlib.lines import Line2D

    from screener.features.swing_points import (
        KIND_HIGH,
        KIND_LOW,
        detect_swing_points,
    )

    return (
        DEFAULT_DEMO_TICKER,
        DOWN,
        FIG_PRICE,
        KIND_HIGH,
        KIND_LOW,
        Line2D,
        UP,
        date,
        detect_swing_points,
        draw_candles,
        finish_figure,
        first_visible,
        format_price_axes,
        get_demo_ticker_suggestions,
        header,
        load_ticker_data,
        mo,
        plt,
        timedelta,
        validate_ticker,
        with_data_label,
    )


@app.cell
def _(header):
    """Display notebook title and description."""
    header(
        "Swing Points Demonstration",
        "Swing highs and swing lows on completed weekly bars, found with the "
        "five-bar pattern.",
        """
        - **Swing High**: a weekly high strictly above the highs of the two
          weeks before and the two weeks after it
        - **Swing Low**: a weekly low strictly below the lows of the two weeks
          before and the two weeks after it
        - **Confirmation**: a swing point is known only two weeks after its
          extreme, when both following weeks have closed. The screener never
          uses a swing point before its confirmation week (no look-ahead)
        - The first two and the last two weeks of a series cannot hold a
          swing point

        The slider sets how many of the most recent swing highs and lows are
        highlighted and labelled with their confirmation week; older ones stay
        visible but faded.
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
    """Create lookback slider widget."""
    lookback_slider = mo.ui.slider(
        start=1,
        stop=10,
        value=5,
        step=1,
        label="Recent swing points to highlight",
        show_value=True,
    )

    lookback_slider  # noqa: B018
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
def _(KIND_HIGH, KIND_LOW, detect_swing_points, validation_error, weekly_df):
    """Detect swing points."""
    if validation_error or weekly_df is None or weekly_df.empty:
        swing_highs = None
        swing_lows = None
    else:
        # Single ticker, so the arrays have shape (1, n_weeks)
        swing_points = detect_swing_points(
            weekly_df["High"].values.reshape(1, -1),
            weekly_df["Low"].values.reshape(1, -1),
        )

        def _select(kind):
            mask = swing_points.kind == kind
            return {
                "extreme_idx": swing_points.extreme_idx[mask],
                "confirm_idx": swing_points.confirm_idx[mask],
                "price": swing_points.price[mask],
            }

        swing_highs = _select(KIND_HIGH)
        swing_lows = _select(KIND_LOW)
    return swing_highs, swing_lows


@app.cell
def _(mo, validation_error, weekly_df):
    """Check for insufficient data."""
    _msg = None
    if not validation_error and (weekly_df is None or len(weekly_df) < 5):
        _msg = mo.callout(
            "Insufficient data for swing point detection (need at least 5 weeks)",
            kind="warn",
        )
    _msg  # noqa: B018


@app.cell
def _(
    DOWN,
    FIG_PRICE,
    Line2D,
    UP,
    draw_candles,
    finish_figure,
    first_visible,
    format_price_axes,
    is_synthetic,
    lookback,
    plt,
    swing_highs,
    swing_lows,
    ticker,
    validation_error,
    weekly_df,
    with_data_label,
):
    """Create weekly candlestick chart with swing points."""
    _output = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= 5
        and swing_highs is not None
        and swing_lows is not None
    ):
        _fig, _ax = plt.subplots(figsize=FIG_PRICE)
        draw_candles(_ax, weekly_df)
        _dates = weekly_df.index

        for _points, _marker, _color, _offset, _va in (
            (swing_highs, "v", DOWN, 12, "bottom"),
            (swing_lows, "^", UP, -12, "top"),
        ):
            # Every swing point, faded; the most recent ones on top
            _ax.scatter(
                _points["extreme_idx"],
                _points["price"] * (1.02 if _marker == "v" else 0.98),
                marker=_marker,
                s=60,
                color=_color,
                alpha=0.3,
                zorder=4,
            )
            _recent = zip(
                _points["extreme_idx"][-lookback:],
                _points["price"][-lookback:],
                _points["confirm_idx"][-lookback:],
                strict=True,
            )
            for _k, (_idx, _price, _confirm) in enumerate(_recent):
                _y = _price * (1.02 if _marker == "v" else 0.98)
                _ax.scatter(
                    _idx,
                    _y,
                    marker=_marker,
                    s=110,
                    color=_color,
                    edgecolor="white",
                    zorder=5,
                )
                # Label with the week the point became known to the screener
                _label = (
                    f"{_dates[_confirm]:%d %b}"
                    if _confirm < len(_dates)
                    else "unconfirmed"
                )
                _ax.annotate(
                    _label,
                    xy=(_idx, _y),
                    # Neighbours alternate between two heights so labels
                    # of close swing points do not overlap
                    xytext=(0, _offset * (1 + _k % 2)),
                    textcoords="offset points",
                    ha="center",
                    va=_va,
                    fontsize=8,
                    color=_color,
                )

        format_price_axes(_ax, weekly_df, first_visible(len(weekly_df)))
        # Head- and footroom (log axis) so the outer labels stay inside the frame
        _bottom, _top = _ax.get_ylim()
        _ax.set_ylim(_bottom / 1.1, _top * 1.1)
        _ax.set_ylabel("Price ($)")
        _ax.set_title(
            f"{ticker} — weekly bars with swing points "
            f"(latest {lookback} of each kind labelled with the week it was confirmed)"
        )
        _ax.legend(
            handles=[
                Line2D([], [], marker="v", ls="", color=DOWN, ms=9, label="Swing high"),
                Line2D([], [], marker="^", ls="", color=UP, ms=9, label="Swing low"),
            ],
            loc="upper left",
        )
        _output = with_data_label(
            finish_figure(_fig, synthetic=is_synthetic), synthetic=is_synthetic
        )
    _output  # noqa: B018


@app.cell
def _(
    is_synthetic,
    mo,
    swing_highs,
    swing_lows,
    validation_error,
    weekly_df,
    with_data_label,
):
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

        _output = with_data_label(
            mo.md(
                f"""
                ## Swing Point Statistics

                - **Weeks analyzed**: {len(weekly_df)}
                - **Swing highs detected**: {num_highs}
                - **Swing lows detected**: {num_lows}
                - **Total swing points**: {num_highs + num_lows}
                """
            ),
            synthetic=is_synthetic,
        )
    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
