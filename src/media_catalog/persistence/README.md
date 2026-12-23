# persistence

The write path for every catalog table. Components receive an open connection and a
timestamp; they never own a transaction, never open a database, and never fetch clocks
from the environment — the caller (a service or the writer facade) is responsible for
transaction boundaries, connection lifecycle, and injected time.

## What belongs here / what does not

- Belongs: INSERT/UPSERT logic for one table family, recency-guarded merge semantics,
  row validators from `records`, and the shared write/read mechanics.
- Does not: orchestration (belongs in the consuming subsystem), SQL migrations
  (`migrations/`), connection management (`database.py`), business policy
  (`discovery/`, `resolution/`, `acquisition/`, …).

## Module organization

- `catalog.py`, `metadata.py`, `lookup.py`, `discovery.py`, `remote.py`, `storage.py`,
  `library.py`, `relationships.py`, `acquisition.py` — the nine `*Writes` domain
  components (accounts/posts/observations, attribution/tag facts, lookup runs, discovery
  runs, remote runs, assets, library expansions, typed relationships, acquisition runs).
- `writer.py` — `CatalogWriter`: the frozen facade delegating to all nine components.
  Every writer in the codebase goes through it; new write methods land on the relevant
  component and are exposed through the facade.
- `support.py` — `now()` (the shared UTC timestamp string), `stable_digest()`,
  `inserted_id()`, `WriteResult`, `caller_connection()`, `platform_id()`,
  `IMAGE_MEDIA_SQL`, `strip_volatile_url_params()`, `strip_volatile_variants_json()`.
- `reads.py` — the shared read-side open rule: `read_connection()` (live catalog →
  borrowed connection with `query_only=ON` restored on exit, zero copy; path →
  `CatalogDatabase.open_read_only_query`, zero copy, deferred read transaction) and
  legacy `open_read_connection()` (owned connection), plus `DatabaseSource`, `rows()`,
  `one()`.
- `evidence.py` — the evidence-ledger mechanics shared by every candidate generator:
  `insert_evidence_row()` (idempotent on the digest) and `attach_and_rescore()` (join +
  rescore + candidate update). Digests and `components_json` are passed in already
  composed — never recomputed here; each detector's digest format is format-locked.

## Contracts and invariants

- Upserts are recency-guarded (`CASE WHEN excluded.last_seen_at >= …`) and first/last-seen
  bounds are monotonic (`MIN(first_seen)`, `MAX(last_seen)`). Each component's conflict
  keys differ deliberately; there is no shared SQL builder on purpose (grep-ability
  beats abstraction here).
- Evidence digests are never recomputed by shared code; bumping a detector's digest format
  re-materializes rows as duplicates.
- Public surfaces are stability-pinned: `test_persistence_compatibility.py` asserts the
  records vocabulary (175 names), the 51 record families with field digests, and the
  `CatalogWriter` method surface.

## Dependencies

`database`, `records`, and the shared candidate scorer (`scoring.py`, used by
`evidence.py`'s rescore step); plus `adapters.contracts.validate_transport_pair`
re-exported through `records/common.py`. Nothing else outside the kernel layer.

## Known limitations

- `CatalogDatabase.open_read_only()` (and `open_read_connection()` when passed a live
  `CatalogDatabase`) still materialize an in-memory copy for callers that require
  strict snapshot-in-memory isolation. All ordinary inspection, planning, and export
  paths now use `read_connection()` / `open_read_only_query()` directly on disk.

## Associated tests

`tests/test_catalog_writer.py`, `tests/test_persistence_support.py`,
`tests/test_persistence_compatibility.py` (the surface pins), plus each subsystem's
persistence tests.
