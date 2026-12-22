# library

Artist library expansion: enumerate a confirmed identity's works across providers,
estimate the expansion surface, plan bounded expansion executions, and report a portfolio
of holdings.

## What belongs here / what does not

- Belongs: enumeration capabilities, plan building, probes (count queries), execution
  coordination, the offline identity portfolio report.
- Does not: metadata fetch itself (`remote_sync/`), acquisition planning for uncovered
  works (`acquisition/planning.py` consumes library outputs), the cross-subsystem
  work-component derivation (root `work_graph.py`).

## Module organization

- `contracts.py` — public redacted contracts: limits, target kinds, authority modes,
  `LibraryExpansionPlan`, `stable_digest` re-export for revision digests.
- `planning.py` — capability-aware plan resolution (`account:ID` / `attribution:ID`
  seeds, explicit target selection, revision digests over retained rows).
- `probes.py` — bounded count probes through each provider adapter.
- `service.py` — expansion execution (bounded, budgeted, resumable).
- `queries.py` — redacted inspection of expansions (composes
  `media_queries.list_media_occurrences` for post detail).
- `portfolio.py` — `--identity N` holdings report: members' posts resolve into work
  components with mirror collapsing and coverage classification
  (`file_verified` / `metadata_only` / `listed_without_occurrence`); offline.

## Contracts

- Expansion never invents targets: only confirmed-identity members and explicit
  operator selections.
- Plan revisions are stable digests over retained rows — reproducible offline.

## Dependencies

`adapters`, `database`, `records`, `writer`, `remote_sync` (execution), root
`work_graph`/`media_queries`.

## Associated tests

`tests/test_library_expansion_*.py` (planning/probes/queries/schema/service/provider
matrix), `test_e621_library_*.py`, `test_identity_portfolio.py`.
