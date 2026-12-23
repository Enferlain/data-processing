# F — Prioritized completion plan (living baseline, revised 2026-12-23)

Accepted working baseline with the maintainer adjustments from 2026-12-23.
No approximate overall completion percentage is used: the repository has substantial
acquisition, provenance, and evidence infrastructure, while significant foundational
functionality remains unfinished.

## Priority order

0. **Catalog integrity and operational safety** (done 2026-12-23)
1. **Database access and performance** (done 2026-12-23)
2. **Search and browsing**
3. **Activation and utilization of retained data and relationships**
4. **Acquisition and deterministic cross-referencing gaps**
5. **End-to-end workflow integration**
6. **Foundational completeness validation**

## Phase 0 — Catalog integrity and operational safety (**Done 2026-12-23**)

| # | task | status | evidence / notes |
| --- | --- | --- | --- |
| P0.1 | **Create and verify a current catalog backup** | Done | `catalog-backups/20261223T085337Z.sqlite3` (6,094,835,712 bytes, schema 54 pre-migration, SHA-256 `d65f0f9f556706b003b939cc8387109a943f65cfbe364d78b588c818eac2b9a7`, manifest verified, 5m36s). Note: prior newest backup on disk was `20261122T225351Z.sqlite3` (1.1 GB, Nov 22), not Nov 14 (23 MB). |
| P0.2 | **Reconcile stale `running` runs** | Done | Extended `remote-reconcile` with `reconcile_interrupted_lookup_runs`. Reconciled the 2 stale `candidate_lookup_runs` (`53889`, `76303` — 0 requests, 0 results, started 2026-11-15) to `failed`/`local_persistence` with explicit local-interruption diagnostic. Verified 0 `running` across `remote_runs`, `candidate_lookup_runs`, and `media_acquisition_runs`. |
| P0.3 | **Establish integrity baseline + backup lag visibility** | Done | `catalog doctor` passed (`ok: true`, `integrity: ["ok"]`, `foreign_key_violations: []`, backup digest verified, all 12 adapter surfaces ok, 58 s). `backup_doctor_section` now reports non-failing `age_hours`, `byte_size`, `catalog_byte_size`, and lag `warning`. |
| P0.4 | Decide single-member-confirmation semantics (302 confirmed-but-unmembered propositions) | Open | Either materialize single-entity identities or label propositions explicitly; counts must reconcile (`confirmed == members + explicit singletons`). |
| P0.5 | Default backup retention schedule | Open | `backup --keep` remains explicit; decide operational retention policy/schedule separately (do not silently delete historical backups). |

## Phase 1 — Database access and performance (**Done 2026-12-23**)

| # | task | status | evidence / notes |
| --- | --- | --- | --- |
| P1.1 | **Efficient zero-copy read-only query path** (do NOT copy DB into RAM) | Done | Added `CatalogDatabase.open_read_only_query(path, *, allow_wal=True)`: regular/no-symlink probe, SQLite magic header, strict schema match, `query_only=ON`, `foreign_keys=ON`, `busy_timeout=5000`, `mode=ro&immutable=1` when clean (zero sidecars, stability re-check) and `mode=ro` when active WAL frames exist (deferred read tx for snapshot consistency). Kept `CatalogDatabase.open_read_only` intact for strict bounded snapshot tests. |
| P1.2 | **Restore all failing inspection, planning, and export surfaces** | Done | Migrated `reads.py` callers, `acquisition/planning.py`, `library/planning.py`, `projections/service.py`, `storage/verification.py`, and `backup.py` (`restore_catalog` also switched to `shutil.copyfile`). All 13 tested CLI commands succeed on the 5.93 GiB catalog in 0.45–0.62 s and 55–60 MiB peak RSS with zero sidecars left behind. |
| P1.3 | **Eliminate per-item full-catalog snapshots** | Done | `read_connection(database)` borrows live `CatalogDatabase.connection` with `PRAGMA query_only=ON` restored on exit (zero `snapshot_connection` calls). `10× (plan_acquisition + check_planned_item_current)` ran in 9.35 ms total (0.94 ms/item, 49.8 MiB RSS) on live 5.93 GiB catalog. |
| P1.4 | **Add missing indexes from actual live query plans** | Done | **Audit correction**: `media_occurrences(post_id)` was *already* indexed via `sqlite_autoindex_media_occurrences_1(post_id, source_key)`. Migration `0055_query_plan_indexes.sql` added 6 verified covering/partial indexes (`media_occurrences_declared_md5_idx`, `occurrence_assets_asset_idx`, `observations_subject_idx`, `post_participants_account_idx`, `work_representations_occurrence_idx`, `post_relations_target_idx`). Applied in 11.07 s, +9.18 MiB (+0.15%). All 6 target queries switched from `SCAN` to `SEARCH ... USING COVERING INDEX`. |
| P1.5 | **Regression tests** | Done | `tests/test_zero_copy_reads.py` pins `READ_ONLY_SNAPSHOT_LIMIT=1` and forbids `snapshot_connection` across ordinary inspection/planning/export paths, verifies sidecar-free immutable reads, active WAL snapshot isolation, bad-path/journal/schema rejection, and doctor lag warning. |
| P1.6 | **Housekeeping directly relevant to Phase 1** | Done | Removed all 3 duplicate open-rule copies outside `reads.py`, hoisted `_IMAGE_MEDIA_SQL` to `persistence/support.py:IMAGE_MEDIA_SQL`, updated `persistence/README.md`, `remote_sync/README.md`, and `discovery/README.md` dependency sections, and replaced hardcoded schema `54` assertions in `tests/test_catalog_backup.py` with `current_schema_version()`. |

## Phase 2 — Search and browsing

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| P2.1 | Fix search: stop rebuilding FTS per query; maintain index incrementally/event-driven; extend coverage to attribution names/aliases and tag spellings alongside post text and author snapshots | P1.1 | `catalog search <name>` finds danbooru/sankaku attribution artists and tags in <2 s live without full rebuild |
| P2.2 | Collection browsing (`catalog observations` / likes-bookmarks view over retained evidence) | P1.2 | operator can list liked/bookmarked items with provenance |
| P2.3 | `resolve report` (identities, propositions by lane, rule reach) | — | command exists; totals match live baseline |
| P2.4 | Raw payload inspection CLI surface | P1.2 | operator can inspect retained raw payloads safely with redaction |
| P2.5 | Uniform argument shapes (`catalog` positional everywhere; consistent subcommand ordering) | — | consistent CLI grammar across command families |

## Phase 3 — Activation and utilization of retained data and relationships

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| P3.1 | **Works anchoring with ongoing consistency** (not a one-shot run): complete `materialize_works` and hook ongoing write/reprocess paths so new posts stay anchored | P1.4 | `works` covers ≥99% of posts with occurrences AND newly ingested/reprocessed posts maintain anchors automatically |
| P3.2 | **Typed relationships with ongoing consistency**: seed `same_bytes` + provider-declared `post_relations` edges, materialize confirmed candidate→relationship edges, and wire ongoing maintenance when labels/decisions/verifications land | P3.1 | `relationships` populated and stays synchronized as decisions and verified assets change; dossier/exports consume one authoritative source |
| P3.3 | **Investigate the 24,160 hashed local files before adoption** | — | determine current availability on disk, storage location, eligibility, required occurrence-source associations, and whether managed CAS copies are desirable before any adoption run |
| P3.4 | **Automated evidence-based resolution for account candidates** (552 pending) — do not require manual review of all 552 | — | account candidates participate in automated evidence-based policy rules with provenance; only genuinely ambiguous/conflicting residuals surface for operator review |
| P3.5 | **Identity correction, undo, and split functionality** | — | append-only operator surfaces to undo a wrong confirmation, release/rebind accounts or attribution entities, and split an erroneously merged identity while preserving full decision provenance |
| P3.6 | Classify `attribution_urls.url_kind` on write and backfill once | — | zero NULL `url_kind` on new writes; backfill recorded as a bounded run |
| P3.7 | Populate `attribution_identity_conflicts` from disagreement lanes and surface conflicts in review | P3.4 | genuinely conflicting confirmations appear in the conflict table and review queue |
| P3.8 | Consume retained pools and `post_relations` in discovery/acquisition/dossier workflows | P3.2 | pools and parent/version relations are surfaced and usable, not merely stored |

## Phase 4 — Acquisition and deterministic cross-referencing gaps

Provider integration must be measured by **usable retrieval and discovery**, not
merely recognized URL grammars or exposed CLI flags.

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| P4.1 | Admit sankaku to `lookup` CLI and verify live retrieval/discovery behavior | — | `lookup run --provider sankaku` executes and returns provenance-recorded candidates |
| P4.2 | x.com URL resolution in `link_resolution` and documented usable retrieval channel status | — | `fetch --resolve-only` resolves x.com status URLs; matrix distinguishes URL grammar from usable retrieval |
| P4.3 | Execute and wire expansion estimates for pixiv/other plans (`estimate_state=unknown` ×7) | — | expansion plans carry explicit estimates before execution |
| P4.4 | Chunk `discover-links` (per-batch commits) or extract links at retention time | P1.4 | interrupted pass resumes; new rows discovered without full re-scan cost |
| P4.5 | Bind seed-channel raw observations to a platform row or explicit `operator` pseudo-platform | — | zero platform-less raw observations on new writes; backfill bounded |
| P4.6 | Remaining provider gaps (pixiv lookup path, mastodon/safebooru/rule34 usable retrieval vs grammar-only classification) | — | provider matrix explicitly reflects usable retrieval & discovery |

## Phase 5 — End-to-end workflow integration

Workflows must support **actual user intents across all seven audited input types**,
not merely concatenate existing commands.

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| P5.1 | Intent-driven workflow drivers across the seven audited input types (archives/likes DBs, bare local files, URLs, existing catalog accounts/attributions, known hashes, expansion plans, review/correction tasks) | P2–P4 | each intent runs end to end with bounded budgets, resume semantics, provenance linkage, and one summary |
| P5.2 | Catalog-wide holdings/staleness report (coverage classes + changed since DATE) | P3.1, P3.3 | one command answers "what do I have / what's missing / what changed since DATE" |
| P5.3 | Import-order smoke test guarding lazy-import placements | — | suite fails if a documented lazy edge becomes a hard cycle |
| P5.4 | Reconcile or retire dormant credential resolvers (`EnvironmentCredentialResolver`, acquisition `CredentialResolver`) | — | active consumer or explicit contract-only documentation |

## Phase 6 — Foundational completeness validation

1. **Zero-copy live-catalog operation**: every CLI surface succeeds on the live-scale catalog without full-DB copies in memory; inspection commands <10 s, planning/currency checks milliseconds.
2. **Search & browsing**: artists reachable by name/alias (including attribution-only platforms), tags searchable, assets by hash, posts by URL — each <5 s live.
3. **Ongoing data-model consistency**: works ≥99% anchored and maintained on write; relationship graph populated and synchronized with decisions/verifications.
4. **Automated resolution & reversibility**: account candidates handled by automated evidence-based rules; identity undo/split proven with append-only provenance; no queue starving.
5. **Operator safety**: current verified backup, lag surfaced in `doctor`, stale runs reconciled, zero unexpected sidecars on clean read-only access.
6. **Provider honesty & intent workflows**: provider matrix measures usable retrieval/discovery; all seven audited input types have tested end-to-end intent workflows.

## Deferred (explicitly out of foundational scope)

Visual/perceptual similarity (beads `ry2`/`hvs`), ML-assisted anything, general web
UI, second data family.
