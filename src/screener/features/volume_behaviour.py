"""Volume on up versus down weeks and during pullbacks (ADR-011).

Spec section 10.2. Inputs are weekly ``close`` and ``volume`` arrays whose last
element is the decision week, and the base length ``L`` in weeks (13..52).
``L + 1`` closes and ``L`` volumes are used. Volumes are capped at
``OUTLIER_CAP`` times the base median, the baseline is the mean capped volume.

Score features only: there is no ``passed`` field. Nothing is filled; unknown
input gives ``invalid`` or ``insufficient`` with all flags False.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray

FloatArray = NDArray[np.float64]
Status = Literal["ok", "insufficient", "invalid"]

OUTLIER_CAP = 3.0
MIN_PULLBACK_WEEKS = 2
DECLINING_SHARE_MIN = 0.5
MIN_BASE_LENGTH = 13
MAX_BASE_LENGTH = 52


@dataclass(frozen=True)
class VolumeBehaviourResult:
    """Up/down volume and pullback volume features for one base window."""

    status: Status
    baseline: float | None
    up_rel: float | None
    down_rel: float | None
    up_down_ratio: float | None
    up_dominant: bool
    pullback_count: int | None
    declining_count: int | None
    declining_share: float | None
    mean_pullback_rel: float | None
    both_confirmed: bool


_INVALID = VolumeBehaviourResult(
    "invalid", None, None, None, None, False, None, None, None, None, False
)


def volume_behaviour(
    close: ArrayLike, volume: ArrayLike, base_length: int
) -> VolumeBehaviourResult:
    """Compute up/down relative volume and pullback volume trend."""
    c = np.asarray(close, dtype=float)
    v = np.asarray(volume, dtype=float)
    if c.ndim != 1 or v.ndim != 1:
        raise ValueError("close and volume must be 1-D")
    if c.size != v.size:
        raise ValueError(f"length mismatch: close {c.size}, volume {v.size}")
    if not MIN_BASE_LENGTH <= base_length <= MAX_BASE_LENGTH:
        return _INVALID
    if base_length + 1 > c.size:
        return _INVALID

    closes = c[c.size - base_length - 1 :]
    vols = v[v.size - base_length :]
    if not (_positive_finite(closes) and _positive_finite(vols)):
        return _INVALID

    capped = np.minimum(vols, OUTLIER_CAP * float(np.median(vols)))
    baseline = float(capped.mean())
    rel = capped / baseline
    change = np.diff(closes)
    up, down = change > 0, change < 0

    if not up.any() or not down.any():
        return VolumeBehaviourResult(
            "insufficient", baseline, None, None, None, False,
            None, None, None, None, False,
        )  # fmt: skip

    up_rel = float(rel[up].mean())
    down_rel = float(rel[down].mean())
    ratio = up_rel / down_rel
    up_dominant = ratio > 1.0

    runs = _down_runs(down)
    if not runs:
        return VolumeBehaviourResult(
            "ok", baseline, up_rel, down_rel, ratio, up_dominant,
            None, None, None, None, False,
        )  # fmt: skip

    declining = sum(1 for s, e in runs if _slope_numerator(rel[s:e]) < 0)
    share = declining / len(runs)
    pull_rel = float(np.concatenate([rel[s:e] for s, e in runs]).mean())
    return VolumeBehaviourResult(
        "ok", baseline, up_rel, down_rel, ratio, up_dominant,
        len(runs), declining, share, pull_rel,
        up_dominant and share >= DECLINING_SHARE_MIN,
    )  # fmt: skip


def _positive_finite(values: FloatArray) -> bool:
    return bool(np.all(np.isfinite(values)) and np.all(values > 0))


def _down_runs(down: NDArray[np.bool_]) -> list[tuple[int, int]]:
    """Half-open index ranges of maximal down runs of at least the minimum."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for i, flag in enumerate([*down.tolist(), False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if i - start >= MIN_PULLBACK_WEEKS:
                runs.append((start, i))
            start = None
    return runs


def _slope_numerator(y: FloatArray) -> float:
    x = np.arange(y.size, dtype=float)
    return float(((x - x.mean()) * (y - y.mean())).sum())  # same sign as the OLS slope
