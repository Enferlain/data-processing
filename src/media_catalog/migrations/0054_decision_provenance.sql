-- Machine-decision provenance (operator directive 2026-12-13, the
-- automated identity-resolution policy): a policy-made decision is
-- explicitly distinguishable from an operator decision and carries its
-- supporting evidence (policy version, rule id, observed inputs).
--
-- Storage is an append-only SIDE TABLE, not columns on the decision
-- ledgers.  Why: the repair path rewinds user_version and replays the
-- migration chain (0025/0026/0027/0048 rebuild pattern), and a ledger
-- rebuild copy can only select statically-named columns — plain
-- ALTER TABLE ADD COLUMN fails the replay outright ("duplicate column"),
-- while the rebuild copy either can't read the added columns (first
-- apply) or must reset them to defaults (replay).  Resetting
-- decision_author/policy_version/rule_id/inputs_json to defaults would
-- silently relabel policy decisions as operator decisions and destroy
-- their evidence the first time a repair replays over a live apply —
-- the one outcome this change exists to make impossible.  A side table
-- keyed by (ledger, decision_id) needs no rebuild: CREATE TABLE IF NOT
-- EXISTS is replay-safe forever, the four ledgers keep their original
-- shapes, and provenance rows are append-only exactly like the
-- decisions they describe.
--
-- Rows exist only for non-operator decisions: the ledger row itself is
-- the operator record (every decision recorded before this change was
-- operator-made, and absent provenance means operator), so policy rows
-- are the exceptional, provenance-carrying ones.

CREATE TABLE IF NOT EXISTS decision_provenance (
    decision_provenance_id INTEGER PRIMARY KEY,
    ledger TEXT NOT NULL CHECK (ledger IN (
        'attribution_candidate_decisions',
        'account_candidate_decisions',
        'post_candidate_decisions',
        'handle_binding_decisions'
    )),
    decision_id INTEGER NOT NULL,
    decision_author TEXT NOT NULL CHECK (decision_author IN ('operator', 'policy')),
    policy_version TEXT CHECK (policy_version IS NULL OR length(policy_version) <= 100),
    rule_id TEXT CHECK (rule_id IS NULL OR length(rule_id) <= 100),
    inputs_json TEXT CHECK (inputs_json IS NULL OR length(inputs_json) <= 20000),
    recorded_at TEXT NOT NULL,
    UNIQUE (ledger, decision_id)
);

CREATE INDEX IF NOT EXISTS decision_provenance_ledger_idx
    ON decision_provenance(ledger, decision_id);

CREATE TRIGGER IF NOT EXISTS decision_provenance_immutable
BEFORE UPDATE ON decision_provenance
BEGIN
    SELECT RAISE(ABORT, 'decision provenance rows are append-only');
END;

CREATE TRIGGER IF NOT EXISTS decision_provenance_no_delete
BEFORE DELETE ON decision_provenance
BEGIN
    SELECT RAISE(ABORT, 'decision provenance rows cannot be deleted');
END;
