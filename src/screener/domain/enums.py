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
