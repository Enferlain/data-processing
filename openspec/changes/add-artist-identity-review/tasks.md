# Tasks

## 1. Review-queue projection

- [ ] 1.1 Implement `build_review_queue` core in
  `media_catalog/projections/review_queue.py`: group pending attribution
  candidates into propositions (subject entity × target account/entity/
  reference, consolidated rows with match_refs + `evidence_generation`/
  `review_revision`), group propositions by artist (confirmed-identity key
  when a member, else the entity), attach target presentation data and
  bounded representative post ids per side. Verify: a fixture-catalog test
  asserting proposition consolidation (two restating rows → one proposition
  with both match_refs) and identity-keyed artist grouping.
- [ ] 1.2 Add evidence classification per proposition: claim-source kinds
  (directory claim from `attribution.url` observations, account self-claim
  from bio/website/profile observations, lexical, portfolio overlap),
  independent-direction count, restated-source reporting. Verify: test with a
  proposition carrying one directory claim + one bio observation → both kinds
  reported, directions=2; same-source restatements → directions=1.
- [ ] 1.3 Add conflict and temporal flags: same-platform competition,
  cross-platform bridge (subject entities share one platform), confirmed-
  identity merge conflict, and handle temporal uncertainty computed from
  targeted per-handle corroboration (first account observation of the handle
  vs claim observation time; historical/unilateral → flag), scoped to the
  queue's distinct claimed handles only. Verify: fixture tests — danbooru+e621
  subjects on one handle flag bridge-not-competition; two same-platform
  subjects flag competition; a claim predating the account's first handle
  observation flags temporal uncertainty.
- [ ] 1.4 Add ordering (flagged first, then unflagged ranked by independent
  directions and name agreement, then the remainder) and queue totals; assert
  the projection performs no writes (candidate state, decisions, references,
  identity membership unchanged after a build against a populated fixture
  catalog).

## 2. CLI surface

- [ ] 2.1 Add the `catalog review` command group (`queue` subcommand) in the
  CLI registration/execute path: renders the projection verbatim as JSON
  with `--artist`, `--limit`, and `--state` filters, no re-sorting. Verify:
  dispatch test asserting the command returns the projection's ordering
  unchanged (compare CLI JSON to a direct `build_review_queue` call on the
  same fixture), plus `--help` wiring.

## 3. Browser review mode

- [ ] 3.1 Implement `IdentityReviewState` in
  `media_catalog/labeling/identity_review.py`: build the queue through
  `build_review_queue` at session start, cursor/navigation over the
  projection's ordering, and per-proposition page-data assembly (profiles,
  aliases, account metadata, evidence provenance, flags, identity
  membership, media-usable representative artworks, dossier entry). Verify:
  unit test over a fixture catalog — navigation advances in projection
  order and page data names the subject's aliases and the target account's
  handle/bio/website.
- [ ] 3.2 Implement rendering (pure-string HTML in the `render.py` style):
  artist-grouped header with position indicator and group counts,
  side-by-side subject/target panels, evidence list with claim sources and
  observation times, flag badges, representative artwork panes (existing
  `/media/` + `/remote-media/` routes), decision bar (confirm/reject/defer
  with key hints), and keyboard shortcuts (j/k next/prev, c/x/d decisions,
  o dossier) via a JS keydown handler. Verify: rendered-page test asserting
  the aliases/handle/bio/flags appear, artwork panes reference the media
  routes, and the shortcut bindings are documented in the page.
- [ ] 3.3 Implement the server: `create_identity_review_server` in
  `labeling/server.py` reusing the existing handler pattern and sharing only
  the read-only media routes; routes `/` (current proposition), `/next`/
  `/prev` navigation, `/queue.json` (projection), POST `/decide`, and
  `/dossier` (server-rendered `build_artist_dossier` for the current
  subject). Verify: HTTP-level tests against a real catalog — GET pages
  render, `/queue.json` equals the projection, `/dossier` renders dossier
  sections, and no pair-labeling route/state is touched by any identity-mode
  request.
- [ ] 3.4 Implement the decision path: POST `/decide` applies the operator's
  decision to each consolidated candidate row through
  `MatchReviewService.review` with the loaded generation/revision, returns
  per-row results, surfaces the first failure with its row, and never writes
  outside the service. Verify: integration tests — a browser confirm lands
  in `attribution_candidate_decisions` with identity membership exactly as
  the CLI path applies it; a stale `review_revision` returns the
  concurrency error and records nothing; a two-row proposition partially
  failing records the succeeded row only, with the failure named.

## 4. Launch wiring and change closeout

- [ ] 4.1 Wire `catalog review ui` (catalog, `--media-root`, `--port`) in
  the CLI registration/execute path. Verify: dispatch test that the command
  constructs the identity server against a fixture catalog; `--help` output
  shows the launch options.
- [ ] 4.2 Run the full quality gates (`uv run pytest`, `uv run ruff check .`,
  `uv run ruff format` on changed files, `uv run ty check src`), update
  `CHANGELOG.md` under the current date, and record the change summary on
  epic bead `data-processing-29i`. Verify: gates green; CHANGELOG entry
  present; bead comment posted.
