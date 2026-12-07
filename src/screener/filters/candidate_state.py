"""Candidate state per ticker and daily date (task 46, spec section 13).

Input is four arrays shaped ``(tickers, days)``, one column per trading
session, oldest first, all computed by the caller:

* ``close`` (float): last completed daily close of the session;
* ``resistance`` (float): the level used on that day, i.e. the frozen level
  from ``FrozenBase.resistance`` (#43, ADR-014);
* ``mandatory_passed`` (bool): ``MandatoryChecksResult.mandatory_passed`` (#45);
* ``weekly_confirmed`` (bool): True on the day a completed week confirms the
  breakout. When that happens is #47; here it is an input.

Rule per ticker and day ``t``, first matching line wins:

1. ``confirmed_breakout`` from the first day ``c`` on which ``weekly_confirmed``
   is True and the ticker is a candidate (line 4 gate holds), and on every
   later day, whatever later closes, checks or flags do. Releasing it is #165.
2. Not a candidate (``None``) when ``mandatory_passed`` is False, or ``close``
   or ``resistance`` is NaN or infinite: unknown input never passes.
3. ``breakout_watch`` when ``close > resistance`` (strictly, ADR-014).
4. ``pre_breakout`` otherwise; a close equal to the level is pre-breakout.

``weekly_confirmed`` on a non-candidate day is ignored. Before confirmation
there is no memory: watch returns to pre-breakout when a later close is at or
below the level.

"Not a candidate" is ``None``: the domain ``CandidateState`` has no
``not_candidate`` member, the API maps ``None`` to it (ADR-016).

Only days ``0..t`` feed the state of day ``t``. Rows (tickers) are
independent, inputs are not mutated, and no file, network or clock is read.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from screener.domain.enums import CandidateState
from screener.features.base_windows import (
    UNAVAILABLE,
    BoolArray,
    FloatArray,
    IntArray,
)

ObjectArray = np.ndarray


@dataclass(frozen=True)
class CandidateStates:
    """``state`` shaped ``(tickers, days)``: ``CandidateState`` or ``None``.

    ``confirmed_day_idx`` shaped ``(tickers,)``: the first confirmed day, or
    ``UNAVAILABLE`` when the ticker was never confirmed.
    """

    state: ObjectArray
    confirmed_day_idx: IntArray


def _validate(arrays: dict[str, np.ndarray]) -> None:
    for name, arr in arrays.items():
        if arr.ndim != 2:
            raise ValueError(f"{name} must be 2-D (tickers, days), got {arr.ndim}-D")
    shape = arrays["close"].shape
    for name, arr in arrays.items():
        if arr.shape != shape:
            raise ValueError(f"shape mismatch: {name} {arr.shape}, close {shape}")


def _as_bool(name: str, values: BoolArray) -> np.ndarray:
    arr = np.asarray(values)
    if arr.dtype != np.bool_:
        raise ValueError(f"{name} must be a bool array, got dtype {arr.dtype}")
    return arr


def assign_candidate_states(
    close: FloatArray,
    resistance: FloatArray,
    mandatory_passed: BoolArray,
    weekly_confirmed: BoolArray,
) -> CandidateStates:
    """Assign the spec section 13 state to every ticker and day."""
    close = np.asarray(close, dtype=np.float64)
    resistance = np.asarray(resistance, dtype=np.float64)
    mandatory_passed = _as_bool("mandatory_passed", mandatory_passed)
    weekly_confirmed = _as_bool("weekly_confirmed", weekly_confirmed)
    _validate(
        {
            "close": close,
            "resistance": resistance,
            "mandatory_passed": mandatory_passed,
            "weekly_confirmed": weekly_confirmed,
        }
    )
    n_tickers, n_days = close.shape

    candidate = mandatory_passed & np.isfinite(close) & np.isfinite(resistance)
    with np.errstate(invalid="ignore"):
        above = close > resistance

    trigger = candidate & weekly_confirmed
    if n_days:
        has_confirm = trigger.any(axis=1)
        first = np.argmax(trigger, axis=1)
    else:
        has_confirm = np.zeros(n_tickers, dtype=bool)
        first = np.zeros(n_tickers, dtype=np.int64)
    confirmed_idx = np.where(has_confirm, first, UNAVAILABLE).astype(np.int64)
    days = np.arange(n_days)[None, :]
    confirmed = has_confirm[:, None] & (days >= confirmed_idx[:, None])

    state = np.full((n_tickers, n_days), None, dtype=object)
    state[candidate & ~above] = CandidateState.PRE_BREAKOUT
    state[candidate & above] = CandidateState.BREAKOUT_WATCH
    state[confirmed] = CandidateState.CONFIRMED_BREAKOUT
    return CandidateStates(state=state, confirmed_day_idx=confirmed_idx)
