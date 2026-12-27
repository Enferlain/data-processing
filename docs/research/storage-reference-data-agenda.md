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
  remote-transactional architecture is deliberately introduced. The proposal
  is the section [Off-site backups and retention](#off-site-backups-and-retention-proposal)
  below.

### Off-site backups and retention (proposal)

Status: **Proposed, awaiting maintainer decision** (2026-12-25). Nothing here is
implemented; every CLI flag mentioned is an option, not a decision. Source line
numbers were checked on 2026-12-25.

#### What exists, and is kept

`src/media_catalog/backup.py` is the only backup mechanism and this proposal adds
no second one:

- `backup_catalog` (`backup.py:143`) writes a consistent `VACUUM INTO` snapshot
  `<UTC timestamp>.sqlite3` plus `<same>.sqlite3.manifest.json` with the
  `catalog-backup-v1` format, schema version, per-table row counts, managed-root
  registry (identity, label, managed location count, byte total), byte size and
  SHA-256 of the file (`backup.py:181-191`).
- `restore_catalog` (`backup.py:254`) is verify-first: the manifest digest must
  match before any target is written, the copy is re-hashed before `os_replace`
  (`backup.py:277-289`), `--verify` runs `integrity_check`, `foreign_key_check` and
  compares row counts to the manifest, and each `--media-root` re-verifies a media
  tree against the restored catalog through the asset verifier (`backup.py:310-325`).
- `backup_doctor_section` (`backup.py:337`) reports the latest pair in the
  **default sibling directory only** — age (`age_hours`), a warning past 7 days,
  and a digest mismatch as a failure.
- CLI: `catalog backup [catalog] [--dest DIR] [--keep N]`,
  `catalog restore <backup> --to PATH [--force] [--verify] [--media-root DIR …]`
  (`src/media_catalog/cli_commands/admin.py:54-92`).

**Replication unit.** The backup file **and** its manifest, as a pair. The manifest
is the trust anchor: a file without one is still restorable (digest is then merely
computed, not compared — `backup.py:241-242`), but nothing can prove it is intact.
Copy both or neither.

Limits of the current implementation that matter off-site (verified in source):

- No incremental path: every backup is a full `VACUUM INTO` (≈6.1 GiB, 5–6 minutes
  for the current catalog, per the audit's Phase 0 record).
- `--keep` counts only; there is no age- or tier-based retention, and a file-only
  backup (no manifest) is never pruned (`backup.py:199-203`), so such files
  accumulate silently.
- Doctor never looks at `--dest`; a backup directory elsewhere is invisible to it.
- `restore` refuses a symlink and requires a regular file (`backup.py:264`): an
  off-site copy is usable only through a mounted filesystem, not over HTTP/FTP.
- The manifest sits beside the file it describes. A copy of both can be altered
  together; the digest anchor is only as independent as the place the recorded
  SHA-256 is also kept.

#### Replication unit copy-then-reverify procedure

Uses existing commands only. Example target: a TrueNAS share mounted at
`/mnt/truenas/catalog-backups`.

1. **Back up locally** (never straight to the network): `catalog backup
   catalog-output/catalog.sqlite3 --keep 5 --json`. Keep the printed `sha256`.
2. **Copy under a temporary name** so nothing sees a half-written pair —
   `_backup_pairs` only considers files named `<timestamp>.sqlite3`
   (`backup.py:29`, `:67-82`), so `…sqlite3.copying` is invisible until renamed.
   Copy the manifest first, then the file, then rename both into their final names.
3. **Reverify the copy with the existing verify path**: `catalog restore
   /mnt/truenas/catalog-backups/<ts>.sqlite3 --to /tmp/restore-test.sqlite3
   --verify --json`. This checks manifest digest, re-hash of the copy, integrity,
   foreign keys and row counts. Delete the scratch file afterwards.
4. **Record** the timestamp and SHA-256 of each verified off-site copy somewhere
   that is not the share (a local log is enough) — that is the independent anchor.
5. **Before relying on an off-site copy in an emergency**, run step 3 again; never
   restore from an unverified pair.

#### Default retention proposal

Counts are proposals for decision. Names are timestamps only, so tiers are
selected by date, by hand or by a small script; no tooling exists for tiers.

| Tier | Where | Cadence | Keep |
| --- | --- | --- | --- |
| Working copies | sibling `<stem>-backups/` (default) | before every schema migration and after every decision-heavy session; at least weekly, since doctor warns past 7 days | newest 5 (`--keep 5`), ≈30 GiB |
| Off-site dailies | TrueNAS | whenever a working copy verifies | 7 |
| Off-site weeklies | TrueNAS | the first verified backup of each ISO week | 4 |
| Off-site monthlies | TrueNAS | the first verified backup of each month | 12 |

≈23 off-site copies ≈ 140 GiB at the current size. Never prune the newest verified
pair at either site, and never delete local copies until the same backup is
verified off-site. The one pre-migration and schema-boundary backups the audit
already recorded (schema 54, 60, 61 from 2026-12-23) are candidates for
permanent retention regardless of tier.

#### Restore-test cadence

- **After every first copy to a new target** (step 3 above).
- **Monthly**: restore the newest off-site pair to scratch with `--verify`, and at
  least quarterly also pass `--media-root` for one managed tree so the
  catalog-to-media check is exercised.
- **After any schema migration**: restore the pre-migration backup to scratch and
  run `catalog doctor` on it, so an old-schema backup is known to open.
- Media trees copied to TrueNAS: `catalog restore … --verify --media-root
  /mnt/truenas/<tree>` is the existing way to check a copy against the catalog.
  [INFERENCE] The spec requires root identity to match the registered root, and
  managed-root identity is derived from device and inode
  (`acquisition/service.py:398`), so a copied tree will probably fail the identity
  check until that is confirmed or a path-rebinding step is specified.

#### What TrueNAS changes and does not change

- **Changes**: the destination of copies — backups, media trees, cold reference
  artifacts. It is a storage target; nothing in `backup.py` needs to know about it.
- **Does not change**: the live SQLite catalog stays on a local filesystem (the
  `catalog-backup-restore` spec's default is the sibling directory; SQLite locking
  over SMB/NFS is not a supported runtime here). No backup command writes to it
  directly in this proposal: backups are taken locally and copied, so a network
  outage cannot fail or stall a backup.
- **Open**: whether to point `--dest` at the share for the *working* tier once
  copy-then-reverify has proven reliable — an option, not a recommendation.

#### Encryption (maintainer decision)

Options, none decided:

1. Encrypted dataset/share on TrueNAS (encryption at rest on the target, copies in
   plaintext over a trusted link) — simplest, no tool change.
2. Encrypted replication or snapshots to a second off-line location (ZFS-native
   on TrueNAS) — covers target loss, still no tool change.
3. Client-side encryption of each pair before copy (e.g. `age`/`gpg` over the
   `.sqlite3` file) — protects while off-site, but the manifest digest then covers
   the ciphertext, so restore needs a decrypt step before `catalog restore`; this
   is the only option that touches procedure.

Private exports and catalog backups must never reach version control (the CLI
guide already says so); the same applies to any public bucket.

#### Incremental backups

Not available in the current mechanism and not proposed for it. Options: keep
full copies (cheap enough at ~6 GiB), or let TrueNAS do block-level incrementals
(ZFS send/replication or snapshots) outside the tool. An SQLite-level incremental
would be a new mechanism and needs evidence first.

#### PostgreSQL or a catalog service: not justified now

The agenda already gates this on multiple machines or concurrent agents needing
remote transactional access. Today one host runs the catalog and the concern is
durability, which backups solve; introducing a server now would add an operational
dependency without a workload that asks for it. Revisit only on that trigger.

#### Inputs needed from the maintainer

- **Host and share**: TrueNAS address, share name, mount protocol (SMB/NFS) and the
  local mount point.
- **Protocol for copies**: plain file copy over the mount, rsync, or TrueNAS
  replication tasks.
- **Encryption**: none / encrypted dataset / client-side (options above), and
  where the independent SHA-256 log is kept.
- **Budget**: storage quota for backups, and whether media and reference
  artifacts share it (sizes: catalog backup ≈6.1 GiB each, index sidecars ≈17 GB
  per the agenda, media trees unmeasured here).
- **Schedule**: who or what runs backups (manual, cron, systemd timer).
- **Media on TrueNAS**: whether managed media moves there, and whether a
  copy must be restorable as a managed root (see the restore-test note above).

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
