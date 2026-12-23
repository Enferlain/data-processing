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
| P0.4 | ~~Decide single-member-confirmation semantics (302 confirmed-but-unmembered propositions)~~ **Audit correction (2026-12-23)** | Closed (not a defect) | All **772/772** confirmed `attribution_match_candidates` (243 entity↔entity + 529 entity↔account) have **every endpoint** present in `identity_attribution_entities` / `identity_accounts` (`confirmed_attribution_unmembered = 0` via `catalog resolve report`). The audit's 302 gap came from counting distinct `identity_attribution_entities.attribution_candidate_id` FKs (470), since each entity row stores only one originating candidate FK when multiple propositions corroborate the same identity. |
| P0.5 | Default backup retention schedule | Open | `backup --keep` remains explicit; decide operational retention policy/schedule separately (do not silently delete historical backups). |

## Phase 1 — Database access and performance (**Done 2026-12-23**)

| # | task | status | evidence / notes |
| --- | --- | --- | --- |
| P1.1 | **Efficient zero-copy read-only query path** (do NOT copy DB into RAM) | Done | Added `CatalogDatabase.open_read_only_query(path)`: regular/no-symlink probe, SQLite magic header, strict schema match, `query_only=ON`, `foreign_keys=ON`, `busy_timeout=5000`, transactional `mode=ro` with `BEGIN` before schema check (concurrent-writer and WAL-transition safe). `immutable=True` is strictly opt-in (used only by `restore_catalog()` on SHA-256-verified offline backups). Kept `CatalogDatabase.open_read_only` intact for strict bounded snapshot tests. |
| P1.2 | **Restore all failing inspection, planning, and export surfaces** | Done | Migrated `reads.py` callers, `acquisition/planning.py`, `library/planning.py`, `projections/service.py`, `storage/verification.py`, and `backup.py` (`restore_catalog` also switched to `shutil.copyfile`). All 13 tested CLI commands succeed on the 5.93 GiB catalog in 0.45–0.62 s and 55–60 MiB peak RSS with zero sidecars left behind. |
| P1.3 | **Eliminate per-item full-catalog snapshots** | Done | `read_connection(database)` borrows live `CatalogDatabase.connection` with `PRAGMA query_only=ON` restored on exit (zero `snapshot_connection` calls). `10× (plan_acquisition + check_planned_item_current)` ran in 9.35 ms total (0.94 ms/item, 49.8 MiB RSS) on live 5.93 GiB catalog. |
| P1.4 | **Add missing indexes from actual live query plans** | Done | **Audit correction**: `media_occurrences(post_id)` was *already* indexed via `sqlite_autoindex_media_occurrences_1(post_id, source_key)`. Migration `0055_query_plan_indexes.sql` added 6 verified covering/partial indexes (`media_occurrences_declared_md5_idx`, `occurrence_assets_asset_idx`, `observations_subject_idx`, `post_participants_account_idx`, `work_representations_occurrence_idx`, `post_relations_target_idx`). Applied in 11.07 s, +9.18 MiB (+0.15%). All 6 target queries switched from `SCAN` to `SEARCH ... USING COVERING INDEX`. |
| P1.5 | **Regression tests** | Done | `tests/test_zero_copy_reads.py` pins `READ_ONLY_SNAPSHOT_LIMIT=1` and forbids `snapshot_connection` across ordinary inspection/planning/export paths, verifies sidecar-free immutable reads, active WAL snapshot isolation, bad-path/journal/schema rejection, and doctor lag warning. |
| P1.6 | **Housekeeping directly relevant to Phase 1** | Done | Removed all 3 duplicate open-rule copies outside `reads.py`, hoisted `_IMAGE_MEDIA_SQL` to `persistence/support.py:IMAGE_MEDIA_SQL`, updated `persistence/README.md`, `remote_sync/README.md`, and `discovery/README.md` dependency sections, and replaced hardcoded schema `54` assertions in `tests/test_catalog_backup.py` with `current_schema_version()`. |

## Phase 2 — Search and browsing (**Done 2026-12-23**)

| # | task | status | evidence / notes |
| --- | --- | --- | --- |
| P2.1 | **Incremental FTS5 search + attribution names/aliases + tags** | Done | Added `attribution_search` and `tag_search` FTS5 tables + `rowid`-keyed incremental triggers across `posts`, `post_participants`, `account_snapshots`, `attribution_names`, and `tags` (in `_initialize_search()`), plus `migrations/0056_search_fts_incremental.sql` (`attribution_tag_links_tag_idx`). Removed per-query rebuild from `database.search()` (and N+1 `platforms` lookup). Added read-only `projections/search.py:search_catalog()`; `catalog search` runs read-only unless `--rebuild` is passed. One-time live backfill: **3.917 s** (`201,710` posts, `3,156` attribution names, `162,771` tags), **+20.81 MiB** total growth. Live `catalog search butterchalk`: **0.546 s / 57.7 MiB RSS** (finds 3 attribution entities, 5 tags, 5 linked posts, zero sidecars). |
| P2.2 | **Collection browsing (`catalog observations`)** | Done | Added `projections/observations.py:list_observations()` and `catalog observations <catalog> [--event liked|bookmarked] [--platform] [--source-kind] [--limit] [--after]`. Live `observations --event bookmarked`: **0.515 s / 55.9 MiB RSS**. |
| P2.3 | **`catalog resolve report`** | Done | Added `resolution/report.py:resolution_state_report()` and `catalog resolve report <catalog>`. Live: **0.657 s / 59.7 MiB RSS**; verified 433 identities, 552 pending account candidates, 772 confirmed attribution candidates with **0** unmembered endpoints, 1,513 `decision_provenance` rows across 6 rules. |
| P2.4 | **Raw payload inspection CLI (`catalog raw list|show`)** | Done | Added metadata-only `list_raw_observations()` and redacted, bounded `get_raw_observation()` in `remote_sync/queries.py` (reuses `SECRET_PARAMETER_NAMES`, `CREDENTIAL_QUERY_PARAMS`, `sanitize_url`, path redaction, `max_bytes` truncation). Live: `raw list` **0.463 s / 55.3 MiB**, `raw show` **0.494 s / 55.3 MiB**. |
| P2.5 | **Uniform CLI argument shapes** | Done (`ingest`) | Normalized all three `ingest` subcommands (`x-likes-db`, `xarchive`, `folder`) from `--catalog` flag to positional `<catalog> <source>`, matching every other catalog command family. Note: `relationships show/review --relationship-id` remains a minor non-`catalog` inconsistency for future cleanup. |

## Phase 3 — Activation and utilization of retained data and relationships (**Implemented & reviewed 2026-12-23**)

| # | task | status | evidence / notes |
| --- | --- | --- | --- |
| P3.1 | **Works anchoring with ongoing consistency** | Done | `CatalogWrites.upsert_media()` anchors every post with occurrences into `works` + `work_representations` automatically (insert & update paths); `ensure_work_anchor()` also links newly added occurrences on existing anchors. Live `works materialize`: **149,484** created + **45,831** existing (**195,315/195,315 = 100%** of posts with occurrences), **150,229** representations linked. |
| P3.2 | **Typed relationships with ongoing consistency** | Done | Added `sync_same_bytes_for_asset()` (matching `_seed_same_bytes` exact evidence shape, O(k) when given `occurrence_id`), hooked in `acquisition/publication.py` and `storage/adoption.py`; added `sync_parent_relation()`, hooked in `remote_sync/persistence.py`; hooked `MatchReviewService.review("post:X", "confirmed")` to materialize and return `materialization`. Live `relationships seed`: **65 `same_bytes`**, **20,784 `parent_of`** (plus 1 pilot `same_work` = **20,850** rows). |
| P3.3 | **Investigate the 24,160 hashed local files before adoption** | Done (no copy; revised policy 2026-12-23) | Documented in [local-files-assessment.md](local-files-assessment.md): **61.94 GiB** (24,145 distinct SHA-256) on `/mnt/e/grabber` (504/504 sampled exist on disk), 245 already in `assets`, 24,059 (99.6%, 61.77 GiB) match `media_occurrences.declared_md5`, **0** `occurrence_sources` rows exist yet. **Maintainer decision (2026-12-23)**: do **not** copy 61.94 GiB into CAS and do **not** register ephemeral local source folders in `managed_roots` (they are pickup-only). Replaced with append-only `location_checks` + dry-run-first `catalog locations link-seeds` / `verify` (schemas 57–59). |
| P3.9 | **Append-only source revisions & transient location history** | Done (schemas 57–59) | Added `post_revisions`, `media_occurrence_revisions`, `occurrence_source_revisions` (schema 57), chronological `*_revision_observations` (schema 58 — `A → B → A` reconstructable without duplicating payloads), `location_checks` (storage CHECK forbids `managed_root_id` unless `location_kind='managed_cas'`), covering partial indexes (schema 59), host/family-only volatile URL param stripping (unknown hosts preserved verbatim; trailing-dot safe), `O_NOFOLLOW` baseline-preserving `verify`, untruncated revision conflict flags, and dossier `locations_and_revisions` summary. Live: `link-seeds --apply` linked **24,044** distinct sightings → **47,047** `location_checks` (`18,786` ambiguous, `101` unmatched, `0` conflicting seed MD5s, `0` source roots, `0` bytes copied); baseline `backfill-revisions` stamped **201,710** post + **196,408** occurrence + **1,142** source revisions and observations. |
| P3.4 | **Automated evidence-based resolution for account candidates** (`R10_official_account_link`) | Done (applied live 2026-12-23) | Added conservative rule `R10_official_account_link` (`stance='supports'`, fail-closed on contradicting evidence, reversed-pair/peer-set rejections, identity conflicts, self-links, mismatched `link_observations.subject_account_id`, and any non-profile supporting `official_link`; allows `account.website`, `account.bio`, `account.profile`, `account.social`). Live audit verified **539/539** supporting rows on the **528** pending resolved candidates; `91/91` overlap with existing identities agreed (**0** conflicts). Applied **528/528** (`errors=0`, `24` unresolved target refs remain pending, `865` total identities, `2,041` `decision_provenance` rows, `0` split, `0` unmembered). |
| P3.5 | **Identity correction, undo, and split functionality** | Done | Added `catalog identity show|undo|split` (`cli_commands/identity.py`) backed by atomic `split_identity()` and guarded `undo_decision()` (verifies latest active `confirmed`/`bound` decision; rejects `--state rejected` on handle bindings) with full append-only provenance. |
| P3.6 | **Classify `attribution_urls.url_kind` on write and backfill once** | Done | Added `classify_attribution_url()` (never emits `'domain'`, handles trailing dots/scheme-less URLs/subdomains) wired into `persistence/metadata.py` writes. Live backfill: **7,900** updated, **0** remaining NULL. |
| P3.7 | **Surface `attribution_identity_conflicts`** | Done | Added `list_attribution_conflicts()`, `catalog identity conflicts` (with `limit > 0` check), and `attribution_identity_conflicts` summary in `catalog resolve report`. Live count currently `0` (all 772 confirmed attribution candidates unified, 0 split, 0 unmembered). |
| P3.8 | **Consume retained pools and `post_relations` in dossier** | Done | Fixed `dossier.py` `same_bytes` (`media_occurrence`↔`media_occurrence`), `same_work` (`work`↔`work`) disagreements (guarded against dangling works), intra-artist `parent_relations` deduplication (including `quote`/`reply`/`unresolved`), TEMP `_dossier_occurrences` (avoiding double scan), enriched `pools` (`platform`, `observed_at`, `member_count=None` when no `pool_observations`, `position`), and `url_kind` `None` (not `"None"`). |

## Phase 4 — Acquisition and deterministic cross-referencing gaps (**Done 2026-12-23**)

Provider integration must be measured by **usable retrieval and discovery**, not
merely recognized URL grammars or exposed CLI flags.

| # | task | status | evidence / notes |
| --- | --- | --- | --- |
| P4.1 | Admit sankaku to `lookup` CLI and verify live retrieval/discovery behavior | Done | Added `sankaku` (`SANKAKU_INSTANCES`) to `cli_commands/lookup.py` (replacing silent `SHARKGONE` fallback with explicit dict + `ValueError`) and `SANKAKU` to `discovery/planning.py:LOOKUP_PROVIDERS`. Live `lookup plan post:3558 --provider sankaku --strategy declared_md5` verified. Live execution requires Sankaku credentials. |
| P4.2 | x.com URL resolution in `link_resolution` and documented usable retrieval channel status | Done | Added `_X_HOSTS` + `_x` (trailing-dot safe). Initially guarded behind `FETCHABLE_PLATFORMS = RESOLVED_PLATFORMS - {"x"}`; subsequently wired `adapters/x.XAdapter` (wrapping `x_likes.provider.FxTwitterClient`), setting `FETCHABLE_PLATFORMS = RESOLVED_PLATFORMS`. Live-verified end-to-end via `catalog fetch https://x.com/i/status/1607560497536307200` (`status: complete`). |
| P4.3 | Execute and wire expansion estimates for pixiv/other plans (`estimate_state=unknown` ×7) | Done | Added `_pixiv_estimate()` reading HTTP 200 `pixiv-app-v1` `profile.total_illusts` (preferring newer `retained_probe` via parsed ISO timestamps; never mutating the 7 immutable historical plans). Live `library plan account:4495` returns `estimate: {state: "count", count: 338, source: "provider_estimate"}`. |
| P4.4 | Chunk `discover-links` (per-batch commits) or extract links at retention time | Done | Added `0060_discovery_run_checkpoints.sql`, keyset-paged `LinkOccurrenceScanner.iter_batches()` (`ael.account_external_link_id` cursor), per-batch commits with `AND complete = 0` + `rowcount == 1` concurrency guards, exact `max_batches` cutoff (no phantom `failed` counts), and `--batch-size`/`--max-batches`/`--resume-from` CLI flags. |
| P4.5 | Bind seed-channel raw observations to a platform row or explicit `operator` pseudo-platform | Done (writers fixed; backfill note) | Bound `platform=` on `RawRecord` in `imports/xarchive.py`, `imports/x_likes_db.py`, and `seeding/service.py`. **Audit correction**: all **3,148** live NULL-platform `raw_observations` already belong to concrete platforms (**3,147** `xarchive` → `x`, **1** `operator_seed` `3177` → `e926`); zero `operator` pseudo-platform needed. |
| P4.6 | Remaining provider gaps (pixiv lookup path, mastodon/safebooru/rule34 usable retrieval vs grammar-only classification) | Done | Updated [provider-matrix.md](provider-matrix.md): separated grammar-only `mastodon` from retrieval-capable (untested live, no lookup) `safebooru`/`rule34`, marked `pixiv` no lookup path, fixed live lookup/failure counts (`sankaku`: 175 lookup runs, 131 `unavailable` `fetch_attribution` runs; `sharkgone`: 174 lookup runs). |
| P4.7 | **Better Sankaku retrieval/refresh strategy** (maintainer note 2026-12-23) | Documented follow-up | Added layered strategy in [provider-matrix.md](provider-matrix.md#b4-dedicated-follow-up--sankaku-signed-url--refresh-strategy-p47) preserving the provider-neutral location model (148,895/148,895 Sankaku occurrences carry signed URLs + `declared_md5`). |

## Phase 5 — End-to-end workflow integration (**Done 2026-12-23**)

Workflows must support **actual user intents across all seven audited input types**,
not merely concatenate existing commands.

| # | task | status | evidence / notes |
| --- | --- | --- | --- |
| P5.1 | Intent-driven workflow drivers across the seven audited input types (archives/likes DBs, bare local files, URLs, existing catalog accounts/attributions, known hashes, expansion plans, review/correction tasks) | Done | Added `src/media_catalog/workflows/` (`WorkflowBudget`, `WorkflowSummary`, 7 in-process drivers) and `cli_commands/workflow.py` (`catalog workflow archive|file|url|hash|subject|expand|review`). Offline/dry-run by default; read-only intents use `read_connection`; single-file `file` intake never sweeps `path.parent` or copies bytes; `resolve` apply respects digest acknowledgement. |
| P5.2 | Catalog-wide holdings/staleness report (coverage classes + changed since DATE) | Done | Added `projections/holdings.py:catalog_holdings_report()` and `catalog holdings [--since DATE] [--platform KEY]` (zero-copy `read_connection`, O(N + M) lookup sets for `location_checks`/`discovery_file_seeds`/`assets`, explicit `scope` label). |
| P5.3 | Import-order smoke test guarding lazy-import placements | Done | Added `tests/test_import_order.py` (27 clean subprocess smoke imports with 30 s timeout + 8 documented lazy-edge `sys.modules` guards). |
| P5.4 | Reconcile or retire dormant credential resolvers (`EnvironmentCredentialResolver`, acquisition `CredentialResolver`) | Done | Marked both explicitly **contract-only** (no production consumer) in docstrings and `remote_sync/README.md` + `acquisition/README.md`, pointing to active `credentials.py` / `adapters/credentials.py`. |

## Phase 6 — Foundational completeness validation (**Done 2026-12-23, schema 61**)

1. **Zero-copy live-catalog operation**: every CLI surface succeeds on the live-scale catalog without full-DB copies in memory; inspection commands <10 s, planning/currency checks milliseconds.
2. **Search & browsing**: artists reachable by name/alias (including attribution-only platforms), tags searchable, assets by hash, posts by URL — each <5 s live.
3. **Ongoing data-model consistency**: works ≥99% anchored and maintained on write; relationship graph populated and synchronized with decisions/verifications; revision-aware `same_bytes` and `occurrence_asset_revisions` added in schema 61.
4. **Automated resolution & reversibility**: account candidates handled by automated evidence-based rules (`R10` stratified-validated; `cid=507` undone via decision `529`); identity undo/split proven with append-only provenance; no queue starving.
5. **Operator safety**: verified schema-60 (`20261223T111150Z.sqlite3`, 6.10 GiB) and schema-61 (`20261223T145110Z.sqlite3`, 6.12 GiB, SHA-256 `944f7498...`) backups, lag surfaced in `doctor`, stale runs reconciled, zero unexpected sidecars on clean read-only access.
6. **Provider honesty & intent workflows**: provider matrix measures usable retrieval/discovery (including live-verified `adapters/x/` single-post fetch and `location_checks` writers for `managed_cas`/`remote_*`/`api_refresh`); all seven audited input types have tested end-to-end intent workflows. Full suite passed after schema-61 pass: `1,776` passed, `9` skipped, `0` failed; `catalog doctor` green (`12/12` adapters).

## Deferred (explicitly out of foundational scope)

Visual/perceptual similarity (beads `ry2`/`hvs`), ML-assisted anything, general web
UI, second data family.
