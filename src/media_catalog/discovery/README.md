# discovery

Link discovery and offline candidate generation: scanning retained text for external
links, the budgeted passes that generate match candidates, and the orchestration that
runs a whole discovery session.

## What belongs here / what does not

- Belongs: URL extraction/canonicalization runs, the candidate-generating passes
  (declared links, identifier pools, work-graph, manual assertions), candidate
  creation/scoring writes through the shared evidence ledger, orchestration.
- Does not: identity decisions (`resolution/`, `labeling/`), live provider requests
  (`remote_sync/`, `candidate_lookup/`), the read-time derivations the passes consume
  (root `work_graph.py`, `lexical.py`, `scoring.py`).

## Module organization

- `orchestration.py` — `DiscoveryOrchestrator`: a full bounded discovery session
  (scan → passes → link resolution lead recording).
- `scan.py`, `attempts.py`, `candidates.py`, `posts.py` — link scanning, search-attempt
  accounting, declared-link candidate generation, manual post assertions.
- `lexical.py` — `LexicalPass`: probes the identifier pool against the artist indexes at
  each normalization rung (consumes root `lexical.py`; distinct module despite the name).
- `work_graph.py` — `WorkGraphPass`: corroborates artist-identity candidates from
  `work_graph.aggregate_lineages` (the root module is the read-time derivation; this is
  the budgeted write pass).
- `planning.py`, `policy.py`, `queries.py` — bounded pass planning, search-policy
  admission, read-only queries over discovery state.
- `review.py` — `MatchReviewService`: candidate review decisions (the only confirm path;
  every decision is recorded with its author).
- `run.py`, `support.py` — CLI-session runner and shared helpers (candidate keys,
  proposition lookup).

Name-collision note: `discovery/lexical.py` and `discovery/work_graph.py` are consumers
of the root `lexical`/`work_graph` modules — producer and pass, not duplicates.

## Contracts

- Every generated candidate carries evidence through the shared ledger
  (`persistence/evidence.py`); digests are detector-local and format-locked.
- Nothing here confirms identity: candidates are propositions pending review (see
  `docs/decisions/research-triage.md` and `docs/plans/automated-resolution.md`).

## Dependencies

Root `links`, `link_resolution`, `lexical`, `scoring`, `work_graph`; `adapters`,
`database`, `records`; `persistence` (writer, support, and evidence — the passes
write candidates through the shared ledger); `candidate_lookup`, `search_index`,
`seeding`, `remote_sync` (orchestration only); `projections` (review reads). Lazy
imports inside orchestration are load-bearing for import-time acyclicity — keep
function-body placement.

## Associated tests

`tests/test_discovery*.py`, `test_lexical_pass.py`, `test_work_graph_pass.py`,
`test_lead_promotion.py`, `test_attribution_*.py`, `test_expansion_membership.py`,
`test_golden_discover.py` (recorded live replay).
