# candidate_lookup

Bounded reverse metadata lookup: given a seed (post, file, or account), plan a bounded set
of provider lookup strategies, execute them through the shared request accounting, and
interpret results into post/account candidates with evidence through the shared ledger.
Whole-catalog batch cross-checking lives here too.

## What belongs here / what does not

- Belongs: lookup planning (strategy admission, limits), the interpreter that turns
  normalized results into candidates, lookup-run persistence, crosscheck batches.
- Does not: the sync engine it composes (`remote_sync/`), discovery passes
  (`discovery/`), adapter wire behavior (`adapters/`).

## Module organization

- `planning.py` — `PlannedLookup` derivation from seeds with material digests and
  bounded limits; offline (no provider access).
- `interpretation.py` — result interpretation: post candidates (local mirror joins),
  artist-account candidates from recognized stable account URLs; every interpretation
  writes evidence through `persistence/evidence.py` with the interpreter's
  format-locked digests.
- `service.py` — `CandidateLookupService`: bounded execution through
  `remote_sync`'s `RequestGate`/`SyncLimits`, honest outcome classification.
- `queries.py` — redacted read-only lookup history (context-manager read connections).
- `crosscheck.py` — whole-catalog batch cross-check: corpus selection and
  per-(subject×provider×strategy) coordination with durable batches, budgets, resume
  (moved from the package root 2026-12-22).

## Contracts

- A lookup miss is an honest outcome (`no_result`), never a tombstone or an absence
  verdict; matches are evidence, never identity.
- The `candidate-lookup` interpreter version is hashed into evidence digests.

## Dependencies

`adapters`, root `links`/`scoring`, `remote_sync` (gate/executor), `writer`, `records`,
`persistence/reads.py`, and `persistence/evidence.py` (the interpreter attaches evidence
through the shared ledger).

## Associated tests

`tests/test_candidate_lookup*.py`, `test_e621_lookup.py`, `test_gelbooru_lookup.py`,
`test_e621_candidate_lookup_service.py`, `test_crosscheck*.py`,
`test_candidate_lookup_live.py` (live-gated).
