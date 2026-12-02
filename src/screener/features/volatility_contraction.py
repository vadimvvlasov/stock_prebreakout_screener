"""ATR contraction between the first and last third of a base (ADR-010).

Spec section 10.1. Input is the weekly ATR% series (ATR(14) / Close, computed by
the caller, see ``atr.py``) whose last element is the decision week, and the
base length ``L`` in weekly rows (13..52). ``n = L // 3``; the first third is
the first ``n`` rows of the base, the last third the last ``n`` rows, the
remaining ``L mod 3`` rows lie in the middle and are unused.

``ratio = mean(last third) / mean(first third)``; ``contracted = ratio <= 0.80``
(inclusive, no epsilon). A score input only, there is no ``passed`` field.

Status: ``ok`` or ``invalid`` (bad ``L``, NaN, infinite or negative value in a
used third, or a non-positive first mean): ratio None, ``contracted`` False.
Nothing is filled. Only rows up to the decision week are read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike

Status = Literal["ok", "invalid"]

CONTRACTION_RATIO_LIMIT = 0.80
MIN_BASE_LENGTH = 13
MAX_BASE_LENGTH = 52


@dataclass(frozen=True)
class VolatilityContractionResult:
    """Contraction ratio and flag for one base window."""

    status: Status
    first_mean: float | None
    last_mean: float | None
    ratio: float | None
    contracted: bool
    n: int | None


_INVALID = VolatilityContractionResult("invalid", None, None, None, False, None)


def volatility_contraction(
    atr_pct: ArrayLike, base_length: int
) -> VolatilityContractionResult:
    """Compare mean weekly ATR% of the first and last third of the base."""
    arr = np.asarray(atr_pct, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"atr_pct must be 1-D, got {arr.ndim}-D")
    if not MIN_BASE_LENGTH <= base_length <= MAX_BASE_LENGTH:
        return _INVALID
    if base_length > arr.size:
        return _INVALID

    n = base_length // 3
    base = arr[arr.size - base_length :]
    first, last = base[:n], base[base_length - n :]
    if not (_usable(first) and _usable(last)):
        return VolatilityContractionResult("invalid", None, None, None, False, n)

    first_mean = float(first.mean())
    last_mean = float(last.mean())
    if first_mean <= 0:
        return VolatilityContractionResult(
            "invalid", first_mean, last_mean, None, False, n
        )
    ratio = last_mean / first_mean
    return VolatilityContractionResult(
        "ok", first_mean, last_mean, ratio, ratio <= CONTRACTION_RATIO_LIMIT, n
    )


def _usable(values: np.ndarray) -> bool:
    return bool(np.all(np.isfinite(values)) and np.all(values >= 0))
