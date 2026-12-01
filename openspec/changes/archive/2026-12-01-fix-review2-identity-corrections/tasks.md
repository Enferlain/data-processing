## 1. Storage and binding guards (prompt fixes)

- [x] 1.1 Migration `0047`: restore `attribution_match_candidates_no_delete` (replay-safe)
- [x] 1.2 Generator `upsert` retains `target_reference_id` for attribution candidates
- [x] 1.3 Tests: DELETE refused on the candidates table (live-verified missing); bind →
      discover-links → release leaves the candidate pending with NO account target and the
      reference retained; confirm after release fails closed on the handle reference;
      re-discovery after release does not resurrect a target

## 2. Temporal window semantics

- [x] 2.1 `handle_resolution.py`: temporal = window containment (first ≤ claim ≤
      claimed-handle last); historical covers acquired-after and abandoned-before
- [x] 2.2 Tests updated: in-window claim → temporal; claim after the handle's last observation
      (rename before claim) → historical; claim before first → historical

## 3. Connecting provenance

- [x] 3.1 `_identity_account_members` fallback selects the connecting confirmed attribution
      candidate (target = this account, subject entity in the same identity)
- [x] 3.2 Tests: account member cites its connecting candidate, never an unrelated entity-pair
      decision in the same identity; no connecting candidate → bounded exclusion

## 4. Post-tag chain

- [x] 4.1 Post branch: post artist tags → tag links → entities (EXPLICIT observed) and their
      confirmed identities' members (CONFIRMED)
- [x] 4.2 Tests: tag-implied entity surfaces as observed target; its identity's members surface
      as confirmed; capability-less entities excluded with reasons

## 5. Verification and close

- [x] 5.1 Full gates: pytest, ruff, format, ty (backup schema pins 46 → 47)
- [x] 5.2 Live: verify the restored trigger on the live catalog (after migration), re-run the
      d-rex report (rename-before-claim rows now historical)
- [x] 5.3 Archive, sync specs, CHANGELOG, close bead buv, commit
