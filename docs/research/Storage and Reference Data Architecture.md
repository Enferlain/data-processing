# Storage and reference-data architecture: research agenda

Recorded 2026-12-03 from operator direction. This is a research and
investigation agenda, **not** a migration or redesign project: the artist
matching and dossier workflows (beads vqv, jmo, k9i — commits `e3d4407`,
`c850ded`, `7f9d0fd`) are the completed current priority, and nothing in this
document interrupts them. Every follow-up lives in Beads; this file records
the reasoning, the six-way distinction between what is implemented, observed
limitations, proposed architecture, research hypotheses, benchmark-gated
decisions, and future opportunities.

## The December 2026 official Danbooru exports (record of fact)

- Upstream: official Danbooru Cloud Storage exports under
  `gs://danbooru_public/data/`, retrieved 2026-12-01.
  The bucket is **Requester Pays**; BigQuery access to the corresponding
  public dataset was **denied**; direct Cloud Storage downloads worked.
- The snapshot covers **21 supplementary metadata tables** and does NOT
  include posts or media files. The **community Danbooru post snapshot
  remains the post reference dataset**; supplementary tables join to it via
  provider-native identifiers.
- **Per-table upstream snapshot dates differ and must be preserved**: most
  supplementary tables updated 2026-12-01; `favorites` and `post_votes`
  are historical 2023–2024 exports. Never treat the archive as uniformly
  current.
- Compression reality: **~8.5 GiB compressed expands to ~80 GB**. Avoid
  unnecessary decompression — streaming importers (bead
  `data-processing-fq2`) are the standing answer.
- Local copy: `/mnt/f/DATASETS/Danbooru/2026/danbooru_hf/2026-12-01/`
  (21 gzip tables; one `artist_commentaries.json.gz.tmp` partial also
  present). Extracted artist tables (already imported) remain at
  `private-exports/danbooru_database/`.
- Remote mirror: Hugging Face dataset
  [`Enferlain/danbooru-database-2026`](https://huggingface.co/datasets/Enferlain/danbooru-database-2026)
  — public, ungated, revision
  `e8b7478003e5b5c32e485de6605893d7b09012c2`, ~9.1 GB, verified via the
  HF API on 2026-12-03. Verify contents and revisions before depending on
  remote availability.
- `artists`/`artist_urls` are already imported (index revision
  `9fda884c944b-danbooru-public-artists-v1-full`); the 2023 danbooru
  artist snapshot is retained at
  `catalog-output/catalog-indexes/danbooru-artists/downloads/artists.tar.xz`.

## Implemented capabilities: the six layers as they exist today

| Layer | Current surface | Status |
| --- | --- | --- |
| Authoritative operational catalog | `catalog-output/catalog.sqlite3` (1.1 GB, schema 47): identities, observations, decisions, provenance, discovery state | Implemented (`provenance-kernel`, `cross-platform-match-review`, `media-catalog-core` specs) |
| Bulk reference datasets | `private-exports/` (821 MB), the F: danbooru archives, the HF mirror | Held informally — no registry, no lifecycle policy |
| Rebuildable search projections | `catalog-output/catalog-indexes/` (17 GB): per-provider `lookup.sqlite` sidecars registered in `search_index_registrations` (`private_path`, snapshot revision); a Parquet importer (`danbooru_parquet.py`) already exists | Implemented (`local-search-indexes` spec) |
| Private learned data | Posts projections carry `origin IN ('export','api')` with `teach_log` and `overlay_generation` (`search_index/projection.py`): rows taught from encountered API results are the private layer | Implemented for posts projections; artist-identifier indexes are export-built only |
| Managed media storage | `dev:ino` matched managed roots | Implemented (`managed-asset-storage` spec) |
| Temporary and evictable caches | `/tmp`, `downloads/` directories | Informal — and mixed with archival snapshots (see limitations) |

The catalog already does **not** physically contain most bulk reference
information: lookup indexes are registered sidecar files and provider
exports are retained as artifacts. The open work is a registry, explicit
per-layer policy, and format/engine decisions — not a storage migration.

## Observed limitations (measured or verified 2026-12-03)

- No unified artifact registry: bulk datasets live as directories held by
  convention; provenance (upstream URI, revision, checksum, snapshot dates)
  is carried in notes and changelogs rather than queryable metadata.
- `catalog-indexes/*/downloads/` mixes **irreplaceable archival snapshots**
  (the 2023 danbooru artists tar.xz) with rebuildable artifacts — an
  eviction-policy hazard.
- Incremental teaching exists only for posts projections; the
  artist-identifier indexes are rebuilt wholesale from exports, so a
  publishable/immutable-base vs private-overlay separation would need design
  there (the posts projections already have the `origin` column hook).
- Works materialization has not covered the danbooru post corpus (dossier
  finding, 2026-12-03) — portfolio surfaces undercount until it runs.
- Backup/restore is implemented and tested for the SQLite catalog
  (`catalog-backup-restore` spec), but retention, off-site, and restore-test
  policy for the 17 GB of index sidecars and the F: archives is undefined.

## Proposed architecture (each gated by its bead)

- **Layering policy and engine per layer** — bead `data-processing-9xn`.
  Evaluate SQLite, DuckDB, compressed Parquet, remotely hosted Parquet,
  PostgreSQL, and ClickHouse against actual workloads per layer. Catalog
  size alone never justifies leaving SQLite for the operational catalog.
- **Hugging Face remote reference backend, public/private boundaries** —
  bead `data-processing-d86`. Publish compressed exports, typed Parquet
  projections, reusable public lookup indexes, manifests, and snapshots;
  measure DuckDB-over-Parquet remote querying (predicate pushdown, column
  pruning, partitioning/sorting/row-group sizes, HTTP range, caching,
  revision pinning). Remote access stays optional; offline operation and
  explicit local materialization are preserved. Public artifacts contain
  only provider snapshots and deterministic projections of them; the
  private list (operational catalog, likes/bookmarks, local paths,
  operator labels and identity decisions, discovery sessions, personally
  acquired API observations, personal embeddings) is never publishable —
  publishing a locally maintained index must not expose personal discovery
  activity, selection history, or private catalog relationships.
- **Artifact registry and lifecycle** — bead `data-processing-ro6`.
  Registry fields: provider/dataset type, upstream source, snapshot and
  download timestamps, remote URI and pinned revision, checksums, byte
  sizes, schema/builder versions, import scope and coverage, dependency
  edges between sources and projections, local availability and cache
  status, public/private classification. Budgets, eviction, on-demand
  materialization, atomic refresh, resumable transfers; never automatically
  evict the only remaining copy of valuable data.
- **Private storage and verified backups** — bead `data-processing-j6s`.
  Evaluate TrueNAS for cold storage, media, and verified catalog backups —
  building on the existing backup/restore implementation, never competing
  with it. The active SQLite catalog stays on a local filesystem unless a
  remote-transactional architecture is deliberately introduced.

## Research hypotheses

- **Benchmark matrix** (`data-processing-9xn`): storage size and
  compression ratio; import/rebuild throughput; exact ID, MD5, URL, and
  artist-name lookups; artist portfolio retrieval; cross-provider joins
  and aggregations; cold and warm performance; peak RAM and temporary
  disk; network transfer for remote queries; random access vs sequential
  scan — over artist records, artist URLs, votes, and media metadata as
  deliberately different representative datasets. Output: which
  information benefits from indexing, which belongs in compressed
  analytical storage, which stays archival source only.
- **Supplementary-table integration** (`data-processing-s68`, gated on
  profiling, never on importer appetite):
  - *Identity and provenance*: `artist_commentaries` (original/translated
    descriptions, titles, potential source links) as cross-platform
    matching signals; `forum_posts`, `forum_topics`, `wiki_pages`,
    `dtext_links` as contextual alias/attribution evidence — textual
    mentions are discovery evidence feeding the alias-evidence queue,
    never automatically verified identity facts.
  - *Work provenance*: `post_replacements` (historical md5s, source URLs,
    replacement relationships), `media_metadata` (ExifTool-derived
    authorship/software/timestamps/encoding/animation/generation
    metadata), `pools` (ordered collections, series relationships),
    `notes` (region-level annotations). Pool membership, similar
    metadata, and matching descriptions are NOT work identity.
  - *Tag knowledge*: `tags`, `tag_aliases`, `tag_implications`,
    `tag_versions`, `bulk_update_requests`, `wiki_pages` for canonical
    resolution, historical aliases, semantic relationships, cross-provider
    vocabulary alignment, and improved lexical retrieval — preserving
    provider-specific semantics, statuses, and temporal provenance.
- **Recommendation/preference modeling** (`data-processing-2ca`, p4,
  future): favorites/post_votes/favorite_groups for collaborative
  filtering and artist discovery; `favorites` and `post_votes` are
  correlated (favoriting auto-upvotes) and are 2023–2024 exports; compact
  Parquet and sparse user-item representations.
- **External analytical infrastructure** (`data-processing-ad4`, p4,
  optional-only): BigQuery (access to the public danbooru dataset was
  denied — recorded), GCS staging, MotherDuck, ClickHouse if justified,
  PostgreSQL only if multi-machine transactional access emerges. Google
  Cloud credits may fund experiments; temporary credits and paid services
  never become mandatory runtime dependencies. Cost controls, query
  limits, and resource requirements recorded per experiment.

## Decisions requiring benchmark evidence

1. Engine per layer (SQLite assumed for the operational catalog until
   measurements say otherwise).
2. Parquet layout for projections (sorting, partitioning, row-group sizes)
   vs SQLite lookup sidecars, per dataset class.
3. Remote (HF-hosted) vs explicitly materialized local storage, per
   dataset class — measured bytes-read for representative queries.
4. Publishable index format: what an immutable public base index looks
   like given the `origin='export'` vs `origin='api'` separation.

## Contradictions with (and reconciliations of) current architecture

- *"The catalog should not necessarily physically contain every piece of
  reference information"* — already substantially true: indexes are
  registered sidecars, exports are artifacts. The gap is registry and
  policy, not a migration.
- *"Existing indexes are incrementally taught from encountered API
  results"* — true **only for posts projections** (`teach_batch`,
  `origin='api'`, `teach_log`, `overlay_generation`). The artist-identifier
  lookup indexes are built wholesale from exports by
  `search_index/importers/`. The base/overlay separation therefore already
  has a schema hook in posts projections and needs design for artist
  indexes.
- *"Use BigQuery for public datasets"* — observed: access to the public
  danbooru dataset was denied (2026-12-01); the requester-pays bucket
  worked for direct download. Keep BigQuery as a hypothesis, not a plan.
- *8.5 GiB → 80 GB expansion* — reinforces streaming decompression
  (`data-processing-fq2`) as the standing import mechanism; extraction to
  disk is the failure mode to avoid.

## Bead index

| Bead | Topic | Priority |
| --- | --- | --- |
| `data-processing-9xn` | Storage layering and engine benchmarks (topics 1–2) | p3 |
| `data-processing-d86` | HF remote reference storage; public/private boundaries (topics 3–4) | p3 |
| `data-processing-ro6` | Artifact registry and lifecycle (topic 5) | p3 |
| `data-processing-j6s` | TrueNAS, private storage, verified backups (topic 6) | p3 |
| `data-processing-s68` | Supplementary danbooru tables profiling (topic 8) | p3 |
| `data-processing-2ca` | Recommendation/preference modeling research (topic 8, future) | p4 |
| `data-processing-ad4` | External analytical infrastructure (topic 9, optional) | p4 |
| `data-processing-fq2` | Streaming decompression importers (pre-existing; mechanism for s68's approved importers) | p4 |

Related existing: `data-processing-q71`/`4u5` (legacy x-likes import,
operator-gated), `data-processing-ry2`/`hvs` (similarity channels),
`data-processing-y65` (tag-profile similarity model).
