-- Worker liveness for /health/ready (task 271). See ADR-037.
-- One row per running worker process, refreshed at every loop tick.

CREATE TABLE worker_heartbeats (
    worker_id  text PRIMARY KEY,
    started_at timestamptz NOT NULL,
    beat_at    timestamptz NOT NULL
);

CREATE INDEX worker_heartbeats_beat_idx ON worker_heartbeats (beat_at);
