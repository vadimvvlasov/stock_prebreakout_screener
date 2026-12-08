"""Synthetic run fixtures: snapshot, candidates, trades, publishing handlers, and an
API client wired to a real PostgreSQL. Everything here is ``synthetic``."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi.testclient import TestClient

from screener.api.app import create_app
from screener.api.settings import Settings
from screener.domain.enums import AdjustmentMode, PitLabel
from screener.jobs.policy import JobPolicy
from screener.jobs.postgres_queue import PostgresJobQueue
from screener.server.wiring import build_services
from screener.services.bundle import ApiServices
from screener.services.handlers import RunContext, raise_if_cancelled
from screener.services.models import (
    DataKind,
    DataQualitySummary,
    ResultRef,
    RunRequest,
    RunType,
    SnapshotInfo,
    SnapshotStatus,
)
from screener.services.provenance import BuildInfo
from screener.services.publishing import ResultPublisher
from screener.services.results import (
    BacktestMetrics,
    BenchmarkRole,
    BenchmarkStatus,
    CandidateDetail,
    CandidateItem,
    Check,
    CheckStatus,
    GroupStatus,
    MandatoryCheckId,
    RelativeStrength,
    ResultState,
    Score,
    ScoreGroup,
    SimulationStatus,
    Trade,
    TradeEntryStatus,
    TradeOutcome,
)
from screener.storage.runs import PostgresRunStore
from screener.worker.runner import JobRunner
from tests.support.services import (
    SYNTHETIC_MODEL,
    SYNTHETIC_RULES,
    FakeSnapshotCatalog,
    SyntheticAllowedRegistry,
    synthetic_execution_models,
    synthetic_rule_sets,
)

SNAPSHOT_ID = "synthetic-snap-1"
DATA_THROUGH = date(2026, 1, 2)
AS_OF = date(2026, 1, 2)
COMMIT = "0123456789abcdef0123456789abcdef01234567"

SNAPSHOT = SnapshotInfo(
    SNAPSHOT_ID,
    SnapshotStatus.OK,
    DataKind.SYNTHETIC,
    (PitLabel.SURVIVORSHIP_BIASED, PitLabel.GICS_HISTORICAL_UNAVAILABLE),
    snapshot_hash="a" * 64,
    provider_id="synthetic",
    provider_version="1",
    universe_snapshot_id="synthetic-universe-1",
    adjustment_mode=AdjustmentMode.SPLIT_ADJUSTED,
    data_through=DATA_THROUGH,
    pit_limitations=("Current universe only",),
    data_quality=DataQualitySummary(3, 0, 30, 30),
)
INVALID_SNAPSHOT = SnapshotInfo("synthetic-bad", SnapshotStatus.INVALID, None, None)

SCREENER_BODY = {
    "snapshot_id": SNAPSHOT_ID,
    "as_of_date": AS_OF.isoformat(),
    "rule_set_version_id": SYNTHETIC_RULES,
}
BACKTEST_BODY = {
    "snapshot_id": SNAPSHOT_ID,
    "start_date": "2025-01-01",
    "end_date": "2025-12-31",
    "rule_set_version_id": SYNTHETIC_RULES,
    "execution_model_version_id": SYNTHETIC_MODEL,
}

# -- candidates ----------------------------------------------------------------

_GROUP_KEYS = (
    "relative_strength", "base_structure", "price_position",
    "volume_behaviour", "volatility_pullback", "resilience",
)


def candidate(
    ticker: str,
    *,
    state: ResultState = ResultState.PRE_BREAKOUT,
    score: float | None = 50.0,
    name: str | None = None,
    sector: str | None = "Information Technology",
    distance: float | None = 0.05,
    base_weeks: int | None = 20,
    failed: Sequence[MandatoryCheckId] = (),
) -> CandidateDetail:
    """A consistent synthetic detail. ``failed`` checks force ``not_candidate``."""
    if failed:
        state = ResultState.NOT_CANDIDATE
    checks = tuple(
        Check(c, c.value.replace("_", " ").capitalize(),
              CheckStatus.FAILED if c in failed else CheckStatus.PASSED, None)
        for c in MandatoryCheckId
    )
    groups = tuple(
        ScoreGroup(k, k.replace("_", " ").capitalize(), 100 / 6, 100 / 6, None, GroupStatus.SCORED)
        for k in _GROUP_KEYS
    )
    item = CandidateItem(
        instrument_id=ticker,
        ticker=ticker,
        name=name if name is not None else f"{ticker} Corp",
        exchange="NASDAQ",
        sector=sector,
        industry=None,
        state=state,
        mandatory_passed=not failed,
        failed_check_ids=tuple(c for c in MandatoryCheckId if c in failed),
        score_total=score,
        close=100.0,
        close_date=AS_OF,
        dollar_volume_20d=1e9,
        base_weeks=base_weeks,
        base_depth=0.2,
        resistance=105.0,
        distance_to_resistance=distance,
        position=0.8,
    )
    strength = tuple(
        RelativeStrength(role, None, BenchmarkStatus.UNAVAILABLE, role is not BenchmarkRole.INDUSTRY,
                         None, None, None, None, None, None, None)
        for role in BenchmarkRole
    )
    return CandidateDetail(
        item=item,
        checks=checks,
        score=Score(score, True, groups),
        base=None,
        rising_lows=None,
        price_position=None,
        volatility=None,
        pullbacks=None,
        volume=None,
        relative_strength=strength,
        corrections=None,
    )


# -- trades --------------------------------------------------------------------


def trade(
    ticker: str,
    signal_date: date,
    *,
    net_r: float | None = 1.0,
    outcome: TradeOutcome | None = TradeOutcome.TARGET,
    status: SimulationStatus | None = SimulationStatus.CLOSED,
    entry_status: TradeEntryStatus = TradeEntryStatus.ENTERED,
) -> Trade:
    closed = status is SimulationStatus.CLOSED
    return Trade(
        ticker=ticker, signal_date=signal_date,
        entry_date=signal_date + timedelta(days=1) if closed else None,
        entry_status=entry_status, simulation_status=status, outcome=outcome if closed else None,
        exit_date=signal_date + timedelta(days=20) if closed else None,
        signal_close=100.0, resistance=101.0, weekly_atr=3.0, entry=101.0, stop=95.0,
        risk=6.0, target=113.0, exit_price=113.0 if closed else None,
        entry_fill=101.1 if closed else None, exit_fill=112.9 if closed else None,
        commission=0.1 if closed else None, dividends=0.0 if closed else None,
        gross_pnl=12.0 if closed else None, net_pnl=11.7 if closed else None,
        net_return=0.1157 if closed else None, gross_r=2.0 if closed else None,
        net_r=net_r if closed else None, score=60.0, snapshot_id=SNAPSHOT_ID,
        parameter_set_id=None, rule_version=SYNTHETIC_RULES,
        execution_model_version=SYNTHETIC_MODEL, dividends_checked=True, events_checked=True,
    )


METRICS = BacktestMetrics(
    target_rate=0.5, stop_rate=0.5, time_exit_rate=0.0, net_r_mean=0.5, net_r_median=0.5,
    gross_r_mean=0.6, gross_r_median=0.6, net_return_mean=0.05, holding_days_mean=10.0,
    holding_days_median=10.0, max_drawdown_r=1.0, exposure=0.4, top1_share=0.7, top5_share=1.0,
)

# -- handlers ------------------------------------------------------------------


class PublishingHandler:
    """Synthetic handler: optionally runs ``before(ctx)``, then publishes."""

    synthetic = True

    def __init__(self, publish: Callable[[str], ResultRef], before=None) -> None:
        self._publish = publish
        self._before = before
        self.calls = 0

    def execute(self, params: RunRequest, ctx: RunContext) -> ResultRef:
        self.calls += 1
        if self._before is not None:
            self._before(ctx)
        raise_if_cancelled(ctx)
        return self._publish(ctx.job_id)


@dataclass
class Harness:
    """API client plus the pieces a test drives: handlers, worker runner, queue."""

    client: TestClient
    services: ApiServices
    queue: PostgresJobQueue
    handlers: SyntheticAllowedRegistry
    publisher: ResultPublisher
    runner: JobRunner

    def run_next(self) -> None:
        """The real worker runner on the next queued job (one attempt)."""
        job = self.queue.claim_next("test-worker")
        assert job is not None
        self.runner.run(job)


QUIET = JobPolicy(heartbeat_interval=timedelta(hours=1), lease_timeout=timedelta(hours=2))


def harness(
    db,
    clock,
    *,
    snapshots: Sequence[SnapshotInfo] = (SNAPSHOT, INVALID_SNAPSHOT),
    candidates: Sequence[CandidateDetail] = (),
    trades: Sequence[Trade] = (),
    with_handlers: bool = True,
    make_handlers: Callable[[ResultPublisher], dict] | None = None,
    settings: Settings | None = None,
    catalog=None,
    **wiring,
) -> Harness:
    """``make_handlers(publisher)`` replaces the default publishing handlers."""
    publisher = ResultPublisher(PostgresRunStore(db, clock))
    handlers = SyntheticAllowedRegistry()
    default = {
        RunType.SCREENER: PublishingHandler(
            lambda job: publisher.publish_screener(job, candidates, synthetic=True)
        ),
        RunType.BACKTEST: PublishingHandler(
            lambda job: publisher.publish_backtest(job, trades, METRICS, synthetic=True)
        ),
    }
    chosen = make_handlers(publisher) if make_handlers else default
    for run_type, handler in (chosen if with_handlers else {}).items():
        handlers.register(run_type, handler)
    services = build_services(
        db,
        catalog=catalog if catalog is not None else FakeSnapshotCatalog(snapshots),
        rule_sets=synthetic_rule_sets(),
        execution_models=synthetic_execution_models(),
        handlers=handlers,
        build=BuildInfo(COMMIT),
        clock=clock,
        **wiring,
    )
    queue = PostgresJobQueue(db, clock)
    app = create_app(settings or Settings(), services=services)
    return Harness(
        client=TestClient(app, raise_server_exceptions=False),
        services=services,
        queue=queue,
        handlers=handlers,
        publisher=publisher,
        runner=JobRunner(queue, handlers, QUIET, clock),
    )

