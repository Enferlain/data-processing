# media_catalog

The platform-neutral local media catalog: a provenance-preserving SQLite evidence layer
(raw observations, declared provider facts, locally verified facts, review history) with
every consumer view a projection with a stated policy. See
[docs/architecture.md](../../docs/architecture.md) for the full map and
[the domain plan](../../docs/plans/cross-platform-media-catalog.md) for the design.

## Package layout

Root modules are the kernel and cross-subsystem vocabulary; every substantial subsystem
is a subpackage with its own README:

| Unit | Responsibility |
| --- | --- |
| `database.py` | `CatalogDatabase`: connection lifecycle, migration runner, transactions, snapshots, read-only opens (194 importers — the foundation) |
| `credentials.py` | env-file bootstrap before any command runs (operator credentials never in flags or DB) |
| `links.py`, `link_resolution.py` | URL canonicalization/recognition into typed platform references; URL→(platform, operation, target) resolution for supported-site grammars. `BOORU_INSTANCES` is the single host vocabulary |
| `lexical.py` | the artist-name normalization ladder (exact/nfkc/separator/compact) — pure, no DB |
| `scoring.py` | the calibrated candidate-evidence scoring policy shared by all score writers |
| `work_graph.py` | read-time work-equivalence components (union-find over hash/relationship/label facts) + artist-pair lineage aggregation — the index consumers derive from; `discovery/work_graph.py` is the pass that writes candidates from it |
| `media_queries.py` | read-only, redacted occurrence browsing (cross-domain read service; `library/queries.py` composes it) |
| `backup.py` | online `VACUUM INTO` backups with digest manifest, pruning, verified restore |
| `tombstone.py` | operator error-tombstones with reasons instead of deletion |
| `output.py` | CLI output rendering, path redaction, bounded errors (used by CLI and non-CLI code) |
| `cli.py` | console-script entry: parser build from `cli_commands.FAMILIES`, rendering, exit codes |
| [records/](records/README.md) [persistence/](persistence/README.md) [storage/](storage/README.md) [migrations/](migrations/README.md) | kernel layer: vocabulary, write path, CAS, schema |
| [adapters/](adapters/README.md) [remote_sync/](remote_sync/README.md) [search_index/](search_index/README.md) | provider layer: bounded adapters, sync/index |
| [imports/](imports/README.md) [seeding/](seeding/README.md) [relationships/](relationships/README.md) | intake layer: imports, seeds, typed relationships |
| [discovery/](discovery/README.md) [candidate_lookup/](candidate_lookup/README.md) [resolution/](resolution/README.md) [labeling/](labeling/README.md) | identity layer: candidates, bounded lookup, rule policy, review |
| [acquisition/](acquisition/README.md) [library/](library/README.md) [projections/](projections/README.md) [locations/](locations/README.md) [workflows/](workflows/README.md) | consumption layer: verified downloads, expansion, reports/exports, locations/revisions, intent workflows |
| [cli_commands/](cli_commands/README.md) | the CLI surface |

## Layering and import rules

Kernel → provider/intake → identity → consumption → CLI. Two subpackage-level cycles
exist and are documented rather than "fixed" (they close only through function-body lazy
imports; import-time is acyclic):

- `records ↔ adapters ↔ links` (one validator edge: `records/common.py` imports
  `adapters.contracts.validate_transport_pair`; `adapters/e621/shapes.py` imports
  `links.recognize_url`).
- the identity/consumption tier (discovery, candidate_lookup, labeling, library,
  projections, remote_sync, acquisition) — orchestrating peers; return edges are lazy.

Keep lazy-import placement intact when moving code (see the DependencyMapper audit in
`docs/archive/repository-reorganization.md`).

## External boundary

`x_likes` (the standalone X-archive importer) is a separate package; `media_catalog`
imports only its provider types (`remote_sync/x_enrichment.py`, `x_timeline.py`) —
x_likes imports nothing from media_catalog. `src/xarchive` is a vendored browser
extension (no Python boundary at all — `imports/xarchive.py` reads its export JSON only).
