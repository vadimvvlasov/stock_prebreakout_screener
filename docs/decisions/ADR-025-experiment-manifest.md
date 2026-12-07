# ADR-025: Experiment manifest schema

## Context

Task #56: each backtest run must be reproducible and its outputs verifiable by
hash. Re-running and comparing is #64; Optuna data is #60; registries are #157.

## Decision

Files `config.json` and `manifest.json` sit in the run directory next to
`trades.parquet`. Both use `render_manifest` (sorted keys, indent 2, trailing
newline). `schema_version` is `1` in both.

`config.json`: `schema_version`, `parameter_set_id`, `parameters` (object, not
empty), `rule_version`, `execution_model` (`version`, `slippage_bps`,
`commission_bps`), `horizon_weeks`.

`manifest.json`: `schema_version`, `rule_version`, `git_commit_sha`,
`git_dirty` (bool), `snapshot_id`, `snapshot_hash`, `universe_snapshot_id`
(read from the snapshot's own `manifest.json`), `classification_mapping_version`,
`execution_model` (as in config), `uv_lock_sha256`, `pit_labels` (sorted by enum
order, names from `compute_pit_labels`), `outputs` (file name to SHA-256, holds
`trades.parquet`, `config.json` and any extra outputs; not `manifest.json`),
`non_deterministic_fields` (list of top-level field names).

Hashed content: `outputs` entries are SHA-256 of file bytes. The manifest itself
is not hashed in itself. Everything above is deterministic: no wall-clock time,
hostname or absolute path.

Non-deterministic rule: an optional run timestamp lives only in the top-level
object `non_deterministic` (`created_at`, ISO 8601 with offset) and
`non_deterministic_fields` lists `non_deterministic`. It is absent unless a
clock is injected. Comparisons must ignore the listed fields.

Failures (nothing written, files go to temp names then are renamed): not a git
repo or git missing, missing `uv.lock`, snapshot manifest or output file, empty
ids, missing PIT labels or mapping version. A dirty tree is recorded, not an
error.

## Alternatives

Placeholder or null values for unknown input: rejected, unknown must not read
as good. Hashing the manifest into itself: impossible.

## Consequences

Same inputs on the same commit give byte-identical files. A dirty tree makes the
SHA insufficient to reproduce; `git_dirty` flags it.

## Status

accepted
