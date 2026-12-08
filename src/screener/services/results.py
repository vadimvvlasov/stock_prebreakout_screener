"""Stored run results: ADR-016 candidate shapes, trades and run summaries (ADR-035).

Plain frozen dataclasses. ``None`` means unknown, never zero. The invariants of
ADR-016 (nine checks in order, six score groups in order, three relative
strength roles, ``mandatory_passed`` and ``failed_check_ids`` agreeing with the
checks) are enforced on construction, so a handler cannot publish a shape the
API would have to repair.
"""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from screener.domain.enums import (
    CheckStatus,
    EntryStatus,
    MandatoryCheckId,
    SimulationStatus,
    TradeOutcome,
)
from screener.services.errors import InvalidResultError
from screener.services.models import JobStatus, Provenance, RunRequest, RunType

__all__ = [
    "CheckStatus",
    "MandatoryCheckId",
    "SimulationStatus",
    "TradeOutcome",
]


class ResultState(StrEnum):
    """ADR-016 ``candidate_state``: the domain states plus ``not_candidate``."""

    PRE_BREAKOUT = "pre_breakout"
    BREAKOUT_WATCH = "breakout_watch"
    CONFIRMED_BREAKOUT = "confirmed_breakout"
    NOT_CANDIDATE = "not_candidate"


class GroupStatus(StrEnum):
    SCORED = "scored"
    NO_INPUT = "no_input"
    REDISTRIBUTED = "redistributed"


class BenchmarkRole(StrEnum):
    SPY = "spy"
    SECTOR = "sector"
    INDUSTRY = "industry"


class BenchmarkStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    INVALID = "invalid"
    INSUFFICIENT = "insufficient"


class TradeEntryStatus(StrEnum):
    """``trades.parquet`` ``entry_status``: the domain ``EntryStatus`` plus ``pending``."""

    ENTERED = EntryStatus.ENTERED.value
    GAP_THROUGH_STOP = EntryStatus.GAP_THROUGH_STOP.value
    RISK_TOO_LARGE = EntryStatus.RISK_TOO_LARGE.value
    ENTRY_UNAVAILABLE = EntryStatus.ENTRY_UNAVAILABLE.value
    INVALID_LEVELS = EntryStatus.INVALID_LEVELS.value
    PENDING = "pending"


SCORE_GROUP_KEYS = (
    "relative_strength",
    "base_structure",
    "price_position",
    "volume_behaviour",
    "volatility_pullback",
    "resilience",
)
CHECK_IDS = tuple(MandatoryCheckId)
BENCHMARK_ROLES = tuple(BenchmarkRole)
_PASSING = (CheckStatus.PASSED, CheckStatus.NOT_APPLICABLE)


def _require(condition: bool) -> None:
    if not condition:
        raise InvalidResultError


# -- candidate ---------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    id: MandatoryCheckId
    name: str
    status: CheckStatus
    reason: str | None


@dataclass(frozen=True)
class ScoreGroup:
    key: str
    label: str
    nominal_weight: float
    effective_weight: float | None
    points: float | None
    status: GroupStatus


@dataclass(frozen=True)
class Score:
    total: float | None
    industry_absent: bool | None
    groups: tuple[ScoreGroup, ...]

    def __post_init__(self) -> None:
        _require(tuple(g.key for g in self.groups) == SCORE_GROUP_KEYS)


@dataclass(frozen=True)
class BaseInfo:
    start_date: date | None
    end_date: date | None
    weeks: int | None
    depth: float | None
    resistance: float | None
    resistance_touches: int | None
    lowest_low: float | None
    frozen: bool | None


@dataclass(frozen=True)
class RisingLows:
    n_lows: int | None
    positive_share: float | None
    slope_atr: float | None


@dataclass(frozen=True)
class PricePosition:
    position: float | None
    distance_to_resistance: float | None
    near_resistance: bool | None
    above_resistance: bool | None


@dataclass(frozen=True)
class Volatility:
    atr_pct_first_third: float | None
    atr_pct_last_third: float | None
    ratio: float | None
    contracted: bool | None


@dataclass(frozen=True)
class Pullbacks:
    n_pullbacks: int | None
    decreasing_share: float | None
    depths: tuple[float, ...] | None


@dataclass(frozen=True)
class VolumeBehaviour:
    up_down_ratio: float | None
    declining_share: float | None
    mean_pullback_rel: float | None
    both_confirmed: bool | None


@dataclass(frozen=True)
class RelativeStrength:
    role: BenchmarkRole
    ticker: str | None
    status: BenchmarkStatus
    mandatory: bool
    return_6m: float | None
    return_12m: float | None
    margin_6m: float | None
    margin_12m: float | None
    rs_distance_from_high: float | None
    rs_slope: float | None
    passed: bool | None


@dataclass(frozen=True)
class CorrectionEpisode:
    peak_date: date | None
    trough_date: date | None
    status: str
    benchmark_drawdown: float | None
    stock_drawdown: float | None
    passed: bool | None


@dataclass(frozen=True)
class CorrectionBenchmark:
    role: BenchmarkRole
    ticker: str | None
    status: str
    corrections: tuple[CorrectionEpisode, ...]


@dataclass(frozen=True)
class Corrections:
    testable: bool | None
    passed: bool | None
    benchmarks: tuple[CorrectionBenchmark, ...]


@dataclass(frozen=True)
class CandidateItem:
    """The ADR-016 list item without ``candidate_id`` (assigned on publish)."""

    instrument_id: str
    ticker: str
    name: str | None
    exchange: str | None
    sector: str | None
    industry: str | None
    state: ResultState
    mandatory_passed: bool
    failed_check_ids: tuple[MandatoryCheckId, ...]
    score_total: float | None
    close: float | None
    close_date: date | None
    dollar_volume_20d: float | None
    base_weeks: int | None
    base_depth: float | None
    resistance: float | None
    distance_to_resistance: float | None
    position: float | None


@dataclass(frozen=True)
class CandidateDetail:
    item: CandidateItem
    checks: tuple[Check, ...]
    score: Score
    base: BaseInfo | None
    rising_lows: RisingLows | None
    price_position: PricePosition | None
    volatility: Volatility | None
    pullbacks: Pullbacks | None
    volume: VolumeBehaviour | None
    relative_strength: tuple[RelativeStrength, ...]
    corrections: Corrections | None

    def __post_init__(self) -> None:
        _require(tuple(c.id for c in self.checks) == CHECK_IDS)
        _require(tuple(r.role for r in self.relative_strength) == BENCHMARK_ROLES)
        passed = all(c.status in _PASSING for c in self.checks)
        failed = tuple(c.id for c in self.checks if c.status not in _PASSING)
        item = self.item
        _require(item.mandatory_passed == passed)
        _require(item.failed_check_ids == failed)
        _require(passed or item.state is ResultState.NOT_CANDIDATE)
        _require(item.score_total == self.score.total)


@dataclass(frozen=True)
class Candidate:
    """A stored candidate: the run-scoped opaque id plus its detail."""

    candidate_id: str
    detail: CandidateDetail


# -- trade -------------------------------------------------------------------


@dataclass(frozen=True)
class Trade:
    """One ``trades.parquet`` row (``screener.execution.trades_table``), as is."""

    ticker: str
    signal_date: date
    entry_date: date | None
    entry_status: TradeEntryStatus
    simulation_status: SimulationStatus | None
    outcome: TradeOutcome | None
    exit_date: date | None
    signal_close: float | None
    resistance: float | None
    weekly_atr: float | None
    entry: float | None
    stop: float | None
    risk: float | None
    target: float | None
    exit_price: float | None
    entry_fill: float | None
    exit_fill: float | None
    commission: float | None
    dividends: float | None
    gross_pnl: float | None
    net_pnl: float | None
    net_return: float | None
    gross_r: float | None
    net_r: float | None
    score: float | None
    snapshot_id: str | None
    parameter_set_id: str | None
    rule_version: str | None
    execution_model_version: str | None
    dividends_checked: bool | None
    events_checked: bool | None


@dataclass(frozen=True)
class StoredTrade:
    trade_id: str
    trade: Trade


# -- summaries ---------------------------------------------------------------


@dataclass(frozen=True)
class StateCounts:
    pre_breakout: int
    breakout_watch: int
    confirmed_breakout: int
    not_candidate: int


@dataclass(frozen=True)
class SectorFacet:
    key: str
    label: str
    count: int


@dataclass(frozen=True)
class ScreenerSummary:
    counts_by_state: StateCounts
    evaluated: int
    sectors: tuple[SectorFacet, ...]


@dataclass(frozen=True)
class TradeCounts:
    """Rows by how they ended (ADR-024 counts)."""

    executed: int
    open: int
    unresolved: int
    pending: int
    not_entered: int


@dataclass(frozen=True)
class OutcomeCounts:
    """Closed trades by exit reason."""

    target: int
    stop: int
    time_exit: int


@dataclass(frozen=True)
class BacktestMetrics:
    """ADR-024 metrics over closed trades; ``None`` when there is none."""

    target_rate: float | None
    stop_rate: float | None
    time_exit_rate: float | None
    net_r_mean: float | None
    net_r_median: float | None
    gross_r_mean: float | None
    gross_r_median: float | None
    net_return_mean: float | None
    holding_days_mean: float | None
    holding_days_median: float | None
    max_drawdown_r: float | None
    exposure: float | None
    top1_share: float | None
    top5_share: float | None


@dataclass(frozen=True)
class BacktestSummary:
    trade_count: int
    counts: TradeCounts
    outcome_counts: OutcomeCounts
    metrics: BacktestMetrics


Summary = ScreenerSummary | BacktestSummary


@dataclass(frozen=True)
class RunRecord:
    """A run as stored. ``summary`` is ``None`` unless the job ``succeeded``."""

    run_id: str
    run_type: RunType
    job_id: str
    status: JobStatus
    created_at: datetime
    request: RunRequest
    provenance: Provenance
    summary: Summary | None
