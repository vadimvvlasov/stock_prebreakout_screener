"""Multi-Stock Comparison Notebook.

Runs the same screening pipeline as notebook 07 on up to ten tickers and
compares the results side by side.
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Multi-Stock Comparison

        The same screener run as notebook 07, for several tickers at once.

        All tickers are screened on the same *as of* day; no later bar is read.
        Pick a past day on which one of the demo tickers was a candidate, or
        set the date yourself.

        Candidates (all nine mandatory checks passed) come first. Within each
        group, tickers are ordered by quality score. A state or score is not a buy
        recommendation and not a probability of success.
        """
    )


@app.cell
def _():
    """Import required modules."""
    import marimo as mo
    import matplotlib.pyplot as plt
    from _support.charts import small_multiples
    from _support.helpers import (
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.scenarios import HISTORY_YEARS, load_scenarios, screen_as_of
    from _support.tables import check_rows, comparison_frame
    from _support.ui import as_of_picker, history_start

    MAX_TICKERS = 10
    DEFAULT_TICKERS = "NVDA,AAPL,MSFT,TSLA,GOOGL"

    return (
        DEFAULT_TICKERS,
        HISTORY_YEARS,
        MAX_TICKERS,
        as_of_picker,
        check_rows,
        comparison_frame,
        get_demo_ticker_suggestions,
        history_start,
        load_scenarios,
        load_ticker_data,
        mo,
        plt,
        screen_as_of,
        small_multiples,
        validate_ticker,
    )


@app.cell
def _(load_scenarios, mo):
    """Day picker: today, or a stored day on which a demo ticker was a candidate."""
    CURRENT = "Today (latest data)"
    scenario_days = {}
    for _s in load_scenarios():
        scenario_days.setdefault(_s.as_of, []).append(_s)
    day_input = mo.ui.dropdown(
        options={
            CURRENT: None,
            **{
                f"{day:%Y-%m-%d}: "
                + ", ".join(f"{s.ticker} {s.state}" for s in found): day
                for day, found in scenario_days.items()
            },
        },
        value=CURRENT,
        label="Historical day",
    )
    day_input  # noqa: B018
    return (day_input,)


@app.cell
def _(
    DEFAULT_TICKERS,
    MAX_TICKERS,
    as_of_picker,
    day_input,
    get_demo_ticker_suggestions,
    mo,
):
    """Ticker list and as-of date, preset by the chosen day."""
    as_of_input = as_of_picker(day_input.value)
    ticker_list_input = mo.ui.text(
        value=DEFAULT_TICKERS,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label=f"Ticker symbols (comma-separated, max {MAX_TICKERS})",
        full_width=True,
    )
    mo.vstack([as_of_input, ticker_list_input])
    return as_of_input, ticker_list_input


@app.cell
def _(MAX_TICKERS, mo, ticker_list_input, validate_ticker):
    """Parse the list, cap it, validate each symbol and report problems."""
    _requested = [
        t.strip().upper() for t in ticker_list_input.value.split(",") if t.strip()
    ]
    ticker_list = list(dict.fromkeys(_requested))[:MAX_TICKERS]
    _errors = [
        f"{t}: {error}"
        for t in ticker_list
        if (error := validate_ticker(t)) is not None
    ]
    ticker_list = [t for t in ticker_list if validate_ticker(t) is None]

    _messages = []
    if len(set(_requested)) > MAX_TICKERS:
        _messages.append(
            mo.callout(
                f"Requested {len(set(_requested))} tickers; showing the first "
                f"{MAX_TICKERS}.",
                kind="warn",
            )
        )
    if _errors:
        _messages.append(mo.callout("Skipped: " + "; ".join(_errors), kind="danger"))
    if not ticker_list:
        _messages.append(mo.callout("Enter at least one valid ticker.", kind="danger"))
    mo.vstack(_messages) if _messages else None
    return (ticker_list,)


@app.cell
def _(HISTORY_YEARS, as_of_input, history_start, load_ticker_data, ticker_list):
    """Load every ticker plus SPY and XLK (sector ETF) up to the as-of day."""
    as_of = as_of_input.value
    # One spare year; screen_as_of keeps the last HISTORY_YEARS
    _end = as_of
    _start = history_start(as_of, HISTORY_YEARS + 1)
    frames = {t: load_ticker_data(t, _start, _end) for t in ticker_list}
    benchmark_frames = {
        "spy": load_ticker_data("SPY", _start, _end),
        "sector": load_ticker_data("XLK", _start, _end),
    }
    return as_of, benchmark_frames, frames


@app.cell
def _(benchmark_frames, frames, mo):
    """Say which series are synthetic."""
    _names = [t for t, df in frames.items() if df.attrs.get("synthetic", False)]
    _names += [
        {"spy": "SPY", "sector": "XLK"}[k]
        for k, df in benchmark_frames.items()
        if df.attrs.get("synthetic", False)
    ]
    (
        mo.callout(
            "Synthetic data: "
            + ", ".join(_names)
            + ". Run notebook 01 to download real data. Relative-strength results "
            "against synthetic series are not meaningful.",
            kind="warn",
        )
        if _names
        else None
    )


@app.cell
def _(as_of, benchmark_frames, frames, screen_as_of):
    """Run the screener for each ticker on the as-of day."""
    runs = [
        screen_as_of(t, df, {**benchmark_frames, "industry": None}, as_of)
        for t, df in frames.items()
    ]
    runs.sort(key=lambda r: (r.state is None, -(r.score.total if r.score else 0.0)))
    return (runs,)


@app.cell
def _(mo):
    """Table header."""
    mo.md(
        """
        ## Comparison

        *Groups scored* counts the score groups that had input (of 6). *Failed
        checks* lists the mandatory checks that failed or had unknown input.
        """
    )


@app.cell
def _(comparison_frame, mo, runs):
    """Comparison table."""
    (
        mo.ui.table(
            comparison_frame(runs),
            selection=None,
            page_size=10,
            show_data_types=False,
            wrapped_columns=["Failed checks"],
            column_widths={"Failed checks": 360},
        )
        if runs
        else None
    )


@app.cell
def _(mo):
    """Check details."""
    mo.md("## Check details")


@app.cell
def _(check_rows, mo, runs):
    """One collapsed section per ticker with its nine checks."""
    _sections = {}
    for _r in runs:
        if not _r.checks:
            _sections[f"{_r.ticker}: {'; '.join(_r.notes)}"] = mo.md("No result.")
            continue
        _lines = "\n".join(
            f"| {_name} | {_result} | {_reason} |"
            for _name, _result, _reason in check_rows(_r)
        )
        _sections[f"{_r.ticker}: {_r.state_label}"] = mo.md(
            "| Check | Result | Details |\n|:--|:--|:--|\n" + _lines
        )
    mo.accordion(_sections) if _sections else None


@app.cell
def _(mo):
    """Chart header."""
    mo.md(
        """
        ## Weekly charts

        Shaded area: chosen base window. Dashed lines: base high and low. Solid
        line: resistance.
        """
    )


@app.cell
def _(plt, runs, small_multiples):
    """Small multiples."""
    _fig = small_multiples(runs) if runs else None
    if _fig is not None:
        plt.close(_fig)
    _fig  # noqa: B018


if __name__ == "__main__":
    app.run()
