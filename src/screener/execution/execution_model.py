"""Versioned execution-model config: slippage and commission (task 50, ADR-022).

``ExecutionModel`` carries the cost rates applied to every trade result and the
``version`` that names the whole rule set. ``"exec-v1"`` stands for the rules
of ADR-022: time exit at the close of the last horizon session, dividends as
cash per share with ``entry_date < ex_date <= exit_date``, adverse slippage on
every fill and commission as a rate on fill notional per side. Those rules are
fixed per version, not free parameters; any change to a rule or a default is a
new version.

Rates are in basis points: ``slippage_bps = 10`` means each fill is 0.1 %
worse for the trader. Zero is allowed for both rates (no-cost research mode;
whether a run may use it is decided in #157).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from numbers import Real

BPS_PER_UNIT = 10_000.0


def _check_bps(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must be a number, got {value!r}")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and >= 0, got {value!r}")


@dataclass(frozen=True)
class ExecutionModel:
    """Cost rates and the version of the execution rules that use them."""

    version: str
    slippage_bps: float
    commission_bps: float

    def __post_init__(self) -> None:
        if not isinstance(self.version, str):
            raise TypeError(f"version must be a str, got {self.version!r}")
        if not self.version.strip():
            raise ValueError(f"version must not be empty, got {self.version!r}")
        _check_bps("slippage_bps", self.slippage_bps)
        _check_bps("commission_bps", self.commission_bps)

    @property
    def slippage_rate(self) -> float:
        """Slippage as a fraction of price (``slippage_bps / 10_000``)."""
        return self.slippage_bps / BPS_PER_UNIT

    @property
    def commission_rate(self) -> float:
        """Commission as a fraction of fill notional per side."""
        return self.commission_bps / BPS_PER_UNIT


DEFAULT_EXECUTION_MODEL = ExecutionModel(
    version="exec-v1", slippage_bps=10.0, commission_bps=0.0
)
