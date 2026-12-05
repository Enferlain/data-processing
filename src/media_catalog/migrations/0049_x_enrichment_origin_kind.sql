-- X enrichment runs carry their own origin kind (0044's pattern, bead
-- data-processing-57g): the vocabulary trigger is replaced with the
-- extended list.  The origin reference is the 64-hex digest over the
-- enriched account's identity, so every fetch run in the pass traces back
-- to the account it was planned for.

DROP TRIGGER IF EXISTS remote_runs_origin_kind_vocabulary;

CREATE TRIGGER remote_runs_origin_kind_vocabulary
BEFORE INSERT ON remote_runs
WHEN NEW.origin_kind IS NOT NULL
  AND NEW.origin_kind NOT IN (
      'library_expansion', 'reprocess', 'artist_lead_promotion', 'x_enrichment'
  )
BEGIN
    SELECT RAISE(ABORT, 'unsupported remote run origin kind');
END;
