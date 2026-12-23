-- Source revision history and append-only location checks (schema 57).
--
-- Design constraints (maintainer directive 2026-12-23):
-- 1. Do NOT register ephemeral local pickup folders in managed_roots.
--    location_checks enforces managed_root_id IS NULL unless
--    location_kind = 'managed_cas'.
-- 2. Preserve source revisions append-only for mutable post, media occurrence,
--    and occurrence source rows (including declared_md5/declared_sha256 changes
--    that keep-first COALESCE on media_occurrences would otherwise drop).
--    Token-bearing signed query parameters are stripped before storing/hashing
--    revision URLs or remote locators so routine token rotation does not spam
--    revisions or leak expiring tokens.
-- 3. All four tables are replay-safe (IF NOT EXISTS) and append-only
--    (BEFORE UPDATE / BEFORE DELETE abort triggers).

CREATE TABLE IF NOT EXISTS post_revisions (
    post_revision_id INTEGER PRIMARY KEY,
    post_id INTEGER NOT NULL REFERENCES posts(post_id) ON DELETE CASCADE,
    canonical_url TEXT,
    text_content TEXT,
    language TEXT,
    created_at TEXT,
    updated_at TEXT,
    rating TEXT,
    availability TEXT NOT NULL,
    status TEXT,
    title TEXT,
    provider_post_type TEXT,
    observed_at TEXT NOT NULL,
    raw_observation_id INTEGER REFERENCES raw_observations(raw_observation_id),
    revision_digest TEXT NOT NULL CHECK (length(revision_digest) = 64),
    UNIQUE (post_id, revision_digest)
);

CREATE INDEX IF NOT EXISTS post_revisions_post_idx
    ON post_revisions(post_id, observed_at DESC, post_revision_id DESC);

CREATE TRIGGER IF NOT EXISTS post_revisions_immutable
BEFORE UPDATE ON post_revisions
BEGIN
    SELECT RAISE(ABORT, 'post revision rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS post_revisions_no_delete
BEFORE DELETE ON post_revisions
BEGIN
    SELECT RAISE(ABORT, 'post revision rows cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS media_occurrence_revisions (
    media_occurrence_revision_id INTEGER PRIMARY KEY,
    media_occurrence_id INTEGER NOT NULL
        REFERENCES media_occurrences(media_occurrence_id) ON DELETE CASCADE,
    media_index INTEGER NOT NULL CHECK (media_index >= 0),
    media_type TEXT NOT NULL,
    role TEXT,
    remote_url TEXT,
    preview_url TEXT,
    mime_type TEXT,
    width INTEGER CHECK (width IS NULL OR width >= 0),
    height INTEGER CHECK (height IS NULL OR height >= 0),
    duration_ms INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
    variants_json TEXT,
    alt_text TEXT,
    availability TEXT NOT NULL,
    declared_md5 TEXT,
    declared_sha256 TEXT,
    declared_file_size INTEGER CHECK (declared_file_size IS NULL OR declared_file_size >= 0),
    observed_at TEXT NOT NULL,
    raw_observation_id INTEGER REFERENCES raw_observations(raw_observation_id),
    revision_digest TEXT NOT NULL CHECK (length(revision_digest) = 64),
    UNIQUE (media_occurrence_id, revision_digest)
);

CREATE INDEX IF NOT EXISTS media_occurrence_revisions_occ_idx
    ON media_occurrence_revisions(
        media_occurrence_id, observed_at DESC, media_occurrence_revision_id DESC
    );

CREATE TRIGGER IF NOT EXISTS media_occurrence_revisions_immutable
BEFORE UPDATE ON media_occurrence_revisions
BEGIN
    SELECT RAISE(ABORT, 'media occurrence revision rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS media_occurrence_revisions_no_delete
BEFORE DELETE ON media_occurrence_revisions
BEGIN
    SELECT RAISE(ABORT, 'media occurrence revision rows cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS occurrence_source_revisions (
    occurrence_source_revision_id INTEGER PRIMARY KEY,
    occurrence_source_id INTEGER NOT NULL
        REFERENCES occurrence_sources(occurrence_source_id) ON DELETE CASCADE,
    source_identity TEXT,
    recorded_at TEXT NOT NULL,
    revision_digest TEXT NOT NULL CHECK (length(revision_digest) = 64),
    UNIQUE (occurrence_source_id, revision_digest)
);

CREATE INDEX IF NOT EXISTS occurrence_source_revisions_source_idx
    ON occurrence_source_revisions(
        occurrence_source_id, recorded_at DESC, occurrence_source_revision_id DESC
    );

CREATE TRIGGER IF NOT EXISTS occurrence_source_revisions_immutable
BEFORE UPDATE ON occurrence_source_revisions
BEGIN
    SELECT RAISE(ABORT, 'occurrence source revision rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS occurrence_source_revisions_no_delete
BEFORE DELETE ON occurrence_source_revisions
BEGIN
    SELECT RAISE(ABORT, 'occurrence source revision rows cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS location_checks (
    location_check_id INTEGER PRIMARY KEY,
    media_occurrence_id INTEGER NOT NULL
        REFERENCES media_occurrences(media_occurrence_id) ON DELETE CASCADE,
    asset_id INTEGER REFERENCES assets(asset_id) ON DELETE SET NULL,
    managed_root_id INTEGER REFERENCES managed_roots(managed_root_id) ON DELETE RESTRICT,
    location_kind TEXT NOT NULL CHECK (
        location_kind IN ('managed_cas', 'local_pickup', 'remote_direct', 'remote_refresh_handle')
    ),
    locator TEXT NOT NULL CHECK (length(locator) BETWEEN 1 AND 2000),
    check_method TEXT NOT NULL CHECK (
        check_method IN (
            'seed_match', 'stat', 'hash_md5', 'hash_sha256',
            'http_head', 'api_refresh', 'download', 'cas_verify'
        )
    ),
    status TEXT NOT NULL CHECK (
        status IN (
            'present', 'missing', 'hash_mismatch', 'expired',
            'deleted', 'unreachable', 'available', 'unknown'
        )
    ),
    observed_size INTEGER CHECK (observed_size IS NULL OR observed_size >= 0),
    observed_sha256 TEXT COLLATE NOCASE CHECK (
        observed_sha256 IS NULL OR length(observed_sha256) = 64
    ),
    observed_md5 TEXT COLLATE NOCASE CHECK (
        observed_md5 IS NULL OR length(observed_md5) = 32
    ),
    http_status INTEGER CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    etag TEXT CHECK (etag IS NULL OR length(etag) <= 1000),
    expires_at TEXT,
    discovery_file_seed_id INTEGER
        REFERENCES discovery_file_seeds(discovery_file_seed_id),
    diagnostic TEXT CHECK (diagnostic IS NULL OR length(diagnostic) <= 1000),
    checked_at TEXT NOT NULL,
    check_digest TEXT NOT NULL CHECK (length(check_digest) = 64),
    CHECK (managed_root_id IS NULL OR location_kind = 'managed_cas'),
    UNIQUE (media_occurrence_id, check_digest)
);

CREATE INDEX IF NOT EXISTS location_checks_occ_idx
    ON location_checks(media_occurrence_id, checked_at DESC, location_check_id DESC);

CREATE INDEX IF NOT EXISTS location_checks_asset_idx
    ON location_checks(asset_id) WHERE asset_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS location_checks_kind_status_idx
    ON location_checks(location_kind, status, checked_at DESC);

CREATE INDEX IF NOT EXISTS location_checks_seed_idx
    ON location_checks(discovery_file_seed_id) WHERE discovery_file_seed_id IS NOT NULL;

CREATE TRIGGER IF NOT EXISTS location_checks_immutable
BEFORE UPDATE ON location_checks
BEGIN
    SELECT RAISE(ABORT, 'location check rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS location_checks_no_delete
BEFORE DELETE ON location_checks
BEGIN
    SELECT RAISE(ABORT, 'location check rows cannot be deleted');
END;
