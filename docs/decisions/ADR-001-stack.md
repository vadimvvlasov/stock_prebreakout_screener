# ADR-001: Baseline technology stack

## Context

The screener needs a free, local, reproducible stack for data storage, feature
calculation, backtesting and parameter search (zero budget, see `docs/tasks.md`).
Correctness and reproducibility matter more than speed in the first version.
Source: `docs/stock_prebreakout_handoff/01_ARCHITECTURE_HANDOFF.md`
(options A to D) and the spec.

## Decision

- Pandas for tabular data: loading, cleaning, DataFrame operations.
- NumPy for numeric arrays and calculations.
- Numba only for hot spots proven by measurement, not by default.
- Parquet via PyArrow for history, features and outputs.
- DuckDB for analytical SQL over Parquet.
- Optuna with SQLite storage for parameter search.
- Own execution engine for trade simulation and base detection.
- Polars is not used until a benchmark on a representative dataset shows a
  clear gain. The benchmark is tracked in follow-up #82.

## Alternatives

- VectorBT as the foundation (handoff option C): rejected. The screener rules
  (unusual base geometry, delayed swing-point confirmation, best-window
  selection, per-ticker RS checks, exact gap and execution rules) do not fit a
  generic vectorized framework. It would not replace the domain-specific base
  detection, execution and corporate-action handling would still need
  independent checks, and it adds a hard framework dependency. It may be used
  later as a research tool to cross-check individual results.
- Zipline Reloaded or another event-driven framework (handoff option D):
  rejected for the first version. It is more complex than needed, base
  detection and ranking would still need an own engine, and a third-party
  framework does not guarantee correctness of the specific rules or
  point-in-time data.
- Polars-centric stack (handoff option B): deferred, not rejected. Added only
  for specific parts if the benchmark in #82 shows a clear gain.

## Consequences

- One DataFrame framework keeps the first version simple and reproducible.
- Pandas may become a bottleneck on wide transformations of very large tables.
- Writing an own execution engine costs development time and needs thorough
  tests, since no framework validates it.
- Optuna with SQLite limits the search to local, modest parallelism.
- Numba adds a dependency only where measurement justifies it.

## Status

`accepted`
