# Architecture map

How the repository is organized, which subsystem owns what, and where to find things.
Per-subsystem details live in each subsystem's README (all 20 are linked from the layer
list below, and from the package map); this document is the index and the layering
contract between them.

The system in one paragraph: a local-first, provenance-preserving catalog. A SQLite
evidence layer retains every observation (raw provider responses, declared facts, locally
verified facts, review decisions); bounded adapters talk to providers; identity of works
and artists is established only through reviewed evidence; media bytes are acquired under
explicit budgets into content-addressed storage; and every consumer view — CLI reports,
review queues, exports — is a read-only projection with a stated policy. Vocabulary and
direction: [provenance kernel plan](plans/provenance-kernel.md), media-family design:
[cross-platform media catalog](plans/cross-platform-media-catalog.md).

## Repository layout

| Path | What it is |
| --- | --- |
| `src/media_catalog/` | The catalog implementation ([package map](../src/media_catalog/README.md)) |
| `src/x_likes/` | Standalone X-archive importer (`x-likes` CLI); own storage, predates the catalog |
| `src/xarchive/` | Vendored browser extension (pure JS, own tests); the catalog reads only its export JSON |
| `tests/` | Flat suite, 1,776 passed / 9 skipped (as of 2026-12-23), offline by default ([README](../tests/README.md)) |
| `scripts/` | Maintenance one-offs and research harnesses ([README](../scripts/README.md)) |
| `docs/` | Documentation by status: current plans, decisions, research, archive ([index](README.md)) |
| `openspec/` | Capability specs (34) and change proposals — the authoritative behavior contracts |
| `catalog-output/` | The live catalog database and backups (gitignored operator data) |

## The media_catalog package

### Layers (bottom → top)

1. **Kernel** — `database.py` (connections, migrations runner, snapshots),
   [`migrations`](../src/media_catalog/migrations/README.md) (the schema, storage-enforced),
   [`records`](../src/media_catalog/records/README.md) (vocabulary + row contracts),
   [`persistence`](../src/media_catalog/persistence/README.md) (all writes through the
   `CatalogWriter` facade; shared read/evidence mechanics),
   [`storage`](../src/media_catalog/storage/README.md) (CAS + verification + adoption),
   plus the cross-cutting vocabulary modules `links.py`, `lexical.py`, `scoring.py`,
   `work_graph.py`.
2. **Provider/intake** — [`adapters`](../src/media_catalog/adapters/README.md) (bounded
   per-provider transports, factory, doctor),
   [`remote_sync`](../src/media_catalog/remote_sync/README.md) (bounded sync runs,
   budgets, request accounting, enrichment passes),
   [`search_index`](../src/media_catalog/search_index/README.md) (local lookup-v1
   indexes), [`imports`](../src/media_catalog/imports/README.md) (idempotent source
   imports), [`seeding`](../src/media_catalog/seeding/README.md) (non-recorded item
   entry).
3. **Identity** — [`discovery`](../src/media_catalog/discovery/README.md) (link +
   offline candidate generation),
   [`candidate_lookup`](../src/media_catalog/candidate_lookup/README.md) (bounded
   reverse lookup + crosscheck),
   [`resolution`](../src/media_catalog/resolution/README.md) (the automated R1-R10
   policy), [`labeling`](../src/media_catalog/labeling/README.md) (review queues,
   review UI, operator labels),
   [`relationships`](../src/media_catalog/relationships/README.md) (typed work
   relationships).
4. **Consumption** — [`acquisition`](../src/media_catalog/acquisition/README.md)
   (verified downloads), [`library`](../src/media_catalog/library/README.md) (expansion +
   portfolios), [`projections`](../src/media_catalog/projections/README.md) (review
   queue, dossier, exports, temporal reports, similarity corpus, search, holdings),
   [`locations`](../src/media_catalog/locations/README.md) (append-only location checks,
   transient pickup verification, source-revision timelines),
   [`workflows`](../src/media_catalog/workflows/README.md) (intent-driven drivers across
   all seven input types), `media_queries.py` (occurrence browsing).
5. **CLI** — [`cli_commands`](../src/media_catalog/cli_commands/README.md) (families),
   `cli.py` (entry, exit codes), plus operator tools `backup.py`, `tombstone.py`,
   `doctor` (in adapters), `corpus`/`temporal` (in projections).

### Where does X belong?

- A new **provider** → an `adapters/<provider>/` package + sync support in `remote_sync/`;
  instance tables in `links.BOORU_INSTANCES` if it has booru-style hosts.
- A new **table/column** → a migration in `migrations/` + vocabulary in `records/` +
  writes in `persistence/` (exposed via `CatalogWriter`).
- A new **candidate source** → a pass in `discovery/` (evidence through
  `persistence/evidence.py`; digests are detector-local).
- A new **report/export** → `projections/` (read-only, policy stated).
- A new **CLI command** → the family in `cli_commands/` (thin; calls a subsystem).
- A new **second data family** → read the kernel plan first; kernel concepts generalize
  by addition only when a concrete consumer needs them.

### Import rules and known cycles

Import-time is acyclic. Two subpackage-level cycles exist and are documented, not
"fixed" (their return edges are all function-body lazy imports — placement is
load-bearing, keep it):

- kernel tangle: `records` → `adapters.contracts` (one validator) and
  `adapters/e621/shapes` → `links` → `records`.
- identity/consumption tier: `discovery`, `candidate_lookup`, `labeling`, `library`,
  `projections`, `remote_sync`, `acquisition` orchestrate each other as peers.

Shared code ownership: read-side connection opening is `persistence/reads.py`; evidence
ledger mechanics are `persistence/evidence.py`; timestamps and stable digests are
`persistence/support.py`; adapter env-pair credentials, stable-id validation, and plain
status mapping are `adapters/credentials.py` / `adapters/contracts.py`; the host
vocabulary is `links.BOORU_INSTANCES`. See each subsystem README for its "what does not
belong" section before adding a new helper.

## Behavior contracts

The authoritative, versioned behavior specs are `openspec/specs/*/spec.md` (34
capabilities). Key invariants that cross subsystem lines:

- **Append-only evidence**: nothing is deleted; errors become tombstones; corrections are
  new rows (storage triggers enforce this).
- **No silent identity**: a match is evidence, never identity/authorship/equivalence;
  confirmation goes through review decisions with recorded author (operator or policy).
- **Bounded provider access**: every request accounted in a run ledger; budgets are
  honest terminal outcomes.
- **Redaction everywhere**: credentials and private paths never reach rendered output.
- **Deterministic digests**: candidate keys, evidence digests, and plan revisions are
  stable and reproducible; shared code never recomputes a caller's digest.

## Tests

`tests/README.md` covers running, live-test gating, fixtures, and the shared-helper
module. Subsystem → test-file mapping appears in each subsystem README. The full suite is
the CI gate and runs offline.

## Historical material

Completed plans and investigations live in `docs/archive/`; landed decision records that
still govern code live in `docs/decisions/` (temporal semantics, evidence dependence,
mirror-vs-live, the matching-spike constraint). This document and the subsystem READMEs
describe the current system only.
