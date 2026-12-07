"""Shared vocabulary enums. Lookup is strict: unknown input raises ValueError."""

from enum import StrEnum


class AdjustmentMode(StrEnum):
    RAW = "raw"
    SPLIT_ADJUSTED = "split_adjusted"
    TOTAL_RETURN = "total_return"


class BarQuality(StrEnum):
    VALID = "valid"
    PROVISIONAL = "provisional"
    STALE = "stale"
    MISSING = "missing"
    REVISED = "revised"
    INVALID = "invalid"


class FetchOutcome(StrEnum):
    OK = "ok"
    FAILED = "failed"


class CandidateState(StrEnum):
    PRE_BREAKOUT = "pre_breakout"
    BREAKOUT_WATCH = "breakout_watch"
    CONFIRMED_BREAKOUT = "confirmed_breakout"


class TradeOutcome(StrEnum):
    TARGET = "target"
    STOP = "stop"
    TIME_EXIT = "time_exit"


class EntryStatus(StrEnum):
    """Outcome of turning a confirmed signal into a trade entry (ADR-020)."""

    ENTERED = "entered"
    GAP_THROUGH_STOP = "gap_through_stop"
    RISK_TOO_LARGE = "risk_too_large"
    ENTRY_UNAVAILABLE = "entry_unavailable"
    INVALID_LEVELS = "invalid_levels"


class SimulationStatus(StrEnum):
    """Result of walking one trade forward on daily bars (ADR-021)."""

    CLOSED = "closed"
    OPEN = "open"
    MISSING_BAR = "missing_bar"
    NOT_ENTERED = "not_entered"


class PitLabel(StrEnum):
    """Point-in-time data labels. Declaration order is the canonical order."""

    PIT_COMPLETE = "PIT_COMPLETE"
    PIT_PARTIAL = "PIT_PARTIAL"
    SURVIVORSHIP_BIASED = "SURVIVORSHIP_BIASED"
    DATA_COVERAGE_INCOMPLETE = "DATA_COVERAGE_INCOMPLETE"
    GICS_HISTORICAL_UNAVAILABLE = "GICS_HISTORICAL_UNAVAILABLE"


class CorporateActionType(StrEnum):
    SPLIT = "split"
    DIVIDEND = "dividend"
    CASH_MERGER = "cash_merger"
    STOCK_MERGER = "stock_merger"
    TICKER_CHANGE = "ticker_change"
    DELISTING = "delisting"


class CheckStatus(StrEnum):
    """Status of one mandatory check (ADR-016)."""

    PASSED = "passed"
    FAILED = "failed"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class MandatoryCheckId(StrEnum):
    """Mandatory check ids. Declaration order is the ADR-016 order."""

    PRICE_LIQUIDITY = "price_liquidity"
    PRIOR_IMPULSE = "prior_impulse"
    BASE_WINDOW = "base_window"
    RESISTANCE = "resistance"
    RISING_LOWS = "rising_lows"
    PRICE_POSITION = "price_position"
    OUTPERFORMANCE = "outperformance"
    RS_LINE = "rs_line"
    CORRECTION_RESILIENCE = "correction_resilience"
