"""Prior Impulse Analysis Notebook.

This notebook visualizes prior impulse analysis before a detected base window.
Prior impulse is a momentum check in the 13-26 weeks immediately before the
base formation, requiring rising swing highs and rising swing lows to qualify.

Key concepts:
- **Prior Impulse Window**: 13-26 weeks BEFORE the base window start
- **Rising Swing Points**: Both swing highs and swing lows must increase over time
- **Qualification**: At least 2 rising swing highs AND 2 rising swing lows,
  with price above a rising 30-week MA
- **Percentage Gain**: Shown for information only; no minimum gain applies
  (ADR-004)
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
    from _support.helpers import (
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.price_chart import draw_candles, first_visible, format_price_axes
    from _support.style import (
        BASE,
        DOWN,
        FIG_PRICE,
        IMPULSE,
        MUTED,
        UP,
        finish_figure,
    )
    from _support.ui import header, with_data_label

    from screener.features.base_windows import enumerate_base_windows
    from screener.features.prior_impulse import detect_prior_impulse
    from screener.features.swing_points import (
        KIND_HIGH,
        KIND_LOW,
        detect_swing_points,
    )

    return (
        BASE,
        DEFAULT_DEMO_TICKER,
        DOWN,
        FIG_PRICE,
        IMPULSE,
        KIND_HIGH,
        KIND_LOW,
        MUTED,
        UP,
        date,
        detect_prior_impulse,
        detect_swing_points,
        draw_candles,
        enumerate_base_windows,
        finish_figure,
        first_visible,
        format_price_axes,
        get_demo_ticker_suggestions,
        header,
        load_ticker_data,
        mo,
        np,
        plt,
        timedelta,
        validate_ticker,
        with_data_label,
    )


@app.cell
def _(header):
    """Display notebook title and description."""
    header(
        "Prior Impulse Analysis",
        "Was there an advance with rising swing highs and lows in the 13 to 26 "
        "weeks before the base?",
        """
        For a base starting at week *b* the impulse window ends at week
        *b − 1*; the base start itself is never inside it. Every window length
        from 13 to 26 weeks is tried, and the **longest** qualifying one wins
        (ADR-004). A window qualifies when:

        - all bars in it are valid (finite, positive, high ≥ low)
        - at its last week the close is above a rising 30-week MA
        - it holds at least **2 swing highs, each higher than the previous**
        - it holds at least **2 swing lows, each higher than the previous**

        Only swing points already confirmed at the window's last week count,
        so the last two weeks never contribute one and no later data is read.

        **No minimum percentage gain is applied.** The gain from the first
        swing low to the last swing high is shown for information only.

        The base start comes from the longest eligible base window (13–52
        weeks, depth ≤ 25%), as in notebook 04.
        """,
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
        # Ten years: the 30-week MA and the impulse window sit before the base
        end_date = date.today()
        start_date = end_date - timedelta(days=10 * 365)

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
def _(enumerate_base_windows, np, validation_error, weekly_df):
    """Find the base start: longest eligible base window."""
    if validation_error or weekly_df is None or weekly_df.empty:
        base_start_idx = None
    else:
        _windows = enumerate_base_windows(
            weekly_df["High"].values.reshape(1, -1),
            weekly_df["Low"].values.reshape(1, -1),
            min_weeks=13,
            max_weeks=52,
            max_depth=0.25,
        )
        _eligible = np.where(_windows.eligible[0, :])[0]
        base_start_idx = (
            int(_windows.start_idx[0, _eligible[-1]]) if len(_eligible) else None
        )
    return (base_start_idx,)


@app.cell
def _(
    base_start_idx,
    detect_prior_impulse,
    np,
    validation_error,
    weekly_df,
):
    """Detect prior impulse before the base."""
    if validation_error or weekly_df is None or base_start_idx is None:
        prior_impulse = None
    else:
        prior_impulse = detect_prior_impulse(
            weekly_df["High"].values.reshape(1, -1),
            weekly_df["Low"].values.reshape(1, -1),
            weekly_df["Close"].values.reshape(1, -1),
            np.array([base_start_idx], dtype=np.int64),
            min_weeks=13,
            max_weeks=26,
        )
    return (prior_impulse,)


@app.cell
def _(KIND_HIGH, KIND_LOW, detect_swing_points, prior_impulse, weekly_df):
    """Swing points that the chosen impulse window used."""
    impulse_swings = None
    if prior_impulse is not None and bool(prior_impulse.qualified[0]):
        _start = int(prior_impulse.start_idx[0])
        _end = int(prior_impulse.end_idx[0])
        # Same rule as the detector: confirmed by the window's last week
        _known = detect_swing_points(
            weekly_df["High"].values.reshape(1, -1),
            weekly_df["Low"].values.reshape(1, -1),
        ).known_as_of(_end)
        _inside = _known.extreme_idx >= _start
        impulse_swings = {
            kind: (
                _known.extreme_idx[_inside & (_known.kind == kind)],
                _known.price[_inside & (_known.kind == kind)],
            )
            for kind in (KIND_HIGH, KIND_LOW)
        }
    return (impulse_swings,)


@app.cell
def _(base_start_idx, mo, validation_error, weekly_df):
    """Explain why the analysis cannot run."""
    _msg = None
    if not validation_error and weekly_df is not None:
        if len(weekly_df) < 39:
            # At least 13 base weeks plus 26 impulse weeks
            _msg = mo.callout(
                "Insufficient data for prior impulse analysis (need at least 39 weeks)",
                kind="warn",
            )
        elif base_start_idx is None:
            _msg = mo.callout(
                "No eligible base (every 13–52 week window is deeper than 25%), "
                "so there is no base start to look back from.",
                kind="warn",
            )
    _msg  # noqa: B018


@app.cell
def _(
    BASE,
    DOWN,
    FIG_PRICE,
    IMPULSE,
    KIND_HIGH,
    KIND_LOW,
    MUTED,
    UP,
    base_start_idx,
    draw_candles,
    finish_figure,
    first_visible,
    format_price_axes,
    impulse_swings,
    is_synthetic,
    plt,
    prior_impulse,
    ticker,
    validation_error,
    weekly_df,
    with_data_label,
):
    """Create weekly chart with prior impulse window highlighted."""
    _output = None
    if not validation_error and prior_impulse is not None:
        _fig, _ax = plt.subplots(figsize=FIG_PRICE)
        _n = len(weekly_df)
        draw_candles(_ax, weekly_df)

        _qualified = bool(prior_impulse.qualified[0])
        if _qualified:
            _start = int(prior_impulse.start_idx[0])
            _end = int(prior_impulse.end_idx[0])
            _ax.axvspan(
                _start - 0.5,
                _end + 0.5,
                color=IMPULSE,
                alpha=0.15,
                label=f"Prior impulse ({int(prior_impulse.length[0])} weeks)",
            )
            for _kind, _marker, _color, _factor, _name in (
                (KIND_HIGH, "v", DOWN, 1.03, "Rising swing highs"),
                (KIND_LOW, "^", UP, 0.97, "Rising swing lows"),
            ):
                _weeks, _prices = impulse_swings[_kind]
                _ax.scatter(
                    _weeks,
                    _prices * _factor,
                    marker=_marker,
                    s=90,
                    color=_color,
                    edgecolor="white",
                    zorder=5,
                    label=_name,
                )
        else:
            # The searched range, so the reader sees where nothing qualified
            _start = max(0, base_start_idx - 26)
            _ax.axvspan(
                _start - 0.5,
                base_start_idx - 0.5,
                color=MUTED,
                alpha=0.1,
                label="Searched range (13–26 weeks), not qualified",
            )

        _ax.axvspan(
            base_start_idx - 0.5,
            _n - 0.5,
            color=BASE,
            alpha=0.06,
            label="Base window",
        )
        _ax.axvline(
            base_start_idx - 0.5,
            color=BASE,
            linestyle="--",
            linewidth=1.5,
            label="Base start",
        )

        format_price_axes(_ax, weekly_df, first_visible(_n, _start))
        _ax.set_ylabel("Price ($)")
        _status = "qualified" if _qualified else "not qualified"
        _ax.set_title(f"{ticker} — prior impulse before the base ({_status})")
        _ax.legend(loc="upper left")
        _output = with_data_label(
            finish_figure(_fig, synthetic=is_synthetic), synthetic=is_synthetic
        )
    _output  # noqa: B018


@app.cell
def _(
    base_start_idx,
    is_synthetic,
    mo,
    prior_impulse,
    validation_error,
    weekly_df,
    with_data_label,
):
    """Display prior impulse statistics."""
    _output = None
    if not validation_error and prior_impulse is not None:
        _dates = weekly_df.index
        _base_start = f"{_dates[base_start_idx]:%Y-%m-%d}"

        if bool(prior_impulse.qualified[0]):
            _start = int(prior_impulse.start_idx[0])
            _end = int(prior_impulse.end_idx[0])
            _fh = prior_impulse.first_swing_high[0]
            _lh = prior_impulse.last_swing_high[0]
            _fl = prior_impulse.first_swing_low[0]
            _ll = prior_impulse.last_swing_low[0]
            _gain = (_lh - _fl) / _fl

            _text = f"""
            ## ✓ Prior Impulse Qualified

            - **Window**: {_dates[_start]:%Y-%m-%d} to {_dates[_end]:%Y-%m-%d}
              ({int(prior_impulse.length[0])} weeks)
            - **Base start**: {_base_start}
            - **Rising swing highs**: {int(prior_impulse.n_swing_highs[0])},
              from {_fh:,.2f} to {_lh:,.2f} ({(_lh - _fh) / _fh:+.1%})
            - **Rising swing lows**: {int(prior_impulse.n_swing_lows[0])},
              from {_fl:,.2f} to {_ll:,.2f} ({(_ll - _fl) / _fl:+.1%})
            - **Gain, first swing low → last swing high**: {_gain:+.1%}
              (information only, no minimum applies)
            """
        else:
            _text = f"""
            ## ✗ Prior Impulse Not Qualified

            No window of 13–26 weeks before the base start ({_base_start})
            meets every rule. At least one of these failed:

            - fewer than 2 strictly rising swing highs
            - fewer than 2 strictly rising swing lows
            - close not above a rising 30-week MA at the window's last week
            - invalid bars inside the window
            """

        _output = with_data_label(mo.md(_text), synthetic=is_synthetic)
    _output  # noqa: B018


if __name__ == "__main__":
    app.run()
