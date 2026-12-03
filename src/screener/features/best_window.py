"""Best-window selection among eligible base windows (task 42, ADR-013, Q5).

Input is a ``BaseWindows`` and a float score array shaped
``(tickers, n_lengths)`` with the same column order as ``BaseWindows.lengths``.
No bars are read and the score formula is not defined here (Q12, #44).

Rule, per ticker:

* Candidates are windows with ``eligible == True`` and a finite score.
  Ineligible, invalid and NaN or infinite score windows are never chosen.
* The highest score wins. Scores are compared as given: no bonus or penalty
  depends on the window length.
* Only when the top scores are exactly equal does length matter: the shortest
  tied window is chosen. The result does not depend on column order.
* No candidate: length, index and score are unavailable (``UNAVAILABLE`` and
  NaN) and no error is raised.

Rows (tickers) are independent and nothing is filled or written to disk.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from screener.features.base_windows import (
    UNAVAILABLE,
    BaseWindows,
    FloatArray,
    IntArray,
)


@dataclass(frozen=True)
class BestWindow:
    """Chosen window per ticker as parallel arrays shaped ``(tickers,)``."""

    duration_weeks: IntArray
    column_idx: IntArray
    score: FloatArray
    n_candidates: IntArray


def _validate(windows: BaseWindows, scores: FloatArray) -> None:
    if scores.ndim != 2:
        raise ValueError(f"scores must be 2-D (tickers, lengths), got {scores.ndim}-D")
    if windows.eligible.ndim != 2:
        raise ValueError(
            f"eligible must be 2-D (tickers, lengths), got {windows.eligible.ndim}-D"
        )
    if scores.shape != windows.eligible.shape:
        raise ValueError(
            f"shape mismatch: scores {scores.shape}, eligible {windows.eligible.shape}"
        )


def select_best_window(windows: BaseWindows, scores: FloatArray) -> BestWindow:
    """Choose one window per ticker: highest score, shortest on exact ties."""
    scores = np.asarray(scores, dtype=np.float64)
    _validate(windows, scores)
    n_tickers, n_lengths = scores.shape

    candidate = windows.eligible & np.isfinite(scores)
    n_candidates = candidate.sum(axis=1).astype(np.int64)
    has_candidate = n_candidates > 0

    if n_lengths == 0:
        best_idx = np.full(n_tickers, UNAVAILABLE, dtype=np.int64)
        return BestWindow(
            duration_weeks=best_idx.copy(),
            column_idx=best_idx,
            score=np.full(n_tickers, np.nan),
            n_candidates=n_candidates,
        )

    masked = np.where(candidate, scores, -np.inf)
    top = masked.max(axis=1)
    tied = candidate & (scores == top[:, None])
    lengths = windows.lengths.astype(np.int64)
    length_if_tied = np.where(tied, lengths[None, :], np.iinfo(np.int64).max)
    idx = np.argmin(length_if_tied, axis=1).astype(np.int64)
    rows = np.arange(n_tickers)

    return BestWindow(
        duration_weeks=np.where(has_candidate, lengths[idx], UNAVAILABLE).astype(
            np.int64
        ),
        column_idx=np.where(has_candidate, idx, UNAVAILABLE).astype(np.int64),
        score=np.where(has_candidate, scores[rows, idx], np.nan),
        n_candidates=n_candidates,
    )
