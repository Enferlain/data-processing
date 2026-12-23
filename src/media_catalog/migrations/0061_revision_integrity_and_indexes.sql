-- Schema 61: Source-revision integrity, asset-to-revision provenance, and hash lookup indexes.
--
-- 1. Fixes SQLite NULL != NULL uniqueness on occurrence_sources when managed_root_id IS NULL.
-- 2. Adds partial case-insensitive indexes for reverse hash lookup across
--    media_occurrence_revisions and location_checks.
-- 3. Adds append-only occurrence_asset_revisions so verified assets record the exact
--    media_occurrence_revision_id they were compared against without breaking the
--    existing occurrence_assets primary key.

CREATE UNIQUE INDEX IF NOT EXISTS occurrence_sources_null_root_uidx
    ON occurrence_sources (media_occurrence_id, relative_path, source_kind)
    WHERE managed_root_id IS NULL;

CREATE INDEX IF NOT EXISTS media_occurrences_lower_declared_md5_idx
    ON media_occurrences (LOWER(declared_md5))
    WHERE declared_md5 IS NOT NULL AND declared_md5 != '';

CREATE INDEX IF NOT EXISTS media_occurrences_lower_declared_sha256_idx
    ON media_occurrences (LOWER(declared_sha256))
    WHERE declared_sha256 IS NOT NULL AND declared_sha256 != '';

CREATE INDEX IF NOT EXISTS media_occurrence_revisions_declared_md5_idx
    ON media_occurrence_revisions (LOWER(declared_md5))
    WHERE declared_md5 IS NOT NULL AND declared_md5 != '';

CREATE INDEX IF NOT EXISTS media_occurrence_revisions_declared_sha256_idx
    ON media_occurrence_revisions (LOWER(declared_sha256))
    WHERE declared_sha256 IS NOT NULL AND declared_sha256 != '';

CREATE INDEX IF NOT EXISTS location_checks_observed_md5_idx
    ON location_checks (LOWER(observed_md5))
    WHERE observed_md5 IS NOT NULL AND observed_md5 != '';

CREATE INDEX IF NOT EXISTS location_checks_observed_sha256_idx
    ON location_checks (LOWER(observed_sha256))
    WHERE observed_sha256 IS NOT NULL AND observed_sha256 != '';

CREATE TABLE IF NOT EXISTS occurrence_asset_revisions (
    media_occurrence_id INTEGER NOT NULL,
    asset_id INTEGER NOT NULL,
    relationship TEXT NOT NULL,
    media_occurrence_revision_id INTEGER NOT NULL,
    match_status TEXT NOT NULL CHECK (
        match_status IN ('matches_declared', 'no_declared_hash', 'hash_mismatch', 'derivative')
    ),
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (media_occurrence_id, asset_id, relationship, media_occurrence_revision_id),
    FOREIGN KEY (media_occurrence_id) REFERENCES media_occurrences(media_occurrence_id)
        ON DELETE CASCADE,
    FOREIGN KEY (asset_id) REFERENCES assets(asset_id)
        ON DELETE CASCADE,
    FOREIGN KEY (media_occurrence_revision_id)
        REFERENCES media_occurrence_revisions(media_occurrence_revision_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS occurrence_asset_revisions_revision_idx
    ON occurrence_asset_revisions (media_occurrence_revision_id);

CREATE TRIGGER IF NOT EXISTS occurrence_asset_revisions_no_update
BEFORE UPDATE ON occurrence_asset_revisions
BEGIN
    SELECT RAISE(ABORT, 'occurrence_asset_revisions rows are immutable');
END;

CREATE TRIGGER IF NOT EXISTS occurrence_asset_revisions_no_delete
BEFORE DELETE ON occurrence_asset_revisions
BEGIN
    SELECT RAISE(ABORT, 'occurrence_asset_revisions rows are immutable');
END;
