# projections

Read-only consumer views over the evidence layer, each with a stated policy: the review
queue, the artist dossier, handle-resolution corroboration, attribution disagreements,
export manifests, as-of snapshots, and the similarity-corpus report. Projections never
write catalog tables.

## What belongs here / what does not

- Belongs: derived read-only reports and views with explicit selection/ordering/
  field-source policies; export manifest building.
- Does not: decisions (`labeling/`, `resolution/`), searches that hit providers
  (`candidate_lookup/`), the review *services* (`discovery/review.py`).

## Module organization

- `spec.py` — the shared export-spec model (versions, formats) — a leaf.
- `review_queue.py` — the artist identity review queue: proposition grouping
  (`_artist_groups` groups in-memory propositions by identity), claim-source
  classification, conflict/temporal flags, ordering.
- `dossier.py` — the artist dossier (identity clusters expanded through
  `identity_accounts`/`identity_attribution_entities`; `_clusters` differs from the
  queue's `_artist_groups` by design — DB-expanded vs in-memory grouping).
- `handle_resolution.py` — `reference_corroboration`: the corroboration read R3/R7
  consume.
- `attribution.py` — attribution entity views (authorship roles only —
  `role IN ('artist', 'author')`; uploader participation is never authorship).
- `works.py`, `assets.py`, `posts.py`, `field_sources.py` — work/asset/post views and
  per-field source attribution for exports.
- `output.py`, `service.py` — shared output shaping; the projection entry facade.
- `temporal.py` — as-of review-state snapshots, between-cutoffs change reports,
  per-subject provenance timelines (moved from the package root 2026-12-22;
  vocabulary per `docs/decisions/temporal-semantics.md`).
- `corpus.py` — the offline similarity-corpus report: material candidate categories
  (byte-identical copies, cross-platform same-work candidates, version groups,
  identity negative pools) derived read-only from retained facts; candidate generation,
  never ground truth (moved from the package root 2026-12-22).
- `search.py` — incremental rowid-keyed FTS5 search (`post_search`, `attribution_search`,
  `tag_search`) with LIKE fallback on read-only connections.
- `holdings.py` — read-only holdings/coverage/staleness report (`catalog holdings`).

## Contracts

- Read-only: no projection module opens a write transaction or mutates a table.
- Every export states its selection, ordering, and field-source policy
  (`docs/plans/provenance-kernel.md` projections rule).

## Dependencies

`database`, root `lexical` (dossier), `library` (dossier lazy import — load-bearing
placement).

## Associated tests

`tests/test_review_queue.py`, `test_artist_dossier.py`, `test_handle_resolution.py`,
`test_export_projections.py`, `test_field_sources.py`, `test_attribution_disagreements.py`,
`test_tag_link_retention.py`, `test_temporal_asof.py`, `test_observation_asof.py`,
`test_corpus_report.py`, `test_media_queries.py`, `test_phase2_search_browsing.py`,
`test_phase5_holdings_workflows.py`.
