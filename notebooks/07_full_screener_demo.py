"""Full Screener Demonstration Notebook.

Runs the complete screener on one ticker: nine mandatory checks, the six-group
quality score, the candidate state and an annotated weekly chart.

All numbers come from ``_support.pipeline.run_screener``, which only calls the
screener's own feature modules. Notebook 08 uses the same pipeline.
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Full Screener Demo

        One ticker, end to end: **nine mandatory checks**, a **quality score** over
        six groups, and the **candidate state**.

        This is an analytical view of rule results. A state or score is not a buy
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
    from _support.charts import weekly_chart
    from _support.helpers import (
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.pipeline import run_screener

    return (
        DEFAULT_DEMO_TICKER,
        date,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        pd,
        plt,
        run_screener,
        timedelta,
        validate_ticker,
        weekly_chart,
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
def _(ticker_input, validate_ticker):
    """Validate ticker input."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    return ticker, validation_error


@app.cell
def _(mo, validation_error):
    """Show validation error if ticker is invalid."""
    _msg = mo.callout(validation_error, kind="danger") if validation_error else None
    _msg  # noqa: B018


@app.cell
def _(date, load_ticker_data, ticker, timedelta, validation_error):
    """Load the stock and its benchmarks (SPY, and XLK as the sector ETF)."""
    if validation_error:
        frames = None
    else:
        _end = date.today()
        _start = _end - timedelta(days=6 * 365)
        frames = {
            "stock": load_ticker_data(ticker, _start, _end),
            "spy": load_ticker_data("SPY", _start, _end),
            "sector": load_ticker_data("XLK", _start, _end),
        }
    return (frames,)


@app.cell
def _(frames, mo):
    """Say which series are synthetic. Metrics on synthetic data mean nothing."""
    _synthetic = (
        []
        if frames is None
        else [
            name
            for name, df in frames.items()
            if df is not None and df.attrs.get("synthetic", False)
        ]
    )
    _msg = (
        mo.callout(
            "Synthetic data: "
            + ", ".join(_synthetic)
            + ". Run notebook 01 to download real data. Relative-strength results "
            "against synthetic series are not meaningful.",
            kind="warn",
        )
        if _synthetic
        else None
    )
    _msg  # noqa: B018


@app.cell
def _(frames, run_screener, ticker):
    """Run the screener once; every cell below reads this result."""
    run = (
        None
        if frames is None
        else run_screener(
            ticker,
            frames["stock"],
            {"spy": frames["spy"], "sector": frames["sector"], "industry": None},
        )
    )
    return (run,)


@app.cell
def _(mo, run):
    """Candidate state, score and data notes."""
    if run is None:
        _out = None
    elif run.score is None:
        _out = mo.callout("; ".join(run.notes), kind="danger")
    else:
        _stats = mo.hstack(
            [
                mo.stat(
                    value=run.state_label,
                    label="Candidate state",
                    caption="all mandatory checks passed"
                    if run.mandatory_passed
                    else "one or more checks failed or were not evaluated",
                ),
                mo.stat(
                    value=f"{run.score.total:.1f} / 100",
                    label="Quality score",
                    caption=f"{run.groups_scored} of 6 groups had input",
                ),
                mo.stat(
                    value=f"{run.best.weeks} weeks" if run.best else "none",
                    label="Chosen base window",
                    caption=f"depth {run.best.depth * 100:.1f}%"
                    if run.best
                    else "no window of 13-52 weeks with depth ≤ 25%",
                ),
            ],
            justify="start",
            gap=2,
        )
        _notes = mo.md("**Data notes:** " + "; ".join(run.notes)) if run.notes else None
        _out = mo.vstack([_stats, _notes]) if _notes else _stats
    _out  # noqa: B018


@app.cell
def _(mo):
    """Checks header."""
    mo.md(
        """
        ## Mandatory checks

        Every check must pass. *Not evaluated* means the input needed to decide
        was missing, which blocks the candidate. The market-corrections check is
        skipped without penalty when no benchmark correction occurred.
        """
    )


@app.cell
def _(mo, pd, run):
    """Checks table."""
    _label = {True: "Pass", False: "Fail", None: "Not evaluated"}
    _table = (
        None
        if run is None or not run.filters
        else mo.ui.table(
            pd.DataFrame(
                [
                    {"Check": f.name, "Result": _label[f.passed], "Details": f.reason}
                    for f in run.filters
                ]
            ),
            selection=None,
            page_size=12,
        )
    )
    _table  # noqa: B018


@app.cell
def _(mo):
    """Score header."""
    mo.md(
        """
        ## Quality score

        Weights are the initial expert weights (spec section 12.2). A group
        without input scores 0 and keeps its weight. Only a group that is *not
        testable* has its weight redistributed.
        """
    )


@app.cell
def _(mo, pd, run):
    """Score table."""
    _table = (
        None
        if run is None or not run.groups
        else mo.ui.table(
            pd.DataFrame(
                [
                    {
                        "Group": g.label,
                        "Weight": g.nominal_weight,
                        "Effective weight": round(g.effective_weight, 1),
                        "Points": round(g.points, 1),
                        "Status": g.state,
                    }
                    for g in run.groups
                ]
            ),
            selection=None,
        )
    )
    _table  # noqa: B018


@app.cell
def _(mo):
    """Chart header."""
    mo.md(
        """
        ## Weekly chart

        Completed weeks only. The shaded area is the chosen base window; dashed
        lines are its high and low; the solid line is the resistance level.
        """
    )


@app.cell
def _(plt, run, weekly_chart):
    """Annotated weekly chart."""
    _fig = None if run is None or run.daily_close is None else weekly_chart(run)
    if _fig is not None:
        plt.close(_fig)
    _fig  # noqa: B018


@app.cell
def _(mo):
    """Methodology, collapsed by default."""
    mo.accordion(
        {
            "How the run works": mo.md(
                """
                1. Daily bars become completed weekly NYSE bars.
                2. Every window of 13–52 weeks with depth ≤ 25% is evaluated with
                   all six score groups. The window with the highest total score
                   is chosen; exact ties go to the shorter window (ADR-013).
                3. The nine checks read the chosen window.
                4. State: **Pre-breakout** when all checks pass and the last daily
                   close is below resistance; **Breakout watch** when it is above.
                   *Confirmed breakout* needs a completed weekly confirmation and is
                   not shown here.

                Benchmarks: SPY and the sector ETF are mandatory. No industry ETF is
                used in this demo, which is reported and does not lower the score.
                """
            )
        }
    )


if __name__ == "__main__":
    app.run()
