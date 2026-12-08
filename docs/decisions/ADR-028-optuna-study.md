# ADR-028: Optuna study scaffolding

## Context

Task #60 adds a reproducible Optuna study (ADR-001: Optuna with SQLite). The
objective for the real screener is #233. Rules not covered by ADR-025..027:

## Decision

- **Failed trials.** An objective that raises, or returns NaN, inf or a
  non-number, gives state `FAIL` with the error text (`ExcType: message`). It
  has no value and is never ranked. Nothing is removed from the table.
- **Best trial.** The best of the `COMPLETE` trials by the explicit direction;
  ties go to the lowest trial number. With no complete trial there is no best
  trial and none is invented.
- **Sampling.** Sequential `ask`/`tell` with `TPESampler(seed)`: the same
  space, seed, budget and objective give the same table. No timeout, pruning
  or parallelism.
- **Existing study.** `create_study(load_if_exists=False)`; a name clash raises
  `StudyExistsError`. Trials are never appended to an old study.
- **Data.** The objective receives `TrialInput(params, data, folds)` where
  `data` is an `OosHoldoutGuard` built from the `WalkForwardSplit`. The study
  never passes `final_evaluation=True`. The audit log is `oos_audit.jsonl` in
  the run directory unless a sink is injected. `budget.json` records the OOS
  range and the fold ranges.
- **Outputs.** `search_space.json` (copy of the config text), `budget.json`,
  `trials.parquet` (no timestamps), written after the study ends, then
  `config.json` and `manifest.json` by `write_experiment_files`. The study has
  no trades, so that writer got `require_trades=False` (default `True`, old
  behaviour unchanged); the search space is recorded as the `parameters` of
  `config.json`.

## Alternatives

- `study.optimize` with `catch`: rejected, error text is not stored per trial.
- Ranking failed trials as worst: rejected, a failure is not a bad score.

## Consequences

#233 supplies the real objective, snapshot reader and manifest inputs.

## Status

`accepted`
