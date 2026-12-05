# Tasks: X identity acquisition via FxTwitter

## 1. Client extension

- [x] 1.1 `FxTwitterClient.fetch_profile(handle)` + profile normalizer
      (`AccountMetadata`, full raw retained; 404 tombstone) reusing the
      existing retry loop; tests over fixture payloads.

## 2. Re-enrichment service

- [x] 2.1 `remote_sync/x_enrichment.py`: `enrich_x_accounts` — offline plan
      (unhandled authors, priority order, per-author recent-first fallback,
      cap 3), stable-id verification, `store_raw` + `upsert_account` writes,
      remote-run/request ledger, pacing, budget boundary.
- [x] 2.2 `resolve_x_profile_claims` — route-path exclusion, case-insensitive
      dedupe, profile resolution, account materialization with today's
      snapshot, reciprocal-link extraction (website + description facets)
      with claiming entity, claim-404 = unilateral (no reference/availability
      writes), its own run ledger.
- [x] 2.3 Tests: mismatch skip, fallback within cap, budget stop with full
      counts, idempotent re-run, changed-handle single new snapshot,
      materialization, extraction, route exclusion, no silent binding.

## 3. CLI

- [x] 3.1 `catalog x-enrich posts|claims <catalog> [--max-requests N]
      [--max-claims N] --json` — explicit network authorization in each
      description; wiring tests.

## 4. Gates

- [x] 4.1 Full gates (pytest, ruff, format, ty); reviewer subagent on the
      diff; spec deltas validated.

## 5. Live bounded validation

- [x] 5.1 Run the 100-request re-enrichment batch; measure accounts
      enriched, request efficiency, tombstones, remaining gaps.
- [x] 5.2 Resolve the profile claims (bounded); exercise the two pending
      d-rex candidates honestly (one measured 404); NO confirm.
- [x] 5.3 Re-run lexical + handle-resolution report + account-seeded
      discovery; measure new candidates, ambiguity, corroboration classes.
- [x] 5.4 Reconcile `data-processing-ddw` against the completed workflow
      demonstrations (inventory of scenario-class coverage; close or
      narrow with the mapping recorded).

## 6. Closeout

- [x] 6.1 Report results; corpus-scale execution stays gated on operator
      review. Archive, sync specs, CHANGELOG, epic notes, bead updates,
      commit.
