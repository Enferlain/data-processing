-- Attribution tag-link evidence basis (bead data-processing-vnq, change
-- write-attribution-tag-links).  attribution_tag_links existed since 0005
-- with a reader (the attribution-disagreements projection's tag-implied
-- channel) but no writer; this change adds the writer and distinguishes
-- the two evidential bases so a provider's own tag declaration is never
-- conflated with a name match:
--   provider_declared - the attribution record carries the provider's tag
--                       id and that tag resolves on the platform
--   name_inferred     - exactly one artist-category tag on the platform
--                       matches the record's primary or alias names
--
-- SQLite cannot ALTER a CHECK, and the house rebuild pattern (0003/0038/
-- 0041) is what keeps migrations replay-safe: repair flows rewind
-- user_version and replay every later migration, so the script must run
-- cleanly against a table that already carries the new column.  The
-- _rebuilt name never persists (renamed at the end), making the whole
-- script idempotent; a schema-rewind replay re-defaults link_basis to
-- provider_declared, which only touches synthetic repair fixtures --
-- production catalogs never rewind, and the writer upgrades bases on the
-- next provider-declared observation anyway.  The writer in
-- persistence/metadata.py must agree.

DROP INDEX IF EXISTS attribution_tag_links_entity_idx;

CREATE TABLE attribution_tag_links_rebuilt (
    attribution_tag_link_id INTEGER PRIMARY KEY,
    attribution_entity_id INTEGER NOT NULL
        REFERENCES attribution_entities(attribution_entity_id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(tag_id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL,
    raw_observation_id INTEGER REFERENCES raw_observations(raw_observation_id),
    link_basis TEXT NOT NULL DEFAULT 'provider_declared'
        CHECK (link_basis IN ('provider_declared', 'name_inferred')),
    UNIQUE (attribution_entity_id, tag_id, raw_observation_id)
);

INSERT INTO attribution_tag_links_rebuilt
    (attribution_entity_id, tag_id, observed_at, raw_observation_id, link_basis)
SELECT attribution_entity_id, tag_id, observed_at, raw_observation_id,
       'provider_declared'
  FROM attribution_tag_links;

DROP TABLE attribution_tag_links;
ALTER TABLE attribution_tag_links_rebuilt RENAME TO attribution_tag_links;

CREATE INDEX IF NOT EXISTS attribution_tag_links_entity_idx
    ON attribution_tag_links(attribution_entity_id, tag_id);
