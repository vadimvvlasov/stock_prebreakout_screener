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

        Pick a **historical scenario** (a past day on which a demo ticker was a
        candidate, found by replaying the screener on real data) or set the
        ticker and *as of* date yourself. No bar after the as-of day is read.

        This is an analytical view of rule results. A state or score is not a buy
        recommendation and not a probability of success.
        """
    )


@app.cell
def _():
    """Import required modules."""
    import marimo as mo
    import matplotlib.pyplot as plt
    from _support.charts import weekly_chart
    from _support.helpers import (
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.scenarios import HISTORY_YEARS, load_scenarios, screen_as_of
    from _support.tables import checks_frame, score_frame
    from _support.ui import as_of_picker, history_start

    return (
        DEFAULT_DEMO_TICKER,
        HISTORY_YEARS,
        as_of_picker,
        checks_frame,
        get_demo_ticker_suggestions,
        history_start,
        load_scenarios,
        load_ticker_data,
        mo,
        plt,
        score_frame,
        screen_as_of,
        validate_ticker,
        weekly_chart,
    )


@app.cell
def _(load_scenarios, mo):
    """Scenario picker: today, or a stored historical candidate day."""
    CURRENT = "Today (latest data)"
    scenario_input = mo.ui.dropdown(
        options={CURRENT: None, **{s.label: s for s in load_scenarios()}},
        value=CURRENT,
        label="Scenario",
    )
    scenario_input  # noqa: B018
    return (scenario_input,)


@app.cell
def _(
    DEFAULT_DEMO_TICKER,
    as_of_picker,
    get_demo_ticker_suggestions,
    mo,
    scenario_input,
):
    """Ticker and as-of date, preset by the chosen scenario."""
    _scenario = scenario_input.value
    ticker_input = mo.ui.text(
        value=_scenario.ticker if _scenario else DEFAULT_DEMO_TICKER,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label="Ticker symbol",
    )
    as_of_input = as_of_picker(_scenario.as_of if _scenario else None)
    mo.hstack([ticker_input, as_of_input], justify="start", gap=2)
    return as_of_input, ticker_input


@app.cell
def _(as_of_input, ticker_input, validate_ticker):
    """Validate ticker input."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    as_of = as_of_input.value
    return as_of, ticker, validation_error


@app.cell
def _(mo, validation_error):
    """Show validation error if ticker is invalid."""
    _msg = mo.callout(validation_error, kind="danger") if validation_error else None
    _msg  # noqa: B018


@app.cell
def _(
    HISTORY_YEARS,
    as_of,
    history_start,
    load_ticker_data,
    ticker,
    validation_error,
):
    """Load the stock and its benchmarks (SPY, and XLK as the sector ETF)."""
    if validation_error:
        frames = None
    else:
        # One spare year; screen_as_of keeps the last HISTORY_YEARS
        _end = as_of
        _start = history_start(as_of, HISTORY_YEARS + 1)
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
def _(as_of, frames, screen_as_of, ticker):
    """Run the screener once; every cell below reads this result."""
    run = (
        None
        if frames is None
        else screen_as_of(
            ticker,
            frames["stock"],
            {"spy": frames["spy"], "sector": frames["sector"], "industry": None},
            as_of,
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
                    else "one or more checks failed or were unknown",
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

        Every check must pass. *Unknown* means the input needed to decide was
        missing or invalid, which blocks the candidate. Correction resilience is
        *not applicable*, without penalty, when no benchmark correction occurred.
        """
    )


@app.cell
def _(checks_frame, mo, run):
    """Checks table."""
    _table = (
        None
        if run is None or not run.checks
        else mo.ui.table(
            checks_frame(run),
            selection=None,
            page_size=12,
            show_data_types=False,
            wrapped_columns=["Details"],
            column_widths={"Check": 220, "Result": 140},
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
def _(mo, run, score_frame):
    """Score table."""
    _table = (
        None
        if run is None or not run.groups
        else mo.ui.table(
            score_frame(run),
            selection=None,
            show_data_types=False,
            wrapped_columns=["Status"],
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
