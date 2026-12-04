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

        Candidates (all nine mandatory checks passed) come first. Within each
        group, tickers are ordered by quality score. A state or score is not a buy
        recommendation and not a probability of success.
        """
    )


@app.cell
def _():
    """Import required modules."""
    from datetime import date, timedelta

    import marimo as mo
    import matplotlib.pyplot as plt
    import pandas as pd
    from _support.charts import small_multiples
    from _support.helpers import (
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.pipeline import run_screener

    MAX_TICKERS = 10
    DEFAULT_TICKERS = "NVDA,AAPL,MSFT,TSLA,GOOGL"

    return (
        DEFAULT_TICKERS,
        MAX_TICKERS,
        date,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        pd,
        plt,
        run_screener,
        small_multiples,
        timedelta,
        validate_ticker,
    )


@app.cell
def _(DEFAULT_TICKERS, MAX_TICKERS, get_demo_ticker_suggestions, mo):
    """Create ticker list widget."""
    ticker_list_input = mo.ui.text(
        value=DEFAULT_TICKERS,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label=f"Ticker symbols (comma-separated, max {MAX_TICKERS})",
        full_width=True,
    )
    ticker_list_input  # noqa: B018
    return (ticker_list_input,)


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
def _(date, load_ticker_data, ticker_list, timedelta):
    """Load every ticker plus SPY and XLK (sector ETF)."""
    _end = date.today()
    _start = _end - timedelta(days=6 * 365)
    frames = {t: load_ticker_data(t, _start, _end) for t in ticker_list}
    benchmark_frames = {
        "spy": load_ticker_data("SPY", _start, _end),
        "sector": load_ticker_data("XLK", _start, _end),
    }
    return benchmark_frames, frames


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
def _(benchmark_frames, frames, run_screener):
    """Run the screener for each ticker."""
    runs = [
        run_screener(t, df, {**benchmark_frames, "industry": None})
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
        checks* lists the mandatory checks that failed or could not be evaluated.
        """
    )


@app.cell
def _(mo, pd, runs):
    """Comparison table."""
    _rows = []
    for _r in runs:
        _bad = [
            f.name.split(".")[0]
            for f in _r.filters
            if f.passed is False or (f.passed is None and not f.name.startswith("9."))
        ]
        _points = {g.label: round(g.points, 1) for g in _r.groups}
        _rows.append(
            {
                "Ticker": _r.ticker,
                "State": _r.state_label,
                "Score": round(_r.score.total, 1) if _r.score else None,
                "Groups scored": f"{_r.groups_scored}/6",
                "Checks passed": f"{sum(f.passed is True for f in _r.filters)}/{len(_r.filters)}",
                "Failed checks": ", ".join(_bad) if _bad else "-",
                "Base weeks": _r.best.weeks if _r.best else None,
                **_points,
                "Data": "synthetic" if _r.synthetic else "real",
            }
        )
    mo.ui.table(pd.DataFrame(_rows), selection=None, page_size=10) if _rows else None


@app.cell
def _(mo):
    """Check details."""
    mo.md("## Check details")


@app.cell
def _(mo, runs):
    """One collapsed section per ticker with its nine checks."""
    _label = {True: "Pass", False: "Fail", None: "Not evaluated"}
    _sections = {}
    for _r in runs:
        if not _r.filters:
            _sections[f"{_r.ticker}: {'; '.join(_r.notes)}"] = mo.md("No result.")
            continue
        _lines = "\n".join(
            f"| {f.name} | {_label[f.passed]} | {f.reason} |" for f in _r.filters
        )
        _sections[f"{_r.ticker}: {_r.state_label}"] = mo.md(
            "| Check | Result | Details |\n|---|---|---|\n" + _lines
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
