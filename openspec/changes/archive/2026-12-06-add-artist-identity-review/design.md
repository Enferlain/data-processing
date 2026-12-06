# Design

## Context

The review path today is per-candidate CLI (`match-show` → `match-review`),
and the only browser surface is the pair-labeling app
(`media_catalog/labeling/`: `server.py` stdlib HTTP handler, `state.py`
session facade, `queue.py` pair assembly, `render.py` pure-string HTML with
inline CSS/JS and keyboard hotkeys, `media.py` local+remote media
resolution). Artist-identity decisions already have full domain contracts in
`MatchReviewService.review` (`discovery/review.py`): append-only decision
ledger, optimistic concurrency via `evidence_generation`/`review_revision`,
fail-closed attribution conflicts, identity membership on confirm, membership
rebuild on reversal. Supporting read-only projections exist:
`handle_resolution` (temporal corroboration), `build_artist_dossier`
(composed dossier). The queue state after full acquisition (measured
2026-12-05): 818 pending propositions, 53 temporal-uncertainty flags, 2
cross-platform bridges, artist-concentrated (six artists own 74).

## Goals / Non-Goals

Goals: one shared queue projection consumed by both surfaces; the browser mode
reuses the labeling app's server/render/media infrastructure and calls the
existing review service as its only write path; work-identity pair labeling
untouched.

Non-Goals: no new decision semantics, no schema changes, no auto-confirmation
of any kind, no new frontend framework (server-rendered strings like the
existing app), no queue persistence between sessions (rebuilt from the
catalog at session start).

## Decisions

### D1: The projection is a report-only module returning a hierarchical result

`media_catalog/projections/review_queue.py`,
`build_review_queue(connection, *, state="pending") -> dict`. Unlike the
flat `ProjectionResult` rows of `handle_resolution`, the queue is
hierarchical (artist groups → propositions → evidence), so the result is a
plain dict: `{"artists": [{key, label, identity_ids, entities,
proposition_count, propositions: [...]}], "totals": {...}}`. Each proposition
carries: consolidated candidate rows (match_refs + generation/revision for the
decision path), target presentation (account metadata / claimed handle /
entity profile), evidence classification (claim-source kinds, independent
directions, restated sources), flags (merge conflict, same-platform
competition, cross-platform bridge, temporal uncertainty), ranking inputs, and
bounded representative post ids per side. Report-only: no decision, binding,
or state writes — mirroring the projections-module convention.

Alternatives: a `DiscoveryService` method (mixes a report surface into the
write-path facade — rejected); CLI-local grouping (blocks the "same
projection" contract — rejected).

### D2: Artist group key is the confirmed identity when one exists

Group key: the subject entity's confirmed identity if it is a member (all of
d-rex's entities group under identity 1), else the subject entity itself. The
group label shows identity members and per-entity propositions. This is what
makes "review by artist" real for confirmed artists instead of fragmenting
across their provider entities.

### D3: One command group, two surfaces: `catalog review queue` / `catalog review ui`

`queue` prints the projection as JSON (sorted by the projection's ordering)
with `--artist`/`--limit` filters. `ui` serves the browser mode. Both call
`build_review_queue` — identical grouping/ordering by construction; neither
re-sorts. Subcommand shape follows the repo convention (`x-enrich posts`,
`lexical run`).

Alternative: extending `catalog label` with a mode flag — rejected: the pair
labeler's state, queue, and routes are pair-shaped; forking them all behind a
flag risks exactly the cross-contamination the separation requirement
prohibits, and the two workflows have different launch needs.

### D4: The identity review mode is a sibling module on the same server pattern

New `media_catalog/labeling/identity_review.py`:
`IdentityReviewState` (holds the projection result, cursor, navigation,
per-page data assembly) plus rendering, following `state.py`'s facade
discipline. `server.py` gains `create_identity_review_server(catalog,
media_root, port)` reusing the existing handler class pattern: the `/media/`
and `/remote-media/` routes are shared verbatim (artwork previews resolve
through the same bounded paths as pair labeling), `/` renders the current
proposition, `/queue.json` exposes the projection, POST `/decide` records
through `MatchReviewService`, `/dossier` renders the composed dossier for the
current subject. No route namespace is shared with pair labeling beyond the
media routes, which only read.

### D5: A proposition decision applies to every consolidated candidate row through the service

One button = one reviewed proposition. The POST carries the proposition's
candidate rows with their loaded `evidence_generation`/`review_revision`; the
server calls `MatchReviewService.review` once per row with the expected
generation/revision (the service's own concurrency check is the enforcement —
no new logic). Per-row results are returned; on any row failure the error
surfaces with the failing row and the remaining rows are skipped (the ledger
stays per-row truthful; re-submitting decides only the remainder). Confirm on
an entity↔account row joins identity and on an entity↔reference row resolves
the reference — both are existing contract semantics; the UI adds none.

### D6: Temporal uncertainty is computed for the queue's handles only

The full-platform `handle_resolution` build measured ~102s on the live
catalog — acceptable once, wrong per page. The projection computes corroboration
only for the distinct claimed handles appearing in the queue's propositions,
using the same subquery shapes as `handle_resolution` (first observation of
the handle on the platform, claim observation time from `link_observations`),
then classifies: temporal (held at claim time), historical (acquired after —
temporal-uncertainty flag), unilateral (no corroboration — also uncertainty
where a directory claim exists). Cost is bounded by queue handles, not
platform size.

### D7: Representative artworks come from the projection, filtered at render

The projection attaches up to N (4) most-recent post ids for the subject
(entity's attributed works' posts) and the target (account's authored posts);
shared works (cross-platform matched works linking both) are listed first
when present. The UI filters to media-usable entries at render time using the
existing `labeling.media`/`queue` resolution helpers (the projection does no
filesystem IO), then displays through the existing media routes. No pair is
enqueued or labeled anywhere in this path.

### D8: Keyboard shortcuts mirror the pair app's mechanics with distinct keys

Server-rendered buttons with key hints and a JS keydown handler, exactly like
`render.py`'s verdict bar. Keys: `j`/`k` (or arrows) next/previous
proposition, `c` confirm, `x` reject, `d` defer (records `pending`), `o`
dossier. Letters instead of the pair app's number keys keep the two modes
muscle-memory distinct.

### D9: Dossier access is a server-rendered page

`/dossier` calls `build_artist_dossier(database, entry)` for the current
subject and renders it in the app's style with a link back to the proposition.
No client-side composition — consistent with the pure-string rendering
approach and the "no review logic in the frontend" constraint.

## Risks / Trade-offs

- [Queue build cost on 818 propositions] → Corroboration is computed per
  involved handle (D6) and the projection is built once per session start and
  refreshed after decisions, not per page render; measured full-queue grouping
  with unbounded corroboration was ~13s — the targeted variant is strictly
  cheaper.
- [Multi-row proposition partially decided on concurrency failure] → Per-row
  service calls with per-row results; the failure names the row, the remainder
  is re-submittable; the ledger never lies about which rows were decided.
- [Artwork previews could pull remote media for pages the operator skips
  past] → Bounded N per side, rendered only for the current proposition, and
  the existing remote-media route's bounded-fetch semantics apply unchanged
  (same exposure as pair labeling, which the operator already runs).
- [Projection/contracts drift] → The projection is read-only and the service
  is the only writer; a contract change that alters candidate shape shows up
  as a projection test failure (fixtures pin grouping/flags), not silent
  drift.

## Migration Plan

New modules and CLI commands only; no schema migrations, no backfills, no
behavior change to existing surfaces. Rollback is removing the command group
and modules; the decision ledger is unaffected because every write goes
through the existing service.

## Open Questions

- Exact shortcut letters and page layout details — operator preference,
  adjustable in `render` strings without touching contracts or the projection.
