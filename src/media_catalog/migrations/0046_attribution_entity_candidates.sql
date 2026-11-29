-- Attribution-entity candidate targets (bead data-processing-eiw, change
-- attribution-entity-candidates).  attribution_match_candidates supported
-- only account targets: two attribution entities claiming the same identity
-- (e621 d-rex + danbooru d-rex) had no direct review path, and vqv's lexical
-- matching / jmo's alias evidence produce exactly these pairs.  The rebuild
-- follows the 0029/0041 house pattern: target_attribution_id joins
-- target_account_id and target_reference_id in the at-least-one CHECK, and
-- the reference-kind triggers accept an account OR artist reference target
-- (an artist directory listing another provider's artist record is the
-- entity-target evidence class).  Replay-safe: the _rebuilt name never
-- persists, and a schema-rewind replay re-derives the same table.

DROP TRIGGER IF EXISTS attribution_candidate_reference_kind_insert;
DROP TRIGGER IF EXISTS attribution_candidate_reference_kind_update;
DROP INDEX IF EXISTS attribution_candidates_subject_idx;
DROP INDEX IF EXISTS attribution_candidates_state_idx;

CREATE TABLE attribution_match_candidates_rebuilt (
    attribution_candidate_id INTEGER PRIMARY KEY,
    candidate_key TEXT NOT NULL UNIQUE CHECK (length(candidate_key) = 64),
    subject_attribution_id INTEGER NOT NULL
        REFERENCES attribution_entities(attribution_entity_id) ON DELETE CASCADE,
    target_account_id INTEGER REFERENCES accounts(account_id),
    target_reference_id INTEGER REFERENCES platform_references(platform_reference_id),
    target_attribution_id INTEGER
        REFERENCES attribution_entities(attribution_entity_id),
    relation_kind TEXT NOT NULL CHECK (relation_kind IN ('same_identity', 'officially_linked')),
    current_state TEXT NOT NULL DEFAULT 'pending' CHECK (
        current_state IN ('pending', 'confirmed', 'rejected')
    ),
    score INTEGER NOT NULL DEFAULT 0,
    score_version TEXT NOT NULL,
    score_components_json TEXT,
    evidence_generation INTEGER NOT NULL DEFAULT 0,
    review_revision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (
        target_account_id IS NOT NULL OR target_reference_id IS NOT NULL
        OR target_attribution_id IS NOT NULL
    )
);

INSERT INTO attribution_match_candidates_rebuilt
    (attribution_candidate_id, candidate_key, subject_attribution_id, target_account_id,
     target_reference_id, target_attribution_id, relation_kind, current_state, score,
     score_version, score_components_json, evidence_generation, review_revision,
     created_at, updated_at)
SELECT attribution_candidate_id, candidate_key, subject_attribution_id, target_account_id,
       target_reference_id, NULL, relation_kind, current_state, score,
       score_version, score_components_json, evidence_generation, review_revision,
       created_at, updated_at
  FROM attribution_match_candidates;

DROP TABLE attribution_match_candidates;
ALTER TABLE attribution_match_candidates_rebuilt RENAME TO attribution_match_candidates;

CREATE INDEX IF NOT EXISTS attribution_candidates_subject_idx
    ON attribution_match_candidates(subject_attribution_id);
CREATE INDEX IF NOT EXISTS attribution_candidates_state_idx
    ON attribution_match_candidates(current_state);
CREATE INDEX IF NOT EXISTS attribution_candidates_target_entity_idx
    ON attribution_match_candidates(target_attribution_id);

CREATE TRIGGER IF NOT EXISTS attribution_candidate_reference_kind_insert
BEFORE INSERT ON attribution_match_candidates WHEN NEW.target_reference_id IS NOT NULL
BEGIN
    SELECT CASE WHEN (SELECT object_kind FROM platform_references
                      WHERE platform_reference_id = NEW.target_reference_id)
                    NOT IN ('account', 'artist')
        THEN RAISE(ABORT, 'attribution candidate target reference must be an account or artist') END;
END;

CREATE TRIGGER IF NOT EXISTS attribution_candidate_reference_kind_update
BEFORE UPDATE OF target_reference_id ON attribution_match_candidates
WHEN NEW.target_reference_id IS NOT NULL
BEGIN
    SELECT CASE WHEN (SELECT object_kind FROM platform_references
                      WHERE platform_reference_id = NEW.target_reference_id)
                    NOT IN ('account', 'artist')
        THEN RAISE(ABORT, 'attribution candidate target reference must be an account or artist') END;
END;
