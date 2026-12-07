"""Mandatory Checks History Notebook.

Replays the nine mandatory checks (ADR-016) on a series of past decision days
for one ticker: which check blocked it, when, and how often it was the only
blocker. Every run is ``_support.scenarios.screen_as_of``, as in notebook 07.
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(header):
    """Title, summary and methodology."""
    header(
        "Mandatory Checks History",
        "The nine mandatory checks of one ticker, replayed day by day: which check "
        "kept it off the candidate list, and when. A status is not a buy "
        "recommendation.",
        """
        - Each column is one decision day. The screener runs as it would have on
          that day: no bar after it is read (same run as notebook 07).
        - Statuses come from `screener.filters.mandatory` as is:
          **passed**, **failed**, **unknown** (input missing or invalid, which
          blocks like a failure) and **not applicable** (only correction
          resilience, when no benchmark correction was testable; no penalty).
        - **Only blocker** counts days on which that check was the single
          failed or unknown check: the days the ticker missed the list by one
          check.
        - A day with too little history has no statuses and stays blank.
        - Benchmarks: SPY and XLK as the sector ETF; no industry ETF.
        """,
    )


@app.cell
def _():
    """Import required modules."""
    import marimo as mo
    import matplotlib.pyplot as plt
    from _support.charts import status_heatmap
    from _support.check_history import (
        candidate_days,
        replay,
        replay_days,
        status_matrix,
        summary_frame,
    )
    from _support.helpers import (
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )
    from _support.scenarios import HISTORY_YEARS
    from _support.tables import checks_frame
    from _support.ui import as_of_picker, data_table, header, history_start

    return (
        DEFAULT_DEMO_TICKER,
        HISTORY_YEARS,
        as_of_picker,
        candidate_days,
        checks_frame,
        data_table,
        get_demo_ticker_suggestions,
        header,
        history_start,
        load_ticker_data,
        mo,
        plt,
        replay,
        replay_days,
        status_heatmap,
        status_matrix,
        summary_frame,
        validate_ticker,
    )


@app.cell
def _(DEFAULT_DEMO_TICKER, as_of_picker, get_demo_ticker_suggestions, mo):
    """Ticker, last decision day, period and step."""
    ticker_input = mo.ui.text(
        value=DEFAULT_DEMO_TICKER,
        placeholder=f"e.g., {get_demo_ticker_suggestions()}",
        label="Ticker symbol",
    )
    end_input = as_of_picker()
    years_input = mo.ui.slider(1, 5, value=2, label="Years replayed", show_value=True)
    step_input = mo.ui.dropdown(
        options={"1 week": 1, "2 weeks": 2, "4 weeks": 4},
        value="4 weeks",
        label="Step",
    )
    mo.hstack(
        [ticker_input, end_input, years_input, step_input], justify="start", gap=2
    )
    return end_input, step_input, ticker_input, years_input


@app.cell
def _(end_input, mo, step_input, ticker_input, validate_ticker, years_input):
    """Validate input; the replay starts only on the button."""
    ticker = ticker_input.value.strip().upper()
    validation_error = validate_ticker(ticker)
    end = end_input.value
    years = years_input.value
    step_weeks = step_input.value
    run_button = mo.ui.run_button(label="Replay checks")
    _days = -(-years * 52 // step_weeks) + 1
    _items = [mo.callout(validation_error, kind="danger")] if validation_error else []
    mo.vstack(
        [
            *_items,
            mo.hstack(
                [
                    run_button,
                    mo.md(f"About {_days} screener runs, under a second each."),
                ],
                justify="start",
                gap=1,
            ),
        ]
    )
    return end, run_button, step_weeks, ticker, validation_error, years


@app.cell
def _(
    HISTORY_YEARS,
    end,
    history_start,
    load_ticker_data,
    mo,
    replay,
    replay_days,
    run_button,
    step_weeks,
    ticker,
    validation_error,
    years,
):
    """Load data once for the whole period and replay every day."""
    mo.stop(
        validation_error is not None or not run_button.value,
        mo.md("Press **Replay checks** to run the screener on each day."),
    )
    _start = history_start(end, years + HISTORY_YEARS + 1)
    frames = {
        "stock": load_ticker_data(ticker, _start, end),
        "spy": load_ticker_data("SPY", _start, end),
        "sector": load_ticker_data("XLK", _start, end),
    }
    _bench = {"spy": frames["spy"], "sector": frames["sector"], "industry": None}
    _days = replay_days(end, years, step_weeks)
    with mo.status.spinner(title=f"Replaying {len(_days)} days for {ticker}"):
        history = replay(ticker, frames["stock"], _bench, _days)
    synthetic = any(df.attrs.get("synthetic", False) for df in frames.values())
    return history, synthetic


@app.cell
def _(candidate_days, history, mo, synthetic):
    """Synthetic banner and headline numbers."""
    _n = len(history)
    _checked = sum(bool(item.run.checks) for item in history)
    _cand = candidate_days(history)
    _stats = mo.hstack(
        [
            mo.stat(value=str(_n), label="Days replayed"),
            mo.stat(
                value=str(_checked),
                label="Days with checks",
                caption="others had too little history",
            ),
            mo.stat(
                value=str(_cand),
                label="All nine passed",
                caption="Pre-breakout or Breakout watch",
            ),
        ],
        justify="start",
        gap=2,
    )
    _banners = (
        [
            mo.callout(
                "Synthetic data in the stock or a benchmark. Run notebook 01 to "
                "download real data; statuses on synthetic prices mean nothing.",
                kind="warn",
            )
        ]
        if synthetic
        else []
    )
    mo.vstack([*_banners, _stats])


@app.cell
def _(history, plt, status_heatmap, status_matrix, synthetic, ticker):
    """Status grid: checks by decision day."""
    _fig = status_heatmap(
        status_matrix(history),
        [item.run.mandatory_passed for item in history],
        f"{ticker}: mandatory checks by decision day",
        synthetic=synthetic,
    )
    plt.close(_fig)
    _fig  # noqa: B018


@app.cell
def _(data_table, history, mo, summary_frame):
    """Per-check counts over the period."""
    mo.vstack(
        [
            mo.md("## How often each check blocked"),
            data_table(
                summary_frame(history),
                numeric=[
                    "Passed",
                    "Failed",
                    "Unknown",
                    "Not applicable",
                    "Only blocker",
                ],
            ),
        ]
    )


@app.cell
def _(history, mo):
    """Pick one day to read its reasons."""
    _options = {f"{item.as_of:%Y-%m-%d}": item for item in reversed(history)}
    day_input = mo.ui.dropdown(
        options=_options, value=next(iter(_options)), label="Decision day"
    )
    mo.vstack([mo.md("## Reasons on one day"), day_input])
    return (day_input,)


@app.cell
def _(checks_frame, day_input, mo):
    """The nine checks with the library's reasons on the chosen day."""
    _run = day_input.value.run
    _out = (
        mo.callout("; ".join(_run.notes) or "No checks on this day", kind="warn")
        if not _run.checks
        else mo.vstack(
            [
                mo.md(f"State: **{_run.state_label}**"),
                mo.ui.table(
                    checks_frame(_run),
                    selection=None,
                    page_size=12,
                    show_data_types=False,
                    wrapped_columns=["Details"],
                    column_widths={"Check": 220, "Result": 140},
                ),
            ]
        )
    )
    _out  # noqa: B018


if __name__ == "__main__":
    app.run()
