# Tasks: add-automated-identity-resolution

## 1. Schema and service provenance

- [x] 1.1 Migration 0054: append-only `decision_provenance` side table keyed by (ledger, decision_id) covering all four decision ledgers (replay-safe storage — the repair path rewinds `user_version` and replays the chain, and ledger columns would fail the replay or silently reset policy provenance to operator defaults; `review()` writes all three candidate tables generically)
- [x] 1.2 `MatchReviewService.review()`: accept provenance kwargs (`decision_author`, `policy_version`, `rule_id`, `inputs`), append a `decision_provenance` row for non-operator decisions inside the same transaction; `bind_handle_reference()` likewise; operator paths unchanged
- [x] 1.3 Update backup/doctor schema-version pins to 54; migration applies cleanly to the live catalog (52→54 chain verified on a scratch v52 catalog)

## 2. Evidence materialization (`media_catalog/resolution/evidence.py`)

- [x] 2.1 `alias_agreement` evidence: target account's latest observed handle/display_name vs subject entity's retained names via `strongest_rung`, evidence row naming rung + both raw spellings (detector `resolution-policy`, version `resolution-policy-v1`), idempotent per candidate key + digest
- [x] 2.2 `reciprocal_link` evidence: target account's `account_external_links` resolving to the subject entity's own platform record (recognizer path, same provenance shape)
- [x] 2.3 `temporal_window` evidence: `reference_corroboration` classification (temporal/historical/ambiguous/unilateral + window timestamps) materialized on handle-claim candidates
- [x] 2.4 Unit tests: idempotence (re-run adds no rows), rung + raw-spelling retention, reciprocity resolution to the subject's record

## 3. Policy engine (`media_catalog/resolution/policy.py`)

- [x] 3.1 Rule R1 (declared link + alias agreement + no conflicts + latest-declaration): pure function over candidate + evidence; conflict evaluation factored from `_attribution_confirm_conflicts` plus same-platform competition and corroborating-account ambiguity
- [x] 3.2 Rule R2 (reciprocal corroboration + no conflicts → confirm)
- [x] 3.3 Rule R3 (current-ownership bind: latest-observed-handle equality, single corroborating account; calls `bind_handle_reference` with author=policy)
- [x] 3.4 Rule R4 (historical claim: materialize temporal evidence, abstain from binding — never resolves)
- [x] 3.5 Rule R5 (portfolio overlap: ≥2 shared declared md5s → evidence row only, never standalone acceptance)
- [x] 3.6 Rule unit tests with scratch catalogs, including the regression anchors: murakami_suigun→pixiv 6756759 resolves under R1; d-rex `D_rex_art` NEVER resolves from the dead-handle claim; `d_rex_too` historical alias records under R4; butterchalk's portfolio overlap attaches as evidence without standalone resolution; ambiguous two-account handle never binds under R3

## 4. Run orchestration and CLI (`media_catalog/resolution/report.py`, `cli_commands/resolve.py`)

- [x] 4.1 Run loop: materialize → R3 binds → re-materialize → R1/R2 confirms → R5 evidence; `--max-candidates` bound; idempotent re-runs (confirmed/rejected skipped)
- [x] 4.2 `catalog resolve run --dry-run`: full simulation report (per-rule counts, abstention reasons, representative examples with consumed evidence, conflicts) writing NOTHING; `--apply` gated on `--acknowledge-dry-run <report digest>`; stratified-sample presentation in the report
- [x] 4.3 CLI dispatch tests: dry-run writes no rows; apply requires the digest gate; re-run is a no-op
- [x] 4.4 Review-queue integration: after an apply run, policy-confirmed candidates leave the pending queue; queue pages name policy-settled siblings with rule id; operator reversal path tested end-to-end
- [x] 4.5 Integrated workflow mode `--auto` (evaluate + apply in one run, no per-batch acknowledgement — valid only after the policy's initial operator validation); stale "nothing auto-confirms" user-facing text cut over (review CLI description, dossier pending-claims banner)

## 5. Validation and rollout

- [x] 5.1 Live dry-run over catalog-output/catalog.sqlite3: 816 pending → 223 R1 confirms (all pixiv, exact-rung alias agreement), 4 R3 binds (claim inside observed window), 358 no-rule, 235 temporally unresolved; digest `488f52262af97287`; recorded on bead `data-processing-iuc`
- [x] 5.2 Stratified sample (10 evenly spaced R1 accepts with entity alias lists + all 4 R3 binds with temporal inputs + R1 abstention histogram) presented for operator validation; operator signed off with conditions (R3 window = supporting evidence verified in rule semantics; R4 reframed to temporally unresolved, never classified as rename/dead/squatter); apply executed: 223 confirms + 4 binds, 213 entity memberships across 210 identities, 593 remain pending
- [x] 5.3 Full gates: `uv run pytest` (green, twice — before and after the v2 expansion), `uv run ruff check .`, `uv run ty check src`; CHANGELOG entries (2026-12-13, 2026-12-14); operator guide section; spec sync of the two amended capabilities happens at archive (operator validates the v2 state first)

- [x] 5.4 Operator follow-up directive executed: R2's dead join edge fixed through the discovery ledger (71 live confirms), R5's account arm extended to verified asset md5s, R6 added (current profile + differing-value alias agreement binds temporally-unresolved claims: 87 binds + 80 follow-on confirms); `--auto` integrated mode; applied to the fixpoint through it — pending 816 → 440, 376 policy confirms + 91 policy bindings with provenance; follow-up beads `62s` (x-post hash verification) and `xux` (pixiv work ingestion)

- [x] 5.5 R7 current-profile reciprocal rule (operator follow-up #3) + v4 soundness retraction: the post-apply audit found the reciprocal join admitted SELF-REFERENTIAL profile links (156 of 232 R2 confirms, 97 of 122 R7 binds) — a squatter satisfies that shape as well as the artist. v4 excludes them in the shared query, R2 runs the live query, and the retraction pass reverted exactly the unsound subset with policy provenance (156 confirmations → pending, 97 bindings released); genuine decisions untouched; v4 fixpoint verified. Squatter-shape regression tests for R2 and R7.
