-- Reviewed handle binding decisions (bead data-processing-ql8, change
-- temporal-handle-binding).  A handle-kind account reference resolves to a
-- stable account only through an operator-gated binding backed by temporal
-- evidence: the account's snapshot history must show the claimed handle on
-- the reference's platform.  The decision ledger is append-only (0029's
-- trigger convention); the live state lives on
-- platform_references.resolved_account_id, which for handle references only
-- this binding ever sets.

CREATE TABLE IF NOT EXISTS handle_binding_decisions (
    handle_binding_decision_id INTEGER PRIMARY KEY,
    platform_reference_id INTEGER NOT NULL
        REFERENCES platform_references(platform_reference_id),
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    decision TEXT NOT NULL CHECK (decision IN ('bound', 'released')),
    evidence_first_observed_at TEXT,
    evidence_last_observed_at TEXT,
    claim_observed_at TEXT,
    note TEXT CHECK (note IS NULL OR length(note) <= 2000),
    decided_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS handle_binding_decisions_reference_idx
    ON handle_binding_decisions(platform_reference_id);

CREATE TRIGGER IF NOT EXISTS handle_binding_decisions_immutable
BEFORE UPDATE ON handle_binding_decisions
BEGIN
    SELECT RAISE(ABORT, 'handle binding decisions are append-only');
END;

CREATE TRIGGER IF NOT EXISTS handle_binding_decisions_no_delete
BEFORE DELETE ON handle_binding_decisions
BEGIN
    SELECT RAISE(ABORT, 'handle binding decisions are append-only');
END;
