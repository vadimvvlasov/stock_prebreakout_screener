-- Strategy profiles with immutable versions (task 69). See ADR-036.

CREATE TABLE strategy_profiles (
    id          uuid PRIMARY KEY,
    owner       text NOT NULL,
    name        text NOT NULL,
    created_at  timestamptz NOT NULL,
    archived_at timestamptz,
    CONSTRAINT strategy_profiles_owner_name_unique UNIQUE (owner, name)
);

-- Version ids of the rule set and execution model are plain text: the
-- registries are code, not tables, so there is no foreign key for them.
-- A profile with versions cannot be deleted (default NO ACTION).
CREATE TABLE strategy_profile_versions (
    profile_id                  uuid NOT NULL REFERENCES strategy_profiles (id),
    version                     integer NOT NULL,
    rule_set_version_id         text NOT NULL,
    execution_model_version_id  text NOT NULL,
    parameters                  jsonb NOT NULL,
    parameters_hash             text NOT NULL,
    created_at                  timestamptz NOT NULL,
    PRIMARY KEY (profile_id, version),
    CONSTRAINT strategy_profile_versions_version_positive CHECK (version >= 1)
);

CREATE FUNCTION reject_row_update() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable: UPDATE rejected', TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$;

CREATE TRIGGER strategy_profile_versions_immutable
    BEFORE UPDATE ON strategy_profile_versions
    FOR EACH ROW EXECUTE FUNCTION reject_row_update();
