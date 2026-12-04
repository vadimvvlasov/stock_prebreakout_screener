"""Data Quality Explorer Notebook.

This notebook visualizes data quality metrics for stock tickers including:
- Coverage metrics (date ranges, session counts)
- Bar quality status distribution
- Corporate action timeline (splits, dividends)

The notebook uses real parquet data when available and falls back to synthetic
data for demonstration purposes.
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full")


@app.cell
def _(mo):
    """Display notebook title and description."""
    mo.md(
        """
        # Data Quality Explorer

        Explore data quality metrics, coverage, and corporate actions for individual tickers.

        Enter a ticker symbol to view:
        - **Coverage metrics**: Date ranges and session counts
        - **Bar quality distribution**: Valid, provisional, stale, missing, revised, invalid counts
        - **Corporate actions**: Timeline of splits and dividends
        """
    )


@app.cell
def _():
    """Import required modules."""
    from datetime import date, timedelta
    from pathlib import Path

    import marimo as mo
    import matplotlib.pyplot as plt
    import pandas as pd

    # Import helper functions
    from _support.demo_data import ensure_demo_data
    from _support.helpers import (
        DATA_DIR,
        DEFAULT_DEMO_TICKER,
        get_demo_ticker_suggestions,
        load_ticker_data,
        validate_ticker,
    )

    # Try importing quality and corporate actions modules
    try:
        from screener.calendars.nyse import NyseCalendar
        from screener.data.bar_quality import BarQualityChecker
        from screener.data.quality_report import empty_status_counts

        quality_available = True
    except ImportError:
        quality_available = False
        NyseCalendar = None
        BarQualityChecker = None
        empty_status_counts = None

    try:
        from screener.data.corporate_actions import CorporateActionsStore

        corporate_actions_available = True
    except ImportError:
        corporate_actions_available = False
        CorporateActionsStore = None
        CorporateActionsStore = None
    return (
        BarQualityChecker,
        CorporateActionsStore,
        DATA_DIR,
        DEFAULT_DEMO_TICKER,
        NyseCalendar,
        Path,
        corporate_actions_available,
        date,
        empty_status_counts,
        ensure_demo_data,
        get_demo_ticker_suggestions,
        load_ticker_data,
        mo,
        pd,
        plt,
        quality_available,
        timedelta,
        validate_ticker,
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
    return (_msg,)


@app.cell
def _(data_status, date, load_ticker_data, ticker, timedelta, validation_error):
    """Load ticker data with synthetic fallback."""
    # data_status makes this cell re-run after a download or refresh.
    _ = data_status
    if validation_error:
        df = None
        is_synthetic = False
    else:
        # Load data for the last 3 years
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
def _(is_synthetic, mo, validation_error):
    """Display warning when using synthetic data."""
    _msg = None
    if not validation_error and is_synthetic:
        _msg = mo.callout(
            "Using synthetic data - real market data not available", kind="warn"
        )
    return (_msg,)


@app.cell
def _(df, validation_error):
    """Calculate coverage metrics."""
    if validation_error or df is None or df.empty:
        coverage_metrics = None
    else:
        # Basic coverage metrics without full quality checking
        first_date = df.index.min().date() if len(df) > 0 else None
        last_date = df.index.max().date() if len(df) > 0 else None

        # Calculate expected sessions (approximate: 252 trading days per year)
        if first_date and last_date:
            days_between = (last_date - first_date).days
            expected_sessions = int(days_between * 252 / 365)
        else:
            expected_sessions = 0

        present_sessions = len(df)
        missing_sessions = max(0, expected_sessions - present_sessions)

        coverage_metrics = {
            "first_date": first_date,
            "last_date": last_date,
            "expected_sessions": expected_sessions,
            "present_sessions": present_sessions,
            "missing_sessions": missing_sessions,
        }
    return (coverage_metrics,)


@app.cell
def _(coverage_metrics, mo, pd, validation_error):
    """Display coverage metrics as a table."""
    _output = None
    if not validation_error and coverage_metrics is not None:
        metrics_df = pd.DataFrame(
            [
                {"Metric": "First Date", "Value": str(coverage_metrics["first_date"])},
                {"Metric": "Last Date", "Value": str(coverage_metrics["last_date"])},
                {
                    "Metric": "Expected Sessions",
                    "Value": coverage_metrics["expected_sessions"],
                },
                {
                    "Metric": "Present Sessions",
                    "Value": coverage_metrics["present_sessions"],
                },
                {
                    "Metric": "Missing Sessions",
                    "Value": coverage_metrics["missing_sessions"],
                },
            ]
        )

        _output = [
            mo.md("## Coverage Metrics"),
            mo.ui.table(metrics_df, selection=None),
        ]
    return (_output,)


@app.cell
def _(
    BarQualityChecker,
    NyseCalendar,
    df,
    empty_status_counts,
    quality_available,
    validation_error,
):
    """Calculate bar quality status distribution."""
    if validation_error or df is None or df.empty or not quality_available:
        status_counts = None
    else:
        try:
            # Use the classes passed as parameters from the main imports cell
            # They are None if quality_available is False
            if NyseCalendar and BarQualityChecker and empty_status_counts:
                # Create calendar and checker
                calendar = NyseCalendar()
                checker = BarQualityChecker(calendar)

                # Check bar quality
                result = checker.check(df)

                # Count status occurrences
                status_counts = empty_status_counts()
                if result and len(result.statuses) > 0:
                    for status_value in result.statuses:
                        status_counts[status_value] += 1

                # Add missing sessions
                if result:
                    status_counts["missing"] = len(result.missing_sessions)
            else:
                # Classes not available
                raise ImportError("Quality modules not available")

        except ImportError:
            # Fallback: create simple status counts
            status_counts = {
                "valid": len(df),
                "provisional": 0,
                "stale": 0,
                "missing": 0,
                "revised": 0,
                "invalid": 0,
            }
    return (status_counts,)


@app.cell
def _(mo, pd, quality_available, status_counts, validation_error):
    """Display bar quality status as a table."""
    _result = None
    if not validation_error and status_counts is not None:
        if not quality_available:
            _result = mo.callout(
                "Quality checking module not available - bar quality status unavailable",
                kind="info",
            )
        else:
            status_df = pd.DataFrame(
                [
                    {"Status": status.capitalize(), "Count": count}
                    for status, count in status_counts.items()
                ]
            )

            _result = [
                mo.md("## Bar Quality Status"),
                mo.ui.table(status_df, selection=None),
            ]
    return (_result,)


@app.cell
def _(
    DATA_DIR,
    CorporateActionsStore,
    corporate_actions_available,
    ticker,
    validation_error,
):
    """Load corporate actions from store."""

    if validation_error or not corporate_actions_available:
        actions_df = None
    else:
        try:
            # Use CorporateActionsStore from parameters
            if not CorporateActionsStore:
                raise ImportError("CorporateActionsStore not available")

            # Load corporate actions table
            store_path = DATA_DIR / "corporate_actions.parquet"
            store = CorporateActionsStore(store_path)

            # Read all actions
            all_actions = store.read()

            # Filter for this ticker
            if len(all_actions) > 0:
                actions_df = all_actions[all_actions["instrument"] == ticker].copy()
            else:
                actions_df = all_actions

        except ImportError:
            actions_df = None
    return (actions_df,)


@app.cell
def _(actions_df, corporate_actions_available, mo, validation_error):
    """Display corporate actions timeline."""
    _result = None
    if not validation_error:
        if not corporate_actions_available:
            _result = mo.callout(
                "Corporate actions module not available - timeline unavailable",
                kind="info",
            )
        elif actions_df is None or len(actions_df) == 0:
            _result = mo.md(
                """
                ## Corporate Actions

                No corporate actions found for this ticker.
                """
            )
        else:
            # Sort by date descending
            display_df = actions_df[["ex_date", "type", "value"]].copy()
            display_df = display_df.sort_values("ex_date", ascending=False)
            display_df["ex_date"] = display_df["ex_date"].astype(str)
            display_df.columns = ["Date", "Type", "Value"]

            _result = [
                mo.md("## Corporate Actions"),
                mo.ui.table(display_df, selection=None),
            ]
    return (_result,)


@app.cell
def _(actions_df, corporate_actions_available, plt, validation_error):
    """Create corporate actions timeline chart."""
    _fig = None
    if (
        not validation_error
        and corporate_actions_available
        and actions_df is not None
        and len(actions_df) > 0
    ):
        _fig, ax = plt.subplots(figsize=(10, 4))

        # Plot splits and dividends separately
        splits = actions_df[actions_df["type"] == "split"]
        dividends = actions_df[actions_df["type"] == "dividend"]

        if len(splits) > 0:
            ax.scatter(
                splits["ex_date"],
                [1] * len(splits),
                marker="^",
                s=100,
                c="blue",
                label="Splits",
                alpha=0.7,
            )

        if len(dividends) > 0:
            ax.scatter(
                dividends["ex_date"],
                [0.5] * len(dividends),
                marker="o",
                s=50,
                c="green",
                label="Dividends",
                alpha=0.7,
            )

        ax.set_ylim(0, 1.5)
        ax.set_yticks([0.5, 1])
        ax.set_yticklabels(["Dividends", "Splits"])
        ax.set_xlabel("Date")
        ax.set_title("Corporate Actions Timeline")
        ax.legend()
        ax.grid(True, alpha=0.3)

        plt.tight_layout()

    # Return figure for display
    return (_fig,)


if __name__ == "__main__":
    app.run()
