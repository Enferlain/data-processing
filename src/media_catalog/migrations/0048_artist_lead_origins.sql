-- Review round 3, finding 3 (bead data-processing-gcz): lead provenance.
-- discovery_artist_leads recorded WHAT the index matched but not WHY the
-- catalog probed it — the originating pool identifier (kind + stable
-- reference), its raw spelling, the matched index name and rung, and
-- whether the match was primary or alias.  bucket[0] discarded all but one
-- supporting match.  The artist-page URL is generated, never observed;
-- that distinction becomes explicit.
--
-- SQLite has no ADD COLUMN IF NOT EXISTS, and the repair path rewinds
-- user_version to replay the chain, so a plain ALTER is not replay-safe:
-- the column-add uses the 0025/0026/0027 rebuild pattern instead —
-- IF NOT EXISTS scaffolding, explicit-column copy, drop/rename, IF NOT
-- EXISTS indexes.
--
-- discovery_artist_leads has two ON DELETE CASCADE children
-- (discovery_lead_promotions, discovery_artist_lead_origins): DROPping the
-- parent performs an implicit delete that would cascade through them.  The
-- children are backed up, emptied, and restored around the swap, so a
-- repair replay preserves every promotion and origin row.  On replay the
-- copy re-derives matched_url_origin from its default ('generated'); every
-- value written to date is 'generated', and any future 'observed' producer
-- ships with its own forward-only migration.

CREATE TABLE IF NOT EXISTS discovery_artist_lead_origins (
    discovery_artist_lead_origin_id INTEGER PRIMARY KEY,
    discovery_artist_lead_id INTEGER NOT NULL
        REFERENCES discovery_artist_leads(discovery_artist_lead_id) ON DELETE CASCADE,
    origin_kind TEXT NOT NULL CHECK (origin_kind IN ('tag', 'entity_name', 'account_identifier')),
    origin_reference TEXT NOT NULL CHECK (length(origin_reference) BETWEEN 3 AND 200),
    origin_raw TEXT NOT NULL CHECK (length(origin_raw) BETWEEN 1 AND 500),
    matched_index_name TEXT NOT NULL CHECK (length(matched_index_name) BETWEEN 1 AND 500),
    matched_rung TEXT NOT NULL CHECK (matched_rung IN ('exact', 'nfkc', 'separator', 'compact')),
    matched_name_kind TEXT NOT NULL CHECK (matched_name_kind IN ('primary', 'alias')),
    recorded_at TEXT NOT NULL,
    UNIQUE (discovery_artist_lead_id, origin_reference, origin_raw,
            matched_index_name, matched_rung)
);

CREATE INDEX IF NOT EXISTS idx_discovery_artist_lead_origins_lead
    ON discovery_artist_lead_origins(discovery_artist_lead_id);

-- 1. Back up and empty the CASCADE children so the parent's DROP cannot
--    cascade through them.
CREATE TABLE IF NOT EXISTS _lead_promotions_0048 AS
    SELECT * FROM discovery_lead_promotions;
CREATE TABLE IF NOT EXISTS _lead_origins_0048 AS
    SELECT * FROM discovery_artist_lead_origins;
DELETE FROM discovery_lead_promotions;
DELETE FROM discovery_artist_lead_origins;

-- 2. Rebuild the leads table with the URL-origin column (0033's shape).
CREATE TABLE IF NOT EXISTS discovery_artist_leads_0048 (
    discovery_artist_lead_id INTEGER PRIMARY KEY AUTOINCREMENT,
    discovery_session_id INTEGER NOT NULL
        REFERENCES discovery_sessions(discovery_session_id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (length(provider) BETWEEN 1 AND 100),
    artist_native_id TEXT NOT NULL
        CHECK (length(artist_native_id) BETWEEN 1 AND 100),
    artist_name TEXT NOT NULL CHECK (length(artist_name) BETWEEN 1 AND 200),
    other_names TEXT NOT NULL DEFAULT '',
    matched_url TEXT NOT NULL,
    matched_url_origin TEXT NOT NULL DEFAULT 'generated'
        CHECK (matched_url_origin IN ('generated', 'observed')),
    is_active INTEGER NOT NULL CHECK (is_active IN (0, 1)),
    snapshot_revision TEXT NOT NULL
        CHECK (length(snapshot_revision) BETWEEN 1 AND 200),
    recorded_at TEXT NOT NULL
);

INSERT INTO discovery_artist_leads_0048
    (discovery_artist_lead_id, discovery_session_id, provider, artist_native_id,
     artist_name, other_names, matched_url, is_active, snapshot_revision, recorded_at)
    SELECT discovery_artist_lead_id, discovery_session_id, provider, artist_native_id,
           artist_name, other_names, matched_url, is_active, snapshot_revision, recorded_at
      FROM discovery_artist_leads;

DROP TABLE discovery_artist_leads;
ALTER TABLE discovery_artist_leads_0048 RENAME TO discovery_artist_leads;

CREATE INDEX IF NOT EXISTS idx_discovery_artist_leads_session
    ON discovery_artist_leads(discovery_session_id);

-- 3. Restore the children against the rebuilt parent and drop the backups
--    (a replay recreates them fresh).
INSERT INTO discovery_lead_promotions
    SELECT * FROM _lead_promotions_0048;
INSERT INTO discovery_artist_lead_origins
    SELECT * FROM _lead_origins_0048;
DROP TABLE _lead_promotions_0048;
DROP TABLE _lead_origins_0048;
