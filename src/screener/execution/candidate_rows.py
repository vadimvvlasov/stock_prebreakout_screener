"""Rows of ``candidates.parquet``: spec section 17 fields of one decision day (#57).

Pure arrangement of the outputs ``candidate_states_from_panel`` already holds
(state, mandatory checks, score, score inputs, frozen boundaries) plus the
benchmark resolution. No rule, threshold or formula is computed here, except
the 20-day average dollar volume, which is the engine's own
``average_dollar_volume`` applied to the last 20 sessions.

A ticker with no finite close on the decision day (halted, delisted, missing
bar) is ``not_candidate`` with the reason ``no bar on <date>``; its metrics are
null: it is never described by stale data.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

import pandas as pd

from screener.data.classification import ClassificationResult
from screener.data.panel_loader import Panel
from screener.domain.enums import CheckStatus, MandatoryCheckId
from screener.execution.candidates_table import ROLE_FIELDS, ROLES, finite_or_none
from screener.execution.screen_wiring import Listing
from screener.features.benchmark_outperformance import HORIZON_6M, HORIZON_12M
from screener.features.benchmark_resolver import BenchmarkResolution
from screener.features.score import GROUPS
from screener.filters.candidate_state_panel import PanelCandidateStates
from screener.filters.price_liquidity import DEFAULT_WINDOW, average_dollar_volume

NOT_CANDIDATE = "not_candidate"
CANDIDATE_STATES = ("pre_breakout", "breakout_watch", "confirmed_breakout")
_NOT_PASSING = (CheckStatus.FAILED, CheckStatus.UNKNOWN)


def _get(obj: object, *path: str) -> Any:
    for name in path:
        if obj is None:
            return None
        obj = getattr(obj, name, None)
    return obj


def _mapped(mapping: Any, key: object) -> Any:
    return None if mapping is None else mapping.get(key)


def dollar_volume_20d(daily: Panel, row: int, day: int) -> float | None:
    """Average close x volume of the 20 sessions ending at ``day``."""
    lo = max(0, day + 1 - DEFAULT_WINDOW)
    index = pd.Index(daily.dates[lo : day + 1])
    close = pd.DataFrame({"x": daily.close[row, lo : day + 1]}, index=index)
    volume = pd.DataFrame({"x": daily.volume[row, lo : day + 1]}, index=index)
    return finite_or_none(average_dollar_volume(close, volume).iloc[-1, 0])


def _role_values(inputs: Any) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    outperformance = _get(inputs, "outperformance")
    rs_line = _get(inputs, "rs_line")
    for role in ROLES:
        comparison = _mapped(_get(outperformance, "benchmarks"), role)
        rs = _mapped(_get(rs_line, "benchmarks"), role)
        values = {
            "return_6m": _mapped(_get(comparison, "returns"), HORIZON_6M),
            "return_12m": _mapped(_get(comparison, "returns"), HORIZON_12M),
            "margin_6m": _mapped(_get(comparison, "margins"), HORIZON_6M),
            "margin_12m": _mapped(_get(comparison, "margins"), HORIZON_12M),
            "rs_distance_from_high": _get(rs, "distance"),
            "rs_slope": _get(rs, "slope"),
        }
        for name in ROLE_FIELDS:
            out[f"{role}_{name}"] = finite_or_none(values[name])
    return out


def _metrics(states: PanelCandidateStates, row: int, day: int) -> dict[str, Any]:
    scores = states.scores
    window = scores.window[row, day]
    inputs = scores.inputs[row, day]
    result = scores.results[row, day]
    out: dict[str, Any] = {
        "base_weeks": None if window is None else int(window.duration_weeks),
        "score_total": finite_or_none(scores.total[row, day]),
        "resistance": finite_or_none(scores.resistance[row, day]),
        "lowest_low": finite_or_none(scores.lowest_low[row, day]),
        "base_depth": finite_or_none(_get(window, "depth")),
        "resistance_touches": _get(inputs, "resistance", "touches"),
        "n_lows": _get(inputs, "rising_lows", "n_lows"),
        "positive_share": finite_or_none(_get(inputs, "rising_lows", "positive_share")),
        "position": finite_or_none(_get(inputs, "price_position", "position")),
        "distance_to_resistance": finite_or_none(
            _get(inputs, "price_position", "distance")
        ),
        "atr_pct_first_third": finite_or_none(_get(inputs, "volatility", "first_mean")),
        "atr_pct_last_third": finite_or_none(_get(inputs, "volatility", "last_mean")),
        "up_down_ratio": finite_or_none(_get(inputs, "volume", "up_down_ratio")),
        "declining_share": finite_or_none(_get(inputs, "volume", "declining_share")),
        "mean_pullback_rel": finite_or_none(
            _get(inputs, "volume", "mean_pullback_rel")
        ),
        "stock_return_6m": finite_or_none(
            _mapped(_get(inputs, "outperformance", "stock_returns"), HORIZON_6M)
        ),
        "stock_return_12m": finite_or_none(
            _mapped(_get(inputs, "outperformance", "stock_returns"), HORIZON_12M)
        ),
        **_role_values(inputs),
    }
    points = _get(result, "points")
    for group in GROUPS:
        out[f"score_{group}"] = finite_or_none(_mapped(points, group))
    return out


def _benchmark_columns(resolution: BenchmarkResolution, daily: Panel) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for role in ROLES:
        out[f"{role}_etf_ticker"] = resolution.benchmarks[role].etf_ticker
    industry = resolution.benchmarks["industry"].etf_ticker
    out["industry_etf_missing"] = industry is None or industry not in daily.tickers
    return out


def build_row(
    states: PanelCandidateStates,
    daily: Panel,
    resolution: BenchmarkResolution,
    classification: ClassificationResult,
    listing: Listing,
    ticker: str,
) -> dict[str, Any]:
    """The section 17 row of ``ticker`` on the last session of the panels."""
    row = states.tickers.index(ticker)
    day = len(states.dates) - 1
    on: dt.date = states.dates[day]
    checks = states.mandatory.results[row, day]
    close = finite_or_none(states.close[row, day])
    state = states.states.state[row, day]
    reasons = [
        f"{check.id.value}: {check.reason}"
        for check in checks.checks
        if check.status in _NOT_PASSING
    ]
    failed = [check_id.value for check_id in checks.failed_check_ids]
    correction = next(
        c.status.value
        for c in checks.checks
        if c.id is MandatoryCheckId.CORRECTION_RESILIENCE
    )
    out: dict[str, Any] = {
        "ticker": ticker,
        "name": listing.name,
        "exchange": listing.exchange,
        "sector": classification.gics_sector,
        "industry": classification.gics_industry,
        "close_date": on,
        "correction_resilience": correction,
        **_benchmark_columns(resolution, daily),
    }
    if close is None:
        out |= {
            "state": NOT_CANDIDATE,
            "mandatory_passed": False,
            "failed_check_ids": failed,
            "reasons": "; ".join([f"no bar on {on.isoformat()}", *reasons]),
        }
        return out
    out |= _metrics(states, row, day)
    out |= {
        "close": close,
        "dollar_volume_20d": dollar_volume_20d(daily, daily.tickers.index(ticker), day),
        "state": NOT_CANDIDATE if state is None else state.value,
        "mandatory_passed": bool(checks.mandatory_passed),
        "failed_check_ids": failed,
        "reasons": "; ".join(reasons) or None,
    }
    return out


def sort_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Candidates by score descending then ticker; ``not_candidate`` after, by ticker."""

    def key(row: dict[str, Any]) -> tuple[int, float, str]:
        if row["state"] == NOT_CANDIDATE:
            return (1, 0.0, row["ticker"])
        score = row.get("score_total")
        return (0, -(score if score is not None else float("-inf")), row["ticker"])

    return sorted(rows, key=key)
