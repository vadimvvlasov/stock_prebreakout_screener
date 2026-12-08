# ADR-032: Reproducibility check

## Context

Task #64: a researcher must be able to check that a finished run (ADR-025:
`config.json`, `manifest.json`, outputs) can be reproduced. The check holds no
screener or backtest formula; the re-run is injected. Wiring it to the real
backtest and CLI parameters is #247. No open strategy question is touched.

## Decision

- **Entry points.** `check_reproducibility(run_dir, rerun, ...)` and
  `screener backtest reproduce <run_dir> [--out DIR]`. `rerun(config,
  snapshot_dir, out_dir)` gets a copy of the stored `config.json` content, the
  verified snapshot directory (`<snapshots-root>/<snapshot_id>`) and the out
  directory, and writes every output file there, `config.json` included (as the
  ADR-025 writer does). A `manifest.json` it writes is used only for the field
  comparison. The out directory is `--out` or a new temp directory; it must be
  empty or absent and separate from the run directory. The stored run directory
  is only read.
- **Preconditions** (checked first, no re-run on failure, named error, own exit
  code): `manifest.json` or `config.json` missing, not a JSON object, or
  `outputs`/`snapshot_id`/`snapshot_hash` malformed: 3; a file listed in
  `outputs` missing from the run dir: 4; snapshot directory not found: 5;
  snapshot verification (#22) failing: 6; the snapshot's own `snapshot_hash`
  differing from the manifest's: 7; unusable out directory: 9.
- **Compared.** SHA-256 of every file in `outputs` against the file the re-run
  wrote (all files under the out dir except `manifest.json` and the report). A
  stored file absent in the re-run (`missing_in_rerun`), an extra file not in
  `outputs` (`extra_in_rerun`) and a hash difference (`modified`) are all
  differences. If the re-run wrote a `manifest.json`, its other top-level fields
  are compared too, except `outputs`, `git_commit_sha`, `git_dirty` and
  `uv_lock_sha256` (the last three are warnings).
- **Ignored.** Fields named in the stored `non_deterministic_fields` (ADR-025,
  `non_deterministic`) are never compared; each is shown as `ignored:
  <field>.<key>` (for example `non_deterministic.created_at`). A differing field
  that is not listed is a failure.
- **Warnings, not failures.** `git_dirty` true in the manifest, the current git
  SHA differing from `git_commit_sha`, the current `uv.lock` hash differing from
  `uv_lock_sha256`, or git or the lock being unreadable: one line each. They never
  change the status; a differing output stays `differs` with the warning shown.
- **Status and exit codes.** `reproduced` 0; `differs` 1 (any file or field
  difference); `error` 8 (the re-run raised; the message is in the report; never
  reproduced). Argparse usage errors stay 2.
- **Report.** Text on stdout and `reproducibility_report.json` in the out
  directory (`render_manifest` rendering: sorted keys, indent 2, trailing
  newline). It holds status, snapshot id, checked files, differences with stored
  and new hash, field differences, ignored fields, warnings and the error. No
  path, clock or host, so the same inputs give a byte-identical report.

## Alternatives

Treating a dirty tree or changed `uv.lock` as failure: rejected, the outputs
decide; the warning explains a difference. Comparing the whole manifest bytes:
rejected, it holds the non-deterministic timestamp.

## Consequences

The CLI command works end to end only once #247 supplies a real re-run; until
then it reports `error` after the preconditions pass. Optuna studies and
sensitivity or ablation tables are not covered.

## Status

accepted
