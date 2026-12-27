# Artifact registry and lifecycle

Status: **Proposed, awaiting maintainer decision** (2026-12-25; Bead `data-processing-ro6`)
Related: [Storage & reference-data agenda](../research/storage-reference-data-agenda.md),
[Local search indexes guide](../guides/local-search-indexes.md),
[Temporal semantics](temporal-semantics.md), the `local-search-indexes` and
`managed-asset-storage` specs.

Source line numbers were checked against the working tree on 2026-12-25; other work
is landing in `cli_commands/maintenance.py`, so the function name is the durable
anchor for each citation.

## Purpose

The repository holds several kinds of stored things — the operational catalog, search
projections, bulk provider exports, managed media, download caches — and today each
kind records its own identity in its own place, if at all. This document maps every
field the registry needs to where it lives now, classifies the artifacts by what may
evict them, and proposes a minimal record convention plus lifecycle rules.

**Non-goals.** No new storage engine, no migration of existing data, no schema change
before the storage-layer benchmark decides projection formats, no remote backend
(the Hugging Face remote reference backend is a separate investigation), no change to
the catalog's provenance kernel. The registry records *where artifacts came from and
whether they are safe to delete*; it does not replace the per-artifact records that
already work.

## Where each requested field lives today

| Requested field | Lives today | Where |
| --- | --- | --- |
| Provider | yes, per projection | `search_index_registrations.provider` (`migrations/0032_search_index_registration.sql:15`); `index_meta.provider` (`search_index/projection.py:355`) |
| Dataset type | partly | `search_index_registrations.index_format` (`lookup-v1` only, `0032…sql:16`); `index_meta.format`; the *kind* of source artifact (export, dump, parquet) is implied by the builder name only |
| Upstream source | **missing** | the e621 listing URL is in `download.py`; the danbooru `gs://danbooru_public/data/` source and the HF mirror revision `e8b74780…` exist only as prose in the agenda |
| Snapshot timestamp (upstream) | **missing** | `download.py` reads the listing's `updated_at` but only for an error message; nothing persists it. `index_meta` has no timestamp at all |
| Download timestamp | **missing** | only the filesystem mtime of the artifact file |
| Remote URI | **missing** | nowhere; `index_meta.artifact_path` is a local path |
| Pinned revision | partly | `index_meta.source_digest` (full SHA-256 of the artifact, or of the extracted content for the artists dump: `importers/danbooru_artists_dump.py:75-89`). No HF commit SHA or GCS object generation is ever recorded |
| Checksums | yes for source artifacts | `index_meta.source_digest`; the projection file itself has no checksum |
| Byte sizes | **missing** for artifacts and projections | only `index_meta.record_count` (rows). Managed media alone has bytes (`asset_locations.byte_size`, `migrations/0004_managed_asset_storage.sql:27`) |
| Schema version | per projection | `index_meta.format` = `lookup-v1` |
| Builder version | yes | `index_meta.builder_version` (`projection.py:362`); baked into the revision string |
| Import scope and coverage | yes | `index_meta.scope` (`full` or `head<n>`), resolved in `ProjectionBuilder.commit` (`projection.py:341-353`); `record_count` |
| Dependencies (source → projection) | one direction, by filename only | `index_meta.artifact_path`; consumed by prune as a basename match (`maintenance.py`, `_execute_index`, `prune` branch). Reverse lookup (which projections use this artifact) requires opening every projection |
| Local availability | derived at read time | `registered_targets` (`projection.py:430`) checks `path.is_file()` and opens the projection; the source artifact's presence is never checked |
| Cache status / class | **missing** | no field says whether anything is disposable |
| Public/private | implicit | `search_index_registrations.private_path` is private by name; `posts.origin` (`export` vs `api`) separates publishable from taught rows inside a projection; nothing classifies the artifact |
| Freshness (extra) | yes | `registered_at`, `last_refreshed_at` (`0032…sql:20-21`); `overlay_generation` |

Three consequences of the mapping:

1. **The revision convention is the de-facto identity.** Every importer builds
   `f"{digest[:12]}-{BUILDER_VERSION}-pending"` (`importers/e621_export.py:188`,
   `e621_artists_export.py:97`, `danbooru_parquet.py:116`, `danbooru_artists_dump.py:133`)
   and `commit` replaces `-pending` with the actual scope. It encodes content,
   builder and coverage in one string — but only 12 hex characters of the digest,
   and it says nothing about *where the content came from*.
2. **The registration row is not the record.** `search_index_registrations` stores
   `snapshot_revision` but the authoritative metadata is the projection's own
   `index_meta`; `_snapshot_from_meta` (`projection.py:148-173`) reads nine keys,
   and the registration is re-validated against it on every `catalog index list`.
   A registry built on the registration table would be a third copy.
3. **Two artifacts cannot be told apart by provenance.** The same danbooru artists
   dump fetched from GCS or from the HF mirror yields the same `source_digest`
   (content is hashed) and therefore the same revision. That is correct for search
   freshness and insufficient for "is this the only copy of the 2026-12-01 export".

## Artifact classes and their eviction rules

| Class | Examples today | Authority | Eviction rule (proposed) |
| --- | --- | --- | --- |
| **Authoritative catalog** | `catalog.sqlite3`, its `<stem>-backups/` pairs | the only record of decisions, review ledgers, discovery state | never evicted by any automated path; covered by the backup document, not by cache budgets |
| **Rebuildable projections** | `<stem>-indexes/<provider>/lookup.sqlite` | derived; reproducible from source artifact + builder | evictable whenever the source artifact is present and pinned; deleting one loses the *taught* rows (`origin='api'`, `teach_log`, `overlay_generation`) — those are not reproducible, so a projection with `overlay_generation > 0` is **not** freely disposable |
| **Bulk reference artifacts** | e621 exports under `downloads/`, `danbooru2026` posts parquet, danbooru public exports under `/mnt/f/DATASETS/…`, `private-exports/` | irreplaceable once the upstream moves (e621's filename is constant, so yesterday's export exists only locally) | evict only when the registry can name a *verified* remote copy (URI + pinned revision + checksum) **and** another local copy exists; never by age or budget alone |
| **Managed media** | content-addressed trees registered in `managed_roots` | the only copy of acquired works | outside the registry's eviction scope entirely; `catalog index prune` never touches them and nothing else should |
| **Caches** | `.part` downloads, `.build-tmp` projections, stale `.restore-tmp`, `/tmp` | none | freely evictable; the one-hour grace in prune is the right idea |

The current hazard, restated from the agenda with the mechanism named:
`catalog index prune --apply` treats **every** file in
`<stem>-indexes/<provider>/downloads/` that is not the `artifact_path` basename of a
currently registered, healthy projection as prunable (`maintenance.py`, prune
branch). That protects the 2023 danbooru artists tar.xz only for as long as the
`danbooru-artists` registration keeps pointing at it; unregister or re-point that
target and the next `--apply` deletes the only known copy. Prune already refuses to
run on broken or path-less registrations — the guard is real, but it is anchored to
registrations rather than to a classification.

## Minimal registry shape (no migration)

Start with a **record convention** layered on the two stores that exist, and add one
file where neither reaches:

1. **Projections: extend `index_meta`, not the registration table.** Add keys
   `source_uri`, `source_revision` (the pinned remote revision: HF commit SHA, GCS
   object generation, e621 listing `updated_at`), `source_snapshot_at`,
   `downloaded_at`, `artifact_byte_size`, `artifact_class`
   (`bulk_reference` | `cache`). `index_meta` is an unversioned key/value table
   (`projection.py:95`) — unknown keys are ignored by older readers, so this needs
   **no migration**; `_snapshot_from_meta` reads the new keys when taught to.
2. **Bulk artifacts that have no projection** (the 21 GCS tables, the HF mirror
   copy, `private-exports/`): one `artifact.json` manifest beside the data, carrying
   the same fields plus `checksums` per file and `copies[]` (location, pinned
   revision, verified date). One artifact, one manifest; the registry is the set of
   manifests. The `catalog-backup-v1` manifest in `backup.py:181-191` is the
   precedent for a self-describing sidecar.
3. **Managed media and the catalog itself**: already registered (`managed_roots`,
   `asset_locations`, the backup manifest); the registry *references* them and adds
   nothing.

**Deferred until the storage-layer benchmark decides formats:** a `catalog_artifacts`
table (artifact id, class, checksum, byte size, remote pin), an
`artifact_dependencies` edge table (artifact → projection), and SQL-level budget
queries. Those need a migration and would freeze a layout that the engine-per-layer
decision may change; the manifest convention above survives any such change because
it describes sources, not storage.

## Lifecycle rules

- **Never evict the last copy.** Any eviction path (prune, budget enforcement,
  materialization cleanup) must first answer "is there a verified second copy?" from
  the registry. No manifest, no recorded remote pin, or an unverified copy means
  **keep**. An unregistered file is treated as irreplaceable — the opposite of
  today's prune default. First application of this rule: list-only mode of a
  registry-aware prune must name *why* each file is prunable.
- **Atomic refresh.** Already the pattern: projections build in `.build-tmp` and
  `os.replace` into place (`projection.py:374`); downloads land in `.part` and are
  replaced only after the published checksum matches (`download.py:122-154`);
  restores copy to `.restore-tmp`, re-hash, then replace (`backup.py:277-289`). Rule:
  a refresh that fails at any point leaves the previous artifact intact and no
  half-written file under the final name. Any new artifact type follows the same
  temp-name → verify → replace sequence.
- **Resumable transfer.** Not available today: an existing `.part` is deleted and
  the download restarts from zero (`download.py:122-124`); the import then re-reads
  the whole artifact. Acceptable for e621's ~7.7 MB–1 GB exports, not for
  multi-GB danbooru material. Rule: a resumable path is worth building only when
  (a) the server advertises range support and (b) the registry records the expected
  size and checksum so a resumed transfer can be verified before replace. Until
  then the rule is "restart cleanly", which the current code does.
- **Budget checks.** Budgets apply to **cache class only**. A configurable byte
  budget per directory class (`downloads/`, `/tmp` scratch) triggers report-first
  eviction of cache-class files, oldest first, never crossing the last-copy rule.
  Rebuildable projections may be evicted under budget **only** when
  `overlay_generation = 0` and the source artifact is registered and present.
- **On-demand materialization.** Means "the registry knows the remote pin and the
  checksum, so a missing local copy can be re-fetched and verified". Depends on the
  remote-backend investigation; the registry contribution is only that the pin and
  checksum are recorded now, while the download still happened.
- **Streaming compressed inputs.** The importers already stream: e621 exports are
  read through `gzip.open` row by row (`importers/e621_export.py:170`), the
  parquet through pyarrow `iter_batches` (`danbooru_parquet.py:84`, `:120`). The
  artists dump is the **exception**: it `extractall`s the tar.xz into a sibling
  directory and keeps it (`danbooru_artists_dump.py:95-100`). With the ~8.5 GiB →
  ~80 GB expansion recorded in the agenda, the rule is: the registry never requires
  an extracted copy; a compressed artifact is the unit of record, and extracted
  intermediates (the sibling directory above, the already-extracted artist tables
  under `private-exports/`) are cache class only while the archive is present.

## Open decisions for the maintainer

1. **Manifest file name and location** for bulk artifacts: `artifact.json` beside
   the data (travels with a copy) versus a central index (one place to query, but
   separable from the data). The recommendation is beside-the-data plus a
   generated combined view.
2. **Default class for unregistered files in `downloads/`**: keep (safe, requires
   explicit registration to prune) or prunable (today's behaviour). The
   recommendation is keep.
3. **Whether taught projections count as disposable.** Losing `overlay_generation`
   rows means re-encountering every taught post; the recommendation is to treat a
   projection with taught rows as a distinct class, "rebuildable with loss", and
   never budget-evict it.
4. **Which existing artifacts get registered first**: the recommendation is the
   three irreplaceable ones — the 2023 artists tar.xz, the 2026-12-01 GCS exports,
   the `danbooru2026` posts parquet.
5. **Whether the remote pin is mandatory** for `bulk_reference` class. Without a
   pin, "rebuildable from remote" cannot be checked; the recommendation is
   mandatory for new imports, best-effort for existing ones.
6. **When to promote the convention to a table** — the recommendation is after the
   storage-layer benchmark, per the agenda's own gate.

## Status

Proposed, awaiting maintainer decision. No code, migration, or OpenSpec change
accompanies this document; implementing any rule above needs a change proposal and
the decisions in the previous section first.
