-- Reverse lookup index so tag-to-attribution search and joins avoid scanning
-- attribution_tag_links (audit Phase 2.1).
CREATE INDEX IF NOT EXISTS attribution_tag_links_tag_idx
    ON attribution_tag_links (tag_id, attribution_entity_id);
