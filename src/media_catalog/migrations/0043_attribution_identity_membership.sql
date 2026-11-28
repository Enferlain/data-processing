-- Attribution identity membership and confirmation conflicts (bead
-- data-processing-nw9, change confirm-attribution-candidates).  Confirming
-- an attribution candidate used to flip state and stop; now it resolves its
-- stable-id reference and joins the subject attribution entity and the
-- target account into one identity.  identity_accounts (0002) is typed to
-- account candidates, so attribution membership is its own provenance-
-- bearing table, mirrored from it; contradicting confirmations record an
-- append-only conflict row and fail closed (0029's trigger convention).

CREATE TABLE IF NOT EXISTS identity_attribution_entities (
    identity_id INTEGER NOT NULL REFERENCES identities(identity_id) ON DELETE CASCADE,
    attribution_entity_id INTEGER NOT NULL
        REFERENCES attribution_entities(attribution_entity_id),
    attribution_candidate_id INTEGER
        REFERENCES attribution_match_candidates(attribution_candidate_id),
    decision_id INTEGER
        REFERENCES attribution_candidate_decisions(attribution_decision_id),
    added_at TEXT NOT NULL,
    PRIMARY KEY (identity_id, attribution_entity_id),
    UNIQUE (attribution_entity_id)
);

CREATE INDEX IF NOT EXISTS identity_attribution_entities_identity_idx
    ON identity_attribution_entities(identity_id);

CREATE TABLE IF NOT EXISTS attribution_identity_conflicts (
    attribution_conflict_id INTEGER PRIMARY KEY,
    attribution_candidate_id INTEGER NOT NULL
        REFERENCES attribution_match_candidates(attribution_candidate_id) ON DELETE CASCADE,
    conflict_kind TEXT NOT NULL CHECK (
        conflict_kind IN ('rejected_same_identity', 'conflicting_stable_id')
    ),
    detail TEXT NOT NULL CHECK (length(detail) <= 1000),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS attribution_identity_conflicts_candidate_idx
    ON attribution_identity_conflicts(attribution_candidate_id);

CREATE TRIGGER IF NOT EXISTS attribution_identity_conflicts_immutable
BEFORE UPDATE ON attribution_identity_conflicts
BEGIN
    SELECT RAISE(ABORT, 'attribution identity conflicts are append-only');
END;

CREATE TRIGGER IF NOT EXISTS attribution_identity_conflicts_no_delete
BEFORE DELETE ON attribution_identity_conflicts
BEGIN
    SELECT RAISE(ABORT, 'attribution identity conflicts are append-only');
END;
