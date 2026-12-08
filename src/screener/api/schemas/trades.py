"""Trade list item and trade detail (ADR-035): ``trades.parquet`` columns only."""

from dataclasses import asdict
from datetime import date

from pydantic import Field

from screener.api.schemas.common import (
    PRICE,
    ApiModel,
    PageInfo,
    ProvenanceOut,
    fraction,
    r_multiple,
)
from screener.services.models import Provenance
from screener.services.queries import Page
from screener.services.results import (
    SimulationStatus,
    StoredTrade,
    TradeEntryStatus,
    TradeOutcome,
)

PER_SHARE = "Per share, in the instrument's currency."


class TradeItemOut(ApiModel):
    trade_id: str = Field(description="Opaque, scoped to the run.")
    ticker: str
    signal_date: date
    entry_date: date | None
    entry: float | None = Field(description=f"Entry price. {PRICE}")
    stop: float | None = Field(description=PRICE)
    target: float | None = Field(description=PRICE)
    exit_date: date | None
    exit_price: float | None = Field(description=PRICE)
    entry_status: TradeEntryStatus
    simulation_status: SimulationStatus | None
    outcome: TradeOutcome | None = Field(description="Exit reason of a closed trade.")
    gross_r: float | None = Field(description=r_multiple("Result before costs."))
    net_r: float | None = Field(description=r_multiple("Result after costs and dividends."))
    net_return: float | None = Field(description=fraction("net_pnl / entry_fill."))

    @classmethod
    def of(cls, stored: StoredTrade) -> "TradeItemOut":
        data = asdict(stored.trade)
        return cls(trade_id=stored.trade_id, **{k: data[k] for k in cls._trade_fields()})

    @classmethod
    def _trade_fields(cls) -> list[str]:
        return [name for name in cls.model_fields if name != "trade_id"]


class TradeDetailOut(TradeItemOut):
    signal_close: float | None = Field(description=PRICE)
    resistance: float | None = Field(description=PRICE)
    weekly_atr: float | None = Field(description=PRICE)
    risk: float | None = Field(description=f"Entry minus stop (1R). {PER_SHARE}")
    entry_fill: float | None = Field(description=f"Entry after slippage. {PER_SHARE}")
    exit_fill: float | None = Field(description=f"Exit after slippage. {PER_SHARE}")
    commission: float | None = Field(description=PER_SHARE)
    dividends: float | None = Field(description=PER_SHARE)
    gross_pnl: float | None = Field(description=PER_SHARE)
    net_pnl: float | None = Field(description=PER_SHARE)
    score: float | None = Field(description="Score points out of 100 at the signal.")
    snapshot_id: str | None
    parameter_set_id: str | None
    rule_version: str | None
    execution_model_version: str | None
    dividends_checked: bool | None
    events_checked: bool | None
    provenance: ProvenanceOut

    @classmethod
    def _trade_fields(cls) -> list[str]:
        return [name for name in cls.model_fields if name not in ("trade_id", "provenance")]

    @classmethod
    def of_detail(cls, stored: StoredTrade, provenance: Provenance) -> "TradeDetailOut":
        data = asdict(stored.trade)
        return cls(
            trade_id=stored.trade_id,
            **{k: data[k] for k in cls._trade_fields()},
            provenance=ProvenanceOut.of(provenance),
        )


class TradePageOut(ApiModel):
    items: list[TradeItemOut]
    page: PageInfo

    @classmethod
    def of(cls, page: Page[StoredTrade]) -> "TradePageOut":
        return cls(items=[TradeItemOut.of(t) for t in page.items], page=PageInfo.of(page))
