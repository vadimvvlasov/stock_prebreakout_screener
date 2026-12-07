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
        BASE,
        FAINT,
        FIG_TWO_PANEL,
        GRID_ALPHA,
        HIGHLIGHT,
        MOVING_AVERAGE,
        finish_figure,
    )
    from _support.ui import (
        as_of_picker,
        data_table,
        header,
        history_start,
        with_data_label,
    )

    from screener.features.base_windows import enumerate_base_windows
    from screener.features.trend_ma import sma

    return (
        data_table,
        BASE,
        DEFAULT_DEMO_TICKER,
        FAINT,
        FIG_TWO_PANEL,
        GRID_ALPHA,
        HIGHLIGHT,
        MOVING_AVERAGE,
        as_of_picker,
        draw_candles,
        enumerate_base_windows,
        finish_figure,
        first_visible,
        format_price_axes,
        get_demo_ticker_suggestions,
        header,
        history_start,
        load_ticker_data,
        mo,
        np,
        pd,
        plt,
        sma,
        validate_ticker,
        with_data_label,
    )


@app.cell
def _(header):
    """Display notebook title and description."""
    header(
        "Base Detection Visualization",
        "Candidate base windows of 13 to 52 weeks ending at the latest "
        "completed week, and their depth.",
        """
        - **Base window**: the last *N* completed weeks, for every *N* from
          13 to 52. All windows end at the decision week (the latest
          completed week)
        - **Depth**: (highest high − lowest low) / highest high of the window
        - **Eligible base**: a valid window with depth ≤ 25%
        - **30-week MA**: simple moving average of weekly closes, the trend
          reference

        This notebook highlights the **longest** eligible window. The full
        screener (notebook 07) scores every eligible window and keeps the best
        one (ADR-013), so its choice can differ.

        The lower panel shows the depth of every window length; bars below
        the depth limit are eligible.

        **Controls.** *As of* replays the screen on a past day: no bar after
        it is read. The window range and depth limit default to the spec
        values (13–52 weeks, 25%); other values are for exploration only and
        are not what the screener uses.
        """,
    )


@app.cell
def _(DEFAULT_DEMO_TICKER, as_of_picker, get_demo_ticker_suggestions, mo):
    """Ticker, as-of date, window range and depth limit."""
    ticker_input = mo.ui.text(
        value=DEFAULT_DEMO_TICKER,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label="Ticker symbol",
    )
    as_of_input = as_of_picker()
    weeks_input = mo.ui.range_slider(
        start=8,
        stop=78,
        value=[13, 52],
        show_value=True,
        label="Window length, weeks (spec 13–52)",
    )
    depth_input = mo.ui.slider(
        start=10,
        stop=40,
        value=25,
        show_value=True,
        label="Max depth, % (spec 25)",
    )

    mo.hstack(
        [ticker_input, as_of_input, weeks_input, depth_input],
        justify="start",
        gap=2,
        wrap=True,
    )
    return as_of_input, depth_input, ticker_input, weeks_input


@app.cell
def _(as_of_input, depth_input, ticker_input, validate_ticker, weeks_input):
    """Validate ticker input and read the controls."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    as_of = as_of_input.value
    min_weeks, max_weeks = (int(w) for w in weeks_input.value)
    max_depth = depth_input.value / 100
    return as_of, max_depth, max_weeks, min_weeks, ticker, validation_error


@app.cell
def _(mo, validation_error):
    """Show validation error if ticker is invalid."""
    _msg = None
    if validation_error:
        _msg = mo.callout(validation_error, kind="danger")
    _msg  # noqa: B018


@app.cell
def _(as_of, history_start, load_ticker_data, ticker, validation_error):
    """Load ticker data with synthetic fallback."""
    if validation_error:
        df = None
        is_synthetic = False
    else:
        # Two years of daily bars up to the as-of day; the longest window
        # (78 weeks) still fits
        df = load_ticker_data(
            ticker=ticker,
            start_date=history_start(as_of, 2),
            end_date=as_of,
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
def _(
    enumerate_base_windows,
    max_depth,
    max_weeks,
    min_weeks,
    np,
    validation_error,
    weekly_df,
):
    """Enumerate base windows and pick the longest eligible one."""
    if validation_error or weekly_df is None or weekly_df.empty:
        base_windows = None
        selected_base_idx = None
    else:
        # Single ticker, so the arrays have shape (1, n_weeks)
        base_windows = enumerate_base_windows(
            weekly_df["High"].values.reshape(1, -1),
            weekly_df["Low"].values.reshape(1, -1),
            min_weeks=min_weeks,
            max_weeks=max_weeks,
            max_depth=max_depth,
        )
        # Lengths ascend, so the last eligible window is the longest
        _eligible = np.where(base_windows.eligible[0, :])[0]
        selected_base_idx = int(_eligible[-1]) if len(_eligible) else None
    return base_windows, selected_base_idx


@app.cell
def _(sma, validation_error, weekly_df):
    """Calculate 30-week MA."""
    if validation_error or weekly_df is None or weekly_df.empty:
        ma_30w = None
    else:
        ma_30w = sma(weekly_df["Close"].values.reshape(1, -1), window=30)[0, :]
    return (ma_30w,)


@app.cell
def _(min_weeks, mo, validation_error, weekly_df):
    """Check for insufficient data."""
    _msg = None
    if not validation_error and (weekly_df is None or len(weekly_df) < min_weeks):
        _msg = mo.callout(
            f"Insufficient data for base detection (need at least {min_weeks} weeks)",
            kind="warn",
        )
    _msg  # noqa: B018


@app.cell
def _(
    BASE,
    FAINT,
    FIG_TWO_PANEL,
    GRID_ALPHA,
    HIGHLIGHT,
    MOVING_AVERAGE,
    as_of,
    base_windows,
    draw_candles,
    finish_figure,
    first_visible,
    format_price_axes,
    is_synthetic,
    ma_30w,
    max_depth,
    max_weeks,
    min_weeks,
    np,
    plt,
    selected_base_idx,
    ticker,
    validation_error,
    weekly_df,
    with_data_label,
):
    """Create weekly chart with the selected base and a depth panel."""
    _output = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= min_weeks
        and base_windows is not None
        and ma_30w is not None
    ):
        _fig, (_ax, _depth_ax) = plt.subplots(
            2, 1, figsize=FIG_TWO_PANEL, height_ratios=(3, 1)
        )
        _n = len(weekly_df)
        draw_candles(_ax, weekly_df)

        _ma_ok = np.isfinite(ma_30w)
        _ax.plot(
            np.arange(_n)[_ma_ok],
            ma_30w[_ma_ok],
            color=MOVING_AVERAGE,
            linestyle="--",
            linewidth=1.8,
            label="30-week MA",
            zorder=4,
        )

        _start = None
        if selected_base_idx is not None:
            _start = int(base_windows.start_idx[0, selected_base_idx])
            _length = int(base_windows.lengths[selected_base_idx])
            _depth = float(base_windows.depth[0, selected_base_idx])
            _ax.axvspan(
                _start - 0.5,
                _n - 0.5,
                color=BASE,
                alpha=0.08,
                label=f"Longest eligible base ({_length} weeks, depth {_depth:.1%})",
            )
            for _level, _name in (
                (base_windows.highest_high[0, selected_base_idx], "Base high"),
                (base_windows.lowest_low[0, selected_base_idx], "Base low"),
            ):
                _ax.hlines(
                    _level,
                    _start - 0.5,
                    _n - 0.5,
                    color=BASE,
                    linestyle="--",
                    linewidth=1,
                    label=f"{_name} {_level:,.2f}",
                )

        format_price_axes(_ax, weekly_df, first_visible(_n, _start))
        _ax.set_ylabel("Price ($)")
        _ax.set_title(
            f"{ticker} — base detection ({min_weeks}–{max_weeks} weeks, "
            f"max depth {max_depth:.0%}), as of {as_of:%Y-%m-%d}"
        )
        _ax.legend(loc="upper left")

        # Depth of every window length; eligible ones in the base colour
        _valid = base_windows.valid[0, :]
        _lengths = base_windows.lengths[_valid]
        _depths = base_windows.depth[0, _valid] * 100
        _eligible = base_windows.eligible[0, _valid]
        _colors = np.where(_eligible, BASE, FAINT)
        if selected_base_idx is not None:
            _colors = np.where(
                _lengths == base_windows.lengths[selected_base_idx],
                HIGHLIGHT,
                _colors,
            )
        _depth_ax.bar(_lengths, _depths, color=_colors, width=0.8)
        _depth_ax.axhline(max_depth * 100, color="black", linewidth=1, linestyle=":")
        _depth_ax.text(
            1.0,
            max_depth * 100,
            f" {max_depth:.0%} limit",
            transform=_depth_ax.get_yaxis_transform(),
            va="center",
            ha="left",
            fontsize=9,
        )
        _depth_ax.set_xlabel("Window length (weeks)")
        _depth_ax.set_ylabel("Depth (%)")
        _depth_ax.set_title(
            "Depth by window length (blue = eligible, gold = highlighted, "
            "grey = too deep)",
            fontsize=10,
        )
        _depth_ax.grid(True, axis="y", alpha=GRID_ALPHA)

        _output = with_data_label(
            finish_figure(_fig, synthetic=is_synthetic), synthetic=is_synthetic
        )
    _output  # noqa: B018


@app.cell
def _(
    base_windows,
    data_table,
    is_synthetic,
    max_depth,
    max_weeks,
    min_weeks,
    mo,
    pd,
    selected_base_idx,
    validation_error,
    weekly_df,
    with_data_label,
):
    """Display base window statistics."""
    _output = None
    if (
        not validation_error
        and weekly_df is not None
        and len(weekly_df) >= min_weeks
        and base_windows is not None
    ):
        _eligible = base_windows.eligible[0, :]
        _summary = f"""
        ## Base Detection Statistics

        - **Weeks analyzed**: {len(weekly_df)}
        - **Window lengths tested**: {len(base_windows.lengths)} ({min_weeks}–{max_weeks} weeks)
        - **Valid windows**: {int(base_windows.valid[0, :].sum())}
        - **Eligible bases** (depth ≤ {max_depth:.0%}): {int(_eligible.sum())}
        """
        _parts = [mo.md(_summary)]

        if selected_base_idx is None:
            _parts.append(
                mo.callout(
                    f"No eligible base: every window is deeper than {max_depth:.0%}, "
                    "or the price history is too short.",
                    kind="info",
                )
            )
        else:
            _dates = weekly_df.index
            _rows = [
                {
                    "Weeks": int(base_windows.lengths[i]),
                    "Start": f"{_dates[int(base_windows.start_idx[0, i])]:%Y-%m-%d}",
                    "Depth": f"{base_windows.depth[0, i]:.1%}",
                    "Highest high": f"{base_windows.highest_high[0, i]:,.2f}",
                    "Lowest low": f"{base_windows.lowest_low[0, i]:,.2f}",
                    "Highlighted": "✓ Longest" if i == selected_base_idx else "",
                }
                for i in reversed(range(len(base_windows.lengths)))
                if _eligible[i]
            ]
            _parts += [
                mo.md("### Eligible Bases (longest first)"),
                data_table(
                    pd.DataFrame(_rows),
                    numeric=["Depth", "Highest high", "Lowest low"],
                ),
            ]

        _output = with_data_label(mo.vstack(_parts), synthetic=is_synthetic)
    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
