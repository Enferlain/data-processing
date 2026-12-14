# Design: add-automated-identity-resolution

## Context

The audit (docs/plans/automated-resolution.md §1–2) established: one confirm chokepoint (`MatchReviewService.review()`) with fail-closed conflict gates and optimistic concurrency; one bind chokepoint (`bind_handle_reference`) with the canonical temporal-window policy; a uniform evidence model (`match_evidence` + `{kind}_candidate_evidence`, detector+version provenance on every row); a lexical ladder (exact → NFKC → separator → compact) reusable for alias agreement; decision ledgers with NO author/policy columns; and signals collected but unused (acquired profile metadata, reciprocal links, temporal windows, portfolio md5 overlap). The research base prescribes a calibrated selective gate; the policy below is its conservative rule-based form.

## Goals / Non-Goals

Goals:

- Machine resolution of well-supported identity candidates through the EXISTING confirm/bind machinery (no parallel write path, no provisional state).
- Explainable rules over evidence combinations; every decision carries rule id + inputs.
- Temporal ownership semantics for handle claims (current vs historical), fail-closed conflicts, dry-run validation before any bulk apply.
- Human review reserved for abstentions, conflicts, and operator reversals — with operator precedence deterministic.

Non-Goals:

- Score thresholds as acceptance (score stays display/ordering-only).
- Automated post/work authorship or work-relation verdicts (out of scope; pair-label autoconfirm for identical md5s stays as-is).
- Provider acquisition changes, new evidence channels beyond materializing what is already collected.
- EM/posterior or ML-based gating (triage-rejected; rules are deterministic and auditable).

## Decisions

### D1 — Reuse `review()` and `bind_handle_reference()` verbatim, extended with provenance kwargs

The policy engine calls `MatchReviewService.review(match_ref, "confirmed", ..., author="policy", policy_version=..., rule_id=..., inputs=...)`. Provenance lives in an append-only `decision_provenance` side table keyed by `(ledger, decision_id)`: a row exists only for non-operator decisions — the ledger row itself is the operator record, so policy decisions are the exceptional, provenance-carrying ones. Identity membership, component rebuild, reversal, and downstream functionality are thereby identical for machine and operator decisions. The side table — not columns on the ledgers — is a replay-safety requirement: the repair path rewinds `user_version` and replays the migration chain, `ALTER TABLE ADD COLUMN` fails that replay ("duplicate column"), and the 0025/0026/0027/0048 rebuild copy would reset added columns to defaults — silently relabeling policy decisions as operator and destroying their evidence after the first live apply. `CREATE TABLE IF NOT EXISTS` is replay-safe forever.

### D2 — Policy engine lives in `media_catalog/resolution/`

New module, three parts:

- `evidence.py` — materialization: `alias_agreement` (account snapshot handle/display vs entity names via `strongest_rung`), `reciprocal_link` (the target's retained links resolving to the subject's own platform record, joined through the DISCOVERY LEDGER — `link_observations` with `subject_account_id`; the profile-acquisition channel's `account_external_links` rows carry `provider-metadata-v1` canonicalization and never get reference rows), `temporal_window` (reference_corroboration classification snapshot). Evidence rows land through the existing `match_evidence` + join tables with detector `resolution-policy` and the policy version — the same provenance shape every other detector uses. Idempotence via the candidate key + digest.
- `policy.py` — rules R1–R5 (see below), each a pure function over (candidate row, evidence rows, context queries) returning `Accept(inputs) | Abstain(reason, detail) | Bind(...)`. Conflict evaluation reuses the same SQL as `_attribution_confirm_conflicts` (factored, not duplicated) plus same-platform-competition and ambiguity checks from the queue projection.
- `report.py` — dry-run/apply run reports: per-rule counts, abstention reasons, examples with evidence, conflicts.

### D3 — Rule set v4 (`resolution-policy-v4`)

- **R1 declared-link+alias**: `official_link` on candidate AND target account materialized with an observed snapshot AND INDEPENDENT alias agreement (differing value when the candidate's reference restates the claimed handle — the circularity guard) AND no conflicts AND declaration is the entity's latest for that URL family → confirm identity.
- **R2 reciprocal corroboration**: `reciprocal_link` evidence (target profile links back to the subject's platform record) AND no conflicts → confirm identity. Outranks lexical; does not require alias agreement.
- **R3 current-ownership bind**: claimed handle == account's latest observed handle (case-insensitive) AND claim time INSIDE the account's observed handle window AND exactly one corroborating account, no ambiguity → bind via `bind_handle_reference` with author=policy; retargeted candidates re-evaluate next run. The window is supporting evidence, never proof of uninterrupted ownership.
- **R4 historical claim**: corroboration exists but only outside the claim window → materialize temporal-window evidence, abstain from binding; the claim stays TEMPORALLY UNRESOLVED — never classified as a demonstrated rename, dead account, or squatter (a dead handle is not proof a claim was false).
- **R5 portfolio overlap**: ≥2 shared md5s (declared provider md5s or file-verified asset md5s — x posts declare none) between entity-attributed works and target-platform posts → evidence only, never standalone acceptance (mirror aggregators make account-level attribution ambiguous).
- **R6 current-profile bind (v2)**: for a temporally-unresolved claim — exactly one account in history, latest handle == claim, current display name is a DIFFERING value matching a retained entity name at exact/NFKC rung, conflicts gate → bind; retargeted candidates re-evaluate next run. Resolves claims whose observed windows opened after the claim time because platform acquisition is young.

- **R7 current-profile reciprocal bind (v3)**: the temporally-unresolved shape corroborated by a RECIPROCAL declaration instead of a display-name match — the account's retained links (joined through the discovery ledger, the same `account_reciprocal_reference` the R2 materializer uses) resolve to one of the artist's own claimed platform records. Strictly more evidence than R2's confirm (current handle ownership + reciprocal), applied to the bind shape; fires where display names are annotated past rung reach ('name | commissions open'). The v3 application bound 122 claims; the v4 audit showed 97 of them rested on SELF-REFERENTIAL profile links (excluded since — see the retraction note in docs/plans/automated-resolution.md §6); 25 genuine bindings stand.

Regression anchors: murakami_suigun→pixiv 6756759 (R1); butterchalk (R5 as supporting); d-rex (`d_rex_too` alias bridge = R4-recorded; `D_rex_art` must never resolve from the dead-handle claim alone).

### D4 — Ordering, precedence, and re-runs

A run materializes evidence, then evaluates every rule over the ORIGINAL pending population (digest stability: binds never change what the same run confirms; retargeted candidates re-evaluate NEXT run), then reports; apply writes binds first, then confirms (bounded). Idempotence: candidates already `confirmed`/`rejected` are skipped; rejected pairs fail closed via conflict gates. Operator precedence is the existing replay: a later operator decision row wins; `rebuild_identity_component` recomputes membership; machine rows are never mutated. Per-run `--max-candidates` bound; `--dry-run` writes no decisions; `--apply` requires `--acknowledge-dry-run <digest>` binding the apply to the operator-validated decision shape; `--auto` (post-initial-validation integrated mode) applies within the run without a per-batch acknowledgement.

### D5 — CLI and workflow wiring

New `resolve` command family (`catalog resolve run [--dry-run|--apply|--auto] [--max-candidates N]`), mirroring the maintenance family pattern. Post-acquisition wiring: the resolve run is explicitly invocable (operator-gated quota unchanged — it costs no network), and the review queue refresh after it reflects policy resolutions. No auto-invocation inside acquisition passes: resolve runs after acquisition completes, as its own bounded command; the integrated `--auto` mode is for routine post-acquisition runs after the policy's initial operator validation.

## Risks / Trade-offs

- **False merges remain the costly error**: mitigated by combination rules (not scores), fail-closed conflicts, dry-run stratified validation, and append-only reversibility with operator precedence.
- **Materialized evidence could double-count in scoring**: alias/reciprocal/temporal evidence joins the ledger with its own kinds; the scoring family map treats unmapped kinds at factor 1.0, and R-rule inputs are read directly, not via score.
- **Spec supersession**: two capability specs' "never automatically" clauses are amended by this change (delta specs included); the apply workflow syncs them at archive.

## Migration Notes

Migration 0054 only: the append-only `decision_provenance` side table (all four decision ledgers write through `review()`/`bind_handle_reference()`); backup/doctor pins 53 → 54. No ledger shape changes; no table rebuilds; no data backfill (every decision recorded to date is operator-made, and absent provenance means operator).
