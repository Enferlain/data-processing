# Documentation index

Everything the repository documents, organized by what it is for. Status column: **current**
(describes the system as it is), **active** (being written to), **decision** (landed record
that still governs code), **research** (open investigation), **historical** (completed or
superseded; kept verbatim).

| Area | Document | Status |
| --- | --- | --- |
| System | [Architecture map](architecture.md) — layering, subsystem index, navigation | current |
| System | [Provenance kernel plan](plans/provenance-kernel.md) — domain-neutral vocabulary and schema mapping | current |
| System | [Media-family domain plan](plans/cross-platform-media-catalog.md) — architecture, data model, policies | current |
| System | [Raw capability requirements](plans/raw_requirements.md) — the operator's requirement set | current |
| Direction | [Foundational capability audit](audit/README.md) — 2026-12-22 measured state of the system (capability matrix, provider matrix, workflows, live baseline, gaps, completion plan) | current |
| Direction | [Automated identity resolution](plans/automated-resolution.md) — the resolution policy directive and its live operator log | active |
| Direction | [Search indexing design](plans/search-indexing-design.md) — lookup-v1 index design; slices landing | active |
| Contracts | [Gelbooru fixture contract](plans/gelbooru-fixture-contract.md) — provider contract behind test fixtures | current |
| Decisions | [Temporal semantics](decisions/temporal-semantics.md) — five timestamp kinds, as-of reconstruction | decision |
| Decisions | [Evidence dependence](decisions/evidence-dependence.md) — lineage dependence policy D1-D5 | decision |
| Decisions | [Mirror vs live](decisions/mirror-vs-live.md) — no provider mirror beyond retained evidence | decision |
| Decisions | [Research triage](decisions/research-triage.md) — consensus triage of the external surveys | decision |
| Decisions | [Matching spike evidence](decisions/matching-spike-evidence.md) — pHash distance distributions; research-only constraint | decision |
| Decisions | [Kernel source discussion](decisions/raw-future-plan.md) — the chat that produced the kernel direction, preserved | decision |
| Decisions | [Artifact registry and lifecycle](decisions/artifact-registry.md) — field map, artifact classes, eviction rules; proposed | decision |
| Research | [Open investigations](research/OPEN-INVESTIGATIONS.md) — live investigation agenda | research |
| Research | [Capability exploration](research/capability-exploration.md) — long-term vision, knowledge propagation, unified querying, and downstream applications | research |
| Research | [Exploration and possibilities](research/exploration-and-possibilities.md) — area-by-area agenda for combining and utilizing existing capabilities | research |
| Research | [Open investigations findings v2](research/OPEN-INVESTIGATIONS-FINDINGS-v2.md) | research |
| Research | [Storage & reference-data agenda](research/storage-reference-data-agenda.md) — layers, registry/backup proposals (off-site backup and retention) | research |
| Research | [Danbooru table profiling](research/danbooru-table-profiling.md) | research |
| Research | [Storage engine benchmark: first pass](research/storage-engine-benchmark.md) — bounded SQLite / Parquet / DuckDB measurements, evidence only | research |
| Research | [Catalog growth](research/catalog-growth.md) — where the live catalog's bytes are, what each re-observation pass adds, methods to bound it; evidence only | research |
| Research | [Booru bulk-snapshot investigation](research/booru-investigation.md) — danbooru half delivered, gelbooru half open | research |
| Research | [External survey library](research/library/) — entity resolution, bitemporal PROV, 2D-art near-duplicate detection | research |
| Historical | [Archive](archive/) — completed plans, finished investigations, superseded drafts (each carries its own status banner) | historical |

## Tool and feature guides

User-facing guides live in `tools/`; feature guides for a single `catalog` capability live
in `guides/`.

| Guide | What it covers |
| --- | --- |
| [`catalog` CLI guide](tools/media-catalog.md) | The complete CLI: import, discovery, lookup, sync, review, acquisition, export, maintenance |
| [`x-likes` guide](tools/x-likes.md) | The standalone X-archive importer |
| [Local search indexes](guides/local-search-indexes.md) | The lookup-v1 index feature (`catalog index …`) |

Add a guide here when adding another tool or a user-facing capability with its own commands.
