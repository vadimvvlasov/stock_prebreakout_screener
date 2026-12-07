"""Relative Strength (RS) Line Analysis Notebook.

This notebook visualizes the Relative Strength (RS) line, which is calculated
as the ticker price divided by a benchmark (typically SPY or a sector ETF).
The RS line helps identify stocks that are outperforming or underperforming
the broader market or sector.

Key concepts:
- **RS Line**: Stock price / Benchmark price (ratio)
- **10-week MA**: Moving average of the RS line to identify trends
- **Distance from 52-week high**: How far the current RS is from its peak
- **RS Slope**: OLS slope of log(RS) over the base period, per week
- **Filter Criteria**: Distance <= 10% and slope >= -tolerance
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
    from _support.helpers import (
        BENCHMARK_TICKERS,
        DEFAULT_BENCHMARK,
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.price_chart import draw_candles, first_visible, format_price_axes
    from _support.style import (
        BENCHMARK,
        FIG_TWO_PANEL,
        GRID_ALPHA,
        HIGHLIGHT,
        MOVING_AVERAGE,
        MUTED,
        RESISTANCE,
        finish_figure,
    )
    from _support.ui import as_of_picker, header, history_start, with_data_label

    from screener.features.relative_strength_line import relative_strength_line

    return (
        BENCHMARK,
        BENCHMARK_TICKERS,
        DEFAULT_BENCHMARK,
        DEFAULT_DEMO_TICKER,
        FIG_TWO_PANEL,
        GRID_ALPHA,
        HIGHLIGHT,
        MOVING_AVERAGE,
        MUTED,
        RESISTANCE,
        as_of_picker,
        draw_candles,
        finish_figure,
        first_visible,
        format_price_axes,
        get_demo_ticker_suggestions,
        header,
        history_start,
        load_ticker_data,
        mo,
        np,
        plt,
        relative_strength_line,
        validate_ticker,
        with_data_label,
    )


@app.cell
def _(header):
    """Display notebook title and description."""
    header(
        "Relative Strength (RS) Line Analysis",
        "Is the stock outperforming its benchmark? RS line = stock close / "
        "benchmark close on completed weeks.",
        """
        - **RS line**: weekly close of the stock divided by the weekly close
          of the benchmark (ADR-008). Its level has no meaning on its own;
          only its direction and its distance from recent highs matter
        - **Distance**: 1 − RS now / highest RS of the last 52 weeks.
          **≤ 10% passes**, ≤ 5% earns a bonus
        - **Slope**: ordinary least-squares slope of log(RS) over the base
          weeks, in log units per week (shown as % per week).
          **≥ 0 passes** (tolerance 0)
        - **10-week MA**: smoothing for the eye only; the filter does not
          use it

        The base length is not detected here: set it with the slider. The
        full screener (notebook 07) uses the length of its chosen base.

        *As of* replays the analysis on a past day: no bar after it is read.
        """,
    )


@app.cell
def _(DEFAULT_DEMO_TICKER, as_of_picker, get_demo_ticker_suggestions, mo):
    """Ticker and as-of date."""
    ticker_input = mo.ui.text(
        value=DEFAULT_DEMO_TICKER,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label="Ticker symbol",
    )
    as_of_input = as_of_picker()

    mo.hstack([ticker_input, as_of_input], justify="start", gap=2)
    return as_of_input, ticker_input


@app.cell
def _(BENCHMARK_TICKERS, DEFAULT_BENCHMARK, mo):
    """Create benchmark dropdown and base-length slider."""
    benchmark_dropdown = mo.ui.dropdown(
        options=BENCHMARK_TICKERS,
        value=DEFAULT_BENCHMARK,
        label="Benchmark",
    )
    base_weeks_slider = mo.ui.slider(
        start=13,
        stop=52,
        value=26,
        step=1,
        label="Base length for the slope (weeks)",
        show_value=True,
    )

    mo.hstack([benchmark_dropdown, base_weeks_slider], justify="start", gap=2)
    return base_weeks_slider, benchmark_dropdown


@app.cell
def _(
    as_of_input,
    base_weeks_slider,
    benchmark_dropdown,
    ticker_input,
    validate_ticker,
):
    """Validate ticker input and get parameters."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    benchmark = benchmark_dropdown.value
    base_weeks = base_weeks_slider.value
    as_of = as_of_input.value
    return as_of, base_weeks, benchmark, ticker, validation_error


@app.cell
def _(mo, validation_error):
    """Show validation error if ticker is invalid."""
    _msg = None
    if validation_error:
        _msg = mo.callout(validation_error, kind="danger")
    _msg  # noqa: B018


@app.cell
def _(as_of, benchmark, history_start, load_ticker_data, ticker, validation_error):
    """Load ticker and benchmark data with synthetic fallback."""
    if validation_error:
        ticker_df = None
        benchmark_df = None
        is_synthetic = False
    else:
        # Three years: the 52-week window plus two years on the chart
        start_date = history_start(as_of, 3)
        end_date = as_of

        ticker_df = load_ticker_data(ticker, start_date, end_date)
        benchmark_df = load_ticker_data(benchmark, start_date, end_date)
        # One synthetic side makes the ratio meaningless
        is_synthetic = ticker_df.attrs.get(
            "synthetic", False
        ) or benchmark_df.attrs.get("synthetic", False)
    return benchmark_df, is_synthetic, ticker_df


@app.cell
def _(benchmark_df, ticker_df, validation_error):
    """Resample to weekly frequency on a shared calendar."""
    from _support.weekly import to_weekly as _to_weekly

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
        # Completed NYSE weeks only (same weeks as the screener)
        ticker_weekly = _to_weekly(ticker_df)
        benchmark_weekly = _to_weekly(benchmark_df)

        # Same weeks on both sides
        common_dates = ticker_weekly.index.intersection(benchmark_weekly.index)
        ticker_weekly = ticker_weekly.loc[common_dates]
        benchmark_weekly = benchmark_weekly.loc[common_dates]
    return benchmark_weekly, ticker_weekly


@app.cell
def _(benchmark_weekly, mo, ticker_weekly, validation_error):
    """Check for insufficient data."""
    _msg = None
    if not validation_error:
        if ticker_weekly is None or benchmark_weekly is None:
            _msg = mo.callout("Failed to load ticker or benchmark data", kind="warn")
        elif len(ticker_weekly) < 52:
            _msg = mo.callout(
                "Insufficient data for RS line calculation (need at least 52 weeks)",
                kind="warn",
            )
    _msg  # noqa: B018


@app.cell
def _(benchmark_weekly, ticker_weekly, validation_error):
    """Calculate RS line and moving average."""
    if validation_error or ticker_weekly is None or len(ticker_weekly) < 52:
        rs_line = None
        rs_ma_10 = None
    else:
        rs_line = ticker_weekly["Close"] / benchmark_weekly["Close"]
        rs_ma_10 = rs_line.rolling(window=10).mean()
    return rs_line, rs_ma_10


@app.cell
def _(
    base_weeks,
    benchmark,
    benchmark_weekly,
    relative_strength_line,
    rs_line,
    ticker_weekly,
):
    """Calculate RS filter result with the screener module."""
    rs_comparison = None
    if rs_line is not None:
        _key = benchmark.lower()
        rs_comparison = relative_strength_line(
            stock_close=ticker_weekly["Close"].values,
            benchmark_closes={_key: benchmark_weekly["Close"].values},
            base_weeks=base_weeks,
            mandatory=(_key,),
            optional=(),
        ).benchmarks[_key]
    return (rs_comparison,)


@app.cell
def _(
    BENCHMARK,
    FIG_TWO_PANEL,
    GRID_ALPHA,
    HIGHLIGHT,
    MOVING_AVERAGE,
    MUTED,
    RESISTANCE,
    as_of,
    base_weeks,
    benchmark,
    draw_candles,
    finish_figure,
    first_visible,
    format_price_axes,
    is_synthetic,
    np,
    plt,
    rs_comparison,
    rs_line,
    rs_ma_10,
    ticker,
    ticker_weekly,
    with_data_label,
):
    """Create two-panel chart: weekly price and RS line."""
    _output = None
    if rs_line is not None:
        _fig, (_ax_price, _ax_rs) = plt.subplots(
            2, 1, figsize=FIG_TWO_PANEL, sharex=True, height_ratios=(3, 2)
        )
        _n = len(ticker_weekly)
        _x = np.arange(_n)
        _first = first_visible(_n)

        draw_candles(_ax_price, ticker_weekly)
        format_price_axes(_ax_price, ticker_weekly, _first)
        _ax_price.set_ylabel("Price ($)")
        _ax_price.set_title(f"{ticker} — weekly bars (completed weeks)")

        _rs = rs_line.to_numpy()
        _ax_rs.plot(_x, _rs, color=BENCHMARK, linewidth=1.8, label="RS line")
        _ax_rs.plot(
            _x,
            rs_ma_10.to_numpy(),
            color=MOVING_AVERAGE,
            linestyle="--",
            linewidth=1.4,
            label="10-week MA (visual only)",
        )

        # 52-week high and the 10% distance limit below it
        _top = float(np.nanmax(_rs[-52:]))
        _ax_rs.hlines(
            [_top, _top * 0.9],
            _n - 52,
            _n - 1,
            colors=[RESISTANCE, MUTED],
            linestyles=["-", ":"],
            linewidth=1.2,
        )
        # Labels outside the plot area, right of the frame, so the RS line
        # never covers them
        for _y, _text in ((_top, " 52-week high"), (_top * 0.9, " −10% limit")):
            _ax_rs.text(
                1.0,
                _y,
                _text,
                transform=_ax_rs.get_yaxis_transform(),
                va="center",
                ha="left",
                fontsize=9,
            )

        # Slope window and its least-squares fit
        _xs = _x[-base_weeks:]
        if rs_comparison is not None and rs_comparison.slope is not None:
            _logs = np.log(_rs[-base_weeks:])
            _fit = np.exp(_logs.mean() + rs_comparison.slope * (_xs - _xs.mean()))
            _ax_rs.plot(
                _xs,
                _fit,
                color=HIGHLIGHT,
                linewidth=2.2,
                label=f"Slope fit over {base_weeks} weeks",
            )
        _ax_rs.axvspan(_xs[0] - 0.5, _n - 0.5, color=HIGHLIGHT, alpha=0.08)
        _ax_rs.scatter(
            [_n - 1], [_rs[-1]], color=BENCHMARK, edgecolor="black", zorder=5
        )

        _shown = _rs[_first:]
        _ax_rs.set_ylim(np.nanmin(_shown) * 0.95, np.nanmax(_shown) * 1.05)
        _ax_rs.set_ylabel(f"{ticker} / {benchmark}")
        _ax_rs.set_title(f"RS line: {ticker} vs {benchmark}, as of {as_of:%Y-%m-%d}")
        _ax_rs.grid(True, alpha=GRID_ALPHA)
        _ax_rs.legend(loc="upper left")

        _output = with_data_label(
            finish_figure(_fig, synthetic=is_synthetic), synthetic=is_synthetic
        )
    _output  # noqa: B018


@app.cell
def _(base_weeks, is_synthetic, mo, rs_comparison, with_data_label):
    """Display RS filter metrics."""
    _output = None
    if rs_comparison is not None:
        _c = rs_comparison

        def _mark(ok):
            return "✓ Pass" if ok else "✗ Fail"

        if _c.status != "ok":
            _text = f"""
            ## RS Line Metrics

            RS line not usable (status **{_c.status}**): too few weeks, or an
            invalid close in the 52-week window. The filter fails.
            """
        else:
            _bonus = " — bonus (≤ 5%)" if _c.bonus else ""
            _text = f"""
            ## RS Line Metrics

            | Measure | Value | Rule | Result |
            |:--|--:|:--|:--|
            | Distance from 52-week high | {_c.distance:.2%} | ≤ 10% | {_mark(_c.distance_ok)}{_bonus} |
            | Slope over {base_weeks} weeks | {_c.slope * 100:+.3f}% per week | ≥ 0 | {_mark(_c.slope_ok)} |
            | **RS filter** | | both pass | **{_mark(_c.passed)}** |
            """
        _output = with_data_label(mo.md(_text), synthetic=is_synthetic)
    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
