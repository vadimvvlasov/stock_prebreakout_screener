"""Publishing a run result: once, keyed by the run id assigned at creation.

A handler calls ``ResultPublisher`` at the very end of ``execute`` with its
``ctx.job_id``. The publisher finds the run created with that job, derives
the summary (state counts, sector facets, trade counts) from the rows, assigns
run-scoped ids and replaces any earlier result of the run in one transaction.
A retried job (ADR-033, at-least-once) therefore overwrites, never adds. The
result becomes readable only once the job ends ``succeeded``; a late result of a
cancelled job stays stored but unreadable (ADR-033 late result rule).
"""

import re
import uuid
from collections import Counter
from collections.abc import Sequence

from screener.services.errors import InvalidResultError, RunNotFoundError
from screener.services.models import ResultRef, RunType
from screener.services.ports import ResultStore, RunOfJob
from screener.services.results import (
    BacktestMetrics,
    BacktestSummary,
    Candidate,
    CandidateDetail,
    OutcomeCounts,
    ResultState,
    ScreenerSummary,
    SectorFacet,
    SimulationStatus,
    StateCounts,
    StoredTrade,
    Trade,
    TradeCounts,
    TradeEntryStatus,
    TradeOutcome,
)

_ID_NAMESPACE = uuid.UUID("5d6c1f0e-7a4b-4c33-9a51-068000000068")
_NON_WORD = re.compile(r"[^0-9a-z]+")


def sector_key(label: str) -> str:
    """``"Information Technology"`` -> ``"information_technology"``."""
    key = _NON_WORD.sub("_", label.strip().lower()).strip("_")
    if not key:
        raise InvalidResultError
    return key


def scoped_id(run_id: str, *parts: str) -> str:
    """Deterministic per run, so a republished row keeps its id."""
    return str(uuid.uuid5(_ID_NAMESPACE, "/".join((run_id, *parts))))


def screener_summary(details: Sequence[CandidateDetail]) -> ScreenerSummary:
    states = Counter(d.item.state for d in details)
    labels: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for detail in details:
        if detail.item.sector is None:
            continue
        key = sector_key(detail.item.sector)
        if labels.setdefault(key, detail.item.sector) != detail.item.sector:
            raise InvalidResultError
        counts[key] += detail.item.state is not ResultState.NOT_CANDIDATE
    return ScreenerSummary(
        counts_by_state=StateCounts(**{s.value: states[s] for s in ResultState}),
        evaluated=len(details),
        sectors=tuple(SectorFacet(k, labels[k], counts[k]) for k in sorted(labels)),
    )


def _row_label(trade: Trade) -> str:
    status = trade.simulation_status
    if status in (SimulationStatus.CLOSED, SimulationStatus.OPEN, SimulationStatus.UNRESOLVED):
        return status.value
    if trade.entry_status is TradeEntryStatus.PENDING:
        return "pending"
    return "not_entered"


def backtest_summary(trades: Sequence[Trade], metrics: BacktestMetrics) -> BacktestSummary:
    labels = Counter(_row_label(t) for t in trades)
    outcomes = Counter(
        t.outcome for t in trades if t.simulation_status is SimulationStatus.CLOSED
    )
    return BacktestSummary(
        trade_count=len(trades),
        counts=TradeCounts(
            executed=labels[SimulationStatus.CLOSED.value],
            open=labels[SimulationStatus.OPEN.value],
            unresolved=labels[SimulationStatus.UNRESOLVED.value],
            pending=labels["pending"],
            not_entered=labels["not_entered"],
        ),
        outcome_counts=OutcomeCounts(**{o.value: outcomes[o] for o in TradeOutcome}),
        metrics=metrics,
    )


class ResultPublisher:
    def __init__(self, store: ResultStore) -> None:
        self._store = store

    def _run(self, job_id: str, run_type: RunType) -> RunOfJob:
        run = self._store.run_for_job(job_id)
        if run is None:
            raise RunNotFoundError
        if run.run_type is not run_type:
            raise InvalidResultError
        return run

    def publish_screener(
        self, job_id: str, details: Sequence[CandidateDetail], *, synthetic: bool
    ) -> ResultRef:
        run = self._run(job_id, RunType.SCREENER)
        instruments = [d.item.instrument_id for d in details]
        if len(set(instruments)) != len(instruments):
            raise InvalidResultError
        summary = screener_summary(details)
        rows = [
            (
                Candidate(scoped_id(run.run_id, d.item.instrument_id), d),
                None if d.item.sector is None else sector_key(d.item.sector),
            )
            for d in details
        ]
        self._store.replace_screener_result(run.run_id, summary, rows)
        return ResultRef(run.run_id, synthetic)

    def publish_backtest(
        self,
        job_id: str,
        trades: Sequence[Trade],
        metrics: BacktestMetrics,
        *,
        synthetic: bool,
    ) -> ResultRef:
        run = self._run(job_id, RunType.BACKTEST)
        rows = [
            StoredTrade(scoped_id(run.run_id, t.ticker, t.signal_date.isoformat()), t)
            for t in trades
        ]
        if len({r.trade_id for r in rows}) != len(rows):
            raise InvalidResultError
        self._store.replace_backtest_result(run.run_id, backtest_summary(trades, metrics), rows)
        return ResultRef(run.run_id, synthetic)
