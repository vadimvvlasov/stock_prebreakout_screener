"""Backtest metrics over a ``trades.parquet`` table (task 55, ADR-024).

Pure functions: a trades table (``pandas.DataFrame`` or ``pyarrow.Table``)
and a ``TradingCalendar`` in, a JSON-serializable ``BacktestMetrics`` out.
Only ``closed`` rows enter rates and statistics.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from screener.calendars.protocol import TradingCalendar
from screener.domain.enums import SimulationStatus, TradeOutcome

PENDING = "pending"
ENTERED = "entered"
_CLOSED_REQUIRED = ("entry_date", "exit_date", "outcome", "net_r")
MFE_MAE_NOTE = "mfe_r/mae_r columns are absent from the table (#210)"


class MetricsInputError(ValueError):
    """The trades table cannot be turned into metrics."""


def _num(value: Any) -> float | None:
    if value is None:
        return None
    value = float(value)
    return None if math.isnan(value) else value


def _mean(s: pd.Series) -> float | None:
    return _num(s.mean()) if len(s) else None


def _median(s: pd.Series) -> float | None:
    return _num(s.median()) if len(s) else None


def _date(value: Any) -> dt.date:
    return value.date() if isinstance(value, pd.Timestamp) else value


@dataclass(frozen=True)
class BacktestMetrics:
    counts: dict[str, Any]
    rates: dict[str, float | None]
    r_stats: dict[str, float | None]
    holding_days: dict[str, float | None]
    pnl: dict[str, float | None]
    drawdown_exposure: dict[str, Any]
    mfe_mae: dict[str, Any]
    concentration: dict[str, Any]
    coverage: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "counts": self.counts,
            "rates": self.rates,
            "r_stats": self.r_stats,
            "holding_days": self.holding_days,
            "pnl": self.pnl,
            "drawdown_exposure": self.drawdown_exposure,
            "mfe_mae": self.mfe_mae,
            "concentration": self.concentration,
            "coverage": self.coverage,
        }


def read_trades(path: Path) -> pd.DataFrame:
    """Optional helper: read a ``trades.parquet`` file."""
    return pq.read_table(path).to_pandas()


def _to_frame(trades: pd.DataFrame | pa.Table) -> pd.DataFrame:
    if isinstance(trades, pa.Table):
        return trades.to_pandas()
    return trades


def row_label(row: pd.Series) -> str:
    """Why a row is not a closed trade: entry status, pending, open, unresolved."""
    sim = row["simulation_status"]
    if isinstance(sim, str) and sim == SimulationStatus.CLOSED.value:
        return SimulationStatus.CLOSED.value
    if isinstance(sim, str) and sim in (
        SimulationStatus.OPEN.value,
        SimulationStatus.UNRESOLVED.value,
    ):
        return sim
    return str(row["entry_status"])


def _counts(df: pd.DataFrame) -> dict[str, Any]:
    labels = Counter(df.apply(row_label, axis=1)) if len(df) else Counter()
    skip = {
        SimulationStatus.CLOSED.value,
        SimulationStatus.OPEN.value,
        SimulationStatus.UNRESOLVED.value,
        PENDING,
    }
    return {
        "signals": len(df),
        "executed": labels[SimulationStatus.CLOSED.value],
        "not_entered_by_status": {
            k: v for k, v in sorted(labels.items()) if k not in skip
        },
        "pending": labels[PENDING],
        "open": labels[SimulationStatus.OPEN.value],
        "unresolved": labels[SimulationStatus.UNRESOLVED.value],
    }


def _closed(df: pd.DataFrame) -> pd.DataFrame:
    closed = df[df["simulation_status"] == SimulationStatus.CLOSED.value]
    for col in _CLOSED_REQUIRED:
        if closed[col].isna().any():
            raise MetricsInputError(f"closed trade with null {col}")
    return closed


def _rates(closed: pd.DataFrame) -> dict[str, float | None]:
    n = len(closed)
    out: dict[str, float | None] = {}
    for outcome in TradeOutcome:
        key = f"{outcome.value}_rate"
        out[key] = (closed["outcome"] == outcome.value).sum() / n if n else None
    return out


def _holding_days(closed: pd.DataFrame, calendar: TradingCalendar) -> pd.Series:
    days = [
        len(calendar.sessions(_date(e), _date(x))) - 1
        for e, x in zip(closed["entry_date"], closed["exit_date"], strict=True)
    ]
    return pd.Series(days, dtype="float64")


def max_drawdown_r(closed: pd.DataFrame) -> float:
    ordered = closed.sort_values(["exit_date", "ticker", "signal_date"])
    peak = equity = worst = 0.0
    for r in ordered["net_r"]:
        equity += float(r)
        peak = max(peak, equity)
        worst = max(worst, peak - equity)
    return worst


def exposure(closed: pd.DataFrame, calendar: TradingCalendar) -> float | None:
    if closed.empty:
        return None
    entries = [_date(d) for d in closed["entry_date"]]
    exits = [_date(d) for d in closed["exit_date"]]
    sessions = calendar.sessions(min(entries), max(exits))
    if not sessions:
        return None
    busy = sum(
        any(e <= s <= x for e, x in zip(entries, exits, strict=True)) for s in sessions
    )
    return busy / len(sessions)


def _mfe_mae(closed: pd.DataFrame) -> dict[str, Any]:
    present = all(c in closed.columns for c in ("mfe_r", "mae_r"))
    if not present:
        return {
            "mfe_r_mean": None, "mfe_r_median": None,
            "mae_r_mean": None, "mae_r_median": None,
            "note": MFE_MAE_NOTE,
        }  # fmt: skip
    mfe, mae = closed["mfe_r"].dropna(), closed["mae_r"].dropna()
    return {
        "mfe_r_mean": _mean(mfe), "mfe_r_median": _median(mfe),
        "mae_r_mean": _mean(mae), "mae_r_median": _median(mae),
        "note": None,
    }  # fmt: skip


def _concentration(closed: pd.DataFrame) -> dict[str, Any]:
    by_ticker = (
        closed.groupby("ticker")["net_r"]
        .sum()
        .sort_values(ascending=False, kind="stable")
    )
    base = float(by_ticker[by_ticker > 0].sum())
    out: dict[str, Any] = {
        "net_r_by_ticker": {t: float(v) for t, v in by_ticker.items()},
        "top1_share": None,
        "top5_share": None,
    }
    if base > 0:
        out["top1_share"] = float(by_ticker.head(1).sum()) / base
        out["top5_share"] = float(by_ticker.head(5).sum()) / base
    return out


def _coverage(
    df: pd.DataFrame,
    closed: pd.DataFrame,
    universe_excluded: Mapping[str, str] | None,
) -> dict[str, Any]:
    with_signal = sorted(set(df["ticker"]))
    with_closed = sorted(set(closed["ticker"]))
    missing = set(with_signal) - set(with_closed)
    reasons: Counter[str] = Counter()
    for _, row in df[df["ticker"].isin(missing)].iterrows():
        reasons[row_label(row)] += 1
    excluded = dict(sorted((universe_excluded or {}).items()))
    return {
        "tickers_with_signal": len(with_signal),
        "tickers_with_closed": len(with_closed),
        "tickers_without_closed": sorted(missing),
        "without_closed_reason_counts": dict(sorted(reasons.items())),
        "universe_excluded": excluded,
        "universe_excluded_reason_counts": dict(
            sorted(Counter(excluded.values()).items())
        ),
    }


def compute_backtest_metrics(
    trades: pd.DataFrame | pa.Table,
    calendar: TradingCalendar,
    universe_excluded: Mapping[str, str] | None = None,
) -> BacktestMetrics:
    df = _to_frame(trades)
    closed = _closed(df)
    n = len(closed)
    hold = _holding_days(closed, calendar) if n else pd.Series(dtype="float64")
    pnl_net, ret = closed["net_pnl"], closed["net_return"]
    return BacktestMetrics(
        counts=_counts(df),
        rates=_rates(closed),
        r_stats={
            "net_r_mean": _mean(closed["net_r"]),
            "net_r_median": _median(closed["net_r"]),
            "gross_r_mean": _mean(closed["gross_r"]),
            "gross_r_median": _median(closed["gross_r"]),
        },
        holding_days={"mean": _mean(hold), "median": _median(hold)},
        pnl={
            "net_pnl_sum": float(pnl_net.sum()) if n else None,
            "net_return_mean": _mean(ret),
        },
        drawdown_exposure={
            "max_drawdown_r": max_drawdown_r(closed) if n else None,
            "exposure": exposure(closed, calendar),
        },
        mfe_mae=_mfe_mae(closed),
        concentration=_concentration(closed)
        if n
        else {"net_r_by_ticker": {}, "top1_share": None, "top5_share": None},
        coverage=_coverage(df, closed, universe_excluded),
    )
