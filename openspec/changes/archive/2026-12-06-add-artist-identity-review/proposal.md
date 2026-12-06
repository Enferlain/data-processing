# Proposal

## Why

The X population acquisition (epic `data-processing-29i`) completed with **818
pending artist-identity propositions** and a review path that is one candidate
at a time (`match-show` → `match-review` on the CLI). At that scale a
sequential drain is infeasible, and the operator directed a prioritized,
artist-grouped review workflow delivered through the existing localhost
application rather than a CLI-only surface — so the queue can be worked in
concentrated artist batches instead of row-by-row.

## What Changes

- **A shared review-queue projection** (report-only, no review logic): groups
  pending attribution candidates into underlying propositions, groups
  propositions by artist, classifies each proposition's evidence (unilateral
  directory claim, account self-claim, lexical agreement, portfolio overlap),
  surfaces conflicts and redundancy (cross-platform bridge vs same-platform
  competition, confirmed-identity merge conflicts, handle-reuse temporal
  uncertainty, restated candidate rows), and orders a representative
  high-confidence set ahead of the long tail.
- **A CLI surface** (`catalog review queue`) that renders the same projection
  for terminal/JSON consumption.
- **An artist identity review mode in the existing localhost application**
  (`catalog review ui`): artist-grouped candidate navigation, side-by-side
  provider profiles (entity names/aliases vs account metadata), representative
  shared artworks, existing confirmed-identity membership, evidence provenance
  with temporal uncertainty and conflict flags, composed artist dossier access,
  and confirm/reject/defer actions — all routed through the EXISTING
  `MatchReviewService` review contracts. Keyboard shortcuts for candidate
  navigation and decisions.
- Work-identity pair labeling is untouched: separate queue, separate routes,
  separate decision ledgers. Artist-identity decisions land in the existing
  candidate-decision and identity-membership tables exactly as CLI review
  does. No review logic is duplicated in the frontend — the browser only
  sends intents; the server calls the same domain service the CLI calls.

## Capabilities

### New Capabilities

- `artist-identity-review-queue`: the shared read-only review-queue
  projection — proposition grouping, artist grouping, evidence
  classification, conflict/redundancy/temporal-uncertainty surfacing, and
  representative-set ordering — with the contract that the CLI and the
  browser interface consume the same projection output.
- `artist-identity-review-ui`: the browser-based artist identity review mode
  of the localhost application — navigation, side-by-side profile panels,
  shared artworks, identity membership, dossier access, keyboard shortcuts,
  and decision actions delegated to the existing review contracts, kept
  separate from work-identity pair labeling.

### Modified Capabilities

None. `cross-platform-match-review` requirements are unchanged — this change
consumes those contracts; `labeling` (pair labeling) is untouched.

## Impact

- New `media_catalog/projections/review_queue.py` (projection) and
  `media_catalog/labeling/identity_review.py` (browser mode state/render),
  reusing the existing labeling server infrastructure (`server.py` handler
  pattern, media routes, render approach) and domain services
  (`MatchReviewService`, `build_artist_dossier`, `handle_resolution`).
- New CLI command group `catalog review` (`queue`, `ui`) in
  `cli_commands/maintenance.py` (or a sibling module following the existing
  registration pattern).
- No schema migrations; no changes to `MatchReviewService`,
  `attribution_candidate_decisions`, or identity membership semantics.
- Tests: projection grouping/classification/flagging, CLI dispatch, server
  routes (GET pages, POST decisions through the real service against a real
  catalog), keyboard shortcut presence in rendered pages.
