-- Runs, stored results and idempotency keys (task 68). See ADR-035.

-- One row per screener or backtest run, created with its job in one transaction.
-- `request` is the normalized request, `provenance` is fixed at creation and
-- never updated. `summary` stays NULL until the handler publishes the result.
CREATE TABLE runs (
    id                  uuid PRIMARY KEY,
    type                text NOT NULL,
    job_id              uuid NOT NULL UNIQUE REFERENCES jobs (id),
    created_at          timestamptz NOT NULL,
    request             jsonb NOT NULL,
    provenance          jsonb NOT NULL,
    summary             jsonb,
    published_at        timestamptz,
    CONSTRAINT runs_type_valid CHECK (type IN ('screener', 'backtest')),
    CONSTRAINT runs_summary_with_publish CHECK (
        (summary IS NULL) = (published_at IS NULL))
);

CREATE INDEX runs_list_idx ON runs (type, created_at DESC, id);

-- Every evaluated instrument of a screener run, `not_candidate` included.
-- Sortable and filterable values are columns; the full ADR-016 shapes are JSON.
CREATE TABLE screener_candidates (
    run_id                 uuid NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    candidate_id           text NOT NULL,
    instrument_id          text NOT NULL,
    ticker                 text NOT NULL,
    name                   text,
    sector_key             text,
    state                  text NOT NULL,
    score                  double precision,
    distance_to_resistance double precision,
    base_weeks             integer,
    base_depth             double precision,
    position               double precision,
    dollar_volume_20d      double precision,
    detail                 jsonb NOT NULL,
    PRIMARY KEY (run_id, candidate_id),
    CONSTRAINT screener_candidates_instrument_unique UNIQUE (run_id, instrument_id),
    CONSTRAINT screener_candidates_state_valid CHECK (state IN (
        'pre_breakout', 'breakout_watch', 'confirmed_breakout', 'not_candidate'))
);

-- One row per signal of a backtest run (the rows of trades.parquet).
CREATE TABLE backtest_trades (
    run_id       uuid NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    trade_id     text NOT NULL,
    ticker       text NOT NULL,
    signal_date  date NOT NULL,
    entry_date   date,
    exit_date    date,
    net_r        double precision,
    record       jsonb NOT NULL,
    PRIMARY KEY (run_id, trade_id)
);

-- Idempotency-Key records. The key, the run and the job are committed together.
CREATE TABLE idempotency_keys (
    owner         text NOT NULL,
    key           text NOT NULL,
    run_type      text NOT NULL,
    request_hash  text NOT NULL,
    run_id        uuid NOT NULL REFERENCES runs (id),
    job_id        uuid NOT NULL REFERENCES jobs (id),
    created_at    timestamptz NOT NULL,
    expires_at    timestamptz NOT NULL,
    PRIMARY KEY (owner, key),
    CONSTRAINT idempotency_keys_run_type_valid CHECK (
        run_type IN ('screener', 'backtest')),
    CONSTRAINT idempotency_keys_expiry_order CHECK (expires_at > created_at)
);
