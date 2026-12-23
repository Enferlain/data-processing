-- Chronological observation events for source revisions (schema 58).
--
-- Separates content-deduplicated revision states (schema 57) from
-- chronological observation events so sequences such as A -> B -> A remain
-- reconstructable without duplicating revision payloads.
--
-- All three tables are replay-safe (IF NOT EXISTS), FK-checked, and
-- append-only (BEFORE UPDATE / BEFORE DELETE abort triggers).

CREATE TABLE IF NOT EXISTS post_revision_observations (
    post_revision_observation_id INTEGER PRIMARY KEY,
    post_id INTEGER NOT NULL REFERENCES posts(post_id) ON DELETE CASCADE,
    post_revision_id INTEGER NOT NULL
        REFERENCES post_revisions(post_revision_id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL,
    raw_observation_id INTEGER REFERENCES raw_observations(raw_observation_id),
    event_digest TEXT NOT NULL CHECK (length(event_digest) = 64),
    UNIQUE (post_id, event_digest)
);

CREATE INDEX IF NOT EXISTS post_revision_observations_post_idx
    ON post_revision_observations(
        post_id, observed_at DESC, post_revision_observation_id DESC
    );

CREATE TRIGGER IF NOT EXISTS post_revision_observations_immutable
BEFORE UPDATE ON post_revision_observations
BEGIN
    SELECT RAISE(ABORT, 'post revision observation rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS post_revision_observations_no_delete
BEFORE DELETE ON post_revision_observations
BEGIN
    SELECT RAISE(ABORT, 'post revision observation rows cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS media_occurrence_revision_observations (
    media_occurrence_revision_observation_id INTEGER PRIMARY KEY,
    media_occurrence_id INTEGER NOT NULL
        REFERENCES media_occurrences(media_occurrence_id) ON DELETE CASCADE,
    media_occurrence_revision_id INTEGER NOT NULL
        REFERENCES media_occurrence_revisions(media_occurrence_revision_id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL,
    raw_observation_id INTEGER REFERENCES raw_observations(raw_observation_id),
    event_digest TEXT NOT NULL CHECK (length(event_digest) = 64),
    UNIQUE (media_occurrence_id, event_digest)
);

CREATE INDEX IF NOT EXISTS media_occurrence_revision_observations_occ_idx
    ON media_occurrence_revision_observations(
        media_occurrence_id, observed_at DESC, media_occurrence_revision_observation_id DESC
    );

CREATE TRIGGER IF NOT EXISTS media_occurrence_revision_observations_immutable
BEFORE UPDATE ON media_occurrence_revision_observations
BEGIN
    SELECT RAISE(ABORT, 'media occurrence revision observation rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS media_occurrence_revision_observations_no_delete
BEFORE DELETE ON media_occurrence_revision_observations
BEGIN
    SELECT RAISE(ABORT, 'media occurrence revision observation rows cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS occurrence_source_revision_observations (
    occurrence_source_revision_observation_id INTEGER PRIMARY KEY,
    occurrence_source_id INTEGER NOT NULL
        REFERENCES occurrence_sources(occurrence_source_id) ON DELETE CASCADE,
    occurrence_source_revision_id INTEGER NOT NULL
        REFERENCES occurrence_source_revisions(occurrence_source_revision_id) ON DELETE CASCADE,
    recorded_at TEXT NOT NULL,
    event_digest TEXT NOT NULL CHECK (length(event_digest) = 64),
    UNIQUE (occurrence_source_id, event_digest)
);

CREATE INDEX IF NOT EXISTS occurrence_source_revision_observations_source_idx
    ON occurrence_source_revision_observations(
        occurrence_source_id, recorded_at DESC, occurrence_source_revision_observation_id DESC
    );

CREATE TRIGGER IF NOT EXISTS occurrence_source_revision_observations_immutable
BEFORE UPDATE ON occurrence_source_revision_observations
BEGIN
    SELECT RAISE(ABORT, 'occurrence source revision observation rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS occurrence_source_revision_observations_no_delete
BEFORE DELETE ON occurrence_source_revision_observations
BEGIN
    SELECT RAISE(ABORT, 'occurrence source revision observation rows cannot be deleted');
END;
