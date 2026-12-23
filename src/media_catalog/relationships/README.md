# relationships

The typed work-relationship model (kernel Phase D): seeding deterministic relationships,
materializing reviewed candidates into relationships, evidence dependence, and review
state transitions.

## What belongs here / what does not

- Belongs: relationship seeding (`same_bytes`, `parent_of`, `thumbnail_of`, `reposted_from`),
  ongoing consistency hooks (`sync_same_bytes_for_asset`, `sync_parent_relation`,
  `ensure_work_anchor`), candidate→relationship materialization, dependence groups,
  relationship review writes.
- Does not: the read-time work-component derivation (root `work_graph.py` —
  `aggregate_lineages` is portfolio overlap, a different "lineage" from
  `dependence.py`'s evidence-dependence groups), candidate generation
  (`discovery/`), projections of relationships (`projections/works.py`).

## Module organization

- `seed.py` — deterministic seed relationships (`same_bytes` shares
  `work_graph.current_verified_occurrence_assets()` and excludes derivative,
  `hash_mismatch`, and superseded revision links).
- `materialize.py`, `materialize_candidates.py` — append-only materialization of
  confirmed candidates.
- `dependence.py` — evidence-dependence groups over the relationship graph
  (policy D1-D5, `docs/decisions/evidence-dependence.md`).
- `review.py` — relationship review decisions and state transitions (append-only).
- `queries.py` — read-only relationship inspection.

## Contracts

- Append-only: review decisions never rewrite history; epistemic status moves forward
  only (`validate_epistemic_status` lives in `records/common.py`).
- Canonical orientation: pair relationships are stored one way with an orientation
  rule (kernel Phase D decision table).

## Dependencies

`database`, `records`, `writer`. A lower layer — imports nothing from other domain
subsystems.

## Associated tests

`tests/test_work_relationships.py`, `test_candidate_materialization.py`,
`test_evidence_dependence.py`, `test_series_references.py`.
