# Proposal: add-automated-identity-resolution

## Why

Entity resolution is the catalog's purpose, not a manual workflow. The original
requirement set (`docs/plans/raw_requirements.md`) demands items "matched against
sources from other databases"; the research base (`docs/research/Abstention-First
Entity Resolution.md`) prescribes a calibrated three-tier gate — auto-merge at
calibrated high confidence, clerical review in the middle band, auto-non-match
below — with abstention as the *middle tier*, not the whole policy. The
implementation built the evidence layer, the calibrated scoring, and the review
queue, but never the resolution gate: component-level safeguards ("no lead is
silently promoted", "lookup results never auto-confirm") hardened into
system-wide automation bans ("never automatically confirm, resolve, or create
any identity" — `cross-platform-match-review/spec.md:348`), leaving 816
well-evidenced propositions pending on six manually confirmed identities.

The murakami_suigun → pixiv 6756759 case is the canonical symptom: the provider
artist record declares the profile link, acquisition materialized the account
under its stable id, the observed handle and display name match two of the
entity's five aliases, and no conflict exists — yet the proposition waits for a
click, and the decision ledger has no mechanism that could record a
policy-made decision at all.

## What Changes

- **Resolution policy** (`resolution-policy-v2`, rules R1–R6): conservative, explainable
  acceptance rules over evidence COMBINATIONS (declared link + independent
  alias agreement + no conflicts; reciprocal link corroboration;
  current-handle ownership bind; current-profile bind for
  temporally-unresolved claims), with temporal ownership semantics
  distinguishing current from historical handle claims, and conflicts
  always gating.
- **Evidence materialization**: acquired profile metadata (alias agreement),
  reciprocal profile links, and temporal windows become machine-consumable
  evidence rows on the candidates they support — collected today, used by
  nothing.
- **Machine decision provenance** (migration 0054): an append-only
  `decision_provenance` side table keyed by (ledger, decision_id) carries
  author (`operator` | `policy`), policy version, rule id, and inputs for
  non-operator decisions (the ledger row itself is the operator record);
  machine decisions write through the SAME confirm/bind machinery (identities,
  membership, component rebuild) so downstream functionality is unchanged;
  operator decisions deterministically outrank machine ones by existing
  append-only replay.
- **Workflow**: `catalog resolve run [--dry-run|--apply|--auto]` — evidence
  materialization + rule evaluation + machine decisions in one command,
  runnable after any acquisition pass; dry-run produces the auditable
  simulation report (counts per rule, examples, conflict abstentions, sampled
  evidence) required before bulk application.
- **Spec amendments**: the "never automatically" clauses in
  `cross-platform-match-review` and `artist-identity-review-queue` are
  superseded — the calibrated selective gate the research prescribed becomes
  the contract, with human review reserved for ambiguous, contradictory, or
  insufficiently supported cases.

## Capabilities

### New capability: `automated-identity-resolution`

The resolution policy, its evidence requirements, rule definitions, temporal
ownership semantics, machine-decision provenance, dry-run validation, and
downstream equivalence with operator decisions.

### Modified capabilities

- `cross-platform-match-review` — "never automatically confirm, resolve, or
  create any identity" becomes "the automated resolution policy may confirm
  when its rules' evidence combinations hold; machine decisions are recorded
  with provenance and are reversible; review is reserved for what the policy
  abstains on".
- `artist-identity-review-queue` — the queue is the ABSTENTION surface: what
  the policy declined to resolve, plus operator review of machine decisions.

## Impact

- Affected specs: `cross-platform-match-review`, `artist-identity-review-queue`,
  new `automated-identity-resolution`.
- Migrations: 0054 (append-only `decision_provenance` side table for all
  four decision ledgers — replay-safe storage: repairs rewind `user_version`
  and replay the migration chain, and ledger columns would fail that replay
  or silently reset to operator defaults).
- Code: `discovery/review.py` (provenance kwargs),
  new `resolution/` module (evidence materialization, policy engine, report),
  new `resolve` CLI family, backup pins 53 → 54.
- Regression anchors: murakami_suigun (rule R1 accept), butterchalk
  (portfolio overlap as supporting evidence), d-rex (historical handle claim
  records but never resolves; dead-handle claims never recorded false).
- Risks: false merges are the costly error (the research's whole thesis);
  mitigations are the combination-based rules (no bare score thresholds),
  conflict gates that fail closed, dry-run validation with a stratified
  sample before bulk application, and append-only reversibility.
