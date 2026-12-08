"""ADR-016 candidate list item and candidate detail, field for field."""

from dataclasses import asdict
from datetime import date

from pydantic import Field

from screener.api.schemas.common import (
    PRICE,
    ApiModel,
    PageInfo,
    ProvenanceOut,
    fraction,
    multiple,
    slope,
)
from screener.services.models import Provenance
from screener.services.queries import Page
from screener.services.results import (
    BenchmarkRole,
    BenchmarkStatus,
    Candidate,
    CheckStatus,
    GroupStatus,
    MandatoryCheckId,
    ResultState,
)

POINTS = "Score points out of 100, not a probability."


class CandidateItemOut(ApiModel):
    candidate_id: str = Field(description="Opaque, scoped to the run.")
    instrument_id: str = Field(
        description="Opaque identity; equals the ticker until #156. Never parse or display it."
    )
    ticker: str = Field(description="Display only.")
    name: str | None
    exchange: str | None
    sector: str | None
    industry: str | None
    state: ResultState
    mandatory_passed: bool
    failed_check_ids: list[MandatoryCheckId]
    score_total: float | None = Field(description=POINTS)
    close: float | None = Field(description=PRICE)
    close_date: date | None
    dollar_volume_20d: float | None = Field(description="20-day average dollar volume.")
    base_weeks: int | None
    base_depth: float | None = Field(description=fraction("Base depth."))
    resistance: float | None = Field(description=PRICE)
    distance_to_resistance: float | None = Field(
        description=fraction("Distance from close to resistance; negative above it.")
    )
    position: float | None = Field(description=fraction("Close within the base range."))

    @classmethod
    def of(cls, candidate: Candidate) -> "CandidateItemOut":
        return cls(candidate_id=candidate.candidate_id, **asdict(candidate.detail.item))


class CheckOut(ApiModel):
    id: MandatoryCheckId
    name: str
    status: CheckStatus
    reason: str | None = Field(description="Display text; never derive a status from it.")


class ScoreGroupOut(ApiModel):
    key: str
    label: str
    nominal_weight: float = Field(description=POINTS)
    effective_weight: float | None = Field(description=POINTS)
    points: float | None = Field(description=POINTS)
    status: GroupStatus


class ScoreOut(ApiModel):
    total: float | None = Field(description=POINTS)
    industry_absent: bool | None
    groups: list[ScoreGroupOut] = Field(description="Always the six ADR-015 groups, in order.")


class BaseOut(ApiModel):
    start_date: date | None
    end_date: date | None
    weeks: int | None
    depth: float | None = Field(description=fraction("Base depth."))
    resistance: float | None = Field(description=PRICE)
    resistance_touches: int | None
    lowest_low: float | None = Field(description=PRICE)
    frozen: bool | None


class RisingLowsOut(ApiModel):
    n_lows: int | None
    positive_share: float | None = Field(description=fraction("Share of rising swing lows."))
    slope_atr: float | None = Field(description=slope("Slope of the lows.", "weekly ATR per week"))


class PricePositionOut(ApiModel):
    position: float | None = Field(description=fraction("Close within the base range."))
    distance_to_resistance: float | None = Field(
        description=fraction("Distance from close to resistance; negative above it.")
    )
    near_resistance: bool | None
    above_resistance: bool | None


class VolatilityOut(ApiModel):
    atr_pct_first_third: float | None = Field(description=fraction("ATR over price, first third."))
    atr_pct_last_third: float | None = Field(description=fraction("ATR over price, last third."))
    ratio: float | None = Field(description=multiple("Last-third over first-third ATR."))
    contracted: bool | None


class PullbacksOut(ApiModel):
    n_pullbacks: int | None
    decreasing_share: float | None = Field(description=fraction("Share of shrinking pullbacks."))
    depths: list[float] | None = Field(description=fraction("Pullback depths, in order."))


class VolumeOut(ApiModel):
    up_down_ratio: float | None = Field(description=multiple("Up-week over down-week volume."))
    declining_share: float | None = Field(
        description=fraction("Share of pullbacks with declining volume.")
    )
    mean_pullback_rel: float | None = Field(
        description=multiple("Mean pullback volume over base volume.")
    )
    both_confirmed: bool | None


class RelativeStrengthOut(ApiModel):
    role: BenchmarkRole
    ticker: str | None
    status: BenchmarkStatus
    mandatory: bool
    return_6m: float | None = Field(description=fraction("6-month return."))
    return_12m: float | None = Field(description=fraction("12-month return."))
    margin_6m: float | None = Field(description=fraction("6-month return margin."))
    margin_12m: float | None = Field(description=fraction("12-month return margin."))
    rs_distance_from_high: float | None = Field(
        description=fraction("RS line distance from its high.")
    )
    rs_slope: float | None = Field(
        description=slope("RS line slope.", "log of the RS ratio per week")
    )
    passed: bool | None


class CorrectionOut(ApiModel):
    peak_date: date | None
    trough_date: date | None
    status: str
    benchmark_drawdown: float | None = Field(description=fraction("Benchmark drawdown."))
    stock_drawdown: float | None = Field(description=fraction("Stock drawdown."))
    passed: bool | None


class CorrectionBenchmarkOut(ApiModel):
    role: BenchmarkRole
    ticker: str | None
    status: str
    corrections: list[CorrectionOut]


class CorrectionsOut(ApiModel):
    testable: bool | None
    passed: bool | None
    benchmarks: list[CorrectionBenchmarkOut]


class CandidateDetailOut(CandidateItemOut):
    checks: list[CheckOut] = Field(description="Always the nine mandatory checks, in order.")
    score: ScoreOut
    base: BaseOut | None
    rising_lows: RisingLowsOut | None
    price_position: PricePositionOut | None
    volatility: VolatilityOut | None
    pullbacks: PullbacksOut | None
    volume: VolumeOut | None
    relative_strength: list[RelativeStrengthOut] = Field(
        description="Always the three roles: spy, sector, industry."
    )
    corrections: CorrectionsOut | None
    provenance: ProvenanceOut

    @classmethod
    def of_detail(cls, candidate: Candidate, provenance: Provenance) -> "CandidateDetailOut":
        detail = asdict(candidate.detail)
        item = detail.pop("item")
        return cls(
            candidate_id=candidate.candidate_id,
            **item,
            **detail,
            provenance=ProvenanceOut.of(provenance),
        )


class CandidatePageOut(ApiModel):
    items: list[CandidateItemOut]
    page: PageInfo

    @classmethod
    def of(cls, page: Page[Candidate]) -> "CandidatePageOut":
        return cls(items=[CandidateItemOut.of(c) for c in page.items], page=PageInfo.of(page))
