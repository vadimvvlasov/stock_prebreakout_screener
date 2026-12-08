"""Run creation bodies, run summaries and list query parameters."""

from datetime import date
from typing import Annotated, Self

from pydantic import AwareDatetime, BeforeValidator, Field, StrictStr, model_validator

from screener.api.schemas.common import (
    ApiModel,
    PageInfo,
    ProvenanceOut,
    RequestModel,
    fraction,
    r_multiple,
)
from screener.services.models import BacktestRunRequest, JobStatus, ScreenerRunRequest
from screener.services.queries import (
    DEFAULT_LIMIT,
    DEFAULT_STATES,
    MAX_LIMIT,
    CandidateSort,
    Page,
    SortOrder,
    TradeSort,
)
from screener.services.results import (
    BacktestSummary,
    ResultState,
    RunRecord,
    ScreenerSummary,
)

Id = Annotated[StrictStr, Field(min_length=1, max_length=128)]


def _date_string(value: object) -> object:
    if not isinstance(value, str):
        raise ValueError("must be a YYYY-MM-DD string")  # noqa: TRY004 - pydantic needs ValueError
    return value


# A session date is a string; numbers are not read as timestamps.
SessionDate = Annotated[date, BeforeValidator(_date_string)]


# -- creation bodies -----------------------------------------------------------


class ScreenerRunCreate(RequestModel):
    snapshot_id: Id
    as_of_date: SessionDate = Field(description="Completed exchange session date, YYYY-MM-DD.")
    rule_set_version_id: Id


class BacktestRunCreate(RequestModel):
    snapshot_id: Id
    start_date: SessionDate
    end_date: SessionDate
    rule_set_version_id: Id
    execution_model_version_id: Id

    @model_validator(mode="after")
    def _range(self) -> Self:
        if self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        return self


# -- query parameters ----------------------------------------------------------


class PageParams(RequestModel):
    limit: int = Field(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    cursor: str | None = Field(None, min_length=1, max_length=2048)


class RunListParams(PageParams):
    status: JobStatus | None = None


class CandidateListParams(PageParams):
    state: list[ResultState] = Field(
        default_factory=lambda: sorted(DEFAULT_STATES),
        description="Repeatable. Default pre_breakout and breakout_watch.",
    )
    q: str | None = Field(
        None, min_length=1, max_length=64, description="Ticker or name prefix, case-insensitive."
    )
    sector: str | None = Field(
        None, min_length=1, max_length=64, description="A `facets.sectors[].key` of the run."
    )
    min_score: float | None = Field(
        None, ge=0, le=100, allow_inf_nan=False, description="Inclusive; null scores never match."
    )
    sort_by: CandidateSort = CandidateSort.SCORE
    sort_order: SortOrder = SortOrder.DESC


class TradeListParams(PageParams):
    sort_by: TradeSort = Field(
        TradeSort.SIGNAL_DATE, description="`r_multiple` sorts by `net_r`."
    )
    sort_order: SortOrder = SortOrder.ASC


# -- screener run summary ------------------------------------------------------


class StateCountsOut(ApiModel):
    pre_breakout: int
    breakout_watch: int
    confirmed_breakout: int
    not_candidate: int


class SectorFacetOut(ApiModel):
    key: str
    label: str
    count: int = Field(description="Candidates (not `not_candidate`) in the sector.")


class FacetsOut(ApiModel):
    sectors: list[SectorFacetOut]


class ScreenerRunOut(ApiModel):
    run_id: str
    job_id: str
    status: JobStatus
    as_of_date: date
    data_through: date | None
    created_at: AwareDatetime
    provenance: ProvenanceOut
    counts_by_state: StateCountsOut | None = Field(description="Null until succeeded.")
    evaluated: int | None = Field(description="Null until succeeded.")
    facets: FacetsOut | None = Field(description="Null until succeeded.")

    @classmethod
    def of(cls, run: RunRecord) -> "ScreenerRunOut":
        request, summary = run.request, run.summary
        if not isinstance(request, ScreenerRunRequest):
            raise TypeError("not a screener run")
        done = summary if isinstance(summary, ScreenerSummary) else None
        return cls(
            run_id=run.run_id,
            job_id=run.job_id,
            status=run.status,
            as_of_date=request.as_of_date,
            data_through=run.provenance.data_through,
            created_at=run.created_at,
            provenance=ProvenanceOut.of(run.provenance),
            counts_by_state=None if done is None else StateCountsOut(**vars(done.counts_by_state)),
            evaluated=None if done is None else done.evaluated,
            facets=None
            if done is None
            else FacetsOut(sectors=[SectorFacetOut(**vars(s)) for s in done.sectors]),
        )


class ScreenerRunPageOut(ApiModel):
    items: list[ScreenerRunOut]
    page: PageInfo

    @classmethod
    def of(cls, page: Page[RunRecord]) -> "ScreenerRunPageOut":
        return cls(items=[ScreenerRunOut.of(r) for r in page.items], page=PageInfo.of(page))


# -- backtest run summary ------------------------------------------------------


class TradeCountsOut(ApiModel):
    executed: int
    open: int
    unresolved: int
    pending: int
    not_entered: int


class OutcomeCountsOut(ApiModel):
    target: int
    stop: int
    time_exit: int


class BacktestMetricsOut(ApiModel):
    """ADR-024 definitions over closed trades; null when there is none."""

    target_rate: float | None = Field(description=fraction("Closed trades that hit the target."))
    stop_rate: float | None = Field(description=fraction("Closed trades that hit the stop."))
    time_exit_rate: float | None = Field(description=fraction("Closed trades that timed out."))
    net_r_mean: float | None = Field(description=r_multiple("Mean net result."))
    net_r_median: float | None = Field(description=r_multiple("Median net result."))
    gross_r_mean: float | None = Field(description=r_multiple("Mean gross result."))
    gross_r_median: float | None = Field(description=r_multiple("Median gross result."))
    net_return_mean: float | None = Field(description=fraction("Mean net return per trade."))
    holding_days_mean: float | None = Field(description="Trading sessions held, mean.")
    holding_days_median: float | None = Field(description="Trading sessions held, median.")
    max_drawdown_r: float | None = Field(
        description=r_multiple("Largest fall of cumulative net R from a running peak.")
    )
    exposure: float | None = Field(description=fraction("Sessions with an open trade."))
    top1_share: float | None = Field(description=fraction("Profit share of the best ticker."))
    top5_share: float | None = Field(description=fraction("Profit share of the best 5 tickers."))


class BacktestRunOut(ApiModel):
    run_id: str
    job_id: str
    status: JobStatus
    start_date: date
    end_date: date
    data_through: date | None
    rule_set_version_id: str
    execution_model_version_id: str
    created_at: AwareDatetime
    provenance: ProvenanceOut
    trade_count: int | None = Field(description="Rows (signals); null until succeeded.")
    counts: TradeCountsOut | None = Field(description="Null until succeeded.")
    outcome_counts: OutcomeCountsOut | None = Field(description="Null until succeeded.")
    metrics: BacktestMetricsOut | None = Field(description="Null until succeeded.")

    @classmethod
    def of(cls, run: RunRecord) -> "BacktestRunOut":
        request, summary = run.request, run.summary
        if not isinstance(request, BacktestRunRequest):
            raise TypeError("not a backtest run")
        done = summary if isinstance(summary, BacktestSummary) else None
        return cls(
            run_id=run.run_id,
            job_id=run.job_id,
            status=run.status,
            start_date=request.start_date,
            end_date=request.end_date,
            data_through=run.provenance.data_through,
            rule_set_version_id=request.rule_set_version_id,
            execution_model_version_id=request.execution_model_version_id,
            created_at=run.created_at,
            provenance=ProvenanceOut.of(run.provenance),
            trade_count=None if done is None else done.trade_count,
            counts=None if done is None else TradeCountsOut(**vars(done.counts)),
            outcome_counts=None if done is None else OutcomeCountsOut(**vars(done.outcome_counts)),
            metrics=None if done is None else BacktestMetricsOut(**vars(done.metrics)),
        )


class BacktestRunPageOut(ApiModel):
    items: list[BacktestRunOut]
    page: PageInfo

    @classmethod
    def of(cls, page: Page[RunRecord]) -> "BacktestRunPageOut":
        return cls(items=[BacktestRunOut.of(r) for r in page.items], page=PageInfo.of(page))
