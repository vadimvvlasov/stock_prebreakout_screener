"""Data Quality Explorer Notebook.

This notebook visualizes data quality metrics for stock tickers including:
- Coverage metrics (date ranges, session counts on the NYSE calendar)
- Bar quality status distribution
- Close-to-close jumps that no split explains
- Corporate action timeline (splits, dividends)

The notebook downloads real market data on first run and falls back to
synthetic data, clearly marked, when no real data is available.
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
    from _support.demo_data import ensure_demo_data
    from _support.helpers import (
        DATA_DIR,
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.price_chart import log_price_axis
    from _support.style import (
        BASE,
        DOWN,
        FIG_STRIP,
        GRID_ALPHA,
        IMPULSE,
        MUTED,
        finish_figure,
    )
    from _support.ui import header, with_data_label

    from screener.calendars.nyse import NyseCalendar
    from screener.data.bar_quality import BarQualityChecker
    from screener.data.corporate_actions import CorporateActionsStore
    from screener.data.jump_check import DEFAULT_JUMP_THRESHOLD, JumpChecker
    from screener.data.quality_report import empty_status_counts

    return (
        BASE,
        BarQualityChecker,
        CorporateActionsStore,
        DATA_DIR,
        DEFAULT_DEMO_TICKER,
        DEFAULT_JUMP_THRESHOLD,
        DOWN,
        FIG_STRIP,
        GRID_ALPHA,
        IMPULSE,
        JumpChecker,
        MUTED,
        NyseCalendar,
        date,
        empty_status_counts,
        ensure_demo_data,
        finish_figure,
        get_demo_ticker_suggestions,
        header,
        load_ticker_data,
        log_price_axis,
        mo,
        np,
        pd,
        plt,
        timedelta,
        validate_ticker,
        with_data_label,
    )


@app.cell
def _(DEFAULT_JUMP_THRESHOLD, header):
    """Display notebook title and description."""
    header(
        "Data Quality Explorer",
        "Coverage, bar quality, suspicious jumps and corporate actions of one "
        "ticker's daily bars (last ten years).",
        f"""
        - **Coverage**: first and last bar, and how many NYSE sessions lie
          between them (exchange calendar, holidays excluded) versus how many
          bars are present
        - **Bar quality**: every bar gets one status from the bar-level checks
          (valid, provisional, stale, missing, revised, invalid). Missing
          sessions are calendar sessions without a bar
        - **Jumps**: close-to-close moves above {DEFAULT_JUMP_THRESHOLD:.0%}.
          A jump is *explained* when a split with a matching ratio has its
          ex-date between the two bars. Unexplained jumps are findings only:
          they do not change any bar status, so a bar can be *valid* and still
          sit on a suspicious jump
        - **Corporate actions**: splits and dividends from the local store
          (`data/corporate_actions.parquet`)

        The first run downloads real data for the demo tickers and the
        benchmarks; the button downloads it again. Without network access the
        notebook uses synthetic data and marks every result built from it.
        """,
    )


@app.cell
def _(mo):
    """Button that re-downloads the real-data cache."""
    refresh_button = mo.ui.run_button(label="Refresh real data")
    refresh_button  # noqa: B018
    return (refresh_button,)


@app.cell
def _(ensure_demo_data, mo, refresh_button):
    """Download real data on first run, and again when refresh is pressed."""
    with mo.status.spinner(title="Fetching real market data (yfinance)..."):
        data_status = ensure_demo_data(refresh=refresh_button.value)

    if data_status.offline:
        _msg = mo.callout(
            "Offline mode: no download attempted. Tickers without a local file "
            "use synthetic data.",
            kind="warn",
        )
    elif data_status.failed:
        _msg = mo.callout(
            "Could not download: "
            + ", ".join(data_status.failed)
            + ". These tickers use synthetic data until a refresh succeeds.",
            kind="warn",
        )
    elif data_status.fetched:
        _msg = mo.callout(
            "Downloaded real data for: " + ", ".join(data_status.fetched),
            kind="success",
        )
    else:
        _msg = mo.callout(
            "Real data is cached locally. Press the button to refresh it.",
            kind="info",
        )
    _msg  # noqa: B018
    return (data_status,)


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
def _(data_status, date, load_ticker_data, ticker, timedelta, validation_error):
    """Load ticker data with synthetic fallback."""
    # data_status makes this cell re-run after a download or refresh.
    _ = data_status
    if validation_error:
        df = None
        is_synthetic = False
    else:
        end_date = date.today()
        start_date = end_date - timedelta(days=10 * 365)
        df = load_ticker_data(ticker=ticker, start_date=start_date, end_date=end_date)
        is_synthetic = df.attrs.get("synthetic", False)
    return df, is_synthetic


@app.cell
def _(BarQualityChecker, NyseCalendar, df):
    """Run the bar-level quality checks once."""
    if df is None or df.empty:
        calendar = None
        quality = None
    else:
        calendar = NyseCalendar()
        quality = BarQualityChecker(calendar).check(df)
    return calendar, quality


@app.cell
def _(calendar, df, is_synthetic, mo, pd, quality, with_data_label):
    """Coverage on the NYSE calendar."""
    _output = None
    if quality is not None:
        _first = df.index.min().date()
        _last = df.index.max().date()
        _expected = len(calendar.sessions(_first, _last))
        _rows = [
            ("First bar", f"{_first:%Y-%m-%d}"),
            ("Last bar", f"{_last:%Y-%m-%d}"),
            ("NYSE sessions in range", f"{_expected:,}"),
            ("Bars present", f"{len(df):,}"),
            ("Sessions without a bar", f"{len(quality.missing_sessions):,}"),
        ]
        _output = with_data_label(
            mo.vstack(
                [
                    mo.md("## Coverage"),
                    mo.ui.table(
                        pd.DataFrame(_rows, columns=["Metric", "Value"]),
                        selection=None,
                    ),
                ]
            ),
            synthetic=is_synthetic,
        )
    _output  # noqa: B018


@app.cell
def _(empty_status_counts, is_synthetic, mo, pd, quality, with_data_label):
    """Bar quality status distribution."""
    _output = None
    if quality is not None:
        _counts = empty_status_counts()
        for _status in quality.statuses:
            _counts[_status] += 1
        _counts["missing"] = len(quality.missing_sessions)
        _table = pd.DataFrame(
            [
                {"Status": str(_status).capitalize(), "Bars": f"{_count:,}"}
                for _status, _count in _counts.items()
            ]
        )
        _output = with_data_label(
            mo.vstack(
                [mo.md("## Bar Quality Status"), mo.ui.table(_table, selection=None)]
            ),
            synthetic=is_synthetic,
        )
    _output  # noqa: B018


@app.cell
def _(CorporateActionsStore, DATA_DIR, ticker, validation_error):
    """Load corporate actions of this ticker from the store."""
    if validation_error:
        actions_df = None
        all_actions = None
    else:
        all_actions = CorporateActionsStore(
            DATA_DIR / "corporate_actions.parquet"
        ).read()
        # The jump check expects splits in date order
        if len(all_actions) > 0:
            all_actions = all_actions.sort_values("ex_date", kind="stable")
            actions_df = all_actions[all_actions["instrument"] == ticker]
        else:
            actions_df = all_actions
    return actions_df, all_actions


@app.cell
def _(JumpChecker, all_actions, df, ticker):
    """Close-to-close jumps above the threshold."""
    jumps = None
    if df is not None and not df.empty and all_actions is not None:
        jumps = JumpChecker().check(ticker, df, all_actions)
    return (jumps,)


@app.cell
def _(
    DEFAULT_JUMP_THRESHOLD,
    is_synthetic,
    jumps,
    mo,
    pd,
    with_data_label,
):
    """Jump findings table."""
    _output = None
    if jumps is not None:
        _title = mo.md(f"## Jumps Above {DEFAULT_JUMP_THRESHOLD:.0%} (close to close)")
        if not jumps:
            _body = mo.md("No close-to-close move above the threshold.")
        else:
            _table = pd.DataFrame(
                [
                    {
                        "Date": f"{_j.day:%Y-%m-%d}",
                        "Previous bar": f"{_j.previous_day:%Y-%m-%d}",
                        "Move": f"{_j.close_return:+.1%}",
                        "Explained": (
                            f"✓ Split {_j.split_ratio:g}:1"
                            if _j.explained
                            else "✗ Not explained"
                        ),
                    }
                    for _j in reversed(jumps)
                ]
            )
            _body = mo.ui.table(_table, selection=None)
        _output = with_data_label(mo.vstack([_title, _body]), synthetic=is_synthetic)
    _output  # noqa: B018


@app.cell
def _(
    DOWN,
    FIG_STRIP,
    GRID_ALPHA,
    MUTED,
    df,
    finish_figure,
    is_synthetic,
    jumps,
    log_price_axis,
    pd,
    plt,
    ticker,
    with_data_label,
):
    """Daily closes of the last two years with unexplained jumps marked."""
    _output = None
    if df is not None and not df.empty and jumps is not None:
        _recent = df[df.index >= df.index.max() - pd.Timedelta(days=730)]
        _fig, _ax = plt.subplots(figsize=FIG_STRIP)
        _ax.plot(_recent.index, _recent["Close"], color=MUTED, linewidth=1.2)
        for _j in jumps:
            _day = pd.Timestamp(_j.day, tz=_recent.index.tz)
            if _j.explained or _day < _recent.index.min():
                continue
            # Mark both bars of the jump; the move is between them
            _pair = df.loc[pd.Timestamp(_j.previous_day, tz=df.index.tz) : _day]
            _ax.scatter(
                _pair.index,
                _pair["Close"],
                color=DOWN,
                edgecolor="black",
                zorder=5,
            )
            _ax.annotate(
                f"{_j.close_return:+.0%} on {_j.day:%d %b %Y}",
                xy=(_day, float(_pair["Close"].iloc[-1])),
                xytext=(8, 8),
                textcoords="offset points",
                fontsize=9,
                color=DOWN,
            )
        log_price_axis(
            _ax, float(_recent["Close"].min()), float(_recent["Close"].max())
        )
        _ax.set_ylabel("Close ($)")
        _ax.set_title(f"{ticker} — daily closes, unexplained jumps marked")
        _ax.grid(True, alpha=GRID_ALPHA)
        _output = with_data_label(
            finish_figure(_fig, synthetic=is_synthetic), synthetic=is_synthetic
        )
    _output  # noqa: B018


@app.cell
def _(actions_df, mo, validation_error):
    """Corporate actions table."""
    _output = None
    if not validation_error:
        if actions_df is None or len(actions_df) == 0:
            _output = mo.md("## Corporate Actions\n\nNone in the local store.")
        else:
            _table = actions_df[["ex_date", "type", "value"]].sort_values(
                "ex_date", ascending=False
            )
            _table = _table.assign(ex_date=_table["ex_date"].astype(str))
            _table.columns = ["Ex-date", "Type", "Value"]
            _output = mo.vstack(
                [mo.md("## Corporate Actions"), mo.ui.table(_table, selection=None)]
            )
    _output  # noqa: B018


@app.cell
def _(
    BASE,
    FIG_STRIP,
    GRID_ALPHA,
    IMPULSE,
    actions_df,
    finish_figure,
    plt,
    validation_error,
):
    """Corporate actions timeline chart."""
    _fig = None
    if not validation_error and actions_df is not None and len(actions_df) > 0:
        _fig, _ax = plt.subplots(figsize=FIG_STRIP)
        for _kind, _y, _marker, _color, _label in (
            ("split", 1, "^", BASE, "Splits"),
            ("dividend", 0.5, "o", IMPULSE, "Dividends"),
        ):
            _rows = actions_df[actions_df["type"] == _kind]
            if len(_rows) > 0:
                _ax.scatter(
                    _rows["ex_date"],
                    [_y] * len(_rows),
                    marker=_marker,
                    s=80,
                    color=_color,
                    label=_label,
                )
        _ax.set_ylim(0, 1.5)
        _ax.set_yticks([0.5, 1])
        _ax.set_yticklabels(["Dividends", "Splits"])
        _ax.set_title("Corporate actions timeline (ex-dates)")
        _ax.grid(True, alpha=GRID_ALPHA)
        # Actions come from the store, never from synthetic prices
        finish_figure(_fig, synthetic=False)
    _fig  # noqa: B018


if __name__ == "__main__":
    app.run()
