## 1. Schema

- [x] 1.1 Migration `0046`: `target_attribution_id` column, CHECK and trigger rebuild
      (replay-safe)
- [x] 1.2 Test: CHECK accepts entity targets; trigger enforces artist-object-kind for entity
      reference targets

## 2. Generation

- [x] 2.1 Generator branch: attribution subject + artist stable-id reference → entity-targeted
      candidate (resolved or reference-retained); self-targets skip
- [x] 2.2 Tests: e621 entity's directory URL listing a danbooru artist record candidates;
      unresolved reference rides the reference path; self-target no-op; account-target
      candidates unchanged

## 3. Review, conflicts, reversal

- [x] 3.1 `confirm_attribution_identity` entity-target path (both memberships, no account);
      conflict detection entity-pair rejected prior + cross-identity; rebuild entity-entity
      edges
- [x] 3.2 Tests: confirm joins two entities into one identity directly (no account exists);
      cross-identity conflict records and fails closed; rejected-pair conflict; reversal
      empties the identity retaining the ledger; mixed account+entity component after an
      entity-entity confirm
- [x] 3.3 `match-show` reports entity members for entity-targeted candidates

## 4. Verification and close

- [x] 4.1 Full gates: pytest, ruff, format, ty
- [x] 4.2 Live: the yaa-promoted entities' URLs flow through the link pass — check for
      artist-kind references on the live catalog (no e621/danbooru cross-listing exists yet
      in the promoted URLs; the machinery is test-verified)
- [x] 4.3 Archive, sync specs, CHANGELOG, close bead eiw, commit
