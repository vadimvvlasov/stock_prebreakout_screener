-- Links from a run to its immutable artifact files, with checksums (task 69).
-- See ADR-036. `path` is relative to the data root.

CREATE TABLE artifact_links (
    id          uuid PRIMARY KEY,
    run_id      uuid NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    kind        text NOT NULL,
    path        text NOT NULL,
    sha256      text NOT NULL,
    size_bytes  bigint NOT NULL,
    created_at  timestamptz NOT NULL,
    CONSTRAINT artifact_links_run_kind_unique UNIQUE (run_id, kind),
    CONSTRAINT artifact_links_sha256_valid CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT artifact_links_size_nonnegative CHECK (size_bytes >= 0)
);

CREATE TRIGGER artifact_links_immutable
    BEFORE UPDATE ON artifact_links
    FOR EACH ROW EXECUTE FUNCTION reject_row_update();
