# ADR-036: Schema for strategy profiles, artifact links and audit events

## Context

Task #69 completes the PostgreSQL schema on the migration runner from #67
([ADR-033](ADR-033-job-queue-and-worker.md)). Jobs, runs, results and
idempotency keys already exist ([ADR-035](ADR-035-run-endpoints-storage.md)).
What remains: named strategy profiles with versions, links from a run to its
immutable artifact files with checksums (`docs/api.md`: never overwrite a
completed artifact, report an integrity error on a checksum mismatch), and an
audit log. Python adapters and endpoints are separate tasks (#267, #268, #269).

## Decision

Three migrations, one table group each: `0003_strategy_profiles.sql`,
`0004_artifact_links.sql`, `0005_audit_events.sql`. Migrations 0001 and 0002
are unchanged.

- `strategy_profiles` (`owner`, `name` unique together, `archived_at`) and
  `strategy_profile_versions` (primary key `(profile_id, version)`, `version >= 1`,
  `parameters` jsonb and `parameters_hash`). A profile is archived, not
  deleted; the foreign key has no cascade, so deleting a profile that has
  versions is refused.
- `artifact_links`: one row per `(run_id, kind)`, `path` relative to the data
  root, `sha256` checked as 64 lowercase hex, `size_bytes >= 0`. Deleting a
  run cascades to its links.
- `audit_events`: identity primary key, `actor`, `action`, `entity_type`,
  `entity_id`, nullable `request_id`, `details` jsonb.

### Immutability by trigger

Profile versions and artifact links reject `UPDATE`; audit events reject
`UPDATE` and `DELETE`. Plain `plpgsql` `BEFORE` triggers raise
`restrict_violation`. A trigger holds for every client, including future code
and manual SQL, which a convention in the adapter would not. Privileges would
also work but need a second database role, which the deployment does not have
yet. Triggers can be dropped by a superuser or table owner: this guards
against mistakes, not against an administrator. A profile change is a new
version; a corrected artifact is a new run.

### Version ids are text without a foreign key

`rule_set_version_id` and `execution_model_version_id` are plain text. The
registries (#157) are code, not tables, so the services validate the ids
before writing; the stored versions stay readable after a registry entry is
retired.

### No parameter values in audit details

`audit_events.details` carries ids and hashes (for example `profile_id`,
`version`, `parameters_hash`, `run_id`, `sha256`), never parameter values or
request bodies. Parameters live in `strategy_profile_versions` and the run
`request`; the audit log must not become a second, uncontrolled copy of them.
This is a rule for the writers (#269).

## Alternatives

- Alembic: a new dependency, not approved; plain numbered SQL is enough.
- Immutability only in the Python adapter: bypassed by any other writer.
- Foreign keys from versions to registry tables: the registries are not tables.
- `ON DELETE CASCADE` for profile versions: would let one statement erase
  the history that runs refer to.

## Consequences

- #267, #268 and #269 write to these tables without schema changes.
- Run deletion removes artifact link rows but not the files; file cleanup
  belongs to the retention work.
- Without CI (#76) the Postgres tests run locally with Docker or
  `SCREENER_TEST_DATABASE_URL`.

## Status

`accepted`
