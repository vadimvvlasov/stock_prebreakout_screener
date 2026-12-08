"""Run creation and run query services."""

from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any

from screener.services.cursors import decode_cursor, encode_cursor
from screener.services.errors import (
    CandidateNotFoundError,
    DateAfterDataThroughError,
    DateRangeError,
    IdempotencyConflictError,
    InvalidCursorError,
    InvalidQueryError,
    InvalidRunParamsError,
    RunNotCompletedError,
    RunNotFoundError,
    SnapshotInvalidError,
    SnapshotNotFoundError,
    TradeNotFoundError,
)
from screener.services.handlers import HandlerRegistry
from screener.services.models import (
    BacktestRunRequest,
    IdempotencyKey,
    JobStatus,
    RunReceipt,
    RunRequest,
    RunSubmission,
    RunType,
    ScreenerRunRequest,
    SnapshotInfo,
    SnapshotStatus,
)
from screener.services.normalize import request_hash
from screener.services.ports import (
    IdempotencyRecord,
    RowPosition,
    RunPosition,
    RunStore,
    RunSubmitter,
    SnapshotCatalog,
)
from screener.services.provenance import ProvenanceBuilder
from screener.services.queries import (
    CandidateQuery,
    CandidateSort,
    Page,
    PageRequest,
    RunListQuery,
    SortValue,
    TradeQuery,
    TradeSort,
)
from screener.services.registries import ExecutionModelRegistry, RuleSetRegistry
from screener.services.results import (
    Candidate,
    CandidateItem,
    RunRecord,
    ScreenerSummary,
    StoredTrade,
    Trade,
)

# -- creation ----------------------------------------------------------------


def _require_id(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise InvalidRunParamsError


def _require_date(value: object) -> None:
    if not isinstance(value, date):
        raise InvalidRunParamsError


def replay(record: IdempotencyRecord, run_type: RunType, hashed: str) -> RunReceipt:
    """Same type and same normalized request replays; anything else conflicts."""
    if record.run_type is not run_type or record.request_hash != hashed:
        raise IdempotencyConflictError
    return record.receipt


class RunCreationService:
    """Validates, builds provenance, then hands one submission to the submitter.

    Order: parameters, handler (no database touched when none is registered),
    idempotent replay, snapshot, rule version, execution model, dates. A
    rejected request reaches the submitter not at all.
    """

    def __init__(
        self,
        catalog: SnapshotCatalog,
        rule_sets: RuleSetRegistry,
        execution_models: ExecutionModelRegistry,
        handlers: HandlerRegistry,
        submitter: RunSubmitter,
        provenance: ProvenanceBuilder,
    ) -> None:
        self._catalog = catalog
        self._rule_sets = rule_sets
        self._execution_models = execution_models
        self._handlers = handlers
        self._submitter = submitter
        self._provenance = provenance

    def create_screener_run(
        self,
        *,
        snapshot_id: str,
        rule_set_version_id: str,
        as_of_date: date,
        idempotency: IdempotencyKey | None = None,
    ) -> RunReceipt:
        for value in (snapshot_id, rule_set_version_id):
            _require_id(value)
        _require_date(as_of_date)
        request = ScreenerRunRequest(snapshot_id, rule_set_version_id, as_of_date)
        return self._create(request, as_of_date, idempotency, lambda: None)

    def create_backtest_run(
        self,
        *,
        snapshot_id: str,
        rule_set_version_id: str,
        execution_model_version_id: str,
        start_date: date,
        end_date: date,
        idempotency: IdempotencyKey | None = None,
    ) -> RunReceipt:
        for value in (snapshot_id, rule_set_version_id, execution_model_version_id):
            _require_id(value)
        _require_date(start_date)
        _require_date(end_date)
        if start_date > end_date:
            raise DateRangeError
        request = BacktestRunRequest(
            snapshot_id, rule_set_version_id, execution_model_version_id, start_date, end_date
        )
        return self._create(
            request,
            end_date,
            idempotency,
            lambda: self._execution_models.get(execution_model_version_id),
        )

    def _create(
        self,
        request: RunRequest,
        last_date: date,
        idempotency: IdempotencyKey | None,
        check_specific: Callable[[], object],
    ) -> RunReceipt:
        self._handlers.get(request.run_type)
        hashed = request_hash(request)
        if idempotency is not None:
            record = self._submitter.find_idempotent(idempotency)
            if record is not None:
                return replay(record, request.run_type, hashed)
        snapshot = self._snapshot(request.snapshot_id)
        self._rule_sets.get(request.rule_set_version_id)
        check_specific()
        if snapshot.data_through is not None and last_date > snapshot.data_through:
            raise DateAfterDataThroughError
        provenance = self._provenance.build(request, snapshot)
        return self._submitter.submit(RunSubmission(request, hashed, provenance, idempotency))

    def _snapshot(self, snapshot_id: str) -> SnapshotInfo:
        snapshot = self._catalog.get(snapshot_id)
        if snapshot is None:
            raise SnapshotNotFoundError
        if snapshot.status is not SnapshotStatus.OK:
            raise SnapshotInvalidError
        return snapshot


# -- queries -----------------------------------------------------------------

_CANDIDATE_VALUE: dict[CandidateSort, Callable[[CandidateItem], SortValue]] = {
    CandidateSort.SCORE: lambda i: i.score_total,
    CandidateSort.TICKER: lambda i: i.ticker,
    CandidateSort.DISTANCE_TO_RESISTANCE: lambda i: i.distance_to_resistance,
    CandidateSort.BASE_WEEKS: lambda i: i.base_weeks,
    CandidateSort.BASE_DEPTH: lambda i: i.base_depth,
    CandidateSort.POSITION: lambda i: i.position,
    CandidateSort.DOLLAR_VOLUME_20D: lambda i: i.dollar_volume_20d,
}
_CANDIDATE_TYPE: dict[CandidateSort, tuple[type, ...]] = {
    CandidateSort.TICKER: (str,),
    CandidateSort.BASE_WEEKS: (int,),
}


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


_TRADE_VALUE: dict[TradeSort, Callable[[Trade], SortValue]] = {
    TradeSort.SIGNAL_DATE: lambda t: _iso(t.signal_date),
    TradeSort.TICKER: lambda t: t.ticker,
    TradeSort.R_MULTIPLE: lambda t: t.net_r,
    TradeSort.ENTRY_DATE: lambda t: _iso(t.entry_date),
    TradeSort.EXIT_DATE: lambda t: _iso(t.exit_date),
}
_DATE_SORTS = frozenset({TradeSort.SIGNAL_DATE, TradeSort.ENTRY_DATE, TradeSort.EXIT_DATE})


def _row_position(
    raw: list[Any], types: tuple[type, ...], nullable: bool, parse: Callable[[Any], SortValue]
) -> RowPosition:
    if len(raw) != 2 or not isinstance(raw[1], str):
        raise InvalidCursorError
    value = raw[0]
    if value is None:
        if not nullable:
            raise InvalidCursorError
        return RowPosition(None, raw[1])
    if isinstance(value, bool) or not isinstance(value, types):
        raise InvalidCursorError
    try:
        return RowPosition(parse(value), raw[1])
    except ValueError:
        raise InvalidCursorError from None


def _page[T](
    rows: Sequence[T], limit: int, position: Callable[[T], list[Any]], context: dict[str, Any]
) -> Page[T]:
    items = tuple(rows[:limit])
    more = len(rows) > limit
    cursor = encode_cursor(context, position(items[-1])) if more and items else None
    return Page(items, limit, cursor)


class RunQueryService:
    """Reads stored runs and results. Triggers no computation."""

    def __init__(self, store: RunStore) -> None:
        self._store = store

    def get_run(self, run_type: RunType, run_id: str) -> RunRecord:
        run = self._store.get_run(run_type, run_id)
        if run is None:
            raise RunNotFoundError
        return run

    def list_runs(
        self, run_type: RunType, query: RunListQuery, page: PageRequest
    ) -> Page[RunRecord]:
        context = {"r": "runs", "type": run_type.value, "status": query.status}
        after = None
        if page.cursor is not None:
            raw = decode_cursor(page.cursor, context)
            after = self._run_position(raw)
        rows = self._store.list_runs(run_type, query, after, page.limit + 1)
        return _page(
            rows, page.limit, lambda r: [r.created_at.isoformat(), r.run_id], context
        )

    @staticmethod
    def _run_position(raw: list[Any]) -> RunPosition:
        if len(raw) != 2 or not all(isinstance(v, str) for v in raw):
            raise InvalidCursorError
        try:
            created_at = datetime.fromisoformat(raw[0])
        except ValueError:
            raise InvalidCursorError from None
        if created_at.tzinfo is None:
            raise InvalidCursorError
        return RunPosition(created_at, raw[1])

    def _completed(self, run_type: RunType, run_id: str) -> RunRecord:
        run = self.get_run(run_type, run_id)
        if run.status is not JobStatus.SUCCEEDED or run.summary is None:
            raise RunNotCompletedError
        return run

    def list_candidates(
        self, run_id: str, query: CandidateQuery, page: PageRequest
    ) -> Page[Candidate]:
        run = self._completed(RunType.SCREENER, run_id)
        if not isinstance(run.summary, ScreenerSummary):
            raise RunNotCompletedError
        if query.sector is not None and query.sector not in {s.key for s in run.summary.sectors}:
            raise InvalidQueryError
        context = {
            "r": "candidates",
            "run": run.run_id,
            "states": sorted(query.states),
            "q": query.q,
            "sector": query.sector,
            "min_score": query.min_score,
            "sort": query.sort_by.value,
            "order": query.sort_order.value,
        }
        value_of = _CANDIDATE_VALUE[query.sort_by]
        after = None
        if page.cursor is not None:
            types = _CANDIDATE_TYPE.get(query.sort_by, (int, float))
            after = _row_position(
                decode_cursor(page.cursor, context),
                types,
                query.sort_by is not CandidateSort.TICKER,
                lambda v: v,
            )
        rows = self._store.list_candidates(run.run_id, query, after, page.limit + 1)
        return _page(
            rows,
            page.limit,
            lambda c: [value_of(c.detail.item), c.detail.item.instrument_id],
            context,
        )

    def get_candidate(self, run_id: str, candidate_id: str) -> tuple[RunRecord, Candidate]:
        run = self._completed(RunType.SCREENER, run_id)
        candidate = self._store.get_candidate(run.run_id, candidate_id)
        if candidate is None:
            raise CandidateNotFoundError
        return run, candidate

    def list_trades(
        self, run_id: str, query: TradeQuery, page: PageRequest
    ) -> Page[StoredTrade]:
        run = self._completed(RunType.BACKTEST, run_id)
        context = {
            "r": "trades",
            "run": run.run_id,
            "sort": query.sort_by.value,
            "order": query.sort_order.value,
        }
        value_of = _TRADE_VALUE[query.sort_by]
        after = None
        if page.cursor is not None:
            dated = query.sort_by in _DATE_SORTS
            after = _row_position(
                decode_cursor(page.cursor, context),
                (str,) if dated or query.sort_by is TradeSort.TICKER else (int, float),
                query.sort_by not in (TradeSort.SIGNAL_DATE, TradeSort.TICKER),
                date.fromisoformat if dated else (lambda v: v),
            )
        rows = self._store.list_trades(run.run_id, query, after, page.limit + 1)
        return _page(rows, page.limit, lambda t: [value_of(t.trade), t.trade_id], context)

    def get_trade(self, run_id: str, trade_id: str) -> tuple[RunRecord, StoredTrade]:
        run = self._completed(RunType.BACKTEST, run_id)
        trade = self._store.get_trade(run.run_id, trade_id)
        if trade is None:
            raise TradeNotFoundError
        return run, trade
