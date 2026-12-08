-- Job queue (task 67). Statuses: see ADR-033.
CREATE TABLE schema_version (
    version    integer PRIMARY KEY,
    name       text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE jobs (
    id                       uuid PRIMARY KEY,
    type                     text NOT NULL,
    status                   text NOT NULL,
    params                   jsonb NOT NULL,
    params_hash              text NOT NULL,
    created_at               timestamptz NOT NULL,
    started_at               timestamptz,
    updated_at               timestamptz NOT NULL,
    finished_at              timestamptz,
    available_at             timestamptz NOT NULL,
    current_stage            text,
    progress_completed       integer,
    progress_total           integer,
    progress_unit            text,
    heartbeat_at             timestamptz,
    worker_id                text,
    attempt                  integer NOT NULL DEFAULT 0,
    max_attempts             integer NOT NULL,
    result_run_id            text,
    result_synthetic         boolean,
    error_code               text,
    cancellation_requested_at timestamptz,
    CONSTRAINT jobs_type_valid CHECK (type IN ('screener', 'backtest')),
    CONSTRAINT jobs_status_valid CHECK (status IN (
        'queued', 'running', 'retrying', 'cancel_requested',
        'succeeded', 'failed', 'cancelled')),
    CONSTRAINT jobs_progress_order CHECK (progress_total >= progress_completed),
    CONSTRAINT jobs_attempt_bound CHECK (attempt <= max_attempts),
    CONSTRAINT jobs_max_attempts_positive CHECK (max_attempts >= 1),
    CONSTRAINT jobs_result_iff_succeeded CHECK (
        (status = 'succeeded') = (result_run_id IS NOT NULL)),
    CONSTRAINT jobs_result_flag_with_result CHECK (
        (result_run_id IS NULL) = (result_synthetic IS NULL))
);

CREATE INDEX jobs_claim_idx ON jobs (created_at, id)
    WHERE status IN ('queued', 'retrying');
CREATE INDEX jobs_lease_idx ON jobs (heartbeat_at)
    WHERE status IN ('running', 'cancel_requested');
