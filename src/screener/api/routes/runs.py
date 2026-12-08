"""``/screener-runs`` and ``/backtest-runs``: create, list, read results.

Routes only translate HTTP to service calls; filtering, sorting and paging
happen in the services and storage.
"""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from screener.api.dependencies import Idempotency, Services
from screener.api.errors import ProblemDetail
from screener.api.schemas.candidates import CandidateDetailOut, CandidatePageOut
from screener.api.schemas.jobs import RunCreatedOut, job_url
from screener.api.schemas.runs import (
    BacktestRunCreate,
    BacktestRunOut,
    BacktestRunPageOut,
    CandidateListParams,
    RunListParams,
    ScreenerRunCreate,
    ScreenerRunOut,
    ScreenerRunPageOut,
    TradeListParams,
)
from screener.api.schemas.trades import TradeDetailOut, TradePageOut
from screener.services.models import RunReceipt, RunType
from screener.services.queries import (
    CandidateQuery,
    PageRequest,
    RunListQuery,
    TradeQuery,
)

_PROBLEM = {"model": ProblemDetail}
_CREATE_ERRORS = {409: _PROBLEM, 422: _PROBLEM, 503: _PROBLEM}
_READ_ERRORS = {404: _PROBLEM, 503: _PROBLEM}
_LIST_ERRORS = {400: _PROBLEM, 422: _PROBLEM, 503: _PROBLEM}
_RESULT_ERRORS = {400: _PROBLEM, 404: _PROBLEM, 409: _PROBLEM, 422: _PROBLEM, 503: _PROBLEM}


def _accepted(response: Response, receipt: RunReceipt) -> RunCreatedOut:
    response.headers["Location"] = job_url(receipt.job_id)
    return RunCreatedOut.of(receipt)


def _page(params) -> PageRequest:
    return PageRequest(limit=params.limit, cursor=params.cursor)


def build_screener_runs_router() -> APIRouter:
    router = APIRouter(prefix="/screener-runs", tags=["screener-runs"])

    @router.post(
        "", status_code=202, response_model=RunCreatedOut, responses=_CREATE_ERRORS
    )
    def create_screener_run(
        body: ScreenerRunCreate, response: Response, services: Services, key: Idempotency
    ) -> RunCreatedOut:
        """Record the request and queue a job; nothing is computed here."""
        receipt = services.creation.create_screener_run(
            snapshot_id=body.snapshot_id,
            rule_set_version_id=body.rule_set_version_id,
            as_of_date=body.as_of_date,
            idempotency=key,
        )
        return _accepted(response, receipt)

    @router.get("", response_model=ScreenerRunPageOut, responses=_LIST_ERRORS)
    def list_screener_runs(
        params: Annotated[RunListParams, Query()], services: Services
    ) -> ScreenerRunPageOut:
        """Newest first. The latest finished run: `?status=succeeded&limit=1`."""
        page = services.queries.list_runs(
            RunType.SCREENER, RunListQuery(params.status), _page(params)
        )
        return ScreenerRunPageOut.of(page)

    @router.get("/{run_id}", response_model=ScreenerRunOut, responses=_READ_ERRORS)
    def get_screener_run(run_id: str, services: Services) -> ScreenerRunOut:
        return ScreenerRunOut.of(services.queries.get_run(RunType.SCREENER, run_id))

    @router.get(
        "/{run_id}/candidates", response_model=CandidatePageOut, responses=_RESULT_ERRORS
    )
    def list_candidates(
        run_id: str, params: Annotated[CandidateListParams, Query()], services: Services
    ) -> CandidatePageOut:
        query = CandidateQuery(
            states=frozenset(params.state),
            q=params.q,
            sector=params.sector,
            min_score=params.min_score,
            sort_by=params.sort_by,
            sort_order=params.sort_order,
        )
        return CandidatePageOut.of(services.queries.list_candidates(run_id, query, _page(params)))

    @router.get(
        "/{run_id}/candidates/{candidate_id}",
        response_model=CandidateDetailOut,
        responses=_RESULT_ERRORS,
    )
    def get_candidate(run_id: str, candidate_id: str, services: Services) -> CandidateDetailOut:
        run, candidate = services.queries.get_candidate(run_id, candidate_id)
        return CandidateDetailOut.of_detail(candidate, run.provenance)

    return router


def build_backtest_runs_router() -> APIRouter:
    router = APIRouter(prefix="/backtest-runs", tags=["backtest-runs"])

    @router.post(
        "", status_code=202, response_model=RunCreatedOut, responses=_CREATE_ERRORS
    )
    def create_backtest_run(
        body: BacktestRunCreate, response: Response, services: Services, key: Idempotency
    ) -> RunCreatedOut:
        """Record the request and queue a job; nothing is computed here."""
        receipt = services.creation.create_backtest_run(
            snapshot_id=body.snapshot_id,
            rule_set_version_id=body.rule_set_version_id,
            execution_model_version_id=body.execution_model_version_id,
            start_date=body.start_date,
            end_date=body.end_date,
            idempotency=key,
        )
        return _accepted(response, receipt)

    @router.get("", response_model=BacktestRunPageOut, responses=_LIST_ERRORS)
    def list_backtest_runs(
        params: Annotated[RunListParams, Query()], services: Services
    ) -> BacktestRunPageOut:
        page = services.queries.list_runs(
            RunType.BACKTEST, RunListQuery(params.status), _page(params)
        )
        return BacktestRunPageOut.of(page)

    @router.get("/{run_id}", response_model=BacktestRunOut, responses=_READ_ERRORS)
    def get_backtest_run(run_id: str, services: Services) -> BacktestRunOut:
        return BacktestRunOut.of(services.queries.get_run(RunType.BACKTEST, run_id))

    @router.get("/{run_id}/trades", response_model=TradePageOut, responses=_RESULT_ERRORS)
    def list_trades(
        run_id: str, params: Annotated[TradeListParams, Query()], services: Services
    ) -> TradePageOut:
        query = TradeQuery(sort_by=params.sort_by, sort_order=params.sort_order)
        return TradePageOut.of(services.queries.list_trades(run_id, query, _page(params)))

    @router.get(
        "/{run_id}/trades/{trade_id}", response_model=TradeDetailOut, responses=_RESULT_ERRORS
    )
    def get_trade(run_id: str, trade_id: str, services: Services) -> TradeDetailOut:
        run, trade = services.queries.get_trade(run_id, trade_id)
        return TradeDetailOut.of_detail(trade, run.provenance)

    return router
