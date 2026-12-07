"""Reusable no-look-ahead check (task #53).

Synthetic data only. Usage::

    assert_no_lookahead(
        compute,    # data -> output (any feature or panel function)
        data,       # input arrays or a panel
        t,          # cut position: an index, or a date for panels
        extract=lambda out, t: out[:, t],   # the part of the output at t
        truncate=truncate_columns,          # (data, t) -> data cut at t
        scramble=ohlc_scramble,             # (data, t, rng) -> data, tail randomized
    )

Two checks, each raising ``AssertionError`` on a difference:

* truncation: ``extract(compute(truncate(data, t)), t)`` equals
  ``extract(compute(data), t)``;
* randomization: the same, with everything after t replaced by seeded random
  values (``numpy.random.default_rng(seed)``).

Comparison is exact (no tolerance) and treats NaN as equal to NaN. Nothing is
hard-coded to a feature: ``compute``, ``extract``, ``truncate`` and
``scramble`` are injected. Ready-made ones for ``(tickers, time)`` arrays are
``truncate_columns``, ``random_tail`` and ``ohlc_scramble``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

DEFAULT_SEED = 0

Compute = Callable[[Any], Any]
Extract = Callable[[Any, Any], Any]
Truncate = Callable[[Any, Any], Any]
Scramble = Callable[[Any, Any, np.random.Generator], Any]


def truncate_columns(arrays: Sequence[np.ndarray], t: int) -> list[np.ndarray]:
    """Arrays cut to ``[..., : t + 1]``."""
    return [np.asarray(a)[..., : t + 1] for a in arrays]


def random_tail(
    arrays: Sequence[np.ndarray], t: int, rng: np.random.Generator
) -> list[np.ndarray]:
    """Arrays with every value after t replaced by uniform(1, 200)."""
    out = []
    for a in arrays:
        a = np.array(a, dtype=float)
        a[..., t + 1 :] = rng.uniform(1.0, 200.0, size=a[..., t + 1 :].shape)
        out.append(a)
    return out


def ohlc_scramble(
    arrays: Sequence[np.ndarray], t: int, rng: np.random.Generator
) -> list[np.ndarray]:
    """``(high, low, close)`` with a random tail keeping high >= close >= low >= 0."""
    high, low, close = (np.array(a, dtype=float) for a in arrays)
    shape = close[..., t + 1 :].shape
    new_low = rng.uniform(0.0, 150.0, size=shape)
    new_high = new_low + rng.uniform(0.0, 100.0, size=shape)
    new_close = new_low + (new_high - new_low) * rng.uniform(size=shape)
    low[..., t + 1 :] = new_low
    high[..., t + 1 :] = new_high
    close[..., t + 1 :] = new_close
    return [high, low, close]


def assert_truncation_invariant(
    compute: Compute, data: Any, t: Any, *, extract: Extract, truncate: Truncate
) -> None:
    """Output at t from data cut at t equals output at t from the full data."""
    full = extract(compute(data), t)
    cut = extract(compute(truncate(data, t)), t)
    np.testing.assert_equal(cut, full)


def assert_randomization_invariant(
    compute: Compute,
    data: Any,
    t: Any,
    *,
    extract: Extract,
    scramble: Scramble,
    seed: int = DEFAULT_SEED,
) -> None:
    """Output at t is unchanged when all data after t is seeded random."""
    full = extract(compute(data), t)
    scrambled = scramble(data, t, np.random.default_rng(seed))
    np.testing.assert_equal(extract(compute(scrambled), t), full)


def assert_no_lookahead(
    compute: Compute,
    data: Any,
    t: Any,
    *,
    extract: Extract,
    truncate: Truncate,
    scramble: Scramble,
    seed: int = DEFAULT_SEED,
) -> None:
    """Run the truncation and the randomization check."""
    assert_truncation_invariant(compute, data, t, extract=extract, truncate=truncate)
    assert_randomization_invariant(
        compute, data, t, extract=extract, scramble=scramble, seed=seed
    )
