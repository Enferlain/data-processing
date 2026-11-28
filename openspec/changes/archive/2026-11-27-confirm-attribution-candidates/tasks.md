## 1. Schema

- [x] 1.1 Migration `0043`: `identity_attribution_entities` (identity, entity, candidate,
      decision, added_at; PK + UNIQUE(entity); FKs) and `attribution_identity_conflicts`
      (candidate, conflict_kind, detail, created_at; append-only triggers) — additive,
      replay-safe
- [x] 1.2 Test: both tables' append-only triggers reject UPDATE/DELETE

## 2. Confirmation

- [x] 2.1 `confirm_attribution_identity` in `MatchReviewService`: stable-id resolution
      (metadata-empty account, reference resolved, candidate gains `target_account_id`,
      reference retained), find-or-extend identity, entity membership with candidate+decision
      provenance, account membership
- [x] 2.2 Handle-reference confirm defers: fail-closed `ValueError` naming the
      handle-resolution path, nothing recorded, candidate stays pending
- [x] 2.3 `review` returns `identity_id` for attribution confirms
- [x] 2.4 Tests: full stable-id confirm (account created `availability='unknown'`, reference
      resolved, membership + provenance); confirm when the account already exists; second
      entity to the same account joins the same identity (direct entity membership, account a
      member not a bridge); handle deferral rollback

## 3. Conflicts

- [x] 3.1 Pre-transaction conflict detection (`rejected_same_identity` on a different candidate
      for the same pair; `conflicting_stable_id` across different identities) with append-only
      recording in a short transaction, then fail-closed raise naming the conflict
- [x] 3.2 Tests: both conflict kinds raise, record rows, and leave the candidate pending with
      no decision; same-candidate re-review after rejection does NOT conflict (normal
      reversal-of-rejection)

## 4. Reversal and mixed rebuild

- [x] 4.1 `rebuild_identity_component` generalizes to mixed account/entity components (entity
      seed, both edge types in closure and union-find, per-type membership re-insert, empty
      identity cleanup); account-path callers unchanged
- [x] 4.2 Attribution reversal (confirmed → pending/rejected) triggers the rebuild; account
      creation and reference resolution retained as facts; decisions retained
- [x] 4.3 Tests: un-confirm removes entity + only-thereby-membered account membership and
      empties the identity; un-confirm with remaining edges keeps the residual component;
      mixed account+entity merge (account-candidate confirm across an entity-membered identity)
      never orphans entity memberships; account-only reversals unchanged (existing suite)

## 5. Query surfaces and eligibility

- [x] 5.1 `match-show` for attribution candidates includes the `identity` block (account and
      entity members) when membered
- [x] 5.2 Test: confirmed candidate visible in `match-show` with identity; handle-resolution
      claims still show the confirmed candidate (reference retained)
- [x] 5.3 Test: after confirmation, the entity is an eligible explicit library-expansion
      target (plan executable)

## 6. Verification and close

- [x] 6.1 Full gates: `uv run pytest`, `uv run ruff check .`, `uv run ruff format` (changed
      files), `uv run ty check src`
- [x] 6.2 Live: confirm-attempt d-rex's pending handle-reference candidate via the Python API —
      expect the deferral diagnostic, candidate stays pending, no decision rows; catalog
      unchanged
- [x] 6.3 Record findings on the epic, archive the change, sync spec deltas, CHANGELOG entry,
      close bead, commit
