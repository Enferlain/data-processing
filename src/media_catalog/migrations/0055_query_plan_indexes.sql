-- Query-plan-verified indexes for high-row lookups (audit Phase 1).
-- Note: media_occurrences(post_id) is already covered by
-- sqlite_autoindex_media_occurrences_1(post_id, source_key) and is not
-- duplicated here.

CREATE INDEX IF NOT EXISTS media_occurrences_declared_md5_idx
    ON media_occurrences (declared_md5)
    WHERE declared_md5 IS NOT NULL;

CREATE INDEX IF NOT EXISTS occurrence_assets_asset_idx
    ON occurrence_assets (asset_id, media_occurrence_id);

CREATE INDEX IF NOT EXISTS observations_subject_idx
    ON observations (subject_kind, subject_id, event_type);

CREATE INDEX IF NOT EXISTS post_participants_account_idx
    ON post_participants (account_id, post_id);

CREATE INDEX IF NOT EXISTS work_representations_occurrence_idx
    ON work_representations (media_occurrence_id, work_id);

CREATE INDEX IF NOT EXISTS post_relations_target_idx
    ON post_relations (target_post_id, source_post_id);
