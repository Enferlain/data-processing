## Context

Verified facts (scout + this change's investigation):

- `MatchReviewService.review` (discovery/review.py:16-83) is generic over candidate kinds for the
  state flip and the append-only decision ledger; only `kind == "account"` gets
  `confirm_identity` (85-157: create account from stable-id reference, resolve
  `platform_references.resolved_account_id`, retarget candidate, create identity +
  `identity_accounts` membership with candidate/decision provenance) and
  `rebuild_identity_component` (159-271: union-find recompute from confirmed account edges,
  identity-id reuse, empty-identity cleanup). Attribution candidates get the hollow flip only.
- `identity_accounts` (migrations/0002:85-93) is hard-typed to account candidates — its FK columns
  cannot carry attribution provenance.
- `rebuild_identity_component` seeds and closes over `identity_accounts` only; identity merges
  delete emptied identities (`DELETE FROM identities WHERE NOT EXISTS ...`, 266-271) — an
  `ON DELETE CASCADE` entity-membership row in a merged-away identity would be silently deleted.
  Adding entity members requires the rebuild to see both node types.
- `attribution_match_candidates` (0029:8-28): `target_account_id` OR `target_reference_id`
  (CHECK allows both); the generator sets the account id when the reference already resolves,
  else keeps the reference. `attribution_candidate_decisions` (0029:41-50) is append-only via
  triggers.
- Account-candidate conflicts fail closed with nothing recorded (review.py:141-142, tested
  rollback); the bead asks attribution conflicts to surface append-only.
- `projections/handle_resolution.py` `_CLAIMS_SQL` reads `target_reference_id` — confirmed
  candidates must keep the reference to stay visible as claim provenance.
- Library planning already accepts `attribution:ID` explicit targets (`_attribution_target`,
  e621 `tag:` entities); expansion seeds stay account/post-only.

## Goals / Non-Goals

**Goals:** confirmed attribution relationships participate: stable-id resolution, identity
membership (entities + accounts), conflict detection (recorded, append-only, fail-closed),
reversal with ledger retention, query visibility. Idempotent, consistent with the account path.

**Non-Goals:** attribution members in library `_candidate_choices` sibling enumeration and the
disagreements projection `_confirmed_join` (bead 3ig, the consumer side); attribution-to-
attribution candidate generation (the candidate schema targets accounts; entity-to-entity joins
happen through shared identity membership); temporal handle resolution itself (onu, landed);
auto-confirmation of anything.

## Decisions

### D1: Membership is a new provenance-bearing table, mirrored from `identity_accounts`

Migration `0043` adds `identity_attribution_entities` — `(identity_id, attribution_entity_id,
attribution_candidate_id, decision_id, added_at)`, PK `(identity_id, attribution_entity_id)`,
`UNIQUE (attribution_entity_id)` (one identity per entity, like accounts), FKs to
`attribution_match_candidates`/`attribution_candidate_decisions` for provenance. Additive
`CREATE TABLE IF NOT EXISTS` + indexes; replay-safe (repair flows re-run it as a no-op), the
rebuild pattern is unnecessary for a fresh table.

### D2: Confirmation mirrors `confirm_identity` with one deviation: the reference is retained

`confirm_attribution_identity`: resolve the stable-id reference exactly like the account path
(metadata-empty account `ON CONFLICT DO NOTHING` with `availability='unknown'`, set
`resolved_account_id`), then record `target_account_id` on the candidate **keeping
`target_reference_id`** — the handle-resolution report's claim provenance reads that column, and
the account path's NULL-ing exists to retire the reference, which for attribution claims would
erase the directory-claim evidence. The CHECK constraint permits both set. Find-or-extend the
identity: entity identity or account identity (conflict if both exist and differ — see D4),
else a new identity; insert the entity membership (with candidate/decision provenance) and the
account membership (reference-side provenance NULL — the attribution row carries it;
`ON CONFLICT DO NOTHING` on both).

Handle references: `ValueError` naming the deferral ("handle reference; confirmation requires a
stable account id — the handle-resolution report supplies temporal candidates"), transaction
rolled back, candidate stays pending — the account path's precedent
(review.py:98-99) verbatim in shape.

### D3: The identity rebuild generalizes to mixed components

`rebuild_identity_component` grows a `subject_attribution_id` seed (account path callers
unchanged): involved sets collect accounts AND entities from every touched identity, closure
runs over confirmed account edges (account↔account) and confirmed attribution edges
(entity↔account), union-find recomputes components over both node types, memberships re-insert
per node type with their own edge provenance, emptied identities deleted. Without this, an
account-side merge cascades away entity memberships in the merged-away identity (D-context
finding). Reversal (confirmed → pending/rejected) calls the rebuild with the un-confirmed
candidate's endpoints, exactly like the account path.

Reversal removes membership only. The account created from the reference and the reference
resolution are retained facts (matching account-candidate reversal, which deletes no accounts
and un-resolves nothing); the decision ledger is append-only and keeps everything.

### D4: Conflicts are recorded append-only, then fail closed

Pre-transaction check in `review` for same-identity attribution confirms; two kinds:
`rejected_same_identity` — a rejected decision on a *different* candidate pairing the same
entity with the same account or reference; `conflicting_stable_id` — the entity and the target
account already hold memberships in different identities. On detection: a short dedicated
transaction inserts `attribution_identity_conflicts` rows (`(attribution_candidate_id,
conflict_kind, detail ≤ 1000, created_at)`, append-only triggers mirroring the decisions
tables), commits, then the confirm fails with the conflict named — detected, reported, recorded,
and nothing confirmed. The same-candidate case never conflicts (re-reviewing a rejected
candidate is the normal reversal-of-rejection flow). In-transaction safety re-check on the
identity conflict guards the race.

### D5: Query surfaces stay minimal

`review` returns `identity_id` for attribution confirms (account parity). `match-show`
(`DiscoveryQueries.candidate`) gains an `identity` block for attribution candidates — the
identity's account and entity members — when a membership exists. The `matches` listing, as-of
state snapshots, and the handle-resolution claims already surface confirmed attribution
candidates through existing machinery.

## Risks

- Two sequential transactions on the conflict path (record, then raise) — the record commits
  before the failure; acceptable (the conflict is evidence of an attempted confirm, and the
  raise prevents the hollow confirm).
- Mixed-node rebuild touches the well-tested account path; account-only behavior is byte-identical
  (same queries when no entity members exist), pinned by the existing suite plus new mixed
  tests.
- The `x.com/i` junk lead (live) targets a reference no account will ever claim; it can never
  confirm — no special handling.
