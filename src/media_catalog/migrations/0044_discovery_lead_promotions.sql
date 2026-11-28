-- Artist lead promotion provenance (bead data-processing-yaa, change
-- promote-artist-leads).  discovery_artist_leads (0033) recorded
-- identifier-index hits as session-scoped leads "for operator inspection,
-- later artist search" — write-only ever since.  Promotion turns a lead into
-- a retained attribution entity via one bounded FETCH_ATTRIBUTION run; this
-- association is the explicit link in the provenance chain: the lead (with
-- its session and index snapshot revision), the promotion's remote run
-- (requests, adapter identity, budgets), and the resulting entity.  One
-- promotion per lead; (provider, artist id) pair idempotence is the
-- service's skip rule, this table's evidence.

CREATE TABLE IF NOT EXISTS discovery_lead_promotions (
    discovery_lead_promotion_id INTEGER PRIMARY KEY,
    discovery_artist_lead_id INTEGER NOT NULL
        REFERENCES discovery_artist_leads(discovery_artist_lead_id) ON DELETE CASCADE,
    remote_run_id INTEGER NOT NULL REFERENCES remote_runs(remote_run_id),
    attribution_entity_id INTEGER REFERENCES attribution_entities(attribution_entity_id),
    status TEXT NOT NULL CHECK (status IN ('promoted', 'failed')),
    reason TEXT CHECK (reason IS NULL OR length(reason) <= 1000),
    promoted_at TEXT NOT NULL,
    UNIQUE (discovery_artist_lead_id)
);

CREATE INDEX IF NOT EXISTS discovery_lead_promotions_run_idx
    ON discovery_lead_promotions(remote_run_id);

CREATE INDEX IF NOT EXISTS discovery_lead_promotions_entity_idx
    ON discovery_lead_promotions(attribution_entity_id);

-- Promotion runs carry their own origin kind (0014's pattern): the
-- vocabulary trigger is replaced with the extended list.  The origin
-- reference is the 64-hex digest over the lead's identity tuple; the
-- human-readable chain runs through the association table.
DROP TRIGGER IF EXISTS remote_runs_origin_kind_vocabulary;

CREATE TRIGGER remote_runs_origin_kind_vocabulary
BEFORE INSERT ON remote_runs
WHEN NEW.origin_kind IS NOT NULL
  AND NEW.origin_kind NOT IN ('library_expansion', 'reprocess', 'artist_lead_promotion')
BEGIN
    SELECT RAISE(ABORT, 'unsupported remote run origin kind');
END;
