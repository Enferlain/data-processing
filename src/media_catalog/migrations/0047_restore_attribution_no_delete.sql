-- Restore the attribution candidates storage guard (bead
-- data-processing-buv, operator review round 2 finding 5).  Migration 0046
-- rebuilt attribution_match_candidates for entity targets but dropped the
-- table's 0029 no-delete trigger with it and did not restore it — verified
-- missing on the live catalog (only the reference-kind triggers survived).
-- CREATE TRIGGER IF NOT EXISTS is replay-safe: a repair-flow schema rewind
-- replays this as a no-op once present, and 0029's own definition is
-- idempotent for fresh catalogs.

CREATE TRIGGER IF NOT EXISTS attribution_match_candidates_no_delete
BEFORE DELETE ON attribution_match_candidates
BEGIN
    SELECT RAISE(ABORT, 'attribution match candidates cannot be deleted');
END;
