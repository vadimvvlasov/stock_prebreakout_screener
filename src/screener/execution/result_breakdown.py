"""Result breakdown by year, month, market regime and ticker (task 63, ADR-031).

A ``trades.parquet`` table in, one Markdown report and a JSON twin out. Every
bucket is measured by ``compute_backtest_metrics`` (ADR-024) on the bucket's
closed rows; nothing here redefines a metric. Pure apart from
``write_breakdown``: no clock, no network, no ``data/`` access. SPY closes come
from an injected reader; given a ``WalkForwardSplit`` they are read through the
OOS holdout guard (ADR-027) over the in-sample range and
``final_evaluation`` is never passed.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa

from screener.calendars.protocol import TradingCalendar
from screener.domain.enums import PitLabel, SimulationStatus
from screener.domain.oos_guard import AuditSink, Clock, OosHoldoutGuard
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import DateRange, WalkForwardSplit
from screener.execution.backtest_metrics import (
    BacktestMetrics,
    MetricsInputError,
    compute_backtest_metrics,
)
from screener.execution.in_sample_data import InSampleInputError, in_sample_range

MIN_CLOSED_TRADES = 20
SMA_SESSIONS = 200
HISTORY_DAYS = 400  # calendar days of SPY read before the first signal date
TOP_TICKERS = 10
MARKDOWN_FILE = "result_breakdown.md"
JSON_FILE = "result_breakdown.json"
NA = "n/a"
NOT_PIT_CLEAN = (
    "WARNING: the numbers are not point-in-time clean "
    "(PIT labels other than PIT_COMPLETE)."
)
DESCRIPTIVE_NOTE = (
    "The regime and period splits are descriptive. "
    "They were not used to choose parameters."
)
REQUIRED_COLUMNS = (
    "ticker",
    "signal_date",
    "entry_status",
    "simulation_status",
    "entry_date",
    "exit_date",
    "outcome",
    "net_r",
    "gross_r",
    "net_pnl",
    "net_return",
)

Trades = pd.DataFrame | pa.Table
SpyReader = Callable[[DateRange], pd.Series]


class BreakdownInputError(ValueError):
    """The breakdown inputs are invalid; the message names the cause."""


class Regime(StrEnum):
    ABOVE = "above_200d"
    BELOW = "below_200d"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class BucketRow:
    label: str
    closed: int
    target_rate: float | None
    stop_rate: float | None
    time_exit_rate: float | None
    net_r_mean: float | None
    net_r_median: float | None
    max_drawdown_r: float | None
    insufficient: bool
    mfe_r_mean: float | None = None
    mae_r_mean: float | None = None


@dataclass(frozen=True)
class TickerRow:
    ticker: str
    net_r: float
    share: float | None


@dataclass(frozen=True)
class Concentration:
    top1_share: float | None
    top5_share: float | None
    top_tickers: tuple[TickerRow, ...]


@dataclass(frozen=True)
class NotInBreakdown:
    signals: int
    open: int
    unresolved: int
    not_entered: int
    pending: int


@dataclass(frozen=True)
class ResultBreakdown:
    snapshot_id: str
    parameter_set_id: str
    rule_version: str
    pit_labels: PitLabelSet
    span: tuple[dt.date, dt.date] | None
    closed_trades: int
    not_in_breakdown: NotInBreakdown
    min_closed_trades: int
    show_mfe_mae: bool
    years: tuple[BucketRow, ...]
    months: tuple[BucketRow, ...]
    regimes: tuple[BucketRow, ...]
    concentration: Concentration | None
    data_range: DateRange | None


# --- regime -----------------------------------------------------------------------


def _normalize_spy(series: pd.Series) -> pd.Series:
    if not isinstance(series, pd.Series):
        raise BreakdownInputError("the SPY reader must return a pandas Series")
    out = series.astype("float64")
    out.index = pd.DatetimeIndex(pd.to_datetime(series.index)).normalize()
    if out.index.has_duplicates:
        raise BreakdownInputError("SPY closes have a duplicate date")
    return out.sort_index()


def spy_regimes(spy: pd.Series, dates: list[dt.date]) -> dict[dt.date, Regime]:
    """Regime per date from SPY data up to and including that date only.

    The average is the trailing mean of the last ``SMA_SESSIONS`` SPY rows
    (the date included). Fewer rows, a gap (NaN) in the window or no close on
    the date give ``unknown``; close equal to the average is ``below_200d``.
    """
    spy = _normalize_spy(spy)
    sma = spy.rolling(SMA_SESSIONS, min_periods=SMA_SESSIONS).mean()
    out: dict[dt.date, Regime] = {}
    for d in dates:
        ts = pd.Timestamp(d)
        if ts not in spy.index or pd.isna(spy[ts]) or pd.isna(sma[ts]):
            out[d] = Regime.UNKNOWN
        else:
            out[d] = Regime.ABOVE if spy[ts] > sma[ts] else Regime.BELOW
    return out


# --- validation and OOS -----------------------------------------------------------


def _check_text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise BreakdownInputError(f"{name} must be a non-empty string")


def _to_frame(trades: Trades) -> pd.DataFrame:
    return trades.to_pandas() if isinstance(trades, pa.Table) else trades


def _check_columns(df: pd.DataFrame) -> None:
    for col in REQUIRED_COLUMNS:
        if col not in df.columns:
            raise MetricsInputError(f"missing required column {col}")


def _as_date(value: Any) -> dt.date:
    return pd.Timestamp(value).date()


def _guard_trades(df: pd.DataFrame, guard: OosHoldoutGuard[Any]) -> None:
    """Refuse a table with a signal or exit date in the OOS range (ADR-027)."""
    oos = guard.oos_range
    for col in ("signal_date", "exit_date"):
        for value in sorted({_as_date(v) for v in df[col].dropna()}):
            if oos.start <= value <= oos.end:
                guard.read(DateRange(value, value))  # audits and raises


# --- buckets ----------------------------------------------------------------------


def _row(
    label: str, closed: pd.DataFrame, calendar: TradingCalendar, minimum: int,
    show_mfe_mae: bool,
) -> BucketRow:  # fmt: skip
    m = compute_backtest_metrics(closed, calendar)
    n = int(m.counts["executed"])
    return BucketRow(
        label=label,
        closed=n,
        target_rate=m.rates["target_rate"],
        stop_rate=m.rates["stop_rate"],
        time_exit_rate=m.rates["time_exit_rate"],
        net_r_mean=m.r_stats["net_r_mean"],
        net_r_median=m.r_stats["net_r_median"],
        max_drawdown_r=m.drawdown_exposure["max_drawdown_r"],
        insufficient=n < minimum,
        mfe_r_mean=m.mfe_mae["mfe_r_mean"] if show_mfe_mae else None,
        mae_r_mean=m.mfe_mae["mae_r_mean"] if show_mfe_mae else None,
    )


def _period_labels(first: dt.date, last: dt.date) -> tuple[list[str], list[str]]:
    months = pd.period_range(first, last, freq="M")
    years = sorted({p.year for p in months})
    return [str(y) for y in years], [str(p) for p in months]


def _concentration(m: BacktestMetrics) -> Concentration:
    by_ticker = m.concentration["net_r_by_ticker"]
    base = sum(v for v in by_ticker.values() if v > 0)
    top = tuple(
        TickerRow(t, v, v / base if base > 0 else None)
        for t, v in list(by_ticker.items())[:TOP_TICKERS]
    )
    return Concentration(
        m.concentration["top1_share"], m.concentration["top5_share"], top
    )


def _not_in_breakdown(df: pd.DataFrame, m: BacktestMetrics | None) -> NotInBreakdown:
    if m is None:
        return NotInBreakdown(0, 0, 0, 0, 0)
    c = m.counts
    return NotInBreakdown(
        signals=c["signals"],
        open=c["open"],
        unresolved=c["unresolved"],
        not_entered=sum(c["not_entered_by_status"].values()),
        pending=c["pending"],
    )


# --- builder ----------------------------------------------------------------------


def build_result_breakdown(
    trades: Trades,
    calendar: TradingCalendar,
    spy_reader: SpyReader,
    *,
    snapshot_id: str,
    parameter_set_id: str,
    rule_version: str,
    pit_labels: PitLabelSet,
    split: WalkForwardSplit | None = None,
    audit_sink: AuditSink | None = None,
    clock: Clock | None = None,
    min_closed_trades: int = MIN_CLOSED_TRADES,
) -> ResultBreakdown:
    for name, value in (
        ("snapshot_id", snapshot_id),
        ("parameter_set_id", parameter_set_id),
        ("rule_version", rule_version),
    ):
        _check_text(name, value)
    if not isinstance(pit_labels, PitLabelSet):
        raise BreakdownInputError("pit_labels must be a PitLabelSet")
    if isinstance(min_closed_trades, bool) or min_closed_trades < 1:
        raise BreakdownInputError("min_closed_trades must be a positive integer")
    df = _to_frame(trades)
    guard = None
    if split is not None:
        if audit_sink is None or clock is None:
            raise BreakdownInputError("a split needs audit_sink and clock")
        guard = OosHoldoutGuard.from_split(split, spy_reader, audit_sink, clock)
    if len(df) == 0:
        return _empty(snapshot_id, parameter_set_id, rule_version, pit_labels,
                      min_closed_trades, None, None)  # fmt: skip
    _check_columns(df)
    if guard is not None:
        _guard_trades(df, guard)
    overall = compute_backtest_metrics(df, calendar)  # validates closed rows
    not_in = _not_in_breakdown(df, overall)
    closed = df[df["simulation_status"] == SimulationStatus.CLOSED.value].copy()
    if closed.empty:
        return _empty(snapshot_id, parameter_set_id, rule_version, pit_labels,
                      min_closed_trades, not_in, None)  # fmt: skip
    closed["_exit"] = [_as_date(v) for v in closed["exit_date"]]
    closed["_signal"] = [_as_date(v) for v in closed["signal_date"]]
    spy, data_range = _read_spy(guard, split, spy_reader, closed["_signal"])
    regimes = spy_regimes(spy, sorted(set(closed["_signal"])))
    closed["_regime"] = [regimes[d].value for d in closed["_signal"]]
    closed["_year"] = [str(d.year) for d in closed["_exit"]]
    closed["_month"] = [f"{d.year:04d}-{d.month:02d}" for d in closed["_exit"]]
    first, last = min(closed["_exit"]), max(closed["_exit"])
    year_labels, month_labels = _period_labels(first, last)
    show = "mfe_r" in closed.columns and "mae_r" in closed.columns

    def rows(labels: list[str], col: str) -> tuple[BucketRow, ...]:
        return tuple(
            _row(lab, closed[closed[col] == lab], calendar, min_closed_trades, show)
            for lab in labels
        )

    return ResultBreakdown(
        snapshot_id=snapshot_id,
        parameter_set_id=parameter_set_id,
        rule_version=rule_version,
        pit_labels=pit_labels,
        span=(first, last),
        closed_trades=len(closed),
        not_in_breakdown=not_in,
        min_closed_trades=min_closed_trades,
        show_mfe_mae=show,
        years=rows(year_labels, "_year"),
        months=rows(month_labels, "_month"),
        regimes=rows([r.value for r in Regime], "_regime"),
        concentration=_concentration(overall),
        data_range=data_range,
    )


def _read_spy(
    guard: OosHoldoutGuard[Any] | None,
    split: WalkForwardSplit | None,
    reader: SpyReader,
    signals: pd.Series,
) -> tuple[pd.Series, DateRange | None]:
    if guard is not None and split is not None:
        try:
            rng = in_sample_range(split)
        except InSampleInputError as exc:
            raise BreakdownInputError(str(exc)) from exc
        return guard.read(rng), rng
    rng = DateRange(min(signals) - dt.timedelta(days=HISTORY_DAYS), max(signals))
    return reader(rng), rng


def _empty(
    snapshot_id: str,
    parameter_set_id: str,
    rule_version: str,
    pit_labels: PitLabelSet,
    minimum: int,
    not_in: NotInBreakdown | None,
    data_range: DateRange | None,
) -> ResultBreakdown:
    return ResultBreakdown(
        snapshot_id, parameter_set_id, rule_version, pit_labels, None, 0,
        not_in or NotInBreakdown(0, 0, 0, 0, 0), minimum, False,
        (), (), (), None, data_range,
    )  # fmt: skip


# --- output -----------------------------------------------------------------------


def _pct(value: float | None) -> str:
    return NA if value is None else f"{value * 100:.1f}%"


def _num(value: float | None) -> str:
    return NA if value is None else f"{value:.3f}"


def _pit_line(result: ResultBreakdown) -> str:
    return f"PIT labels: {', '.join(label.name for label in result.pit_labels)}"


def _is_clean(labels: PitLabelSet) -> bool:
    return set(labels) == {PitLabel.PIT_COMPLETE}


def _table(
    title: str, rows: tuple[BucketRow, ...], result: ResultBreakdown
) -> list[str]:
    cols = ["Bucket", "Closed", "Target rate", "Stop rate", "Time-exit rate",
            "Mean net R", "Median net R", "Max DD (R)"]  # fmt: skip
    if result.show_mfe_mae:
        cols += ["Mean MFE R", "Mean MAE R"]
    out = [f"## {title}", "", _pit_line(result), "", "| " + " | ".join(cols) + " |",
           "|" + "---|" * len(cols)]  # fmt: skip
    for r in rows:
        cells = [
            r.label + (" (insufficient)" if r.insufficient else ""),
            str(r.closed), _pct(r.target_rate), _pct(r.stop_rate),
            _pct(r.time_exit_rate), _num(r.net_r_mean), _num(r.net_r_median),
            _num(r.max_drawdown_r),
        ]  # fmt: skip
        if result.show_mfe_mae:
            cells += [_num(r.mfe_r_mean), _num(r.mae_r_mean)]
        out.append("| " + " | ".join(cells) + " |")
    return [*out, ""]


def _concentration_table(result: ResultBreakdown) -> list[str]:
    c = result.concentration
    assert c is not None
    out = [
        "## Ticker concentration (whole run)", "", _pit_line(result), "",
        f"Top 1 share: {_pct(c.top1_share)}", f"Top 5 share: {_pct(c.top5_share)}", "",
        "| Ticker | Net R | Share of positive total |", "|---|---|---|",
    ]  # fmt: skip
    out += [
        f"| {t.ticker} | {_num(t.net_r)} | {_pct(t.share)} |" for t in c.top_tickers
    ]
    return [*out, ""]


def render_markdown(result: ResultBreakdown) -> str:
    n = result.not_in_breakdown
    span = (
        NA
        if result.span is None
        else f"{result.span[0].isoformat()} to {result.span[1].isoformat()}"
    )
    lines = [
        "# Result breakdown", "",
        f"- Snapshot id: {result.snapshot_id}",
        f"- Parameter set id: {result.parameter_set_id}",
        f"- Rule version: {result.rule_version}",
        f"- Trade date span (exit dates of closed trades): {span}",
        f"- {_pit_line(result)}",
        f"- Closed trades in breakdown: {result.closed_trades}",
        (
            f"- Not in breakdown: open {n.open}, unresolved {n.unresolved}, "
            f"not_entered {n.not_entered}, pending {n.pending} "
            f"(signals total {n.signals})"
        ),
        f"- Insufficient sample: fewer than {result.min_closed_trades} closed trades",
        "",
    ]  # fmt: skip
    if not _is_clean(result.pit_labels):
        lines += [NOT_PIT_CLEAN, ""]
    lines += [DESCRIPTIVE_NOTE, ""]
    if result.closed_trades == 0:
        lines += ["No closed trades.", ""]
    else:
        lines += _table("By year (exit date)", result.years, result)
        lines += _table("By month (exit date)", result.months, result)
        lines += _table("By regime (SPY vs 200-session average at signal date)",
                        result.regimes, result)  # fmt: skip
        lines += _concentration_table(result)
    return "\n".join(lines).rstrip("\n") + "\n"


def _row_dict(r: BucketRow, show: bool) -> dict[str, Any]:
    d: dict[str, Any] = {
        "label": r.label, "closed": r.closed, "target_rate": r.target_rate,
        "stop_rate": r.stop_rate, "time_exit_rate": r.time_exit_rate,
        "net_r_mean": r.net_r_mean, "net_r_median": r.net_r_median,
        "max_drawdown_r": r.max_drawdown_r, "insufficient": r.insufficient,
    }  # fmt: skip
    if show:
        d["mfe_r_mean"] = r.mfe_r_mean
        d["mae_r_mean"] = r.mae_r_mean
    return d


def render_json(result: ResultBreakdown) -> str:
    """Deterministic JSON text (sorted keys, no NaN)."""
    c = result.concentration
    rng = result.data_range
    show = result.show_mfe_mae
    payload = {
        "snapshot_id": result.snapshot_id,
        "parameter_set_id": result.parameter_set_id,
        "rule_version": result.rule_version,
        "pit_labels": [label.name for label in result.pit_labels],
        "pit_clean": _is_clean(result.pit_labels),
        "span": None if result.span is None else [d.isoformat() for d in result.span],
        "closed_trades": result.closed_trades,
        "min_closed_trades": result.min_closed_trades,
        "not_in_breakdown": {
            "signals": result.not_in_breakdown.signals,
            "open": result.not_in_breakdown.open,
            "unresolved": result.not_in_breakdown.unresolved,
            "not_entered": result.not_in_breakdown.not_entered,
            "pending": result.not_in_breakdown.pending,
        },
        "data_range": None
        if rng is None
        else [rng.start.isoformat(), rng.end.isoformat()],
        "note": DESCRIPTIVE_NOTE,
        "years": [_row_dict(r, show) for r in result.years],
        "months": [_row_dict(r, show) for r in result.months],
        "regimes": [_row_dict(r, show) for r in result.regimes],
        "concentration": None
        if c is None
        else {
            "top1_share": c.top1_share,
            "top5_share": c.top5_share,
            "top_tickers": [
                {"ticker": t.ticker, "net_r": t.net_r, "share": t.share}
                for t in c.top_tickers
            ],
        },
    }
    return json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n"


def write_breakdown(result: ResultBreakdown, output_dir: Path) -> tuple[Path, Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    md, js = output_dir / MARKDOWN_FILE, output_dir / JSON_FILE
    md.write_text(render_markdown(result), encoding="utf-8")
    js.write_text(render_json(result), encoding="utf-8")
    return md, js
