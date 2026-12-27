# Changelog

<!-- markdownlint-disable MD024 -->

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Rules:

- Use proper sub titles "Added", "Changed", "Removed" and "Fixed"
- Keep proper track of days for where entries should go
- Be concise and mention all changes without necessarily detailing each one

## [2026-12-27]

### Fixed

- **Stray text in `persistence/lookup.py` SQL insert** — removed accidental text on line 25 of `begin_candidate_lookup()` that broke `ruff` and every lookup run insert.
- **Expired cooldown timestamps in `tests/test_interleaved_acquisition.py`** — computed recent terminal-failure timestamps relative to `datetime.now(UTC)` so cooldown tests no longer age out past `_DEAD_COOLDOWN_DAYS = 7`.
- **Minor cleanup in `remote_sync/pools.py`** — removed unused `platforms` join from `_BACKFILL_SQL` and passed the resolved `platform_row` into `_mine_post_pools()`.

## [2026-12-26]

### Added

- **Catalog growth notes** — [docs/research/catalog-growth.md](docs/research/catalog-growth.md): measured size breakdown of the live catalog (63% tag storage), what one re-observation pass adds under the current write path, and methods to bound it; evidence only, no decision.

## [2026-12-25]

### Added

- **Hash lookup anchors (schema 62, `migrations/0062_hash_lookup_seeds.sql`)** — a bare operator-supplied MD5 with no retained post or file seed now anchors `catalog workflow hash --live --lookup-provider`: new `discovery_hash_seeds` table (one row per value) and a fourth mutually-exclusive `seed_hash_id` on `candidate_lookup_runs` (table rebuilt with every run, id, child reference, named index, and immutable-inputs trigger preserved). `hash:ID` seeds plan exactly one `declared_md5` material (`provenance_kind=discovery_hash_seed`: declared, never verified bytes), persist, resume through the shared `stored_seed()`, and interpret to `post_match` results with no post or file claims. The offline scan reports `hash_seeds` and suggests the live command; a SHA-256 without a retained anchor is refused with a reason (`candidate_lookup/`, `records/lookup.py`, `persistence/lookup.py`, `workflows/drivers.py`; OpenSpec change `add-hash-lookup-anchors`).
- **e621 pool backfill pass (`catalog reprocess pools <catalog> [--provider e621|e926] [--limit N] [--dry-run] [--json]`)** — `backfill_post_pools()` in `remote_sync/pools.py` mines `pools[]` from retained e621-family post raws into `post_pool_observations` at each raw's own `observed_at` with `raw_observation_id` provenance: idempotent, single-transaction, batch-limited, exact dry run, skip counters for malformed, empty, and unretained cases, zero network, no run row. The observation digest now lives in `post_pool_observation_digest()` shared by the writer and the pass (OpenSpec change `add-e621-pool-backfill`).
- **Planning artifacts for parked features** — OpenSpec change `add-custom-import-rules` (config-driven custom import rules; first slice: strict JSON rule file with a JSONL reader that links local files to extracted hashes as ordinary file seeds under rule-digest provenance) and `add-sankaku-batched-refresh` (windowed Sankaku md5 refresh sized against the signed-URL TTL, Layer 0 local-pickup skip, one run row per window, with a delta to the per-item signed-URL interleave requirement).
- **Storage research starting points** — `docs/decisions/artifact-registry.md` (registry field map against existing columns, artifact classes with eviction rules, lifecycle rules), an off-site backup and retention proposal in [docs/research/storage-reference-data-agenda.md](docs/research/storage-reference-data-agenda.md), and a bounded storage-engine benchmark harness (`scripts/storage-bench/`) with its first evidence document [docs/research/storage-engine-benchmark.md](docs/research/storage-engine-benchmark.md).

### Fixed

- **`workflow hash` and `workflow file` live lookup refused every provider** — `_run_bounded_lookup()` tested the provider string against `LOOKUP_PROVIDERS`, a tuple of provider instances, so every `--live --lookup-provider` call raised and the error path itself crashed on `sorted()`; providers are now matched by `platform_key`, and the check runs before any hash seed is registered.
- **Lookup run inspection misreported file-seeded runs** — `_public_run()` formatted them as `post:<file seed id>`; it now maps every seed column to `kind:id`.

## [2026-12-23]

### Added

- **Exploration research docs (`docs/research/capability-exploration.md`, `docs/research/exploration-and-possibilities.md`)** — placed and renamed `raw1.md`/`raw2.md` under `docs/research/` with exploration status metadata, relative repository links, cross-links between the two documents, and entries in `docs/README.md`.
- **X single-post adapter (`src/media_catalog/adapters/x/`, `tests/test_x_adapter.py`)** — wraps `x_likes.provider.FxTwitterClient` (added single-attempt `fetch_status_response()` supporting bare `httpx.Client()` without `base_url`) behind the standard `Adapter` contract with raw-envelope retention for `404`/`401` tombstones, RFC-2822/ISO-8601 UTC timestamp normalization, `post_id` mismatch rejection, `type == 'url'` bio facet extraction, `adapters/factory.py` registration, and `FETCHABLE_PLATFORMS = RESOLVED_PLATFORMS`. Live-verified end-to-end via `catalog fetch https://x.com/i/status/1607560497536307200` (`status: complete`, `remote_runs: 1`, `raw_observations: 1`, `posts: 1`, `accounts: 1`, `post_participants: 1`, `media_occurrences: 2`, `location_checks: 2`).
- **Revision-aware acquisition, work-graph, and workflow regression tests (`tests/test_revision_acquisition_and_work_graph.py`)** — covers signed-URL rotation digest stability, `A → B → A` satisfaction & exact revision binding under concurrent metadata updates, derivative classification, `work_graph.py` obsolete-vs-legacy asset handling, and strictly identity-scoped `run_subject_workflow()`.
- **Foundational integration and validation pass (schema 61, `migrations/0061_revision_integrity_and_indexes.sql`)** — added append-only `occurrence_asset_revisions` (linking verified assets to the exact `media_occurrence_revision_id` and `match_status` without changing `occurrence_assets`'s PK), unique expression index `occurrence_sources_null_root_uidx` (fixing SQLite `NULL != NULL` duplicates for `managed_root_id IS NULL`), and partial case-insensitive indexes on `media_occurrences`, `media_occurrence_revisions`, and `location_checks` (+20.34 MiB live; `EXPLAIN QUERY PLAN` seeks verified on schema 61). Added `src/media_catalog/locations/README.md` and `src/media_catalog/workflows/README.md`, and expanded regression coverage in `tests/test_zero_copy_reads.py` and `tests/test_locations_revisions.py`.

### Changed

- **Current-state documentation sync** — reconciled [docs/audit/README.md](docs/audit/README.md), [completion-plan.md](docs/audit/completion-plan.md), [capability-matrix.md](docs/audit/capability-matrix.md) + `.json`, [provider-matrix.md](docs/audit/provider-matrix.md), [docs/architecture.md](docs/architecture.md), [README.md](README.md), [ROADMAP.md](ROADMAP.md), and subsystem READMEs (`adapters/`, `acquisition/`, `relationships/`) with schema-61 state (`adapters/x/`, `FETCHABLE_PLATFORMS = RESOLVED_PLATFORMS`, `location_checks` production writers, `mode=ro` default, `PLAN_VERSION = "media-acquisition-plan-v2"`, `same_bytes` current-revision guard, schema-61 backup `20261223T145110Z.sqlite3`, `1,776` passed / `9` skipped); marked `live-baseline.md` and `workflow-assessment.md` as schema-54 snapshots; documented `review`, `identity`, `holdings`, `observations`, `raw`, `locations`, `workflow`, `resolve report`/`--identity-id`, `sankaku` lookup, and `x.com` status fetch in [docs/tools/media-catalog.md](docs/tools/media-catalog.md).
- **Docstring hygiene rule (`AGENTS.md`, `openspec/config.yaml`)** — documented the convention not to put or leave bead IDs, OpenSpec/change names, task/phase/roadmap labels, review-round/finding citations, or plan/decision doc references in source or test docstrings and comments.
- **Docstring & comment cleanup across `src/` and `tests/`** — removed bead IDs (`data-processing-*` and short IDs), OpenSpec/change tags, review-round/finding citations, roadmap/phase/task labels, and plan/decision doc references across 175 Python files while preserving technical rationale and keeping executable AST identical (excluding `migrations/`, `vendor/`, `docs/`, and runtime strings).
- **Subject-scoped full resolution policy (`R1`–`R10`)** — added optional `identity_id` scoping to `run_resolution()` (`src/media_catalog/resolution/report.py`) and `--identity-id` to `catalog resolve run` (`src/media_catalog/cli_commands/resolve.py`), building `WorkComponentIndex` lazily only when attribution candidates are in scope, skipping R3/R6/R7 handle binds when the target account belongs to another identity or the handle reference is shared with pending candidates outside scope, copying `account_abstained` before computing `report_digest` (recording R10 apply-time errors separately in `apply_failures`), and keeping unscoped digests/CLI call shapes unchanged. Wired `run_subject_workflow()` (`src/media_catalog/workflows/drivers.py`) through `run_resolution(..., identity_id=...)` with full `acknowledge_dry_run` enforcement (replacing the prior R10-only loop).
- **Revision-aware `same_bytes` relationships and auto `pair_labels` (`data-processing-wwox`)** — extracted `current_verified_occurrence_assets()` and `DERIVATIVE_RELATIONSHIPS` in `src/media_catalog/work_graph.py` as the shared contract for both `work_graph.py` and `relationships/seed.py` (using PK-prefix/index-driven queries without correlated `LIMIT 1` subqueries, guarding metadata-only bumps against derivative `mo.role`, and checking `asset-sha256` evidence inline only for confirmed `same_bytes` rows). Stopped `_seed_same_bytes()` and `sync_same_bytes_for_asset()` from emitting `same_bytes` on derivative, `hash_mismatch`, or superseded revision links; filtered hash-seeded `same_bytes` edges and auto-confirmed `identical_md5` `pair_labels` (`relation_note LIKE 'auto:%'`) in `work_graph.py` against current revision state while keeping human verdicts unconditional. Fixed `autoconfirm_identical_md5_pairs()` and the `A1` queue query in `src/media_catalog/labeling/queue.py` to use `LOWER(declared_md5)`, exclude empty strings and unavailable occurrences, and enforce `m1.post_id < m2.post_id` (preventing `CHECK (post_a_id < post_b_id)` failures).
- **Revision-aware acquisition & work relationships (`PLAN_VERSION = "media-acquisition-plan-v2"`)** — added `source_revision_id` to `PlannedAcquisitionItem` (outside pinned `records/`), dropped `raw_observation_id` from `material` so volatile signed-URL rotation keeps the same `material_digest`, tightened `_satisfied_asset()` to require `material_digest` and declared-hash agreement (excluding derivatives), extended `CatalogWrites.link_asset()` to bind `occurrence_asset_revisions` to the exact acquired revision (without mixing hashes from other revisions), mapped `sample`/`preview`/`thumbnail`/`derivative` variants to derivative relationships in `acquisition/publication.py`, and updated `work_graph.py` to exclude obsolete/conflicting/derivative links while allowing metadata-only revision bumps on matching hashes and honoring legacy links without inventing history.
- **Location observation production writers** — wired `record_location_check` into `acquisition/publication.py` (`managed_cas` `download`/`cas_verify`, `remote_*` `hash_mismatch`), `acquisition/service.py` (failed/expired/deleted/missing/available `remote_*` using the same final HTTP attempt's status & ETag, guarded on oversized URLs and non-network outcomes), `storage/adoption.py` (`managed_cas` `cas_verify`), and `remote_sync/persistence.py` (`api_refresh`, suppressed during offline `reprocess.py`). Tightened `classify_remote_location_kind()` to check actual volatile signing query keys and truncated `etag` to 1000 chars.
- **Disconnected workflow & provider completion** — added bounded deterministic external lookup (`--live --lookup-provider`, validated against `LOOKUP_PROVIDERS`, returning `unmatched_seed_ids` directly from `link_discovery_file_seeds()`, and never passing `asset_id` as `file:<id>`) to `workflow file` and `workflow hash`; made `workflow subject` strictly identity-scoped (evaluating only pending `R10` account candidates touching `identity_id`; refusing silent catalog-wide mutation); surfaced exact correction command templates in `workflow review` (`confirm|reject|pending`, `undo`, `split`); fixed `NormalizedPageWriter._write_media` so non-MIME `media_type` (`"photo"`) is not copied into `mime_type`.
- **R10 `cid=507` correction & live Sankaku validation** — returned `cid=507` (decision `505`, provenance `2018`) to `pending` via `catalog identity undo` (new decision `529`; `identity:224` detached unavailable `pixiv:9153585`). Located credentials via `load_credentials()`, live-verified `catalog lookup run post:166466 --provider sankaku --strategy declared_md5` (`candidate_lookup_run_id: 77334`, `status: complete`, `result_count: 1`), and proved `/v2/posts/keyset` supports **comma-separated multi-MD5 batching** (`md5:<m1>,<m2>` → 2 hits in `0.17 s`). Live schema-61 `catalog doctor` green (`ok: true`, `integrity: ["ok"]`, `foreign_key_violations: []`, `search_backend: fts5`, `12/12` adapters) and verified backup `20261223T145110Z.sqlite3` (`6.12 GiB`, SHA-256 `944f7498f3cba00bf706662c951d3568de283ddb717e7b6044dad6e13bc85768`). Full suite: `1,776` passed, `9` skipped, `0` failed after updating 8 WAL-mode sidecar assertions and 1 e621 variant-relationship assertion.
- **Transactional zero-copy read-only access** — `CatalogDatabase.open_read_only_query()` now defaults to ordinary lock-safe `mode=ro` on mutable live catalogs (including cleanly checkpointed WAL-mode DBs); `immutable=True` is strictly opt-in (used only by `restore_catalog()` on SHA-256-verified backups) and fails closed on any non-empty `-wal` (including `1..32`-byte headers). `read_only_connection()` executes `BEGIN` before `_check_current_version()`, moving the active-WAL `OperationalError` wrapper around the first SQL execution; `AssetStorageVerifier.verify()` uses `read_connection()`; `imports/x_likes_db.py`, `search_index/projection.py`, and `discovery/lexical.py` enforce `.as_uri()`, `PRAGMA query_only = ON`, `busy_timeout = 5000`, and safe cleanup on setup error; `backup.py` rejects symlink backups.
- **Source-revision and consumer unification** — aligned `media_occurrences.declared_md5`/`declared_sha256` and `occurrence_sources.source_identity` to recency-guarded keep-latest semantics matching `*_revisions`; switched `is not None` checks in `upsert_post`/`upsert_media` `comparable` (including `declared_*`); coalesced out-of-order partial updates against the latest observation `<= observed_at` (including `rev_created_at`); handled `occurrence_sources` NULL-root upserts deterministically; routed `tombstone_posts()` through `post_revisions` + `post_revision_observations` with `strip_volatile_url_params(..., platform=...)`; ordered `list_source_revisions()` by latest observation time DESC (`A → B → A` shows `A` first) and separated `asset_hash_conflict` (excluding derivatives) from `matched_historical_revision`; matched `link_discovery_file_seeds()` against both current and historical MD5/SHA-256 with optional `session_id` scoping; normalized `LOWER()` across `acquisition/interleaved.py`, `work_graph.py`, and `resolution/policy.py`; stripped volatile params in `acquisition/planning.py` `material_digest`.
- **R10 stratified validation & guard** — audited all 528 live `R10_official_account_link` confirmations (`66` reciprocal, `436` R10-only uncorroborated, `6` conflicting target X links all same-person/alt, `identity:179` verified canonical Danbooru duo `tamaki_iori`, `1` unavailable target `cid=507` `pixiv:9153585`). Added fail-closed unavailable-target guard in `evaluate_r10_account()`.
- **Workflow & provider integration** — fixed `--auto` apply gating in `archive` and `subject`; scoped `file` seed linking by `session_id`; preserved `"partial"` status in `url`; extended `hash` to query `media_occurrence_revisions`, `asset_fingerprints` (`fingerprint_kind`-indexed), and `discovery_index_hits` with latest-status `local_pickup_present` and concrete mirror hints; added identity-scoped `subject_scope` + `identity_portfolio()` totals to `subject`; added `--live`/`--resume-from` (validated) executing/resuming `ArtistLibraryExpansionService` in `expand`; surfaced paused/failed `remote_runs` and deferred `discovery_steps` in `review`; preferred unsigned mirrors before expiring Sankaku URLs in `library/portfolio.py`; live-verified anonymous X post retrieval via existing `x_likes.provider.FxTwitterClient` (HTTP 200 in 0.16 s — disconnected from `adapters/`, not externally blocked).
- **Housekeeping & audit sync** — split 1,150-line `src/media_catalog/locations.py` into `src/media_catalog/locations/{__init__,checks,pickup,revisions}.py` (preserving public facade parity); updated package/CLI/projection/relationship READMEs, `docs/architecture.md`, `docs/audit/README.md`, `docs/audit/provider-matrix.md`, and synchronized `docs/audit/capability-matrix.{md,json}` to schema 61.

### Fixed

- **`projections/works.py` dropped all live verified assets** — `works.py` filtered `oa.relationship = 'exact_bytes'` while all 1,135 live `occurrence_assets` rows use `'downloaded'` (and adoption uses `'reference'`); widened to `IN ('downloaded', 'reference', 'exact_bytes')` (verified live `work_id=99` → `4f69664c2e27...`).
- **`projections/holdings.py` unmatched-seed key** — included `md5` alongside `(source_path, sha256)` when comparing `discovery_file_seeds` against `location_checks`.
- Addressed all findings from two parallel independent Helium High reviews (including `replan_library_execution` `seed_attribution_id` KeyError, `run_expansion_workflow` result keys, `portfolio_summary` `"totals"` key, stale `local_pickup_present`, index-defeating `LOWER()` calls, `tombstone.py` platform URL stripping, and `link_asset` derivative `relationship` classification).

### Added

- **Phase 6 foundational completeness validation** — full repository gates passed (`uv run ruff check .`, `uv run ty check src`, `uv run pytest -q`: `1,768` passed, `9` skipped, `0` failed in `20m26s`). Live schema-60 `catalog doctor` passed (`ok: true`, `integrity: ["ok"]`, `foreign_key_violations: []`, `search_backend: fts5`, `12/12` adapters ok, zero stray `-wal`/`-shm` sidecars after `PRAGMA wal_checkpoint(TRUNCATE)`). Created verified schema-60 backup `20261223T111150Z.sqlite3` (`6,547,927,040` bytes / `6.10 GiB` compacted, SHA-256 `268129985d9129fb578ddd2c2879dced39d2088815a830efc0898639811929d4`). Updated living capability matrix (`docs/audit/capability-matrix.{md,json}`) to schema 60.
- **Phase 5 intent-driven workflows, catalog-wide holdings report, import-order guards, and contract-only credential docs (`P5.1`–`P5.4`)** — added `src/media_catalog/workflows/` (`WorkflowBudget`, `WorkflowSummary`, in-process drivers for `archive`, `file`, `url`, `hash`, `subject`, `expand`, `review`) and `cli_commands/workflow.py` (offline/dry-run default, read-only intents via `read_connection`, single-file `file` intake without sweeping `path.parent`, digest-gated resolve apply, lazy-imported workflow package); added zero-copy `projections/holdings.py:catalog_holdings_report()` and `catalog holdings [--since DATE] [--platform KEY]` using O(N + M) lookup sets across `assets`, `location_checks`, and `discovery_file_seeds` with explicit `scope` labeling; added `tests/test_import_order.py` (27 clean subprocess smoke imports with timeout + 8 lazy-edge `sys.modules` guards); marked `EnvironmentCredentialResolver` and acquisition `CredentialReference`/`CredentialResolver` contract-only; fixed pre-existing `_dossier_occurrences` uncommitted temp-table transaction leak in `projections/dossier.py`. Addressed findings from two parallel independent Helium High Phase 5 reviews.
- **Phase 4 acquisition and deterministic cross-referencing gaps (`P4.1`–`P4.7`, `migrations/0060_discovery_run_checkpoints.sql`)** — admitted `sankaku` to `lookup` CLI (`cli_commands/lookup.py`, replacing the silent `SHARKGONE` fallback with an explicit dict + `ValueError`) and `discovery/planning.py:LOOKUP_PROVIDERS`; added `x.com`/`twitter.com` status URL resolution (`link_resolution.py`, trailing-dot safe) with `FETCHABLE_PLATFORMS` guarding Wave B `fetch_post` scheduling (`discovery/orchestration.py`) and non-`--resolve-only` `fetch` (`cli_commands/discovery.py`); added offline `_pixiv_estimate()` reading HTTP 200 `pixiv-app-v1` `profile.total_illusts` (preferring newer `retained_probe` using parsed ISO timestamps; live `account:4495` → `count: 338`); implemented keyset-chunked resumable `discover-links` (`discovery/scan.py:iter_batches`, `discovery_run_checkpoints`, per-batch commits, `AND complete = 0` + `rowcount == 1` concurrency guards, exact `max_batches` cutoff without phantom `failed` counts, `ael.account_external_link_id` cursor); bound `platform=` on `RawRecord` writes in `imports/xarchive.py`, `imports/x_likes_db.py`, and `seeding/service.py` (audit confirmed all 3,148 live NULL-platform `raw_observations` already belong to `x` [3,147] and `e926` [1], so no `operator` pseudo-platform is needed); corrected `docs/audit/provider-matrix.md` (separating grammar-only `mastodon` from retrieval-capable `safebooru`/`rule34`, fixing lookup/failure counts, documenting `P4.7` layered Sankaku follow-up). Also applied the evidence-verified `528` `R10_official_account_link` decisions live (`errors=0`, `91/91` overlap agreed, `865` identities, `2,041` `decision_provenance` rows). Addressed findings from two parallel independent Helium High Phase 4 reviews.
- **Append-only source revisions, chronological observations, and transient location checks (`migrations/0057_source_revisions_and_location_checks.sql`, `0058_revision_observations.sql`, `0059_location_check_indexes.sql`, `src/media_catalog/locations.py`, `cli_commands/locations.py`)** — separates content-deduplicated `post_revisions`, `media_occurrence_revisions` (including changed `declared_md5`/`declared_sha256` that keep-first `COALESCE` preserves), and `occurrence_source_revisions` from chronological `*_revision_observations` so `A → B → A` sequences stay reconstructable without duplicating payloads. `location_checks` enforces `managed_root_id IS NULL OR location_kind = 'managed_cas'` so ephemeral pickup folders (`/mnt/e/grabber`) are never registered in `managed_roots` and zero bytes are copied. Added `catalog locations link-seeds|verify|show|list|revisions|backfill-revisions`, host/family-only volatile URL parameter stripping (`strip_volatile_url_params`/`strip_volatile_variants_json`, preserving unknown-host query strings verbatim and stripping trailing dots), `O_NOFOLLOW` + baseline-preserving `verify_local_locations`, untruncated revision conflict flags, cursor-batched `backfill_source_revisions`, dossier `locations_and_revisions` summary (with `CROSS JOIN` driving plans and latest-status counts), and tightened `R10_official_account_link` (`lo.subject_account_id` + all-evidence account-profile checks). Live: linked `24,044` distinct sightings → `47,047` `location_checks` (`18,786` ambiguous, `101` unmatched, `0` conflicting seed MD5s, `0` source roots, `0` bytes copied); baseline backfill stamped `201,710` post + `196,408` occurrence + `1,142` source revisions and observations. Addressed findings from two parallel independent Helium High reviews.
- **Phase 3 activation, ongoing consistency, R10 account resolution, undo/split, and dossier fixes** — activated `works materialize` live (`149,484` created, `45,831` existing, `150,229` representations linked = 100% of posts with occurrences) with ongoing anchoring in `CatalogWrites.upsert_media()` and `ensure_work_anchor()`; activated `relationships seed` live (`65` `same_bytes`, `20,784` `parent_of`) with incremental O(k) `sync_same_bytes_for_asset()` (shared exact evidence shape with `_seed_same_bytes`), `sync_parent_relation()`, and post-confirmation materialization in `MatchReviewService.review()`. Documented P3.3 investigation of the 24,160 local files (`docs/audit/local-files-assessment.md`: 61.94 GiB on `/mnt/e/grabber`, 504/504 sampled exist on disk, 24,059 match `declared_md5`, 0 `occurrence_sources`, no unapproved copy). Added conservative `R10_official_account_link` rule (stance/contradiction/peer-rejection/conflict guards, included in `report_digest` and shared `max_candidates` cap; live dry-run: 528/552 eligible, 24 unresolved refs). Added `catalog identity show|undo|split|conflicts|backfill-url-kinds` with atomic `split_identity()` and guarded `undo_decision()`. Added `classify_attribution_url()` (never emits `'domain'`; backfilled 7,900/7,900 live `attribution_urls` rows, 0 remaining NULL). Fixed dossier `same_bytes` (`media_occurrence`↔`media_occurrence`), `same_work` (`work`↔`work`) disagreements, intra-artist `parent_relations` dedup, `_dossier_occurrences` temp table, enriched `pools` (`member_count=None` when unbacked), and `url_kind` `None` rendering. Addressed all independent Helium High Phase 3 review findings (including duplicate adoption call, `R10` digest/stance/rejection hardening, `undo_decision` guards, atomic `split_identity`, and `local-files-assessment.md` GiB units).
- **Phase 2 search and browsing (`migrations/0056_search_fts_incremental.sql`, `projections/search.py`, `projections/observations.py`, `cli_commands/inspect.py`, `resolve report`, `raw list|show`)** — incremental `rowid`-keyed FTS5 triggers maintain `post_search`, `attribution_search`, and `tag_search` without per-query rebuilds (live one-time backfill: 3.917 s for 201,710 posts, 3,156 attribution names, and 162,771 tags; +20.81 MiB). `catalog search` runs read-only via `open_read_only_query` unless `--rebuild` is passed (live `search butterchalk`: 0.546 s / 57.7 MiB RSS, zero sidecars), finding posts, author snapshots, attribution artists, and tags; `database.search()` preserves its 2-key return contract without N+1 platform lookups or rebuilds. Added `catalog observations` (0.515 s live), `catalog resolve report` (0.657 s live; also proved the audit's "302 confirmed-unmembered" figure was an FK-counting artifact — 772/772 confirmed attribution candidates have every endpoint in an identity, 0 unmembered), and `catalog raw list|show` (0.46–0.49 s live, recursive secret/URL-query/path redaction and `max_bytes` truncation). Normalized `ingest x-likes-db|xarchive|folder` to positional `<catalog> <source>` matching every other catalog family.
- **Zero-copy read-only catalog access (`CatalogDatabase.open_read_only_query`) and Phase 1 regression tests (`tests/test_zero_copy_reads.py`)** — ordinary inspection, planning, and export paths open disk catalogs directly without full-database deserialization or the 512 MiB snapshot bound, enforcing regular/no-symlink probes, SQLite magic header and strict current-schema checks, `PRAGMA query_only = ON`, `foreign_keys = ON`, `busy_timeout = 5000`, sidecar-safe `mode=ro&immutable=1` on clean checkpoints (zero sidecars created, stability re-verified) and `mode=ro` on active WAL files inside a deferred read transaction for snapshot consistency. `CatalogDatabase.open_read_only()` stays intact for strict bounded in-memory snapshot tests.
- **Query-plan-verified indexes (`migrations/0055_query_plan_indexes.sql`)** — six covering/partial indexes addressing live `SCAN` plans (`media_occurrences_declared_md5_idx`, `occurrence_assets_asset_idx`, `observations_subject_idx`, `post_participants_account_idx`, `work_representations_occurrence_idx`, `post_relations_target_idx`); live catalog grew +9.18 MiB (+0.15%) in 11.07 s. `media_occurrences(post_id)` was verified already covered by `sqlite_autoindex_media_occurrences_1(post_id, source_key)` and was not duplicated.
- **Stale lookup-run reconciliation (`reconcile_interrupted_lookup_runs`)** — wired into `catalog remote-reconcile`, marking stale `running` `candidate_lookup_runs` as `failed`/`local_persistence` with an explicit local-interruption diagnostic while preserving requests and results. Reconciled the two stale 2026-11-15 lookup runs (`53889`, `76303`); zero `running` runs remain across all ledgers.

### Changed

- **Phases 0–1 live-catalog safety and read-path activation** — verified backup taken (`20261223T085337Z.sqlite3`, 6,094,835,712 bytes, SHA-256 verified), `catalog doctor` baseline green (58 s, `ok: true`, non-failing backup-lag metadata added to `backup_doctor_section`), and `restore_catalog` switched to `open_read_only_query(..., allow_wal=False)` plus `shutil.copyfile`. `persistence/reads.py:read_connection()` now borrows live `CatalogDatabase.connection` with `PRAGMA query_only = ON` restored on exit (zero `snapshot_connection` calls), eliminating the 2× per-item full-catalog copies in `acquisition/interleaved.py` and `acquisition/service.py` (10× plan+recheck ran in 9.35 ms total / 0.94 ms per item, 49.8 MiB RSS live). All 13 tested inspection, planning, and export CLI commands succeed on the 5.93 GiB catalog in 0.45–0.62 s and 55–60 MiB peak RSS with zero sidecars left behind.
- **Phase 1 housekeeping and living audit baseline** — removed the three duplicate open-rule copies outside `reads.py` (`acquisition/planning.py` ×2, `library/planning.py`), hoisted `_IMAGE_MEDIA_SQL` to `persistence/support.py:IMAGE_MEDIA_SQL`, updated subsystem READMEs (`persistence`, `remote_sync`, `discovery`), replaced hardcoded schema `54` assertions in `tests/test_catalog_backup.py` with `current_schema_version()`, and updated `docs/audit/` (new priority order 0–6, removed approximate % estimate, added identity undo/split and local-file/account-candidate/provider/workflow corrections, updated capability matrix MD and JSON).

### Fixed

- **Independent Helium High review fixes for Phases 0–2 (`02e627a`, `19b605b`)** — added `search_index_state` completeness sentinel so unbackfilled or partially triggered upgraded catalogs fall back to `LIKE` instead of silently hiding pre-upgrade rows (brand-new empty catalogs initialize ready immediately; `rebuild_search_index()` stamps all three lanes); added missing FTS5 triggers (`post_participants` delete + `post_id` update, `account_snapshots` update/delete), guarded trigger install when `migrate=False`, rejected NUL bytes and whitespace queries, deduplicated `search_catalog()` attributions in SQL (`GROUP BY`), and exposed `tags_truncated` + post `availability`. Hardened `get_raw_observation()` and `sanitize_url()` (scrubbed `text/*` and `*xml*` previews, stripped URL `userinfo` and fragments, case-insensitive query params, expanded normalized secret-key/bearer/Windows-path/`file://` redaction, kept benign JSON `user_id` visible, avoided full BLOB loads for non-JSON rows, fixed malformed-URL JSON fallback and UTF-8 boundary trimming). Hardened `open_read_only_query()` (`-shm` sidecar checks, post-connect active-WAL checks, actionable missing-`-shm` error), moved `PRAGMA query_only` + `BEGIN` inside `try:` in `read_only_connection()`, added `confirmed_attribution_split_identity` to `resolution_state_report()`, hardened `restore_catalog()` (post-copy SHA-256 verification and stale sidecar cleanup on `--force`) and `backup_doctor_section()` (naive `created_at` + WAL-aware size), hardened `reconcile_interrupted_lookup_runs()` (positive finite `stale_hours`, UTC `datetime` comparison, `rowcount == 1`), removed dead `search` code in `cli_commands/admin.py`, and refreshed stale audit matrix entries/errata and `workflow_trace.sh`.

## [2026-12-22]

### Added

- **Foundational capability audit (bead `data-processing-86o3`; docs under `docs/audit/`)** — the entire repository and the live 5.9 GB catalog audited against the eight-area capability brief, read-only, with deliverables A–F: master capability matrix (+ machine-readable `capability-matrix.json`), provider capability matrix, end-to-end workflow assessment (real CLI traces on a throwaway fixture plus live read-only derivations), measured live-catalog baseline (exact SQL; 26.3M rows; per-platform populations, identity/decision/evidence state, coverage denominators), gap analysis in the brief's eight classes, and a dependency-aware completion plan with acceptance criteria. Headline measured findings: the acquisition/identity core is complete and proven (10,276 bounded remote runs, 1,513 provenance-recorded policy decisions, total byte dedup, idempotent re-runs, honest failure taxonomies — every re-measurable changelog claim held exactly); the read path breaks at current scale (media/assets/lookup-runs/metadata-runs/export surfaces refuse the 5.9 GB catalog via the 512 MiB read-only cap while corpus/portfolio/as-of/review/dossier derivations run in 2–76 s on live connections); dormant implemented capabilities (typed relationships: 1 pilot row; works anchoring: 22.7%; file adoption: 0 runs against 24,160 already-hashed local files; account review: 552 pending, no queue; sankaku lookup absent from the CLI); search coverage excludes attribution artists and tags, rebuilds its FTS index inside every query, and has never been exercised on the live catalog (live FTS table empty); the newest backup (2026-11-14, 23 MB) predates five weeks of decisions. Verdict: the gather/organize/cross-reference/verify core is complete and reliable (~80% of the foundational system); the utilize half is integration work on existing machinery, not missing capability.

### Changed

- **Repository reorganization and maintainability pass (bead `data-processing-874z`; plan preserved at `docs/archive/repository-reorganization.md`)** — structural pass only; behavior, CLI surface, database compatibility, and regression coverage preserved (full suite green at every unit, 1,700 tests collected before and after). Eight root modules moved into their subsystems with all importers rewritten and no shims: `writer` → `persistence/`, `doctor`/`adapter_factory` → `adapters/` (`factory.py`), `crosscheck` → `candidate_lookup/`, `remote_queries` → `remote_sync/queries.py`, `temporal`+`corpus` → `projections/`, `operator_labels` → `labeling/`. Verified duplication consolidated: `persistence/reads.py` (the snapshot-or-readonly open rule, ~10 copies), `persistence/evidence.py` (the evidence-ledger insert/join/rescore mechanics from eight writers — digests always passed in), `persistence.support.now()` (~23 copies) and `stable_digest` (three byte-identical copies), `lexical.strongest_rung` replacing one re-implementation, `adapters/credentials.py` env-pair resolution with `DanbooruCredentials`/`E621Credentials` extracted to per-adapter modules, `adapters.contracts.stable_id`/`status_failure` (four copies each), and `link_resolution` host tables derived from `links.BOORU_INSTANCES`. Documentation reorganized by status (`docs/decisions/`, `docs/research/` + `research/library/`, `docs/guides/`, `docs/archive/` with status banners; single index in `docs/README.md`), stale claims fixed (top README's "no projection surfaces", ROADMAP refreshed to the artist-centric milestone and 34 capabilities, kernel "implementation pending", the automated-resolution audit superseded note), every inbound link updated. New navigation: `docs/architecture.md`, per-subsystem READMEs (16 + package map), `tests/README.md`, `scripts/README.md`; the de-facto shared test helpers extracted to `tests/support.py` with cross-test imports removed.

### Removed

- **Dead `__init__` re-exports (105 names across 16 package inits)** — AST-verified zero importers via each package path; the `records` vocabulary surface is kept in full (its 175-name vocabulary and 51 record families are stability-pinned by `test_persistence_compatibility`), and `_variant_map`, a private one-caller compatibility alias in `acquisition/planning.py`, is inlined.

### Fixed

- **Documentation consistency follow-up to the reorganization pass (operator review)** — the architecture map and package map now link every subsystem README directly (18 + package map + tests/scripts); an internal link check (one-off) verified all current documentation references resolve and fixed the stale ones left by the moves (the archived plan-doc pointer, the pre-move `corpus.py` path in the automated-resolution plan, and cross-directory links among plans, decisions, and archive docs); the persistence README's dependency statement now names the shared scorer (`evidence.py`'s rescore step) and the discovery/candidate_lookup/resolution dependency lists name their shared-ledger use; and the read helper's O(database-size) in-memory copy per open is recorded as a known limitation in both `reads.py` and the persistence README for the capability audit to assess. Archived investigation notes keep their references to past/external states verbatim by policy.

## [2026-12-21]

### Added

- **Experiment-oriented acquisition selection (`download-fresh --selection experiment`)** — the interleaved harvest gains an explicit mode that completes similarity-experiment pair classes in three deterministic tiers: cross-platform mirrors (unverified posts whose work component holds a file-verified member on another platform), corroborated versions (components bound by reviewed equivalence evidence), and provider-scale pairs (sample variants of file-verified originals — the sample is named explicitly, the original never re-downloaded, satisfied samples leave the tier). Identity scope, terminal-failure cooldowns, and item/byte/time budgets apply exactly as to the normal harvest; the normal harvest is untouched when the mode is not requested; the run reports each tier's selected and attempted counts.
- **Offline catalog-fed corpus manifest for the matching-spike harness (`scripts/matching-spike/corpus_manifest.py`)** — the same manifest schema `measure.py` consumes, built entirely offline from retained catalog facts: fixture bytes are CAS copies of file-verified assets (recorded SHA-256 checked at copy time, no network), synthetic transforms derive from those originals through a shared transforms module (extracted from `fetch.py`, one implementation), and only pair-participating assets become fixtures. Every pair carries its binding evidence, a 60-pair per-identity cap for artist-diverse hard negatives, and a seeded work-level calibration/evaluation split; `measure.py --split` sweeps one set. First live measurement: 878 fixtures, 810 pairs — balanced hard-negative band phash@8 18/30/42 across 20+ identities, crops again inside the negative band, the two version candidates split 0/34 (the corroboration burden candidates carry).

### Changed

- **The corpus report is candidate generation, never ground truth (operator feedback)** — every derived pair now names its `binding_evidence` (byte identity for shared-hash copies; the component's binding kinds for cross-platform/version candidates), the negative-pool category is renamed `identity_negative_candidate_pools`, and the report asserts no equivalence or true-negative verdicts: distinct components are hard-negative candidates and distinct hashes are version candidates, each pending review corroboration.

### Fixed

- **Timeline post budgets count newly ingested posts only** — repeated calls with a post budget below the page size never advanced through the interrupted page: every processed row consumed budget, including idempotent re-covers of already-materialized rows, so each resumed call re-processed the same first row. The budget now decrements only on newly inserted posts (operator integration check; regression walks a three-row page with four `max_posts=1` calls, one new post each, to the timeline's end).
- **Transform temporary files keep their image suffix (`X.part.png`, not `X.png.part`)** — PIL infers the save format from the extension and `.part` is not a format, so every extension-inferred synthetic transform failed on the temp-suffixed path; only explicit-format webp derived. The October fetch fixtures predate the temporary dance and re-runs skipped them, which is why the breakage stayed invisible until the corpus builder's fresh derives hit it.

## [2026-12-20]

### Added

- **Offline similarity-corpus report (`catalog corpus report`)** — the deferred matching experiments' material categories derived offline from retained facts (work components, verified assets, identity attribution): byte-identical cross-platform copies (hash-value keyed), cross-platform same-work re-encode candidates, version groups, multi-page works, and per-identity hard-negative pools counting distinct components (C(n,2), pages never inflate). Exact totals with capped listings; deterministic; no provider requests, no model downloads. First live measurement: 899 verified components, 5 byte-identical copies, 2 version groups, 21 identity pools totaling 20,563 hard-negative pairs.

### Fixed

- **CI green again: the `ruff format` gate was red on every push since 2026-12-12** — `ruff format --check .` (whole tree) failed on `docs/research/OPEN-INVESTIGATIONS-FINDINGS-v2.md:208`: ruff formats the Python code blocks embedded in markdown, and the research doc's model-definition snippets carried one blank line between top-level classes where the formatter requires two. The file landed in `8284da1` without a whole-tree format pass, and every later session's scoped `ruff format --check` (changed files only) missed it — nine consecutive CI runs died at the format step (12-19s) before tests ever ran. Fixed by formatting the file (two blank-line insertions inside the code fences, no semantic change); the full CI gate sequence now passes locally end to end (`uv sync --frozen`, `ruff check .`, `ruff format --check .`, `ty check src`, `pytest -q`, `catalog adapter-doctor`, `uv build`).
- **pixiv series references (bead f23)** — the series external-reference item emitted `reference_kind: "series"`, a kind the record contract never admitted; every series-bearing artwork's detail fetch failed validation (11 live posts). The series-ness lives in the typed platform reference's `object_kind`; the item now emits the contract's `provider_id`. All 11 blocked posts detailed — the pixiv batch is 630/630.
- **e621 wire migration (bead loos)** — the current API serializes a `files` object, stats-nested engagement counts, and a FLAT tags array; the categorized-tags contract refused all four first-seen posts. The files-object shape is coerced onto the legacy container fields (single-path normalization, existing validators, malformed shapes fail closed) and flat tags land as honest unknown-category observations, never invented categories. The live capture is retained verbatim as a new fixture suite; all four posts downloaded (4 new verified components).
- **Timeline continuation state is provider-namespaced and lossless under budgets** — FxTwitter and rettiwt cursors are incompatible, so checkpoints carry a provider key and only the current provider's own state resumes (legacy checkpoints discard in favor of one idempotent fresh re-walk); a post budget interrupting a page re-anchors the checkpoint to the page's fetch cursor so unprocessed rows are never stranded; exhaustion — and incremental `since` mode — only activates from a fully processed cursorless page.
- **Harvest terminal-failure cooldowns are occurrence-level** — one non-retryable occurrence failure no longer excludes the post's every mirror representation for the cooldown window; selection and the batch loop filter occurrences, not posts, and the batch loop no longer re-spends dead occurrences it previously re-picked mid-batch.

## [2026-12-19]

### Fixed

- **Portfolio and harvest integration fixes (operator review of the harvesting loop)** — five narrow corrections: (1) the shared image predicate admits the X vocabulary (`photo`, `animated_gif`) alongside `image/*` spellings — portfolio coverage and harvest selection previously filtered all 3,401 x photo occurrences out entirely; (2) attribution restricted to authorship roles (`author`, `creator`) — a booru uploader's 44,622 participant rows are involvement, never authorship, and must not attribute a post to a confirmed identity; (3) timeline ingestion is progressively resumable — each completed page saves its continuation as a remote checkpoint, bounded invocations continue from the previous stop instead of restarting at the first page, an exhausted timeline switches to incremental `since` mode (only newer posts), and a reposts-only page is NOT exhaustion while a continuation cursor exists; (4) occurrence convergence — a post already in the catalog through another channel (the bookmark import) keeps its existing occurrence row instead of a cross-channel duplicate; (5) harvest selection skips occurrences with a recent non-retryable acquisition failure (retryable=0, 7-day cooldown) so repeated runs advance past permanently dead occurrences instead of re-spending budgets.

### Added

- **`x-enrich timeline --source rettiwt`: the alternative X timeline provider is wired (no FxTwitter dependency)** — the rettiwt-api 7.2.0 guest CLI's `user timeline <id> <count>` measured live (full payloads with top-level PHOTO media, ISO createdAt, cursor `next` on public accounts) and normalized to the same `TimelinePage` both providers share, with the same ingestion pass, ledger identity, author verification, and honest failure classification. Measured limitation recorded honestly: guest credentials do not serve every account (butterchalk's adult-content account answers an empty list while a high-volume public account enumerates fully) — an honest empty page reads as end-of-timeline for THAT pass, never a tombstone and never an absence-of-works verdict. The guest CLI's silent `undefined` failure stays a retryable `ProviderError`, never a tombstone.

### Changed

- **Loop three ran autonomously: 34 more R1 confirmations; 183 policy decisions today, zero manual bindings** — the pixiv detail fetches (619/630 summaries detailed, 1,338 occurrence rows, 11 blocked on adapter edge bead f23) and seven bounded harvest batches (197 distinct new work components, ~559 MB: danbooru 3 batches, sankaku 3, pixiv 2 — the first pixiv harvest) fed the discovery pass (217,316 scanned, 0 failed); the resolution loop confirmed 34 R1 candidates on the newly materialized account posts. Standing after the fixpoint: account memberships 474 → 501, identities with accounts 296 → 313, R1 decisions 367 → 401. Portfolio coverage across the nine harvested identities: verified components 8 → 253 (+1060 components joining from the detail-fetched pixiv works).

- **e621 role-named variants download under their explicit role** — e621 occurrences expose role-named variants (original/sample/preview) and the harvest's generic `primary` selection was excluded by the policy as unsupported (4/4 items failed before any transfer, found live during the d-rex harvest). `_variant_key` now selects the occurrence's explicit role (original > sample > preview; generic primary otherwise), pinned by wire-shape and preference tests. The 4 d-rex posts still block on a separate adapter edge ("post response lacks categorized tags", bead loos — fixture-contracted strictness needing a fixture review).

## [2026-12-18]

### Added

- **`catalog metadata sankaku-artist` materializes sankaku artist records as attribution entities (the artist IS the provider's artist tag)** — closes plan doc §10's honest limit (sankaku's 206 deep-lineage names waited on an artist-fetch adapter that did not exist). The tag-search endpoint cannot serve the fetch: its index knows only display spellings case-sensitively (`butterchalk` misses a tag displayed as `Butterchalk`, and displays like `Kgt (Pixiv12957613)` are underivable from the tagName) — the first batch against it materialized only 75/206. The working channel rides the provider's own case-insensitive tag resolution: one bounded `GET /v2/posts/keyset?tags=<name>&limit=20` listing whose posts embed the full typed artist-tag records (opaque base62 id, `tagName`, `name_en`, `name_ja`, `post_count`); normalize scans across posts for the artist-type tag with the exact casefolded tagName (embedded records carry `translations: null` — null is absent, not malformed), `name_ja` and translations land as aliases, and a name whose listed posts never embed the record fails `unavailable` honestly. Wire-captured fixture (`sankaku_artists.json`, butterchalk) + 10 new tests pin wire shape, exact-name pinning, skip of substring/neighbour tags, typed failure shapes, and the sync path (attribution entity + `name_inferred` tag link, never an account).

- **All 206 deep-lineage sankaku artists materialized; R9 confirms 36 → 239; identities 268 → 430** — after the adapter landed, one bounded batch completed the materialization (130 more through the keyset scan, 0 failures), sankaku artist-tag→entity links moved 0 → 207, the work-graph pass moved both-sides resolutions 41 → 271, and resolution-policy-v8 confirmed 203 entity-entity candidates through R9 (each cross-platform artist pair with ≥3 shared work components and exact/NFKC name agreement; fixpoint verified). The catalog's cross-platform identity graph now covers every deep lineage's every side that the providers expose artist records for.

- **The declared-link floodgate opened: first link-discovery pass since the artist records landed (run 10: 215,490 scanned, 0 failed)** — the 2026-12-16 danbooru/e621 artist records and the new sankaku entities had never been scanned for declared links (last run 2026-12-05). The pass materialized the `official_link` evidence R1 requires, and the next resolution apply confirmed 48 + 20 candidates and bound 38 + 2 references through R1/R2/R3/R7 — policy-authored, no manual binding. butterchalk is the end-to-end exhibit: the danbooru record declares `x.com/MerrowLover` and lists MerrowLover as an alias, the account snapshot's handle agrees at rung exact, and both the danbooru and e621 entities confirmed into one identity (danbooru + e621 + sankaku entities + x + pixiv accounts, every membership policy-confirmed with provenance).

- **`catalog assets download-fresh` productizes the interleaved refresh→download shape (openspec change `add-interleaved-media-acquisition`)** — for one platform's posts with unverified image occurrences, each post's metadata is refreshed through its own adapter and its download is planned and executed from those fresh URLs before the next post refreshes (sankaku's tokens die in ~25-40 min; batched refresh fails wholesale — plan doc §11). Posts already fully verified are skipped without refresh spend (repeated invocations advance), one dead item never stops the batch (per-item failure containment with bounded examples), and item/byte/time budgets stop the operation between items with durable per-item state. The summary reports `distinct_new_works` — distinct MD5 values newly file-verified — so mirrors and re-encodes never inflate the yield. 10 tests pin the interleave order, both skip shapes, containment, all three budget stops, the works report, and CLI dispatch.

- **`catalog library portfolio --identity N` reports a confirmed identity's holdings as works, offline** (openspec change `add-identity-portfolio-harvesting`) — members' posts (attribution entities through retained tag links, accounts through participation) resolve into work components, mirrors collapsing into single rows naming every holding side; each component is coverage-classified (`file_verified` / `metadata_only` / `listed_without_occurrence`) and uncovered components carry acquisition-candidate occurrence references the existing planner accepts unchanged. No network, no writes. butterchalk's identity 2 reads 493 components (3/341/149); a representative sample of 8 identities reads 441 components with only 8 file-verified — the harvesting runway quantified per identity.

- **`download-fresh` selection became deliberate harvesting: uncovered works first, identity scoping, known-identical skip** — posts of work components with no file-verified occurrence anywhere in the catalog are attempted before covered components' new representations; `--identity` (repeatable) restricts the harvest to confirmed identities' members' posts with out-of-scope posts reported; occurrences declaring already-file-verified MD5s are skipped by default with a reported count (`--include-known-md5` overrides), because downloading known-identical bytes adds no work. butterchalk end-to-end: 130,959 out-of-scope posts excluded, 142 uncovered in scope, one known-identical skipped, 5 attempted / 5 downloaded / 0 failed, **5 distinct new work components** — coverage moved 3 → 8 verified components.

- **`catalog x-enrich timeline` ingests one stable X account's own timeline through FxTwitter `/2/profile/<account>/statuses`** (openspec change `add-x-timeline-ingestion`) — the channel audit (plan doc §14) measured that every existing x post came from the 2026-10-04 bookmark import and no network channel had ever produced posts; the statuses endpoint (zero auth, cursor pages ≤100, verified live against @MerrowLover: 371 statuses, 133 media, author id exactly matching) is the enumerated door. Each page records a `list_account_posts` remote run with per-attempt ledger rows and account-scoped raw retention; every row's author id is verified against the account's stable id before retention (foreign reposts skipped and counted); a backend 404 is a pass tombstone — never an absence-of-works verdict — while 5xx/transport failures stay retryable; a local materialization failure closes its run honestly. Re-invocation is idempotent; no identity/binding/candidate state changes. 9 tests. The live smoke stays open on the backend's measured flapping (500/404 across seven attempts; one real page landed pre-fix and drove the Twitter-format timestamp conversion now landing ISO-8601).

### Changed

- **`download-fresh` yield reporting corrected: hashes and works are separate numbers** (operator review of the metric documented above) — the summary now reports `new_verified_md5s` AND `new_work_components` (distinct work components that gained their first file-verified occurrence through the operation); the previous `distinct_new_works` counted newly verified MD5 values, so a re-encode of a covered work inflated it. Mirrors inflate file and hash counts but never the work count. 13 tests pin the two-tier ordering, scope restriction, known-identical skip, containment, budget stops, and the dual-metric semantics.

- **The 1118 abstention population is bucketed by missing evidence and acquisition channel** (plan doc §15) — never treated as permanently unresolved or defaulted to manual review: 879 handle-claims never probed (addressable by `x-enrich claims` batches), 115 temporally-unresolved renames (display-name evidence), 52 squatter-guard abstentions + 42 no-declared-link account targets (artist-record display names and declared links), and 30 entity-entity abstentions that are correct limits. The analysis replicates the policy loop read-only and reruns on demand.


## [2026-12-17]

### Added

- **`sankaku-media-v2` admits both signed-CDN hosts; the 500-file content pilot completed at 494 verified** (operator feedback item 7) — the sankaku media request policy admits `s.sankakucomplex.com` alongside `v.sankakucomplex.com` (both wire-observed; version bumped because a planned item's policy version is part of its staleness contract), with tests for host admission and rejection of untrusted host, scheme, and port. The bounded pilot (500 posts, one per artist tag, harvest pool only — content acquisition, not identity strategy) established the channel's shape: signed media tokens die within ~25-40 minutes of issuance regardless of their `e=`/`expires=` parameters, so batched refresh-then-download fails wholesale (384 dead-link redirects, 61 403s), while interleaved per-item refresh→download→verify worked — 494/500 occurrences verified with md5 declared==verified in every file, 1.40 GiB retained inside the 2 GiB cap; the 6 permanent failures are `response_too_large` responses above the 128 MiB per-item ceiling (5 long-form gif, 1 webp).

### Fixed

- **R8 keeps its account-side file-verification requirement at component level** (`resolution-policy-v8`, operator review of the component-counting refactor) — a shared work component now counts toward R8 only when some md5 value it contains is both declared on an entity-side post and file-verified on an account-side post (the original pre-v6 acceptance combination, preserved at component granularity): components bound only by declared hashes or structural edges (work anchors, reviewed relationships, labels) remain corroborating evidence — visible to R5 and R9 — but are never file-verified overlap, and the rule's wording no longer calls them verified. Zero live impact: R8 has never confirmed live (no `decision_provenance` rows; dry-run before and after both show 0 accepts, 473 abstentions). New tests pin both exclusion shapes (declared-only and relationship-bound shared components abstain while the component index still reports them shared).

### Changed

- **OpenSpec changes `add-identity-aware-resolution-gates` and `add-entity-portfolio-resolution` archived and their deltas synced into the main spec**: the acceptance-combination requirement of `automated-identity-resolution` now carries identity-aware conflict/competition semantics, component counting with the account-side file-verification requirement (a portfolio-link component counts only when a hash value it contains is declared on an entity-side post and file-verified on an account-side post), and the new entity-pair requirement (cross-platform entities resolve from ≥3 shared work components plus name agreement at exact/NFKC); all 33 main specs validate.

## [2026-12-16]

### Added

- **`resolution-policy-v7`: R9 — entity-to-entity resolution from shared
  works plus name agreement** (bead `data-processing-b60`, OpenSpec change
  `add-entity-portfolio-resolution`, operator feedback item 3) — closes
  the coverage gap the audit found: every confirm rule required an
  account target, so work-graph candidates (attribution entity to
  attribution entity) were structurally excluded from automatic
  acceptance.  First the prerequisite, targeted entity materialization:
  251 artist-record fetches behind deep (>=3-work) lineage tags through
  their own recorded id-carrying leads — metadata only, no media bytes
  (danbooru 186/186, e621 65/66 with one transient; sankaku's 206 names
  wait on an artist-fetch adapter that does not exist — the honest
  limit).  The work-graph pass then moved from 2 to 41 both-sides
  resolutions and created 37 entity-entity candidates.  **R9** confirms
  such a candidate when ALL hold: >=3 shared work components between
  the entities' attributed works (the v6 component machinery — mirrors
  and multi-page works cannot inflate the count), a CROSS-PLATFORM pair
  (same-platform is one provider's own records), name agreement between
  their retained names at exact/NFKC — the collaboration-collision
  guard: two distinct artists sharing collaborative works never share
  names — and no standing conflict (entity-pair shape with the v6
  identity-peer expansion).  Measured eligible before implementation:
  36, zero conflict-gated; the dry-run accepted exactly those 36 with
  clean stratified examples (`cafin` 25 works, `axianorange` 9,
  `Norankkori`/`norankkori` at NFKC, `arrax_(wdah8558)`, `brikot`).
  Applied through the integrated workflow (digest
  `44ad37c283fadb1d`): **36 cross-platform artist identities merged**
  with full provenance (component count, binding kinds, agreement rung,
  both matched names); fixpoint verified.  Standing policy state: 380
  confirms (R1 268, R2 76, R9 36) + 117 bindings; entity memberships 307
  across 268 identities; 473 pending.  4 new tests (confirm with
  provenance, same-platform abstain, collision shape abstain, threshold
  abstain).

## [2026-12-15]

### Added

- **`resolution-policy-v5`: R8 — declared link + verified work overlap**
  (bead `data-processing-iuc`, OpenSpec change
  `add-portfolio-link-resolution`) — the operator's follow-up: portfolio
  overlap must be able to contribute to automatic resolution, not only
  accumulate.  R8 confirms a candidate whose provider-declared link (the
  trust anchor R1 rests on) is corroborated by >=3 distinct works shared
  between the entity's attributed works and the target account's
  author-participating posts, the account side file-VERIFIED — fires where
  R1's alias agreement fails (renamed handles) and R2's reciprocal is
  absent; a faithful mirror satisfies the overlap exactly as well as the
  artist, so the declaration always carries the identity.  R5 stays
  evidence-only standalone and feeds this rule.  Live: dormant over the
  standing 474 pending (digest `717d94f6fc0adc70`) until verified
  account-side hashes exist.  2 new tests (3-shared-works confirms with
  provenance; 2 works abstain below threshold).

- **X media request policy `x-media-v1` + x byte-verification pass (bead
  `62s`)** — the acquisition channel previously had no platform policy
  for x, so every x occurrence failed at planning (`policy_failure`).
  `XMediaPolicy` admits exactly the public `pbs.twimg.com` photo CDN
  (video hosts join after a live capture shows them), no Referer,
  fail-closed destination validation, registered for platform `x`.  The
  verification pass then byte-verified 42/42 unverified occurrences on
  pending-target accounts (69 assets with verified md5s).  Honest yield:
  R5/R8 coverage stays 0 — 0 of the verified md5s appear as declared
  md5s anywhere (liked x posts and booru-mirrored attributed works are
  different files); activation needs pixiv work ingestion (bead `xux`)
  or the broader media-harvest population.  8 new policy tests.

### Fixed

- **Pixiv artwork detail fetches now persist media occurrences (bead
  `xux`, live-probe find)**: the App API reports single-page works with
  `meta_pages: []` while the captured fixture carries `null` — the
  page-occurrence fallback caught only null, so live detail fetches
  emitted ZERO media occurrences and artwork bytes never reached the
  download channel (tests stayed green against the fixture the whole
  time).  Both shapes now yield the page occurrence; regression-tested
  with the live shape, then proven live: 12/12 artwork detail fetches
  and 13/13 byte verifications on the probe account, with 2 of the 13
  verified originals matching catalog-declared md5s on gelbooru/sankaku
  mirrors — byte-identical pixiv↔booru mirroring exists, so R8's
  intersection is real.  Of the 7 R8-eligible pixiv accounts, 5 have
  zero public works (their candidates abstain permanently), and the two
  biggest portfolios sit behind the same-platform competition gate
  (fail-closed until an operator resolves which entity owns the
  account); the real activation population is the operator-bound
  media-harvest.

- **`resolution-policy-v6`: identity-aware conflict gates; R8 counts
  work components** (bead `data-processing-hrh`, OpenSpec change
  `add-identity-aware-resolution-gates`, operator feedback 2026-12-15) —
  two soundness holes, both measured live before fixing.  (1) The
  same-platform competition gate compared raw subject entity ids, so two
  provider representations of ONE artist (operator-merged into a
  confirmed identity) blocked each other forever: all 4 live
  competition-gated candidates were same-identity claimants (the
  butterchalk danbooru/e621 pair claiming pixiv 89447404 — 53
  byte-identical shared works prove one artist — plus the handle claim),
  0 genuine contests.  Claimants sharing a confirmed identity are now
  one artist, not a contested target; symmetrically, a rejection
  recorded through one representation fails-close confirms through its
  same-identity siblings (both conflict shapes), so a rejected pairing
  cannot be re-entered through another provider's record.  (2) R8
  counted distinct raw md5s: a 3-page work mirrored page-per-post
  satisfied the 3-work threshold from ONE work.  R8 now counts distinct
  work COMPONENTS through the work-equivalence machinery (new read-only
  `WorkComponentIndex`, one build per run), which also gained
  file-verified hash binding — declared and verified md5s of the same
  value join one component (verified-only account posts previously
  never joined any component, leaving the account side of an overlap
  invisible).  Applied live through the integrated workflow: both
  butterchalk representations resolved to the pixiv account under R1
  (joining identity 2) and the `@merrowlover` handle claim bound under
  R6 — the exact pair the operator's investigation asked about.  3 new
  tests (same-identity claimants resolve; rejection through one
  representation blocks the sibling; one multi-page work counts once).

### Changed

- **OpenSpec change `add-portfolio-link-resolution` archived and its delta
  synced into the main spec**: the acceptance-combination requirement of
  `automated-identity-resolution` now names verified work overlap
  corroborating a provider-declared link, with the resolves/below-threshold
  scenarios; all 33 main specs validate.  Beads `62s` (x media policy +
  byte verification) and `xux` (pixiv portfolio ingestion probe) closed
  with honest outcomes recorded on the change's plan document.

## [2026-12-14]

### Added

- **`resolution-policy-v2`: reciprocal links resolve, and current-profile
  ownership resolves temporally-unresolved claims** (bead
  `data-processing-iuc`, follow-ups to the first apply) — the R2/R5
  zero-yield trace found the breaks: R2's account-side join ran through
  `account_external_links → external_link_references`, an edge no writer
  creates (the profile-acquisition channel's link rows carry
  `provider-metadata-v1` canonicalization and never get reference rows;
  the discovery scan re-resolves the same URLs under its own rows), and
  R5's account arm had no md5 source (x posts declare none; pixiv has no
  posts).  R2 now joins through the discovery ledger
  (`link_observations` with `subject_account_id`) — live yield: 75
  reciprocal evidence rows, 71 confirmations; R5's account arm also reads
  file-verified asset md5s (coverage still 0 until x-post hash
  verification acquisition runs — recorded as follow-up).  **R6
  (new)**: a temporally-unresolved claim binds when exactly one account
  in history currently holds the claimed handle and its current display
  name — a DIFFERING value (the circularity guard: a squatter showing
  the bare handle proves nothing) — matches a retained artist name at
  exact/NFKC rung; conflicts gate as everywhere.  This is the
  current-profile rule for claims whose observed windows opened after
  the claim time because platform acquisition is young — the window stays
  supporting evidence, never proof of uninterrupted ownership.  Applied
  to the fixpoint through the integrated mode: **71 R2 + 80 follow-on
  confirms and 87 R6 binds written** (the retargeted claims re-evaluated
  under R1/R2 on the next run, exactly the designed loop); pending
  propositions fell 591 → **440** (381 handle claims no retained account
  corroborates — 233 never observed, 148 still temporally unresolved —
  plus 51 account-targeted awaiting reciprocal or hash evidence).
  R6's remaining abstentions: 233 handles no retained account ever
  showed, 3 restating display names.  4 new tests (R5 verified-md5, R6
  bind/circularity/R3-exclusivity).

- **`resolution-policy-v3`: R7 — current-profile + reciprocal-declaration
  bind** — the rule the operator's follow-up asked for: a
  temporally-unresolved claim (observed window opened after the claim —
  young acquisition history) binds when the sole current handle holder's
  retained links resolve to one of the artist's own claimed platform
  records, corroborated without historical snapshots and without display
  names (annotated past rung reach: 'name | commissions open').  The
  reciprocal lookup is factored into ONE shared query
  (`account_reciprocal_reference`) used by the evidence materializer and
  both reciprocal rules; `release_handle_reference` gained policy
  provenance kwargs.  2 new tests (reciprocal bind + abstention).

- **Integrated workflow mode for identity resolution — `catalog resolve
  run --auto`** — one run evaluates the policy and applies its accepted
  decisions without the per-batch dry-run acknowledgement.  The
  acknowledgement gate remains the initial-validation protocol (the
  operator's stratified-sample sign-off binds an ad-hoc `--apply` to the
  validated decision shape); once the policy itself is validated, the
  normal acquisition/discovery workflow runs `--auto` after its passes
  and review keeps only what the policy abstains on.  Reports,
  provenance, conflict gates, bounding, and idempotence are identical in
  all apply modes.  Spec delta and operator guide updated; CLI dispatch
  and functional tests cover the new mode.


### Fixed

- **`resolution-policy-v4`: self-referential reciprocal links excluded,
  unsound decisions retracted with provenance** — the post-application
  audit of the v2/v3 reciprocal rules found the account-side join
  admitted the account's OWN profile URL (same platform, resolving to
  the claimed handle or a reference bound to the account): a restatement
  of the claim, not artist-side corroboration — a squatter's profile
  satisfies it exactly as well.  156 of 232 R2 confirmations and 97 of
  122 R7 bindings rested on it.  v4 excludes self-references in the
  shared query, R2 now runs the live query (append-only materialized
  rows could keep a stale circular row fireable), and the retraction
  pass reverted exactly the unsound subset through the same reviewed
  machinery that wrote it: 156 confirmations retracted to `pending`
  (components rebuilt), 97 bindings released (claims returned to their
  reference-targeted shape) — every retraction row carries author
  `policy`, rule id, and the retracted decision id, and the genuine
  76 R2 confirms + 25 R7 binds were never touched.  A v4 run over the
  result is a clean fixpoint.  Post-retraction standing state: 342
  policy confirmations (R1 266, R2 76), 116 policy bindings (R3 4,
  R6 87, R7 25), 235 entity memberships across 232 identities, 474
  pending; review-queue sibling annotations now read only the LATEST
  decision per candidate.  Squatter-shape regression tests cover R2 and
  R7 (a self-referential profile link corroborates nothing).

### Changed

- **Temporal-claim semantics sharpened per the operator's apply
  conditions**: R3's observed handle window is recorded explicitly as
  SUPPORTING evidence for a reviewed, reversible bind — never proof of
  uninterrupted ownership — and R4's temporally uncorroborated claims
  are recorded as TEMPORALLY UNRESOLVED, never classified as
  demonstrated renames, dead accounts, or squatters.  The review CLI
  description and the dossier's pending-claims banner dropped their
  stale "nothing auto-confirms" wording (the policy settles
  well-supported cases; review is for the rest).

- **OpenSpec change `add-automated-identity-resolution` archived and its
  delta specs synced into the main specs** (operator's v4 validation
  passed all five checks): new main spec `automated-identity-resolution`
  (7 requirements — evidence-combination resolution, conflict gates,
  temporal ownership, current-profile binds, machine-decision
  provenance, evidence materialization, dry-run/apply/auto workflow);
  `artist-identity-review-queue` gains the policy-abstention requirement;
  `bounded-candidate-lookup` and `cross-platform-match-review` carry the
  supersession — a lookup- or lexical-fed candidate resolves by the
  policy's rules or operator decision, never by the score alone, and
  the policy never overrides a recorded operator decision.  All 33 main
  specs validate.

## [2026-12-13]

### Added

- **Automated identity-resolution policy, `resolution-policy-v1` (bead
  `data-processing-iuc`, OpenSpec change
  `add-automated-identity-resolution`)** — entity resolution is the
  catalog's purpose, not a manual workflow: the audit traced the
  "never automatically confirm" spec clauses to component safeguards
  (no SILENT promotion) incorrectly elevated into system-wide
  automation bans — the calibrated selective gate the research base
  prescribes was never built.  This change restores it.  `catalog
  resolve run` materializes the policy's evidence (alias agreement
  between acquired profile metadata and retained entity names with
  rung + both raw spellings; temporal handle-window classifications;
  reciprocal declarations; portfolio md5 overlap — all through the same
  evidence tables and provenance shape as every detector, idempotent)
  and evaluates conservative, explainable rules over evidence
  COMBINATIONS, never bare score thresholds: R1 declared link +
  independent alias agreement + no conflicts → confirm; R2 reciprocal
  declaration → confirm; R3 current handle ownership (claim INSIDE the
  handle window, single corroborating account) → bind; R4 historical
  claims record their temporal evidence and never resolve; R5 portfolio
  overlap is evidence-only.  Two guards the regression anchors forced
  into existence are load-bearing: circular handle agreement that
  merely restates the claim is not independent corroboration (57 live
  catches), and current-equality after a rename is historical, not
  proven ownership (239 naive binds collapse to 4 genuine).  Machine
  decisions write through the SAME confirm/bind machinery with author
  `policy`, policy version, rule id, and inputs (migration `0054` adds an
  append-only `decision_provenance` side table — replay-safe storage:
  repairs rewind `user_version` and replay the migration chain, and ledger
  columns would fail that replay or silently reset provenance to operator
  defaults); operator decisions outrank them
  deterministically through the existing append-only replay, and
  reversal is one operator decision on the same candidate.  `--apply`
  is gated on the acknowledged digest of a validated dry-run report.
  Live dry-run over the catalog's 816 pending propositions (evidence
  committed, zero decisions written): **223 R1 confirmations + 4 R3
  binds available**, 593 honest abstentions (480 no stable account
  target, 57 circular-restate, 54 no declared link, 2 same-platform
  competition); operator validated the stratified sample and the apply
  executed under digest `488f52262af97287`: **223 policy confirms + 4
  binds written**, 213 entity memberships across 210 identities, 593
  propositions remain pending (358 no-rule, 235 temporally unresolved).
  The review queue now names what the policy
  settled per artist (rule ids) beside what it abstained on; 15 new
  tests pin the regression anchors: murakami_suigun→pixiv resolves
  under R1, d-rex's dead-handle claim NEVER resolves, ambiguous handles
  never bind, and the operator-reversal path rebuilds identities with
  the machine decision retained as history.

## [2026-12-12]

### Added

- **Pending claims confirmable from the artist dossier (operator
  follow-up, bead `data-processing-2bd`)** — the dossier now lists every
  pending claim of its artist with the action its target shape honestly
  supports: a confirmable claim carries the same reviewed `/decide`
  confirm button the queue page records (own optional note), a
  bind-needed claim shows its honest block reason and a `review in
  queue` link where the reviewed bind is.  A subject pin
  (`/dossier?subject=<id>`) holds the dossier on one artist across
  decisions recorded from it — the operator works an artist's claims in
  place instead of walking the queue one proposition at a time.
  Nothing bypasses the review contracts; the refs payload mirrors the
  buttons exactly, and pins are integration-tested end to end.

- **Open-investigations report (`docs/research/OPEN-INVESTIGATIONS.md`)** —
  what needs a solution only findable online, each with live-catalog
  evidence, the online step, and candidate solutions: sankaku
  transport-cap vs 100-post listing pages (live blocker `demimond23`),
  a second X profile source for the 196 `live_lookup_miss` claims
  (195 of 260 tombstones measured LIVE by oEmbed), the 42
  error-exhausted x-post accounts, gelbooru original-media header
  policy, deferred model tooling (RDCD export availability, DINOv3-S
  input contract), and the hand-only `d_rex_too` vs `D_rex_art`
  question; plus the operator-gated blocks (q71's legacy likes file,
  the media-harvest bound, stuck-run reconciliation, batch-2 timing).

- **X post-first stable-ID recovery channel (OPEN-INVESTIGATIONS A2,
  operator findings v2)** — `catalog x-enrich post-first`: for each
  artist-claimed handle with retained `x.com/<handle>/status/<id>` URLs
  (the offline join measured 44 of the 195 live-lookup-miss handles),
  one bounded `/2/status` fetch yields the live author, whose stable id
  materializes the account with a today-observed snapshot and
  reciprocal links — the artist's own cited posts resolve what the
  profile endpoint misses.  Honesty rules are load-bearing: the URL's
  textual handle is the artist's citation, never proof of ownership —
  a recovered author currently holding the claimed handle counts
  `recovered_current_handle`, a different handle counts
  `recovered_renamed_handle` evidence, and NOTHING binds either way
  (materializing an account moves no platform reference; binding stays
  a reviewed handle-bind decision).  The returned post id is validated
  against the request; dead posts fall back within a per-handle cap
  (snowflake-newest first) and record terminal tombstones; run rows
  group per claimed handle so the ledger answers "what was tried for
  this handle" directly; resumability follows the whole-population
  eligibility contract (recently-recovered handles are skipped so
  bounded batches advance).  The claim collection was factored into
  `_handle_claims` shared with the claims channel, unchanged in
  behavior.  4 new pass tests: recovery+materialization+no-bind,
  renamed-author evidence, join/bound/tombstone-fallback ordering,
  CLI dispatch.  Live first pass (operator-unlocked window, 51
  requests): **32 handles recovered to stable ids** (31
  current-handle + 1 renamed-handle evidence — `ideolo` →
  `81290793` independently agreeing with the rettiwt benchmark), 13
  tombstone-exhausted, 0 errors, 28 reciprocal-link extractions
  (fanbox/skeb/pixiv profiles) ready for the discovery scan.

- **Rettiwt guest mode as the claims second source (bead
  `data-processing-53v`, operator findings A2)** — `catalog x-enrich
  claims --source rettiwt`: the npm `rettiwt-api` guest CLI (pinned
  7.2.0, subprocess transport, no API key) resolves profile-lookup
  misses the FxTwitter endpoint cannot see (benchmark: 5 of 9
  sampled).  Honesty rules are load-bearing and tested: the CLI's
  silent `undefined` failures raise the RETRYABLE error class — never
  `ProviderUnavailable`, so a live handle can never be tombstoned by a
  guest-mode glitch; only a parsed user object with a stable id
  resolves.  The claims machinery gained `skip_recent_tombstones`
  (default on): the second source disables it explicitly — the
  recently-tombstoned handles ARE its population, one source's miss is
  the other's mandate — while the first source keeps skipping them.
  Run, request, and raw rows all carry the rettiwt transport identity
  (`rettiwt-guest-v1`), so provenance distinguishes the second source
  from the FxTwitter probes it supplements; the client protocol split
  (`ProfileLookupClient` for claims, `FxClient` for post-fetching
  passes) keeps the type surface honest.  5 new tests: measured-shape
  normalization, undefined-is-retryable, transport-failure mapping,
  tombstoned-population probing with own identity + first-source
  skip, CLI dispatch with the no-silent-fallback default.

- **Interrupted-run reconciliation (operator findings D)** — `catalog
  remote-reconcile`: stale `running` remote runs (a process died
  without recording a finish — killed batches, lock collisions) flip
  to `failed`/`interrupted` with a diagnostic naming the local
  interruption; migration `0053` widens the `remote_runs` /
  `remote_requests` outcome vocabulary with `interrupted` via the
  CHECK-rebuild idiom.  Runs younger than the staleness threshold
  (default 1h — sync time budgets are minutes) are left alone: they
  may belong to a live process; terminal states are never revisited;
  requests, checkpoints, and raw observations stay exactly as
  recorded — reconciliation is ledger maintenance, not data repair,
  and it is idempotent.  Live against the catalog: the 3 stuck rows
  (x lock-collision residue 4919, the demimond23 ledger-crash 5030,
  chubb from the killed retry) all reconciled — zero `running` rows
  remain.  Backup/doctor pins follow migration 0053 (52 → 53).

### Fixed

- **A dossier visit no longer breaks the next confirm (operator-reported
  live bug, bead `data-processing-2bd`)** — the dossier's TEMP
  scratch-table writes opened an implicit sqlite transaction nothing
  committed, so the NEXT `/decide` POST hit the nested-transaction guard
  and failed with a 500 — the operator could not confirm claims after
  browsing the dossier, and the error handler's rollback cleared the
  leak, making the failure intermittent and easy to misread.  The
  scratch load now commits unless the caller owns the transaction;
  integration test pins `connection.in_transaction` stays clean.

- **Review shortcuts never fire under modifier keys (operator-reported,
  bead `data-processing-2bd`)** — `Ctrl+C` stayed copy instead of
  confirming, and `Ctrl+X`/`Ctrl+D` no longer reject/defer: both the
  identity-review and pair-labeling keydown handlers now ignore
  Ctrl/Cmd/Alt-held keys and any editable field (INPUT/TEXTAREA/SELECT,
  contentEditable).  Verified live in the browser: `Ctrl+C` and typing
  into the note field record zero decision requests.

- **FxTwitter post-path terminal classification (live bug from the x-posts
  residual, bead `data-processing-4wg`)** — `normalize_fxtwitter` raised a
  generic retryable `ProviderError` for FxTwitter's terminal null-status
  payloads: HTTP 404 `{"code": 404}` (deleted/suspended posts) and HTTP
  401 `{"code": 401}` (protected posts — the second shape found during the
  live verification), so the posts channel re-fetched dead posts until each
  account's budget burned (42 accounts error-exhausted, ~116 transient
  ledger runs across two passes).  Both shapes now raise
  `ProviderUnavailable` (`post_not_found` / `post_protected`) — terminal,
  provider-scoped, never proof of deletion or a dead author.  The old
  `test_rejects_payload_without_tweet` pin (which asserted the wrong class
  for the 404 shape) is deleted; three regressions pin the two terminal
  shapes and the stays-retryable rest.  Verified live: residual passes 3+4
  settled all 64 accounts terminal (`remaining_accounts = 0` — 60
  no_live_candidates, 4 tombstone_exhausted), zero retries left.

### Changed

- **Sankaku transport cap raised to 8 MiB, measured (bead
  `data-processing-hvs`, OPEN-INVESTIGATIONS A1)** — the heaviest observed
  100-post listing page is 6.86 MiB (artist `demimond23`, whose pages
  exceeded the former 2 MiB cap even at 50 posts/page — both probes
  ledger-recorded), so `MAX_RESPONSE_BYTES` moves 2 MiB → 8 MiB: finite
  (bounds accepted payload size), with headroom over the observed
  maximum.  The listing page size stays 100.

## [2026-12-11]

### Added

- **X oEmbed existence second source for profile-lookup misses (bead
  `data-processing-fjf`)** — the benchmark measured that FxTwitter's
  profile endpoint misses live profiles (20 of 30 sampled "not-found"
  handles were live), so every standing tombstone now gets a
  second-source verdict from X's own first-party anonymous oEmbed
  endpoint, which renders iff the handle's account exists:
  `catalog x-enrich existence` runs `check_x_handle_existence`, a
  bounded pass (migration `0050` widened the remote-operation vocabulary
  with `check_existence`, registered under x's own operation set with
  its own `x-oembed-v1` adapter identity) over the ledger-derived
  population — every distinct handle whose latest `fetch_account` probe
  ended unavailable — with recent-check skipping and `--refresh`.
  The review queue's acquisition status is now two-source:
  `live_lookup_miss` (profile lookup not-found, oEmbed 200 — kept open
  for reciprocal evidence), `confirmed_unavailable` (BOTH sources
  not-found — the strongest dead-today verdict),
  `unavailable_unverified` (not-found, second source not yet answered —
  names the exact `x-enrich existence` command), plus the existing
  never-queried/resolved/transient states; the review page's reason and
  profile-lookup fact row speak the same two-source vocabulary. LIVE
  against the catalog: all 260 standing tombstones checked in one run
  (260 requests, zero transient failures) — **195 live lookup misses
  (75%), 65 confirmed dead by both sources**; the queue now reads 196
  live_lookup_miss / 66 confirmed_unavailable / 194 resolved / 12
  never_queried.  M_tomoyohi's x claim shows "LIVE — X's own embed
  endpoint confirms the account (2026-12-11); the profile lookup missed
  it (2026-12-09)" beside its pixiv reciprocal declaration, and the
  known-dead `D_rex_art` is the first both-sources-confirmed death.
  4 new pass tests (population/order/bound, ledger verdicts,
  skip/refresh, CLI dispatch) plus queue/UI two-source pins; the
  backup/doctor schema-version pins follow migration 0050 (49 → 50).

- **Pixiv related-works as a bounded operation (bead `data-processing-cyp`,
  the bead's remaining scope)** — `catalog metadata pixiv-related <id>`:
  `/v2/illust/related` joins the remote-operation vocabulary as
  `list_related_posts` (migration `0051` widens the remote_runs /
  remote_requests / remote_checkpoints CHECK lists via the established
  rebuild idiom, preserving every row id — smoke-proven on a seeded v50
  catalog). The pixiv adapter serves the same illusts-array listing shape
  as account artworks: each related work lands as a bare post summary plus
  one `post_relation` to the queried artwork with the deliberately
  undetermined `unresolved` type — the provider associates the pair; the
  adapter draws no semantic conclusion — and pagination follows the shared
  opaque next_url continuation within the explicit page/request budgets
  (the continuation decode, including the secret scan and offset
  validation, is factored out of the account-listing branch unchanged).
  New `related_artworks` fixture case; adapter tests pin the bounded
  listing, relation shape, and end-to-end persistence (bare source post +
  both relations survive a `MetadataSyncService` run); backup/doctor
  schema-version pins follow migration 0051 (50 → 51).

### Fixed

- **Run ledger accepts every adapter outcome (live bug from the first
  sankaku artist sweep, bead `data-processing-hvs`)** — metadata
  adapters raise `response_too_large` when a provider response exceeds
  the transport byte limit (sankaku, gelbooru, pawchive all do), but the
  run ledger's outcome vocabulary rejected it: the failing run crashed
  `_finish`, left its row stuck in `running`, and the sweep could only
  report a bare `ValueError` (live occurrence: artist `demimond23`,
  whose 100-post listing page exceeds sankaku's 2 MiB transport
  bound). Migration `0052` widens the `remote_runs` /
  `remote_requests` outcome CHECK lists via the established rebuild
  idiom (row ids preserved — smoke-proven on a seeded v51 catalog),
  `REMOTE_OUTCOMES` gains `response_too_large`, and a new contract
  invariant pins the whole class: **every `AdapterOutcome` value is
  recordable in the run ledger**. Backup/doctor schema-version pins
  follow migration 0052 (51 → 52).


### Changed

- **Sweep prior-run skipping is page-bound aware (bead
  `data-processing-hvs`)** — a listing run paused at this invocation's
  page bound is now skipped like a complete one: re-listing the same
  top pages at the same bound re-fetches identical data (the first
  sweep batch left 173 artists paused at the 2-page bound; re-running
  the same command would have burned ~350 requests re-listing them).
  Raising `--pages-per-artist` later still re-attempts and extends
  coverage; failed names (e.g. `demimond23`) stay retryable.
  Fixture-pinned with a paused-at-bound test at both bounds.

## [2026-12-10]

### Added

- **Pixiv profile acquisition for stable-id accounts (bead
  `data-processing-ryw`, reciprocal completion for x profile-lookup
  misses)** — `catalog metadata pixiv-profile-sweep`: a bounded,
  operator-gated batch that fetches the pixiv profiles of every claimed
  stable-id account the catalog does not hold yet (one standard
  `MetadataSyncService` fetch_account run per profile — the full
  remote-run ledger, raw retention, and page persistence), first-claim
  order, prior-completion skipping so repeated batches advance through
  the population, per-target failure containment, and an explicit
  `--refresh` re-observation path. The discovery scanner now also reads
  `account_external_links` (provider-declared profile links) as
  account-source link observations — a fetched profile linking its x
  handle becomes evidence for the artist's x claim without manual
  discovery (fixture-proven end to end; handle-target declarations are
  evidence for the operator's reviewed bind, never an auto-candidate),
  and `account.social` joins the shared source-context vocabulary.
  Confirmable stable-id claims whose profile has materialized now surface
  WHO the confirm joins on the review page — `confirms account: handle
  (display name), account id, profile observed date` — instead of a bare
  number. LIVE against the catalog: all 726 claimed profiles swept in
  one pass (726 requests, 724 materialized with handles/display
  names/bios as today-observed snapshots, 2 authorization-denied
  failures recorded per-target), and the honest negative measured:
  pixiv's `/v1/user/detail` returns zero populated external-link fields
  (webpage/twitter_url/social all empty across all 724 profiles; the
  only non-empty field is `pawoo_url`, an OAuth URL, and bios carry no
  URLs), so no reciprocal links entered the catalog from this pass — the
  operator-visible yield is the materialized profiles themselves:
  M_tomoyohi's pixiv 54642 claim now shows `confirms account:
  m_tomoyohi (トモヨヒ), account 4948` (the profile handle matching the
  artist's own alias), while its x-handle claim keeps the honest
  not-found-with-lookup-miss caveat. 6 new tests: population
  ordering/held-exclusion, bounded order + stop reason,
  prior-probe-advance + refresh, failure containment, the end-to-end
  reciprocal chain (sweep → account_external_links → discovery
  observation → reference attachment → queue declaration → page
  rendering), and CLI dispatch; plus a queue pin for the materialized
  surfacing.

- **Pixiv web AJAX reciprocal-link channel (operator review of
  `1a03654`, beads `data-processing-29i`/`data-processing-fjf`
  context)** — the operator's lead was right: the app API's
  `/v1/user/detail` returns empty external-link fields (measured 0/724
  profiles), but the web API —
  `GET www.pixiv.net/ajax/user/{id}?full=1&lang=en`, anonymous — exposes
  `body.social` destinations (twitter, bluesky, circlems, ...), the
  `webpage` field, and the HTML profile comment (first probe, M_tomoyohi
  54642: HTTP 200 with `social.twitter.url =
  https://twitter.com/M_tomoyohi` — the exact reciprocal the app API
  hid). Live comparison across 30 profiles: 28/30 carry explicit
  external links vs 0/724 from the app dialect; zero failures, zero
  authentication. Integrated as a second provider-neutral dialect:
  `PixivWebAdapter` (FETCH_ACCOUNT over the AJAX endpoint, its own
  `pixiv-web-v1`/`pixiv-web-ajax-v1` versions so raws and runs keep
  separate provenance, status classification shared with the app
  transport), `catalog metadata pixiv-web-sweep` (the same bounded sweep
  machinery, dialect-aware probe ledgers — a completed app probe never
  satisfies the web channel — and observe-held semantics: the web
  channel's population is the profiles the app dialect already
  materialized, so nothing is duplicated and richer app fields are never
  overwritten). Extraction maps social destinations to `account.social`,
  webpage to `account.website`, comment URLs to `account.bio`, filters
  service-authentication URLs (Pawoo OAuth handoffs are not artist
  destinations), and deduplicates. LIVE: all 726 claimed profiles swept
  (726 requests, 726/726 complete, zero failures) yielding 1,374
  `account_external_links` (742 social, 230 website, 402 bio-comment;
  706 x-family destinations); `discover-links` integrated them into the
  link graph (1,870 new account link observations, 0 failed) generating
  11 new pixiv-subject account candidates through the standard reviewed
  path, and the review queue now surfaces reciprocal declarations on
  **287 handle claims** — M_tomoyohi's x claim reads "declared by: pixiv
  account 54642 (account 4948, account.social, observed 2026-12-10)"
  beside the honest x-lookup caveat, the complete evidence for the
  operator's bind judgment.

- **X alternative-provider benchmark (operator request, bead
  `data-processing-fjf`)** — measured live: vxtwitter is
  Cloudflare-walled on every path (script-unsusable), the nitter family
  is dead (410/403/unreachable), but X's own first-party anonymous
  `publish.twitter.com/oembed` is an account-existence oracle that
  renders iff the handle exists — 404 on a certainly-nonexistent handle
  and the known-dead `D_rex_art`, 200 on the known-live `d_rex_too`,
  **and 200 on M_tomoyohi (the FxTwitter profile miss)**. Bounded
  benchmark over the 2026-12-09 claims batch: 20/20 resolved handles
  agree (oEmbed 200), and **20 of 30 sampled FxTwitter-"not-found"
  handles are actually live** — the "confirmed unavailable" verdicts are
  two-thirds lookup misses, not dead profiles. Recorded as bead
  `data-processing-fjf` (not yet implemented): probe oEmbed as the
  second source on a FxTwitter not-found; a 200 reclassifies the claim
  as live-lookup-miss (kept open for reciprocal evidence), a 404 from
  both sources is a much stronger dead-today verdict.

### Changed

- **Bind-service evidence consolidated onto the canonical handle policy
  (bead `data-processing-gdn`, operator review correction)** —
  `MatchReviewService.bind_handle_reference` no longer carries its own
  first/last-observed `account_snapshots` subqueries: the reviewed
  binding's evidence gate, the ledger's
  `evidence_first_observed_at`/`evidence_last_observed_at`/`claim_observed_at`
  columns, and the returned outcome now derive from
  `reference_corroboration()` — the one canonical window policy the
  handle-resolution report, the review queue, and the bind-approval panel
  already consume (the rules were verified identical before the swap:
  case-insensitive handle match, observation+snapshot-id ordering,
  platform scoping, the claim-time query).  The fail-closed behavior and
  the recorded columns are byte-identical: all 68 existing bind, policy,
  and queue tests pass unchanged; a new equivalence pin asserts the
  recorded ledger window equals the canonical policy's candidate fields
  exactly — including a case-differing earliest handle spelling — so the
  two surfaces can never drift apart again.  This closes the discrepancy
  the operator flagged in the round-3 review (the report had claimed the
  service already consumed the canonical policy; now it does).

## [2026-12-09]

### Added


- **Unresolved-claim acquisition diagnosis and integration (operator
  live-review finding, bead `data-processing-29i`)** — live review showed
  matsumoto_tomoyohi's `m_tomoyohi` x-handle claim unresolved although the
  profile is active; the measured cause: the Danbooru snapshot promotion
  introduced handle claims that were never submitted to the FxTwitter
  profile lookup (of 466 distinct x-handle claims, only 98 had ever been
  probed — the four-way breakdown of the 413 unresolved-lane x claims was
  356 never queried / 57 confirmed unavailable / 0 transient / 0
  resolved-but-unreflected). A bounded acquisition run
  (`catalog x-enrich claims --max-claims 400`) probed all 356 remaining
  claims: 151 profiles resolved into today-observed account snapshots,
  205 returned not-found, 0 transport errors; `discover-links` then
  integrated the reciprocal-link evidence (415 new link observations,
  104 `account.website` reciprocals, recognized stable-id references,
  40 new account candidates). The review queue moved unresolved 417 → 264,
  needs_binding 55 → 206 — every resolved claim now shows its bind panel
  with the corroborating account and the honest historical
  classification. Every x-handle proposition now carries its probe
  history (`target.acquisition`: never_queried / confirmed_unavailable /
  transient_failure / resolved) read LIVE from the remote-run ledger
  (never through the session corroboration cache), the unresolved page's
  reason names the actual state — never probed names the exact
  `x-enrich claims` command, not-found names the profile endpoint's
  measured lookup-miss weakness (the M_tomoyohi probe itself returned
  not-found while the profile is live), transport failure says retry —
  and the target panel shows a profile-lookup fact row. The remaining
  reciprocal gap (pixiv stable-id accounts materialize bare, without
  profile fetch, so their website links never enter the catalog) is
  recorded as bead `data-processing-ryw`.


## [2026-12-08]

### Fixed

- **Identity review UI: circular artwork, bind disclosure, honest counts,
  deferral (operator follow-up round 3, bead `data-processing-29i`)** —
  review comparisons now distinguish confirmed, inferred, and proposed
  attribution (finding 1): the subject side's artwork traversal splits
  accounts of confirmed candidates and confirmed identity members
  (independent evidence) from accounts resolved from claimed references
  through reviewed handle bindings (inferred — reported in a clearly
  labeled "inferred through bound handles" section, never feeding
  comparison metrics), and the proposed target account is excluded from
  the subject side entirely — its artwork lives in the target pane, so an
  account never corroborates a proposal of itself even when its identity
  membership is already confirmed. Handle binding now discloses its full
  impact before approval (finding 2): the bind panel lists every other
  pending claim on the reference the retargeting will also retarget, and
  historical corroboration renders an explicit caveat that agreement
  outside the claim's observation window is not proven ownership at claim
  time — the same canonical window policy the binding service enforces.
  Shared-work counts report distinct works (finding 3): the
  portfolio-overlap count reads the work-graph lineage evidence's own
  `distinct_works` measurement (strongest pair, never the number of
  evidence rows), the per-proposition overlap reports an exact distinct
  count over the scanned attribution windows, and the displayed id list
  is labeled a bounded sample of it. Deferred propositions leave ordinary
  active review (finding 4): default and lane views, lane counts, and
  same-group related links all hide them until the deferred view revisits
  them or materially new evidence (an advanced evidence generation past
  the recorded deferral) re-admits them; empty views point at the
  deferred queue. Verified live against the catalog: the butterchalk
  `merrowlover` bind panel shows the reference-wide impact table and the
  historical caveat, the alphonse page reports "1 shared work(s) ...
  (bounded scan) (sample: work 7029)", and deferring the haku89
  `mak0hita7_haku` claim (ledger-verified) dropped it from the default
  view, the unresolved lane count, and the group's related links while
  the deferred view shows it with a previously-deferred badge. 63 focused
  pins across the review suites; full suite, ruff, and ty green.

- **Identity review UI: decision clicks were dead for ~15s (operator
  testing-session report, bead `data-processing-29i`)** — clicking
  confirm/reject/defer (or bind) posted to a handler that synchronously
  rebuilt the whole queue, and against the 1.2 GB live catalog that
  rebuild spent ~14.2 of its ~14.8 seconds re-deriving the canonical
  handle corroboration for all ~750 distinct claimed references — with
  no UI feedback the click looked broken, and impatient repeat clicks
  queued further 15-second requests behind the single-threaded server.
  The review state now keeps ONE corroboration cache across rebuilds
  (decisions never touch the policy's inputs — snapshots, references,
  observations; a binding invalidates the reference it resolves), and
  the decision buttons disable with an immediate "recording <decision>…"
  status while a decision is in flight, so a repeat click or keypress
  cannot double-submit.  Decision turnaround measured against the live
  catalog: ~15s → 0.46s (32×); fresh page renders 0.08s.  Verified in
  the browser: the click acknowledges instantly, the button is disabled
  mid-flight, exactly one POST fires under a rapid double click, and the
  next proposition renders.  The operator's own "dead" click had in fact
  recorded — twice, 15 seconds apart (the himuro_shunsuke `eichiesu1`
  claim, now waiting in the deferred view).  While verifying, one more
  defect surfaced and is fixed with this: in-page navigation (j/k, the
  prev/next buttons, and the post-decision redirect) dropped the active
  lane or deferred view — pages now embed their view query and every
  in-page navigation carries it; and the page-contract test now runs
  `node --check` on the rendered script (a template edit that mangled
  the decide() if/else had silently killed every button while all
  string pins stayed green).  Remaining consolidation (recorded as bead
  `data-processing-gdn`): the binding service still carries its own
  temporal-evidence queries instead of consuming the canonical
  `reference_corroboration` policy.


## [2026-12-06]

### Added

- **Artist identity review change proposal (`add-artist-identity-review`,
  epic `data-processing-29i`)** — OpenSpec planning artifacts for the
  prioritized review workflow extended to the browser: a shared read-only
  review-queue projection (proposition grouping by underlying claim,
  artist/identity grouping, claim-source classification, conflict/bridge/
  temporal-uncertainty flags, representative ordering) consumed identically
  by a `catalog review queue` CLI surface and an artist identity review mode
  of the existing localhost labeling application (artist-grouped navigation,
  side-by-side profiles, representative artworks through the existing media
  routes, identity membership, evidence provenance, dossier access, keyboard
  shortcuts). All decisions route through the existing `MatchReviewService`
  contracts with optimistic concurrency; pair labeling stays separate and
  untouched. Authorized and applied the same day (below).
- **Artist identity review shipped (change `add-artist-identity-review`,
  epic `data-processing-29i`)** — the shared review-queue projection
  (`media_catalog/projections/review_queue.py`, report-only): pending
  attribution candidates grouped into underlying propositions (consolidated
  candidate rows with their decision-path concurrency tokens), propositions
  grouped by artist (keyed on confirmed identity when a member), evidence
  classified by claim source and independence (directory claim vs account
  self-claim vs lexical vs portfolio overlap, restatements counted), risk
  flags (same-platform competition, cross-platform bridge, confirmed-identity
  merge conflict, handle temporal uncertainty from targeted per-handle
  corroboration), and representative ordering — `catalog review queue`
  renders it as JSON with `--artist`/`--limit`/`--state` filters that
  never re-sort. `catalog review ui` serves the browser review mode of the
  localhost app: artist-grouped navigation with position indicator,
  side-by-side subject/target panels (names, aliases, account handle/bio/
  website, or claimed-handle corroboration), evidence provenance with
  observation times, flag badges, representative artworks through the
  shared read-only media routes, server-rendered artist dossier, and
  keyboard shortcuts (j/k navigation, c/x/d decisions, o dossier);
  confirm/reject/defer go through the existing `MatchReviewService`
  contracts per consolidated row with the loaded generation/revision (a
  stale row fails by name, the ledger stays per-row truthful), pair
  labeling is untouched, and the media routes were extracted to one
  shared read-only server function. LIVE against the catalog (818
  propositions, 245 artist groups, 14 bridges, 751 temporal-uncertainty
  flags): the queue renders, keyboard navigation and the dossier work
  end-to-end in the browser. A live-session browser hang exposed a
  single-threaded-server defect: a speculative preconnect socket with no
  request data blocked the request readline forever; the identity-mode
  handler now sets a socket timeout so stalled connections drop (the
  latent identical pattern in the pair-labeling server was noted, not
  changed). The single-threaded server also serializes remote-media
  fetches behind page renders (the pair app's established behavior,
  amplified by 8 artwork panes per page) — media-heavy propositions load
  slowly; bounded per request. The change is archived
  (`2026-12-06-add-artist-identity-review`) with both capability specs
  synced to the main specs (`artist-identity-review-queue` 7
  requirements, `artist-identity-review-ui` 9 requirements).

### Fixed

- **Second operator review round on the identity review UI (8 findings,
  bead `data-processing-29i`)** — the queue now reuses the canonical
  handle-resolution policy: `reference_corroboration()` extracted into
  `handle_resolution.py` (all candidate accounts, first/last observation
  windows, rename detection, per-candidate temporal classification,
  ambiguity, reuse) serves the report, the queue, and the bind panel —
  one policy, not three. Review lanes (finding 7): confirmable →
  needs_binding → conflict → unresolved ordering with counts, chips, and
  a deferred revisit view; ambiguous handles go to conflict, dead-handle
  claims to unresolved with the explicit "unresolvable today, not proven
  false" reason, and stable-id references stay confirmable (the service
  materializes them at confirm time — they carry no handle-window
  uncertainty). In-review handle binding (finding 2): a bind panel with
  the canonical temporal evidence, an explicit approval button / `b`
  shortcut, and binding recorded through the existing
  `bind_handle_reference` (fail-closed on temporal evidence); the
  retargeted proposition re-presents as a confirmable account target and
  the cursor follows it across the re-sorted queue — binding stays a
  separate decision from confirmation. Merge conflicts (finding 4) now
  check account targets against `identity_accounts` too; competition and
  bridge flags (finding 5) read actual identity membership — claims from
  one confirmed identity's members are one artist agreeing
  (`same_artist_claims`), not competition or bridge. Flagged totals
  (finding 6) count flag values, not nonempty dicts. Artwork (finding 1)
  traverses the dossier's own attribution path (artist tags, identity
  co-members, account participants) with per-side totals distinguishing
  "none known" from "known but not displayable", plus shared-works and
  portfolio-overlap counts. Presentation (finding 8): clickable profile
  and website URLs, avatars with dead-link removal, per-decision
  meaning statements, identity membership on both sides, related
  propositions in the artist group with lane names, and `/goto` links.
  Two defects the live session caught are fixed and pinned: after a bind
  the cursor stayed at its numeric position instead of following the
  retargeted proposition (two-subject claims made this visibly wrong),
  and stable-id (numeric) platform claims were rendered with a
  contradictory unresolvable reason and a spurious temporal-uncertainty
  badge (281 propositions queue-wide). Also: `?lane=all` is honored as
  the unfiltered view, the deferred empty view names its scope, and an
  explicit `/goto` clears an active lane filter instead of snapping to
  the nearest visible proposition. Verified live against the catalog
  (816 pending propositions): d-rex `d_rex_too` bound from the browser
  (`b`) and confirmed (`c`) into identity 1 through the existing
  services — decision rows and `identity_accounts` membership verified
  in the ledger; `D_rex_art` shows the unresolvable reason; butterchalk
  members claim as one artist; tam_u shows genuine same-platform
  competition; lane chips, deferred view, and related-proposition links
  navigate correctly.

- **Review UI operator-session fixes (first live use of the artist
  identity review mode)** — confirming a proposition whose target is a
  bare handle reference was always going to fail closed (identity
  membership requires a stable account id), but the page still offered
  the button; the projection now computes a `confirmable` field per
  proposition (handle-reference targets are not confirmable; account,
  entity, and stable-id-reference targets are) and the page disables
  confirm with the reviewed unblock path named: for a handle an account
  demonstrably holds, the exact `catalog handle-bind <ref> --account
  <id>` command with the corroborating account id (plus the
  handle-reuse caveat when the corroboration is historical); for a dead
  handle, "reject or defer" — the keyboard guard shows the same reason
  without a POST. The page also now opens with a plain-sentence
  proposition statement and a one-line legend explaining each flag
  (bridge = corroboration, not conflict), alias lists are deduplicated
  (provider re-fetches retained the same names twice — also fixed in the
  CLI JSON), the restated-rows separator no longer renders a stray comma,
  and decision-rejection errors are shown verbatim instead of with a
  doubled prefix. Verified live against the catalog on the d-rex group:
  the dead `D_rex_art` page shows the reject/defer reason, the
  `d_rex_too` page shows `handle-bind 3205 --account 4147` with the
  reuse note, keyboard `c` surfaces the reason with zero requests and
  zero ledger writes.

## [2026-12-05]

### Added

- **X identity acquisition through FxTwitter, unblocked from the legacy
  archive (bead `data-processing-57g`, change `x-identity-acquisition`)**
  — two operator-gated bounded passes, each invocation the explicit
  network authorization, every fetch recorded under the new
  `x_enrichment` remote-run origin (migration `0049`, the 0014 trigger
  pattern; platform `x` registered in the operation registry for the two
  operations it honestly declares): `catalog x-enrich posts` re-enrichs
  existing X posts' authors through `/2/status` — the run row commits
  before each network call, the live author's stable id is VERIFIED
  against the account before anything is retained, tombstones fall back
  within a per-author cap and never touch availability, and unchanged
  re-observations write no duplicate state; `catalog x-enrich claims`
  resolves the retained artist-URL handle claims through
  `/2/profile/{handle}` — route paths never reach the network, 404s keep
  claims unilateral, resolved profiles materialize the claimed account by
  stable id and extract reciprocal links (website + description facets) as
  cross-platform discovery evidence. Temporal semantics hold structurally:
  every write is a today-observed snapshot bound by stable id, never by
  handle; a reviewer pass over the full diff found two ledger-honesty
  defects (raws dropped on failure paths; single-transaction crash risk)
  and both were fixed with regression tests — failure fetches now retain
  their payloads and fail their runs honestly, and each fetch commits its
  run before the network and its request/raw/finish after. LIVE bounded
  batch (198 requests total, public API, no credentials): the posts pass
  enriched **94 accounts in 100 requests** (zero stable-id mismatches,
  zero fabricated data, 1,746 remaining of 1,841 planned); the claims pass
  resolved **43 of 98 distinct handle claims** with 55 honest 404
  tombstones and zero errors — `d_rex_too` resolved to its stable id
  carrying bsky/discord reciprocal links claimed by both d-rex entities,
  `D_rex_art` correctly stays unilateral (renamed/deleted). 137 X accounts
  now carry handles (was zero); the handle-resolution report classifies
  the d_rex_too claim **historical** — the claim predates the first
  observation, so current ownership corroborates nothing — and re-running
  lexical matching produced **35 new entity-account candidates**, 41
  pending total, including `attribution:13` (the d-rex entity ↔ its
  recovered X account, exact-rung agreement between the retained danbooru
  alias `d_rex_too` and the recovered handle). Account-seeded artist
  discovery probes the artist indexes offline from the recovered profile
  URLs. Nothing auto-confirmed; corpus-scale enrichment is gated on
  operator review of this batch.
- **Corpus-scale X enrichment executed and measured (bead
  `data-processing-29i`)** — a 500-request posts batch enriched **456
  accounts (91.2% hit rate, zero mismatches)** before the budget stopped
  it exactly at 500; 593 X accounts now carry handles, 1,290 author
  accounts remain. Downstream surfaces re-ran and the full link chain is
  measured live: 593 snapshots → 48,805 recognized URLs (485 bio-facet,
  379 website) → 749 platform references (597 x, 152 pixiv) → **162 new
  strong (score 70–99) official_link candidates in one batch** — profile
  links are consumed end-to-end, not dead weight. Handle-resolution
  reports 550 temporal, 43 historical, 82 unilateral rows (zero
  ambiguous); a 200-lead danbooru promotion (200/200 promoted) re-ran
  lexical for +17 exact-rung candidates and banked 13,064 leads total.
  Review queue: 216 pending (164 strong), 15 touching confirmed
  identities. Per-account candidate yield is flat batch-over-batch
  (0.373 → 0.355), with quality up (strong links vs weak lexical) —
  acquisition is not the bottleneck; the manual review queue is.
  **Population then acquired in full** (operator-verified corrections
  applied first): batches 3–5 enriched 1,225 more accounts (462, 444,
  319) — **1,818 of 1,841 X author accounts now carry handles (98.8%,
  1,775 enriched / 1,984 requests across the epic, zero stable-id
  mismatches)**; 43 transient-error authors stay retry-eligible. Final
  downstream state: 61,184 snapshots link-scanned (50,951 recognized),
  16,989 leads banked, 818 pending propositions (0 redundant rows after
  the v3 scoring fix; 53 reuse-risk flags, 2 cross-platform bridges,
  0 merge conflicts; six artists own 74 propositions — artist grouping
  concentrates review), identities still exactly 2 — nothing
  auto-confirmed.
- **Danbooru 2026 supplementary-table profile (bead
  `data-processing-s68`, `docs/research/danbooru-table-profiling.md`)** —
  all 21 gzip tables stream-profiled from the F: mirror (never
  extracted): schemas, exact row counts (19/21; favorites and
  media_metadata extrapolated to 0.002% agreement), field coverage,
  upstream snapshot dates (favorites 2024-01-30 and post_votes 2023-11-21
  are historical, and favorites rows carry no timestamps at all), and
  full-stream join coverage against the live catalog. Importer decisions:
  stream `artist_urls` (63,847 rows already reference our 6,000 danbooru
  leads), `artist_commentaries` (91% join on catalog posts), `artists`
  (`other_names` aliases), `wiki_pages` and the tag alias/implication
  ladders; leave-archival the interaction tables, `media_metadata`
  (unjoinable — no `media_asset_id` in the catalog, and the community
  `nyanko-devs/danbooru2026` posts snapshot does not supply it either:
  its `media_asset.id` is null in all 11,740,666 rows, while 90.2% of
  catalog posts appear there) and governance tables; pools/groups/notes
  deferred; `post_replacements` retained as a future version-tracking
  opportunity (`old_md5`/`old_media_asset_id`/`original_url` are prior
  file states of the same post). Favorites↔votes overlap measured (3
  shared user-post pairs in 400 K-pair prefixes — dedupe by
  `(user_id, post_id)` if ever imported). No importer implemented.

### Fixed

- **X enrichment budget and tombstone memory (bead `data-processing-29i`,
  pre-execution corrections)** — the request budget now counts real HTTP
  attempts (transport retries surfaced by the client on
  `last_request_attempts`), and both passes remember dead probes across
  batches: posts whose recent `fetch_post` runs ended `deleted/unavailable`
  and handles whose recent `fetch_account` runs ended `unavailable` are
  excluded from later batches within a 7-day cooldown (expired tombstones
  become eligible again; transient failures stay retry-eligible), with
  `no_live_candidates` / `skipped_recent_tombstones` as measured outcomes.
  Five regression tests pin the four pre-execution properties.
- **Operator review of the corpus-scale batch (2026-12-05, four
  findings)** — (1) the request budget is now enforced inside the client
  retry loop (`fetch`/`fetch_profile` take a per-call attempt cap bounded
  by the remaining budget), so a retrying final fetch can never overshoot
  the budget, and the persistent ledger records actual transport attempts:
  one `remote_requests` row per HTTP attempt with its status code (earlier
  attempts outcome `rate_limited`/`transient_provider`, only the final
  attempt links the raw) and `remote_runs.request_count` is the real
  attempt count; (2) the claims pass is resumable: eligibility
  (tombstone cooldown plus a skip of recently-resolved handles) is
  computed over the whole population before the claim bound slices it, so
  repeated bounded batches advance through the population — re-observing
  a live handle is the explicit `--refresh` path; (3) official_link
  evidence that restate one source link (the same claim URL re-scanned)
  now count once per source — max per source key, summed across distinct
  sources (`calibrated-evidence-v3`) — fixing the four d-rex
  propositions that doubled 70→140 on a second link scan while genuinely
  independent claims stay additive; (4) investigations recorded on the
  bead: 0 of 593 accounts show multi-handle history yet (renames only
  become detectable through refresh re-observations), most of the 550
  temporal handle corroborations are account self-references from the
  same batch's snapshots (same-observation circularity — genuine
  directory claims number 98, of which 43 prove historical), and the
  review-queue grouping shows the 216 pending rows are 216 propositions
  with zero restated rows after the scoring fix: 2 cross-platform
  bridges, 45 handle-reuse-risk flags (unproven temporal order — claim
  dates need the s68 artist_urls import), 0 genuine merge conflicts, and
  a clean name-matched high-confidence head (skirthike, ijigendd,
  ideolo, Butterchalk).

### Removed

- **`data-processing-ddw` closed (reconciled)** — the incremental
  integration suite grew alongside each vertical slice as directed; the
  final composed workflow test (`tests/test_artist_workflow_integration.py`)
  runs the real service stack end-to-end (retention → lexical →
  work-graph → reviewed confirmation → reversal → dossier) with
  three-entry-point convergence and all seven scenario classes covered
  across the workflow tests; the class-to-test mapping is recorded on the
  bead.

## [2026-12-04]

### Added

- **Post-decision reconsideration surface (bead `data-processing-gcz`,
  review round 3 finding 6e)** — `match-show` now carries a
  `reconsideration` block (last decision, its recorded evidence
  generation, the current generation, `new_evidence_since_decision`) and
  `catalog matches` flags decided candidates whose evidence grew after the
  decision. Informational only: nothing re-opens without an operator
  decision.

### Fixed

- **Matching correctness before scaling (bead `data-processing-gcz`,
  change `fix-review3-matching-correctness`, operator review of
  `7f9d0fd`)** — all six findings verified against source; five confirmed
  and fixed, one (rung consistency of collision/agreement measurement)
  verified consistent and documented. **Convergence**: identity
  candidates now key on the proposition — `find_identity_candidate` in
  `discovery/support.py` (orientation-safe for entity pairs, directional
  for entity-account) plus canonical creation keys — and the lexical pass
  attaches-or-creates like the work-graph pass; execution order no longer
  decides duplication, decided/rejected states survive convergence, and no
  duplicates existed to reconcile (verified live). **Provider scoping**:
  work-graph side resolution is channel-based — retained tag links vs
  same-platform name agreement — and cross-provider names never resolve a
  side; the three d-rex corroborations that resolved danbooru/sankaku
  sides through cross-provider names (circular: restating the lexical
  signal) are gone, recorded honestly. **Lead provenance** (migration
  `0048`): `discovery_artist_lead_origins` retains every distinct
  supporting match (origin kind, stable reference, raw spelling, matched
  index name, rung, primary-vs-alias) on the single lead; the generated
  artist-page URL is marked `matched_url_origin`; `is_active` reads from
  the artist record (inactive artists matched through aliases keep their
  status); the pool carries ALL tag links (a tag linked to two entities
  stands for both — the `LIMIT 1` ambiguity hid). The 0048 rebuild is
  replay-safe (repair chain rewind tested) and preserves the leads table's
  two CASCADE children — the naive DROP would have cascaded through
  5,445 live origin rows; backup schema pins 47→48. **Measurement
  completeness**: lead/candidate budgets gate creation only; the alias
  queue reports its true total (124, was capped at 20) with bounded shown
  examples; both passes report `creation_skipped_by_limit`. **Coverage**:
  lineages derive from work-equivalence components (binding kinds
  recorded: 17,539 label+md5 / 259 md5-only / 1 relationship live), so
  different-byte equivalent works produce portfolio evidence; the
  shared-md5 baseline reproduces exactly (315 lineages, 76 multi-work).

  Live validation (finding 7): bounded promotion exposed two danbooru API
  drifts, both fixed — `urls` omitted from the default artist response
  (fetch now selects fields explicitly) and `group_name: ""` for no group
  (normalized) — plus the promotion CLI wiring bug where `--provider
  danbooru` built an e621 adapter; 52 danbooru artists promoted (52
  requests, zero failures), creating the retention the work-graph pass
  needs: **d-rex's danbooru entity now resolves its lineage side through a
  retained tag link**, producing candidates `attribution:1↔6` and
  `2↔6` (lexical + 5-work portfolio evidence, score 45, pending) — while
  the operator-confirmed `1↔2` correctly gains NO circular corroboration.
  Butterchalk end-to-end: both provider artists fetched and retained,
  `catalog works materialize` created the 42,621 missing work anchors
  (45,831 total verified), lexical proposed the pair and the work-graph
  corroborated it with **53 distinct shared works** (candidate
  `attribution:6`, score 45, pending), and the dossier renders butterchalk
  from every entry — with `name:butterchalk` correctly returning the
  choice list: two unjoined provider clusters, never a silent merge.
  Works sections for tag-anchored danbooru artists went from 0 to
  materialized (butterchalk: 179 danbooru / 103 e621 works). Nothing
  auto-confirmed; every merge remains an operator decision.

### Changed

- **X identity discovery unblocked from the legacy archive (operator
  review second item; `4u5` superseded by `q71`)** — `q71` and `4u5` were
  word-for-word duplicates (created seconds apart on 2026-11-27);
  `4u5` is superseded and `q71` is narrowed to the legacy HISTORICAL
  import only: per-observation handle ground truth for temporal rename
  corroboration, operator-blocked on the `likes.sqlite3` file. Current
  X evidence acquisition no longer waits on it — live investigation on a
  small representative batch (40 bounded public FxTwitter requests, no
  credentials) measured three channels: post re-enrichment joins live
  `/2/status` author stable ids to the existing 1,841 X accounts at
  **19/19 exact stable-id joins** (19/20 live, one transient) — a bounded
  pass over the 3,147 participant-bearing x posts binds current handles
  to nearly the whole X account population with no legacy data; artist
  record handle claims measure **99 distinct handles** in
  `attribution_urls` (the 189 x-family URLs include 82 `x.com/i` route
  paths that must be excluded), with a 20-handle sample resolving 7 and
  honestly tombstoning 13 (`D_rex_art` renamed/deleted stays a unilateral
  historical claim; `d_rex_too` resolves to its stable id carrying a
  reciprocal bsky website link — cross-platform discovery evidence); and
  the artist indexes hold 1,157,918 distinct x-family URLs as a
  corpus-scale resolution source for bounded batches. `/2/profile/{handle}`
  is verified live as the profile lookup (stable numeric id, current
  handle, description facets, website). Temporal semantics preserved by
  design: re-enrichment writes today-observed snapshots bound by stable
  id, never by handle — current ownership never claims historical
  ownership, and 404 tombstones keep old claims unilateral. Findings,
  measurements, and the implementation design (client extension +
  first-class adapter evaluation, bounded batches, reviewed confirmation
  only) are recorded on new bead `data-processing-57g`; epic notes
  updated.

## [2026-12-03]

### Added

- **The artist dossier: a composed read surface, and the first live
  booru-to-booru identity confirmation (bead `data-processing-k9i`, change
  `artist-dossier`)** — one read-only composed view per artist:
  `catalog artist-dossier <catalog> <entry> --json` resolves an artist from
  six entry points (an account, an artist tag, a provider attribution
  entity, a resolved identity, a known work, or a free-text name through
  the lexical ladder at its strongest rung with hits), expands anchors
  through confirmed identity membership into artist clusters, and renders
  the sections — identity and membership with confirming candidate/decision
  provenance, names and historical account names, entities and accounts,
  presences (artist-record URLs, provider references, account handles),
  attributed posts and distinct works, related works (labeled pairs, parent
  relations, work relationships, pools), pending candidates and
  attribution disagreements, per-member expansion plans through the
  existing offline planner, and discovery coverage with unprobed/unretained
  gaps — every section citing its source tables, list values bounded with
  exact totals. Ambiguous entries return the labeled CHOICE list (one
  labeled cluster with its selecting reference — the expansion plan's
  contract) and never a silent selection; multi-artist works return their
  artists as choices; the surface is read-only (all-table counts unchanged,
  tested). LIVE, the operator-authorized demonstration: the d-rex
  entity-pair candidate (attribution:3, exact-rung lexical agreement plus
  portfolio overlap across 9 distinct shared works) was confirmed through
  the normal match-review surface with a recorded operator note — identity
  1 with both representations as members — and the dossier now renders the
  merged artist from every entry point: the name, work, and e621 tag entries
  that were ambiguous before, the two attribution refs that were split, and
  the identity. The danbooru d-rex tag and butterchalk render as
  tag-anchored artists — butterchalk's coverage section surfaces both
  provider index leads (e621 46060, danbooru 218465) as unpromoted gaps,
  matching lead names against entity names and raw tag spellings alike.
  This path is fully q71-independent (no X account involved); X
  bind→confirm→release stays q71-gated and untouched. Known limitation
  recorded: works materialization has not covered the danbooru post corpus,
  so tag-anchored danbooru artists render attributed posts but zero
  distinct works until materialization runs.
- **Storage and reference-data research agenda recorded (operator direction,
  2026-12-03)** — `docs/research/Storage and Reference Data Architecture.md`
  maps the six storage layers to what is implemented today (operational
  catalog, registered sidecar projections, bulk artifacts, the
  `origin='export'`/`origin='api'` base-overlay boundary already present in
  posts projections, managed media, informal caches), records the
  December 2026 official Danbooru export facts (requester-pays bucket,
  BigQuery denied, 21 supplementary tables at ~8.5 GiB compressed /
  ~80 GB expanded, per-table snapshot dates — favorites/post_votes are
  2023–2024, HF mirror `Enferlain/danbooru-database-2026` at revision
  `e8b7478`), and files seven scoped research beads:
  `data-processing-9xn` (storage layering + engine benchmarks),
  `data-processing-d86` (HF remote reference storage and public/private
  dataset boundaries), `data-processing-ro6` (artifact registry and
  lifecycle), `data-processing-j6s` (TrueNAS and verified backups),
  `data-processing-s68` (supplementary-table profiling before any importer
  decisions), `data-processing-2ca` (recommendation modeling, p4),
  `data-processing-ad4` (external analytical infrastructure, p4, optional
  only). `data-processing-fq2` updated with the confirmed dataset
  locations. No migration underway; every engine/format decision is gated
  on benchmark evidence.

## [2026-12-02]

### Added

- **Lexical artist matching: the normalization ladder and the retrieval
  pass (bead `data-processing-vqv`, change `lexical-artist-matching`)** —
  the a24 objective's missing matcher: a measured four-rung
  normalization ladder (exact → NFKC-casefolded → separator-equivalent →
  compact; raw spellings and qualifiers preserved at every rung) plus
  `catalog lexical run`, an offline pass that probes the catalog's
  identifier pool — artist tags, attribution entity names and aliases,
  and current AND historical account handles/display names (live: ~29k
  identifiers) — against every registered artist index's primary names
  and aliases through all rungs. Index hits record as leads with the
  provider artist-page URL and snapshot revision (never bulk-copied);
  retained-entity name agreement produces reviewable candidates through
  the existing contracts with `lexical_name` weak evidence carrying the
  rung and both raw spellings — nothing auto-confirms; cross-provider
  key agreement is reported as evidence, distinct from same-provider
  ambiguity distributions. Live on the operator catalog: **the first
  lexical identity candidate — the two d-rex representations (numeric
  record 24584 and `tag:326944`) joined as a pending entity pair** at
  the exact rung, 3,006 leads recorded across both indexes, 8,777
  danbooru artists hit, 1,160 cross-provider agreement keys, and the
  measured ambiguity distribution (one danbooru key matches 73 distinct
  artists — surfaced, not deduplicated). Baseline: over today's
  identical-md5 cross-platform tag pairs (240 distinct name pairs), the
  ladder covers 138 (57.5%) — exact 126, separator +2, compact +10 —
  leaving 102 pairs (42.5%) as the alias-evidence queue for stronger
  evidence (`0227` vs `0227_(art_0227)`, `aoki6311` vs `aoki_(fumomo)`).
- **Work-graph artist matching: portfolio overlap as reviewable identity
  evidence (bead `data-processing-jmo`, change
  `work-graph-artist-matching`, audit W5)** — the 710 identical-md5
  cross-platform pairs carrying artist tags on both sides were completely
  unused identity evidence. `catalog work-graph run` derives artist-pair
  lineages at read time from retained work-identity facts only
  (byte-identical declared hashes, `same_work`/`same_bytes` equivalence in
  conclusion statuses, reviewed `same` pair labels; descent kinds never
  merge — a variant is a different work), counting DISTINCT works per
  platform-pair/tag-pair: N works over one artist pair are ONE lineage
  (the kernel lineages-not-observations rule), mirrors and copied tag rows
  collapse into the works they restate with the multi-post count reported
  alongside, never subtracted. Lineages whose sides resolve to retained
  entities create or corroborate `same_identity` attribution candidates
  with `artist_pair_lineage` evidence (distinct works + both raw spellings,
  rung-independent; weak at one work, moderate at two or more, never
  strong — mirrors can copy tag rows); resolution ambiguity blocks
  creation, never corroboration; name-disagreement lineages reaching no
  entity surface as the report-only alias-evidence queue (never verified
  aliases); `artist_pair_lineage` joins the same-artist correlated group so
  the kinds compound, never sum, with the post-level negative calibration
  untouched; nothing auto-confirms and no work-domain row is ever written.
  Live on the operator catalog: the 710-pair class reproduces exactly
  (19,292 cross-platform pairs, 710 artist-tagged), aggregating to 315
  lineages over six platforms — 76 multi-work (`personal_ami`↔
  `personalami` 63 works, `butterchalk` 54, `polki` 34), 191 name-agreeing
  (exact 175, separator 2, compact 14), 124 in the alias queue (`0227`↔
  `0227_(art_0227)`, `aelion_umbr`↔`aelion_draws`) — and **the d-rex pair
  (candidate 3) gains three portfolio-overlap evidence rows**: danbooru×e621
  5 distinct works, danbooru×sankaku 3, e621×sankaku 1, compounding with
  its lexical evidence to score 45, pending review.

## [2026-12-01]

### Added

- **The danbooru artists index closes the dominant coverage gap (bead
  `data-processing-bsf`, change `add-danbooru-artists-index`, audit B1)** —
  the identifier-resolution index existed only for e621 (129,523 entries)
  while danbooru is the corpus's dominant matcher. The dataset investigation
  (documented in the change's design) evaluated the local posts parquet (no
  artist tables), the canonical daily `gs://danbooru_public` /
  BigQuery export, its mirrors, and `/artists.json` sweeps; the chosen
  source is the danbooru public dump — `catalog index import --provider
  danbooru --export artists --artifact <dump>` builds the SAME lookup-v1
  artist projection the e621 exporter builds (no new projection kind; same
  URL canonicalization, scope, revision, and freshness lifecycle), from
  `artists.json` + `artist_urls.json` JSONL joined by artist id, with the
  snapshot revision hashing the dump's content so a fresh dump replans.
  Live on the operator catalog: `danbooru-artists` registered with
  384,151 artist entries and 1,709,242 URLs (543,226 twitter/x, 527,779
  pixiv) — the dump retained beside its projection; a real discovery run
  resolves an artist through it end to end. Coverage on the audit's probe
  class (938 distinct x/twitter profile URLs in the posts index sources):
  unique URL-level joins rise from 96 (10.2%, e621-only) to 316 (33.7%,
  both indexes) with 113 cross-provider ambiguous URLs surfaced — the
  pipeline's disagreement review queue, working as designed.

### Changed

- **Current danbooru artist tables replace the 2023 bootstrap (operator
  dataset update)** — the operator located the official Danbooru Cloud
  Storage exports (`gs://danbooru_public/data/`, requester-pays) and
  downloaded the current artist tables: `private-exports/danbooru_database`
  (692,149 artists / 3,215,057 URLs, current as of 2026-12-01). Imported
  through the existing importer unchanged — revision
  `9fda884c944b-danbooru-public-artists-v1-full`, ~1.9× the 2023 snapshot
  (retained beside its projection as potential historical evidence).
  Coverage re-measured on the 938-probe class: danbooru-2026 alone
  resolves 582 unique (62.0%, only 2 same-provider ambiguous) — combined
  487 unique (51.9%) plus 105 cross-provider agreements. The combined-
  unique dip below danbooru-only is the cross-provider same-artist class
  (one artist, different provider ids): valuable evidence for the
  entity-pair confirmation path, not same-provider competition. The
  remaining downloaded datasets (tags, commentary, pools, wiki, media
  metadata — zstd-compressed JSONL) are deliberately not imported; their
  integration is assessed separately after artist matching (streaming
  decompression filed as `data-processing-fq2`).

### Fixed

- **Five identity corrections from operator review round 2 (bead
  `data-processing-buv`, change `fix-review2-identity-corrections`)** —
  two live regressions and three accuracy fixes. The candidate generator
  cleared the retained reference when a binding resolved it, so
  bind → re-discover → release stranded a confirmable account target;
  attribution candidates now retain their reference (claim provenance) on
  re-discovery and the full cycle is regression-tested — a released
  binding leaves the candidate pending with no target, and confirming
  after release fails closed. Migration 0046 dropped
  `attribution_match_candidates_no_delete` with its table rebuild;
  migration 0047 restores it (verified live: schema 47, deletion refused).
  Temporal corroboration now requires the claimed handle's observation
  window to CONTAIN the claim (an account that renamed away before the
  claim is historical — the directory listing lags — as is a handle
  acquired after). Library account-member provenance cites only a
  connecting confirmed attribution candidate (target = the account,
  subject entity in the same identity), never an unrelated identity
  decision. And post-seeded expansion consumes the post_tags → tag-links →
  entity → confirmed-identity chain: a tagged post surfaces its implied
  entity as an observed attribution and the entity's identity members as
  CONFIRMED targets.



## [2026-11-29]

### Fixed

- **Handle-resolution report: platform-scoped candidates and temporal
  corroboration (bead `data-processing-ql8`, change
  `temporal-handle-binding`, operator review finding 1)** — the candidate
  query matched snapshot handles without filtering accounts by the
  reference's platform, so a same-named account on any platform surfaced as
  a candidate for an x.com reference; handles are platform-namespaced and
  candidates are now platform-scoped. Corroboration distinguishes
  `temporal` (the account already held the handle when the claim was
  observed) from `historical` (the account acquired the handle only after
  the claim — handle-reuse risk — or the claim time is unknown), rows
  carry the claim's observation time and the handle's last observation,
  and multi-candidate references (X recycles handles) carry an ambiguity
  flag.

- **Tag-link bases stay per-observation; consumers project the strongest
  (bead `data-processing-f7c`, change `retain-tag-link-basis`, operator
  review finding 5)** — the provider-declared upgrade retroactively
  relabeled existing name-inferred rows while keeping their original raw
  observation provenance — an evidence mislabel (a row bound to a name-only
  observation claimed the provider declared it). Cross-observation relabeling
  is gone: each fetch retains its own link row keyed by its raw observation,
  a provider-declared re-extraction of the same raw upgrades that row only
  (provenance stays true for the same bytes), and the disagreements
  projection's tag-implied channel reports one entry per entity-tag pair
  carrying the strongest currently supported basis — `provider_declared`
  over `name_inferred` — while the stored rows stay untouched. Live tag
  links (entities 1, 2, 5) are unaffected: all name-inferred with distinct
  raw provenance, no provider-declared re-observations have run.


### Added

- **Reviewed handle binding: the operation connecting a handle claim to a
  stable account (bead `data-processing-ql8`, change
  `temporal-handle-binding`, operator review finding 2)** — `catalog
  handle-bind <catalog> <reference_id> --account ID` binds a handle-kind
  reference to a stable account through an append-only decision backed by
  temporal evidence (fail-closed unless the account's snapshot history on
  the reference's platform shows the claimed handle), resolving the
  reference and retargeting pending attribution candidates so the normal
  confirmation path proceeds — import → backfill → report → bind →
  confirm → identity, no manual SQL. `--release` reverses the live state
  (reference un-resolves, pending candidates un-retarget) while confirmed
  candidates keep their decisions and membership. Live on the operator
  catalog: binding d-rex's reference fails closed with the evidence
  diagnostic (no handle history yet — the q71 legacy-likes import unlocks
  the real workflow) and the report's two unilateral rows now carry claim
  observation times.

- **Attribution candidates target attribution entities directly (bead
  `data-processing-eiw`, change `attribution-entity-candidates`, operator
  review finding 3)** — two attribution entities claiming the same identity
  (e621 d-rex + danbooru d-rex) had no direct review path: the candidate
  schema was account-targeted only. The link pass now candidates an
  attribution-subject observation that recognizes another provider's artist
  record (artist-kind stable-id reference — an artist directory listing
  another provider's artist), resolving to the retained entity at generation
  or retaining the reference until the record is fetched; confirmation joins
  both entities into one identity directly with candidate + decision
  provenance — no intermediary account exists or is created — and the
  conflict families (rejected prior on the entity pair in either direction,
  cross-identity membership) record append-only and fail closed; reversal
  recomputes the identity component over account-account, entity-account,
  and entity-entity edges together. Unblocks the lexical (vqv) and alias
  (jmo) evidence paths that produce exactly these pairs.

### Changed

- **Library expansion composes across membership (bead
  `data-processing-9gm`, change `compose-expansion-membership`, operator
  review finding 4)** — four composition gaps closed: attribution entities
  seed expansion (`attribution:ID` plans the seed as an explicit target and
  its confirmed identity's account and entity members enumerate under
  CONFIRMED authority); plain-numeric e621 artist records — the promoted-lead
  shape — resolve through their retained canonical tag link (exactly one
  distinct artist-category tag; zero or ambiguous links fail closed) and
  the resolved enumeration identity is the `tag:<ID>` form, so estimates and
  rendering see the same stable shape; the confirmed-sibling enumeration
  covers every account member of the seed's identity, citing the confirming
  account candidate or — for accounts membered exclusively through
  attribution decisions — the confirming attribution candidate and decision,
  never a fabricated reference; and post seeds consume resolved artist
  membership, enumerating participant accounts' confirmed identities'
  attribution-entity members as CONFIRMED targets. Live on the operator
  catalog: d-rex's numeric entity 24584 (one name-inferred tag link) now
  seeds an executable expansion resolved to `tag:326944`, while
  greengirdle's link-less 115103 fails closed naming the missing link.

## [2026-11-27]

### Added

- **X account identity recovered from retained raws: handle backfill,
  temporal resolution report, account-seeded artist probes (bead
  `data-processing-onu`, change `backfill-x-handle-history`, slice 2 of
  the artist identity epic)** — the x-likes importer now falls back to the
  raw author object when the legacy database's structured columns are empty
  (the drop the audit measured at 3,147 handleless snapshots); `catalog
  backfill` walks retained X raws in observation order into temporal
  snapshot observations — state-sampled, repairing the importer's own
  empty extractions in place, never touching another writer's populated
  rows, idempotent — then fills missing account canonical URLs (NULL-only)
  from the latest handle-bearing snapshot; a `handle-resolution` export
  projection joins handle-kind references against recovered handle history
  with unilateral/corroborated semantics (an artist directory listing the
  URL is a unilateral claim; the account observed under the handle is
  corroboration), rename flags, and claim provenance — report-only, nothing
  confirms; account seeds now probe the artist-identifier index with their
  profile URLs, one per distinct historical handle (renames stay matchable
  under old directory listings), with no operator search term — the missing
  account→artist-record transition. Live on the operator catalog: the
  backfill correctly no-ops (the xarchive export's author objects carry
  null handles; the ground-truth FxTwitter payloads live in the legacy
  likes database, bead `data-processing-q71` to import) and d-rex's two
  X handle references surface as unilateral claims subject to the d-rex
  entity in the new report.

### Added

- **Attribution confirmation joins identities: reference resolution,
  entity membership, recorded conflicts (bead `data-processing-nw9`,
  change `confirm-attribution-candidates`, slice 2 of the artist identity
  epic)** — confirming a same-identity attribution candidate stops being a
  hollow state flip: a stable-id target reference resolves exactly like an
  account candidate (metadata-empty account created from platform + native
  id, reference resolved, candidate retargeted while retaining the
  reference as claim provenance for the handle-resolution report), and the
  subject attribution entity and the target account become members of one
  identity — attribution entities hold membership directly with
  candidate + decision provenance (new `identity_attribution_entities`
  table), so two entities confirmed to the same account join one identity
  without any account acting as a bridge. Handle references defer
  fail-closed with a diagnostic naming the temporal handle-resolution
  path; contradicting confirmations (a rejected same-identity claim on the
  same pair, or entity and account already in different identities) record
  an append-only conflict row (`attribution_identity_conflicts`) and fail
  closed; reversal recomputes membership from the remaining confirmed
  candidates — the account-candidate identity rebuild is generalized to
  mixed account/entity components so entity memberships survive
  account-side merges and reversals. `match-show` reports an attribution
  candidate's identity members; a confirmed entity remains an executable
  explicit library-expansion target. Live on the operator catalog (now
  schema 43): confirm-attempting d-rex's pending handle-reference
  candidate defers with the diagnostic and records nothing.

### Changed

- **Identity consumers see attribution members (bead `data-processing-3ig`,
  change `extend-attribution-identity-consumers`, slice 2 of the artist
  identity epic)** — "everything confirmed to be artist X" now spans accounts
  and attribution entities in both consumers: library expansion planning
  from an account seed enumerates the seed's confirmed identity's
  attribution-entity members as CONFIRMED-authority targets (capability
  gated, with candidate/decision provenance; capability-less members surface
  as bounded exclusions), and the attribution-disagreements projection's
  confirmed join spans member types — a tag-implied entity joined to a
  participant account or another entity excludes a pair exactly as account
  membership does, while account joins become platform-qualified so equal
  native identifiers on different platforms no longer false-join.


### Added

- **Artist leads promote into retained entities with full provenance (bead
  `data-processing-yaa`, change `promote-artist-leads`, slice 3 of the
  artist identity epic)** — `discovery_artist_leads` was write-only since
  0033 ("operator inspection, later artist search" that never existed);
  `catalog leads promote` is that step: one bounded `FETCH_ATTRIBUTION` run
  per un-promoted lead (the proven `metadata e621-artist` path), persisting
  the artist as an ordinary attribution entity — URLs, names, and
  name-inferred tag links — with the chain explicit end to end: a
  `discovery_lead_promotions` association binds the lead (session, matched
  URL, index snapshot revision) to the remote run (requests, adapter
  identity, budgets, new `artist_lead_promotion` origin kind) and the
  resulting entity. Idempotent per lead and per (provider, artist id)
  pair — the duplicate pair skips with the prior promotion named — failed
  promotions retry, a command-level request budget stops at lead
  boundaries, and other providers' leads are reported rather than ignored.
  Live on the operator catalog: all 4 recorded leads promoted (greengirdle,
  rmnarte, kyaputenu; the duplicate greengirdle pair skipped by pair), 3
  requests total, each entity carrying its real URLs and names — the
  audit's W1 lead-promotion wire is closed live.



## [2026-11-26]

### Fixed

- **Artist pipeline correctness: four surfaces stop misreporting (bead
  `data-processing-r8b`, change `fix-artist-pipeline-correctness`, slice 1
  of the artist identity epic)** — the attribution-disagreements projection
  now scans work-level relationships (what materialization actually
  produces) and resolves work endpoints to member-post attribution with
  per-entry `source_post_id` provenance (live: the confirmed pair surfaces
  with an honest `attribution_missing_on_end` instead of silence); e621
  artist lookups run as two-page bounded continuations — tag/alias page,
  then the provider's artist record (`/artists.json?search[name]`) — with
  the record's URLs and other names retained on the attribution entity and
  deliberately NOT on the result data, so name-retrieved URLs can never
  become account-identity candidates (live d-rex run: 2 requests, entity
  24584 with 18 URLs, 0 account candidates); artist-lead matched URLs must
  be handle-shaped (`x.com/i` intent pages are reported and skipped, never
  recorded); name-targeted artist fetches fail with a diagnostic naming the
  numeric-id requirement and the `artist_exact_name` resolution path.

### Added

- **Attribution tag links get a writer and an evidence basis (bead
  `data-processing-vnq`, change `write-attribution-tag-links`, slice 1)** —
  `attribution_tag_links` had a schema and a reader (the disagreements
  projection's tag-implied channel) but no writer since 0005; `upsert_attribution`
  now links entities to their platform's artist tag — provider-declared when
  the record carries a resolvable provider tag id, name-inferred at an
  exactly-one artist-category name match (primary or aliases; ambiguous
  name-sets write nothing; provider-declared upgrades name-inferred, never
  the reverse) — with the basis recorded per link (migration `0042`, replay-safe
  rebuild) and surfaced on the projection's tag-implied entries. Live: the
  d-rex entity's two representations (record-keyed `24584` and
  tag-keyed `tag:326944`) both link to e621 artist tag `d-rex` and now
  surface on every d-rex-tagged post — the tag-implied channel works for
  the first time.

## [2026-11-24]

### Added

- **As-of review snapshots and change reports (bead `data-processing-2ai`,
  change `add-asof-review-reports`)** — `catalog as-of <catalog> --at T`
  reconstructs every review ledger's state at a cutoff (latest decision at
  or before T across pair labels, account/post/attribution candidates, and
  relationship reviews, with birth-state reconstruction for never-decided
  relationships and reversal counts), and `--from T1 --to T2` reports what
  was decided and what arrived in the half-open window (decisions,
  transitions, reversals, first-time labelings, new candidates and
  relationships, observations landed, runs finished). Cutoffs are
  calendar-validated, comparisons parse both sides for mixed
  whole/fractional-second precision, and the reports write nothing.

- **Provenance timelines and accounts-as-of (bead `data-processing-2ai`,
  change `add-provenance-timelines`)** — `catalog timeline <catalog> --post
  N | --account N [--limit]` lists every retained event about one subject
  in time order: source observations with their originating
  remote/import run, metadata observations, account snapshots, pair labels
  with their decision history, match candidates, and relationships. The
  as-of snapshot report gains an `accounts` section (accounts known at the
  cutoff and retained snapshot volume from the append-only ledger).
  Read-only, bounded, validated subjects. The attribution-worklist as-of
  follow-on stays parked: the relationships table holds one row, so the
  worklist it would reconstruct does not exist yet.

## [2026-11-23]

### Added

- **Series references as typed evidence (bead `data-processing-7jx`, change
  `add-series-references`)** — `platform_references.object_kind` widens with
  `series` (replay-safe rebuild migration `0041`, guard triggers recreated),
  `OBJECT_KINDS` follows, pixiv series URLs
  (`www.pixiv.net/artworks/series/<id>`) recognize as `series`/`stable_id`
  references, and the pixiv adapter retains a non-null artwork `series` key
  as exactly one external series reference per post. Series references are
  evidence-only by decision: no resolution, no candidate targets (guards
  enforce), no seed role. Unblocks cyp's series-membership slice.

- **Grabber sidecar tags parsed and retained on folder ingest (bead
  `data-processing-h6d`, change `parse-grabber-sidecars`)** — `<image>.txt`
  sidecars now parse during the ingest walk (danbooru-style category
  prefixes mapped onto the kernel tag vocabulary, `pool:` metatags counted
  apart) and land as one categorized raw observation per file seed under an
  idempotent `folder_sidecar` import run — operator-supplied declared
  material from the original download. Provider tag tables stay untouched
  (live lookup remains authoritative for matched files), orphan sidecars are
  counted but never opened, and the ingest result reports
  `sidecar_parsed`/`sidecar_orphan`/`sidecar_pool_tags`.

### Fixed

- **Two sharkgone-night regressions the full suite caught** — the sharkgone
  registration had displaced the `sankaku` entry in `SOURCE_OPERATIONS` and
  the `pawchive.pw` host mapping (both restored); platform-count and backup
  schema-version test pins re-pinned for migrations 0040/0041.

## [2026-11-22]

### Changed

- **Candidate scoring is calibrated by operator label rates (bead
  `data-processing-vo8`, change `add-calibrated-scoring-policy`)** — a new
  shared policy (`scoring.py`, `calibrated-evidence-v2`) replaces the three
  writers' duplicated additive SUM: each evidence family's weight is its
  strength scaled by a Laplace-smoothed same-or-variant rate from the
  operator's pair labels (Wilson 95% CI recorded in `score_components_json`),
  families that are majority `different` contribute negative weight, and
  correlated identity evidence (artist name inside a source URL) compounds
  instead of summing. The lookup interpreter now attaches a
  `same_artist_overlap` evidence row when seed and result share an artist
  tag — agreement that alone scores negative (same_artist_* labels are
  96–100% different). Writer versions bumped (`candidate-lookup-score-v2`,
  `link-evidence-v2`); prior candidates keep their v1 rows. Unmapped kinds
  keep factor 1.0, so existing suites passed unchanged.

### Added

- **Sharkgone as a Danbooru-family cross-search instance (bead
  `data-processing-9ds`, change `add-sharkgone-instance`)** — the operator's
  personal booru (`booru.sharkgone.com`) is registered at every family seam:
  `SHARKGONE` instance with env-only credentials and the four non-artist post
  lookup strategies (artists endpoint empty), crosscheck lane, discovery
  provider, lookup/library/reprocess CLIs, link recognizer + resolution,
  kernel operations, replay-safe platform migration `0040`, and a doctor
  surface. Live-captured anonymous fixtures (`sharkgone.json` single post +
  `sharkgone_lookup.json` md5 hit/miss) pin the contract; independent
  source, never danbooru failover.

## [2026-11-21]

### Changed

- **Split `labeling/server.py` into cohesive modules (bead `data-processing-cne`,
  change `split-labeling-server-state`)** — the 1,362-line file now keeps only the
  HTTP surface (`create_handler`, `create_server`, `serve`); post media resolution
  moved to `labeling/media.py`, HTML rendering to `labeling/render.py`, and the
  labeling session (`LabelingState`: queue, cursor, verdict application with
  decision history) to `labeling/state.py`. Pure move with no behavior change:
  tests stay green with zero edits, and module-boundary invariants (monkeypatched
  `CatalogDatabase`/`serve` globals, request-time `httpx.Client()` lookup) are
  documented in the change's design.md.

- **Labeling queue interleaves signal families round-robin (bead
  `data-processing-xm9`, change `interleave-labeling-queue-families`)** —
  `build_queue` now assembles the session queue one pair per signal family
  per rotation instead of presenting whole family blocks, so a dominant
  family (e.g. `pool_member`: 7,762 unlabeled pairs, 87% from three large
  pools) can no longer monopolize a session's queue head. Eligibility,
  first-family attribution, pair details, and the revisit-unsure path are
  unchanged. Follow-up to the operator labeling report that also surfaced
  the double-add bug above.

### Added

- **Sankaku md5 lookup lane in `catalog crosscheck` (bead `data-processing-hvs`
  phase 1, change `add-sankaku-md5-lookup`)** — `SankakuInstance` declares
  `declared_md5`/`verified_md5` capabilities and `SankakuAdapter` implements the
  `LookupAdapter` protocol by rendering `tags=md5:<hash>` through the existing
  authorized keyset listing path; `crosscheck` gains a `sankaku` provider lane
  with the usual budgets, 2.0s pacing floor, and candidate-only outcomes.
  Credentials may be absent without crashing a batch: construction defers to a
  typed per-item authentication failure (gelbooru pattern). Live capture
  fixtures (hit + miss) pin the response contract in
  `tests/fixtures/metadata_adapters/sankaku_lookup.json`; verified end-to-end
  with a bounded live smoke (seeded md5 → pending `same_work` candidate).


### Fixed

- **Label UI recovers from a stale page instead of dead-ending (bead
  `data-processing-xve`)** — after a queue rebuild (server restart, or the
  interleave change) an already-open tab kept 400ing every verdict with
  `stale pair mismatch` and left the operator stuck. The page now detects
  that specific 400, flashes an explanation, and reloads to the current
  queue. The server-side guard is unchanged; no label ever misapplies.

- **Label UI saves again after the render-extraction off-by-one (bead
  `data-processing-v0y`)** — the `render.py` extraction mapped both
  `self.cursor + 1` (display position) and `self.cursor` (submit
  `pair_index`) onto one `pos` parameter, so every rendered page sent an
  index one past the pair it showed: each verdict 400ed as a stale mismatch,
  nothing saved, and the same pair re-rendered forever. `render_pair_page`
  now takes `pos` and `pair_index` separately, and a new round-trip test
  parses the page's own submit fields and posts them — the coverage gap that
  let hand-built HTTP bodies stay green while the real UI was broken.

- **Label page script parses again after the flash-message wrap (bead
  `data-processing-1kf`)** — the stale-reload flash message was split across
  two adjacent string literals for the source line limit; JavaScript does not
  implicitly concatenate them, so the whole page script failed to parse
  (`submit is not defined`) and every verdict button was inert while skip
  (an inline onclick) kept working. Joined with an explicit `+`; the
  round-trip test now also rejects quote-newline-quote adjacency inside the
  served script, and the served page was parse-checked with `node --check`.

- **Labeling queue no longer double-adds every candidate pair (bead
  `data-processing-763`)** — `build_queue`'s shared `add()` helper appended
  each `PairCandidate` twice (a paste error in commit `342f4b4`), so a
  50-pair session offered only ~25 distinct pairs and the position counter
  counted skipped duplicates. Identified from an operator report of the
  queue feeling odd; every family was affected since 2026-11-12.
- **`openspec/specs/labeling/spec.md` validates again (bead
  `data-processing-fr5`)** — the main spec was a raw delta-format file
  (`## ADDED requirements`, no Purpose), a leftover from a past sync that
  failed `openspec validate --specs`. Converted to main-spec format with a
  Purpose and unchanged requirement content; the spec tree now validates
  29/29.

## [2026-11-20]

### Fixed

- **Pool discovery no longer aborts on one bad name (change
  `contain-pool-discovery-failures`)** — a live overnight pass died on an
  uncontained `httpx.ReadTimeout`; `discover_pools` now records a per-name
  `failed` outcome (mirroring the artist sweep's containment contract), charges
  the request, and continues, so a single transport hiccup costs one name instead
  of the whole pass. Failed names retry naturally on the next discovery pass.

### Changed

- **Extracted the e621 shape validators into `adapters/e621/shapes.py` (Bead
  `data-processing-zw3`, change `extract-e621-shape-validators`)** — the fourteen
  module-level wire-shape validators and query-render helpers that trailed the
  `E621Adapter` class moved verbatim to their own sibling module, following the gelbooru
  package's multi-file convention. Pure move, no behavior change.

## [2026-11-19]

### Added

- **`catalog metadata sankaku-sweep`: artist sweep + md5 overlap report (Bead
  `data-processing-hvs` phase 2, change `add-sankaku-artist-sweep`)** — bounded bulk
  keyset listing of the catalog's top artist names through the existing sankaku adapter
  (cross-platform name ranking with a 3-post floor, prior-run skipping, per-name failure
  containment, strict request budgeting — a name runs only when the budget funds all its
  pages — and platform-floor pacing), concluding with the compare half of the expansion
  plan: sankaku posts whose declared md5 is known elsewhere versus md5s new to the
  catalog. No schema change; similarity and media phases stay open.

## [2026-11-15]

### Added

- **Provider-parallel crosscheck lanes (Bead `data-processing-jq1`, change
  `add-crosscheck-provider-lanes`)** — `run_crosscheck` now runs each provider in its own
  lane: a sequential subject loop on its own WAL connection with its own adapter, so the
  per-provider pacing floors hold trivially, HTTP round-trips overlap across providers
  (~3× wall-clock on a 3-provider sweep; the sweep was latency-bound, not rate-bound), and
  provider-disjoint items never collide. Budgets reserve one request per in-flight item
  (the sequential overrun bound holds), lane failures trip the shared stop flag so sibling
  lanes stop issuing requests, and batch keys and resume semantics are unchanged; `pending`
  now reports the durable row count. Spec updated: lanes replace the single-connection
  sequential clause, with the WAL-serialization rationale documented. No schema change.

- **As-of revision playback index (Bead `data-processing-i94`, change
  `add-observation-revision-asof-index`)** — migration `0039` adds the playback index
  `observation_revisions(observation_id, observation_revision_id DESC)` so the as-of query
  (latest revision of an observation at or before a revision-id cutoff) is a single indexed
  seek — EXPLAIN-pinned in tests (no scan, no temp b-tree). The bead's enforcement half
  (append-only abort triggers on `raw_observations` and `observation_revisions`) already
  existed via the 0012 kernel-storage enforcement migrations and is now regression-tested
  rather than re-added; the as-of query is documented in the provenance kernel plan.

- **Labeling audit stream + calibration report (Bead `data-processing-4o3`, change
  `add-labeling-audit-stream`)** — `catalog label --audit N [--seed S]` serves a
  deterministic seeded sample split across three populations — a slice of
  auto-confirmed identical-md5 pairs, unlabeled same-artist backlog, and random
  cross-artist negatives drawn from sampled post ids (never a quadratic cross
  product) — recording verdicts under distinct `audit_*` signals through the
  ordinary flow. `catalog label-stats` reports per-family label counts, same-or-variant
  rates, and Wilson 95% intervals — the population-error bound the abstention-first triage
  asked for. No schema change.

- **`catalog metadata danbooru-pool-search`: pool discovery with membership in one
  request (Bead `data-processing-rip`, change `add-danbooru-pool-discovery`)** — the new
  `SEARCH_POOLS` operation renders `GET /pools.json?search[name_matches]=<name>` whose
  response carries complete ordered `post_ids` (verified by live capture), so one bounded
  run records every matching pool as an ordered observation anchored to the retained
  search report; `--discover` drives the catalog's top artist names (>=3 held posts,
  prior-run skipping, request budget). Migration `0038` widens the three remote-table
  operation CHECKs with `search_pools` (the 0016/0017 rebuild idiom, every row and
  trigger preserved). Danbooru pools now feed the `pool_member` labeling family.

- **`pool_member` labeling family over existing pool observations (Bead
  `data-processing-rip`, change `add-pool-membership-evidence`)** — provider-declared
  pool co-membership (`post_pool_observations`, already recorded from payload `pools[]`
  by the metadata writer and replayable offline via `catalog reprocess`) now enqueues as
  a labeling family: available-post pairs within one platform namespace get the content
  question — a pool can hold re-encodes, variants, and separate pages, so membership
  never decides, and the same pool id on two platforms never pairs. No schema change. An
  earlier draft duplicated the observation store as a new hints table with its own miner;
  review caught the duplication and it was dropped in favor of consuming the existing
  table.

- **`catalog tag`: operator labels — free-form local facts on subjects (Bead
  `data-processing-j7l`, change `add-operator-labels`)** — create/retire labels at will and
  apply/revoke them on any subject (file seed / post / asset / work). Assertions are
  append-only and attributed to the operator (latest wins; history kept), provider tag tables
  are never touched, and search expands a label to identical content regardless of platform
  (seeds sharing a verified hash pair; posts sharing an md5) while variants never inherit.
  Doubles as a grouping/collection mechanic with a fully operator-owned vocabulary. Migration
  `0036` (additive).

## [2026-11-14]

### Added

- **`catalog crosscheck --corpus file-seeds` (Bead `data-processing-0ui`, change
  `add-crosscheck-file-seeds-corpus`)** — bare-file discovery seeds (e.g. the 24k
  grabber-collection seeds from `catalog ingest folder`) are now a cross-checkable
  corpus beside the post corpora: canonical subject per verified hash pair (lowest
  seed id, matching `find_file_seed_id`), verified-md5 as the only query material,
  honest `no-query-material` skips for unsupported strategies, items recorded under
  seed kind `file` with the same budgets/resume/reuse controls. Migration `0035`
  widens the `crosscheck_batches.corpus` CHECK via the standard rebuild (existing
  batches preserved; `crosscheck_items` already accepted `'file'`).

## [2026-11-11]

### Added

<!-- artist-identifier entry moved below from 2026-11-10 during wrap-up -->

- **`artist_identifier`: offline artist resolution from the e621 artists export (Bead
  `data-processing-an1`, change `add-index-artist-identifier`)** — `catalog index import
  --provider e621 --export artists [--download]` builds a second lookup-v1 projection
  (target `e621-artists`, real 12-column export: name/other-names/active+inactive URLs)
  serving exactly `artist_identifier` via per-target `index_meta.capabilities`; posts
  projections exclude the method by capability, artists projections exclude the post
  methods. Probes are the seed's account identities — participating-account profile URLs
  and profiles derived from x/twitter status URLs (`https://x.com/<handle>`; the handle is
  the stable identity) — plus recorded source URLs; hits are artist entries recorded as
  session-scoped leads in `discovery_artist_leads` (migration `0033`; leads only, never
  facts, never a fetch bridge). Artists refreshes carry their own revision and never
  invalidate posts-index attempts. Also fixes export URL canonicalization for both
  importers: bare host/path tokens (`furaffinity.net/user/x`, case-preserved) are retried
  as `https://…` instead of stored unmatchable, and postgres arrays parse in both quoted
  and unquoted element styles (the artists export ships `{name,name}`). Includes all seven
  review fixes (teach never touches artists projections; numeric account ids synthesize
  nothing; explicit `--name` required to register non-post projections; duplicate artist
  ids replace child rows; lead names bounded at the lookup boundary; prune refuses
  `--apply` under broken registrations; sqlite failures contained to the step). Validated
  on real data: X seed resolves `greengird11e` → e621 artist `greengirdle` offline
  (256 probes, 129k entries, 75 MB projection, integrity ok).

- **X status-URL canonicalization: one form across catalog and indexes (Bead
  `data-processing-an1`)** — the handle in an x/twitter status URL is decoration:
  `canonicalize_url` now normalizes `x.com/<handle>/status/N` and
  `twitter.com/<handle>/status/N` to `https://x.com/i/status/N` (the form the catalog
  already synthesizes), and index URL probes fold legacy stored handle spellings.
  Previously catalog probes (`x.com/i/status/N`) could never match provider-stored
  handle spellings — the e621 index holds 2.26 M x/twitter status URLs. Real-catalog
  URL hits: 71 → 225 distinct seed source URLs. Benefits every future provider index
  (Danbooru/Gelbooru store the same spelling family); stored catalog keys keep their
  original form and never need rewriting.

- **Canonicalizer feedback fixes** — `CANONICALIZER_VERSION` bumps to
  `url-canonicalizer-v2`: canonicalization semantics materially changed (status-URL
  normalization), and the version namespaces the `external_links` identity space, so
  v2 rows coexist with legacy v1 rows instead of silently rebinding link identity
  (probe folding covers cross-version matching). X status URLs also drop their query
  entirely now — share parameters (`s=20`, `t=…`) are not part of a status URL's
  identity; 1,139 of 2.26 M index status keys carried queries and collapse to one form.

- **`catalog crosscheck`: whole-catalog batch provider cross-check (Bead
  `data-processing-p1t`, change `add-catalog-cross-check`)** — one first-class command
  over the existing candidate-lookup machinery: explicit corpus selection
  (`hash-material` default — subjects with md5 or foreign-id material; `downloaded`;
  `all` with metadata-only bookmarks labeled, never silently swept), serialized writes
  (one connection, sequential lookups — the jh3 concurrent-writer `OperationalError`
  class cannot occur), durable per-item state (migration `0034`: batches keyed by
  corpus+providers+recheck, items subject × provider × strategy with
  checked/matched/skipped/failed/pending states and reasons incl. `fresh-run-reused`,
  `no-query-material`, rate limits with `retry_after`), item-boundary budgets with
  graceful stop, and resume by re-running the same command — completed items are never
  re-executed. Matches stay candidate-lookup results with run provenance; no
  relationship facts. Integration tests pin resume/budget/reuse/rate-limit/no-facts
  behavior.

- **`identical_md5` pairs auto-confirm as `same` (labeling queue)** — operator
  calibration reached 59/59 `same` with zero exceptions: an identical content md5 means
  byte-identical assets, so review only re-spent attention. The labeling server confirms
  such pairs automatically at session start (visible, auditable labels carrying an
  `auto:` note; idempotent) and they no longer enqueue — the last batch would have been
  48 of 67 items shorter. Other signals are untouched: `provider_parent` (75% variant),
  `shared_source_url` (73% variant), and the near-pure-negative `same_artist_*` families
  still go to the operator.

- **`catalog ingest folder`: bulk local-folder ingest (Bead `data-processing-an1`)** —
  records every media file in a directory (non-recursive) as an idempotent bare-file
  discovery seed under one batch session: md5/sha256 computed from bytes (filenames
  never trusted), dimensions/MIME derived where possible, sidecar/tag files counted
  but not parsed (sidecar ingestion is a deliberate follow-up), no posts or platform
  identities created. Real run on the operator's grabber collection: 24,142 seeds
  materialized from 24,146 media files in 28 min (1 oversize file rejected loudly).
  Offline payoff against the existing e621 posts index: 3,123 md5 hits (12.9%),
  pointing at 3,120 e621 posts not yet in the catalog — previously the whole
  hash-material corpus was 107 subjects.

- **danbooru bootstrap index (Bead `data-processing-an1`, change `add-danbooru-index`)** —
  `catalog index import --provider danbooru --artifact posts-snapshot.parquet` builds a
  lookup-v1 posts projection from the `nyanko-devs/danbooru2026` community snapshot
  (4.1 GB parquet, 11,740,666 rows; pyarrow added as a runtime dependency, row-group
  streaming with bounded memory). Danbooru's schema carries `tag_string_artist`, so the
  danbooru target serves the artist-name methods the e621 posts export cannot; URLs reuse
  the proven extraction/canonicalization (incl. x-status normalization) and `is_deleted OR
  is_banned` folds into the deleted flag. Bootstrap-only semantics per
  `docs/plans/booru_investigation.md`: the revision identifies snapshot digest + builder +
  scope; misses fall through to live lookups; incremental refresh and `pixiv_id`
  foreign-id lookups are recorded follow-ups. Real-data results: full import of
  11,740,666 rows in 43 min (6.0 GB projection, integrity ok); the grabber
  file-seed corpus hits danbooru at **66.9%** (16,163/24,160 — vs 12.9% on e621;
  the collection is largely danbooru-sourced); 12 of the 40 e621-miss subjects
  now resolve offline. Review pass: `--download`/`--export` rejected with clear
  errors for danbooru; whitespace-only sources normalized.

### Fixed

- **Prune review fixes (Bead `data-processing-an1`)** — `catalog index prune --apply` now
  skips files modified within the last hour (an import registers its artifact only after
  the build finishes; previously a concurrent first-import's `.part` or freshly downloaded
  artifact could be deleted mid-flight) and refuses to run when a provider registration is
  broken or records no artifact path (a projection without its artifact reference could
  not protect its rebuild source). Reviewer found the checksum-compare and progress units
  clean; the spec gained the operator-checksum pin scenario.

- **www-variant URL probes match in index lookups (Bead `data-processing-dp8`)** —
  e621 exports list both `furaffinity.net/…` and `www.furaffinity.net/…` spellings of the
  same page while `links.py` deliberately keeps `www` for unknown hosts, so
  `source_post_url` and `artist_identifier` probes could silently miss the other spelling.
  The fold happens at the probe boundary in `lookup()` (each HTTPS URL probe tries its www
  and non-www twin): no stored-key changes, no re-import, canonicalization untouched.
  Tests pin both directions for both methods.

- **Three real-data correctness fixes from the acceptance/coverage pass (Bead
  `data-processing-an1`)** — (1) `discover --search-state` crashed with
  "'artist_identifier' is not a valid LookupStrategy" once an artists projection was
  registered: index-only methods now carry the index target version as their strategy
  version (`lookup-v1.<revision>.g<generation>`), which is what freshness compares anyway.
  (2) the CLI `--method` vocabulary rejected `artist_identifier`, making the method
  unselectable; it now derives from `INDEX_METHODS` too. (3) profile derivation treated
  the literal `/i/` in X's canonical status URLs (`x.com/i/status/N`) as a handle,
  producing false artist leads against junk export entries (`https://x.com/i`); the
  canonical path form is now excluded. Regression tests pin all three.

## [2026-11-10]

### Added

- **`catalog index import --download` (Bead `data-processing-an1`)** — the explicit network
  path for e621 index imports: one request to the public `/db_exports.json` listing, one
  streamed artifact download with the identifying e621 User-Agent, SHA-256 verified against
  the listing before the import reads it, retained under
  `<catalog-stem>-indexes/e621/downloads/`. A matching existing artifact is reused without a
  second download, so for e621 — daily full exports — re-running `import --download` is the
  refresh: a newer export is a new checksum and snapshot revision, replanning every subject's
  index searches. Mutually exclusive with `--artifact`; two mocked-transport tests cover the
  verify/reuse/mismatch paths.

- **`catalog index import --download --checksum`** — an operator-supplied checksum with
  `--download` is now explicitly compared against the provider listing before any transfer
  (pins the exact export revision; a listing that moved on refuses) instead of being
  silently replaced by the listing checksum.

- **`catalog index prune` (Bead `data-processing-an1`)** — retention hygiene for downloaded
  export artifacts: reports (and with `--apply`, deletes) files under
  `<catalog-stem>-indexes/<provider>/downloads/` that no registered projection references —
  stale `.part` temp files from killed downloads and superseded exports. Referenced
  artifacts are never pruned. e621's export filename is constant, so daily refreshes replace
  the artifact in place rather than accumulating.

- **Progress output for index download/import (Bead `data-processing-an1`)** —
  `catalog index import --download` now reports transfer progress every 64 MiB and import
  progress every 500k rows on stderr; stdout remains machine-readable for `--json`. The
  2 GB download and ~15 min full import previously printed nothing.

### Fixed

- **e621 export import vs. the real artifact (Bead `data-processing-an1`)** — validated
  against the real 2026-11-09 posts export (1.99 GB, 6,834,929 rows; fixture now pins the
  actual 32-column header): (1) legacy source-array elements that pack several URLs —
  newline-separated or concatenated with no separator (37% of source-bearing rows) — are
  split into one normalized lookup key per embedded URL; (2) absent optional export columns
  (the real export has no `tag_string_artist`; artist tags are not separable in this
  artifact) are reported in the import result instead of silently degrading — artist rows
  come from teach material until the artist exports land in a later slice.

## [2026-11-08]

### Added

- **Local search indexes: lookup-v1 projections as offline discovery targets (Bead
  `data-processing-an1`, stage 2 slice 1)** — `catalog index register/list/import` maintain
  per-provider disposable SQLite lookup databases (migration `0032`; default
  `<catalog-stem>-indexes/<provider>/lookup.sqlite`) built from raw provider artifacts: the
  e621 daily DB export importer verifies the published SHA-256, streams the gzipped CSV,
  records the snapshot identity, and swaps atomically; artifacts are retained untouched as
  the rebuild source. Registered indexes appear in `catalog discover` as ordinary `index`
  targets — same policy filters, freshness skips, and `--dry-run`/`--search-state`
  explanations — executing offline and ordered before providers, with snapshot-scoped
  strategy versions (`lookup-v1.<revision>`) so a refreshed snapshot replans every subject.
  Index hits are leads (`discovery_index_hits`) that bridge into the existing fetch
  follow-up generation; only the fetch pipeline writes catalog facts. Every persisted
  provider post — fetch, metadata sync, candidate lookup, discovery — teaches its
  provider's index at a shared post-commit boundary in the normalized-page writer
  (failure-contained; rolled-back transactions teach nothing; no-op without a
  registration). The version-pattern contract gained an optional dot-suffix for
  snapshot-stamped versions. Danbooru importer and refresh strategies are follow-ups.

- **`catalog backup` / `catalog restore --verify` (Bead `data-processing-dbq`, roadmap P0.5)** —
  online consistent catalog snapshots via SQLite `VACUUM INTO` (safe under active WAL writers
  such as the labeling server) into a timestamped file plus a self-describing manifest (schema
  version, row counts, managed-root registry, SHA-256). Restore is verify-first: digest check
  before any write, `--force` for existing targets, `--verify` integrity/foreign-key/row-count
  checks, and `--media-root` re-verifies media trees through the asset verifier. `--keep N`
  retention never prunes the newest verified backup, and `catalog doctor` now reports backup
  state — neutral when absent, failing when the latest backup's digest drifts. No schema change;
  backups are sidecar files.
- **Discovery search policy, freshness ledger, and run transparency (Bead `data-processing-19p`)** —
  `catalog discover` now obeys an explicit search policy and remembers what was searched.
  Executed searches land in a durable attempt ledger (migration `0031`) keyed by
  subject x target x method x strategy version x query evidence, so repeat runs skip fresh
  successes (naming the attempt) and retry only failed, deferred, or never-attempted work;
  zero-result searches record their scope and never assert nonexistence. New operator surface:
  `--recheck unsearched|stale|force` with `--stale-after`, `--include-source`/`--exclude-source`,
  `--method`, `--search-mode trails|active`, `--dry-run`, `--search-state` (offline inspection
  of per-target attempts and freshness), and repeatable subject inputs running sequentially
  under one shared budget with per-subject progress and aggregate counts. Budget-exhausted
  steps end `deferred` (resumable) instead of failed; sessions track `requests_used`. Bare-file
  discovery is idempotent by content, so freshness applies to file subjects too. Stage 2
  (index/optimization targets) and stage 3 (more providers) extend the same vocabulary.

### Fixed

- **Danbooru-family media policy sends the identifying User-Agent** — danbooru's CDN
  enforces the site bot policy: browser and library-default agents get 403, and only a
  descriptive custom agent with the site Referer is served (live matrix 2026-11-08:
  default-ua 403, browser-ua 403, catalog agent 200). The danbooru-family policies
  (danbooru/aibooru/gelbooru/rule34/safebooru) now carry the catalog's identifying
  agent alongside the Referer, fixing failed image loads in the labeling UI and the
  acquisition path for danbooru originals.
- **Selected downloads plan against committed WAL state (Bead `data-processing-818`)** —
  `catalog assets download` previously planned via the path-based read-only open, which
  refuses any WAL frames and made ordinary selected downloads fail while the labeling
  server was writing. The mutating download command now opens the catalog and plans
  through the supported snapshot, so committed concurrent writes are planned against;
  the explicitly read-only `download-plan` keeps its stricter no-WAL guarantee.
- **Relationship materialization no longer requires works-first ordering (Bead
  `data-processing-e2l`)** — `catalog relationships materialize` refused confirmed
  work-level candidates with `work_anchor_missing` whenever `catalog works materialize`
  had not run yet. Work anchors for posts with occurrences are now ensured lazily under
  the same deterministic rule (kind from occurrence count, representations linked), making
  the two commands order-independent and idempotent; only a target post with no
  representations to anchor keeps the refusal.

- **Search-index freshness correctness (Bead `data-processing-an1` review)** — two gaps in
  slice 1 where index searches could wrongly stay fresh. (1) Bounded `--max-records` imports
  shared the full import's revision: the snapshot revision now identifies the actual
  searchable scope (artifact digest + builder version + `full` when the artifact was consumed
  to EOF, else the bounded prefix), so expanding a bounded import replans prior zero-result
  searches. (2) Teach-on-result mutated projections invisibly to freshness: each teach batch
  is now one projection transaction (whole or rolled back — no partial rows on failure), bumps
  a teach overlay generation only when content actually changed (reconfirmations do not churn
  freshness), records a durable `teach_log` row for inspection, and the generation rides the
  target version (`lookup-v1.<revision>.g<n>`) so taught content invalidates prior attempts —
  including zero-result ones. Teach material now also covers provider source URLs
  (`source_url` external references) and artist tags, completing the spec contract; catalog
  success remains fully independent of index-teach success.

## [2026-11-07]

### Added

- **`catalog label` — interactive local labeling UI (Bead `data-processing-w7j`)** —
  a stdlib-only localhost server for calibrating match heuristics the way the
  operator described: brings up image pairs side by side (served from managed
  storage, remote URL fallback), shows the queueing signal and per-image
  metadata, and takes a verdict (same / variant / different / unsure,
  keyboard 1-4) plus a free-text relation description. Pairs are queued from
  NON-perceptual signals so the tool never needs the similarity judge it
  calibrates: identical md5 across platforms, shared source URLs,
  provider-recorded parent/child variant relations, shared external ids,
  same-artist tag overlap, and same-artist contrast pairs for the
  false-positive side. Labels persist to `pair_labels` (migration `0030`)
  with append-only decision history; labeled pairs drop from future queues,
  so the calibration corpus accumulates as the catalog grows.

### Fixed

- **Sankaku images in the label UI (Bead `data-processing-hjr`)** — route signed CDN media
  through native-client headers, renew expired links in memory, and retry a denied link once.
  Validate refreshed post/hash identity and use stable post links without changing catalog facts.
- **Expired Sankaku label link refreshed (Bead `data-processing-cud`)** — refreshed cached
  signed media for the reported post and verified the original with browser-compatible headers;
  automatic URL renewal is tracked in `data-processing-hjr`.
- **Provider-aware remote label media (Bead `data-processing-wae`)** — serve remote media
  through existing provider request policies, including required Referer headers and bounded
  video ranges, without requiring asset downloads. Admit the observed Aibooru CDN host
  (`data-processing-mqn`) while retaining exact-host validation.
- **Local originals for remote-blocked label images (Bead `data-processing-ax0`)** — acquired
  five remaining Gelbooru cross-check originals; verified local serving bypasses CDN requests
  that return HTML without a provider Referer. Aibooru CDN policy follow-up is tracked separately.
- **Automatic catalog credentials (Bead `data-processing-2f3`)** — load the private central
  credentials file and current directory `.env` without extra flags; explicit environment
  variables take precedence and local values override central defaults.
- **Reusable local provider credentials (Bead `data-processing-1fs`)** — documented the private
  central environment-file location and explicit loading through the ignored project `.env` link.
- **Label server startup and shutdown errors (Bead `data-processing-a59`)** —
  commands without `--json` report errors and shutdown normally; a failed server bind closes
  its catalog connection instead of leaking it or masking the port error with `AttributeError`.
- **Fresh descriptions for label revisits (Bead `data-processing-482`)** —
  previous notes remain visible as context; the editable description starts blank and clears
  after a successful save, so old notes are not silently resubmitted with a new verdict.
- **Incomplete pairs deferred during label revisits (Bead `data-processing-efw`)** —
  `--revisit-unsure` applies the same media and post availability checks as the normal queue,
  preserves deferred labels and notes, and reports them without claiming they were relabeled.
  Byte-verified originals use declared format hints when inspection only reports generic binary,
  allowing downloaded WebM files to render without overriding specific detected formats.
- **`catalog label` media resolution, format rendering, streaming, and save guarantees (Bead `data-processing-efw`)** —
  resolves post media respecting `st_dev:st_ino` managed root identity and local file
  existence; prioritizes local primary/original media over previews, handles multiple
  acquisition history records without arbitrary ordering, and applies neutral badges to
  unverified local copies; renders multi-format media (`<video>` with controls for WebM/MP4,
  native animated GIF, audio, preview badges, and missing/unavailable explanation boxes with
  source links); supports video Range streaming (HTTP 206 Partial Content including suffix
  ranges); improves save feedback with HTTP error statuses, transaction rollback on failure,
  flash banner across reloads, note preservation, Enter key prevention, and adds
  `--revisit-unsure` queue mode.
- **Legacy `/post/show/<id>` links resolve (danbooru-family + e621-family)** —
  the operator's test list uses danbooru's old route; the link recognizer
  already accepted both path shapes but the fetch resolver did not, so
  `catalog fetch` rejected them. Both families now normalize `/post/show/N`
  to the same identity as `/posts/N`, pinned by test.

### Changed

- **Cross-check originals acquired (Bead `data-processing-ee7`)** — downloaded and verified
  original images for the two newly cataloged focused matches into managed media storage.
- **Focused calibration cross-check (Bead `data-processing-jh3`)** — stopped the broad X
  bookmark sweep and verified coverage for reviewed/downloaded examples; retained results,
  unavailable-provider status, and exclusions in the operator run report.
- **qi7 study 2: tier calibration grounded in labeled truth** — the
  operator's three-group test list (including a with/without-text variation
  set) populates the middle band the two-threshold design needed:
  cross-platform identical files hash at 0%, text/variation pairs at
  1.6–12.5% (matching the operator's own structure note), different
  artworks never below 37.5%, same-artist negatives never below 29.7%.
  Certain ≲2% / uncertain 2–15% / no-match ≳25% now has labeled evidence
  behind it. Details in `docs/plans/qi7-image-hash-study.md`.

## [2026-11-05]

### Added

- **Attribution candidates complete the artist identity bridge (Bead
  `data-processing-s1j`)** — a recognized artist-record URL now becomes a
  reviewable `attribution_match_candidates` row (migration `0029`, mirroring
  the account candidate tables): subject is the attribution entity, target
  the recognized account reference, relation `same_identity`, evidence the
  provider's own listing. Live on d-rex: two pending candidates (`x:
  d_rex_art`, `x: d_rex_too`) reviewable through the generic
  `matches`/`match-show`/`match-review` surfaces via `attribution:ID` refs.

- **Attribution URLs feed the recognized link graph (Bead
  `data-processing-9er`)** — artist-record URLs persisted by attribution
  fetches were opaque strings in `attribution_urls`, never canonicalized or
  recognized, so a fetched artist's stable account links (the tag-to-handle
  identity bridge) stopped one table short. The link pass now observes them
  as `attribution`-subject link occurrences (migration `0027` widens
  `link_observations` with a third subject kind via the established rebuild
  pattern): the d-rex artist record's nine URLs now carry two recognized
  x-account references (`D_rex_art` and `d_rex_too`) with the rest honestly
  unresolved, queryable through `catalog links --subject-kind attribution`.
  Domain-shaped rows are skipped; candidate generation from
  attribution-subject links is the recorded follow-up.

- **Gelbooru-family media acquisition policies (Bead `data-processing-3xv`)** —
  gelbooru, rule34, and safebooru representations are acquirable, closing the
  Milestone B gap the live run exposed. Live-captured wire behavior
  (2026-11-05): gelbooru's CDN answers only with a `https://gelbooru.com/`
  Referer (a plain fetch gets a 302 to an HTML page — the existing
  danbooru-style Referer header covers it); rule34 serves images from
  `api-cdn.rule34.xxx` with no referer requirement though its DAPI needs
  credentials; safebooru serves media from its base host. Only observed
  hosts are allowed — `img1..3.gelbooru.com` remain rejected until a
  capture shows them. Proof: the gelbooru original of the Milestone B pair
  downloaded through the catalog and deduplicated onto the e621 original's
  CAS address (same sha256, one asset from two providers).

### Fixed

- **Corrective migration `0028` from the deferred 9er review** — 0027's
  rebuild had accidentally tightened `link_observations.occurrence_digest`
  to a global inline UNIQUE (0002 keys uniqueness on digest plus extractor
  version, so a future extractor bump could no longer record re-observations
  and would crash the store path) and silently relaxed `discovery_run_id` to
  nullable with an AUTOINCREMENT key; 0028 restores 0002's exact constraints
  while keeping the attribution subject widening. The external-link-discovery
  spec now covers attribution-subject extraction.

- **Milestone B live run found four defects, all fixed** — `relationships
  list`/`show` crashed on every call (an unbound LIMIT placeholder in the
  query); planning an e621 original was impossible because one unoffered
  variant role (`sample` with `url: null`) poisoned the whole variant map
  (null-URL roles are now skipped, malformed JSON and ambiguous roles still
  fail); `assets download-plan --variant` now works with `--select`
  selections so e621's explicit original/sample/preview roles are reachable
  without a library plan; and the sqlite snapshot pattern that deadlocked
  discovery (2026-11-04) existed as nine copy-pasted backup sites — all now
  route through one guarded `snapshot_connection` helper that commits any
  open transaction before `backup()` can block on it.

### Added

- **`catalog tombstone` operator command** — marks bad catalog data as
  errored without deleting evidence, productizing the 2026-11-04 lesson:
  `--post <id>… --reason <text>` marks posts unavailable with an
  error-tombstone status carrying the reason; `--lookup-run <id> --reason`
  marks a degenerate lookup run failed with the diagnostic while its inputs
  stay trigger-immutable. Idempotent, missing ids reported, reasons required.

- **Offline golden replay of bare-file discovery (session 32)** — the
  recorded wire payloads of the first fixed bare-file run (gelbooru md5 hit,
  two honest zero-results, one rate-limited refusal) now replay through the
  real discovery pipeline in CI: `tests/fixtures/golden_discover/` plus a
  test that pins the computed-hash query construction, generation-zero
  outcomes per provider, the single wave-A fetch of the provider-native
  post, and the persisted hit — drift in the bare-file path fails before a
  live run can be surprised.
- **Milestone B vertical slice proven live** — candidate confirm →
  `work:gelbooru:11165341 ⟷ work:e621:5486288` reviewed relationship →
  works materialized → policy-gated `download-plan` (e621-media) → the
  original downloaded into managed storage with its declared md5
  (`761b6db8…`) verified against the stored bytes.

## [2026-11-04]

### Fixed

- **Source-URL lookup material kept its query string** — the alias builder
  rebuilt every non-x source URL without the query, degrading gelbooru-family
  post URLs (id in the query) to a bare site root; a wave-B source lookup
  then matched fifty unrelated posts. Non-x hosts now preserve the query;
  x.com aliases stay path-canonical as before. Found live on a second
  Grabber validation batch (2026-11-04).

### Added

- **Bare-file discovery root and generational fan-out (Bead `data-processing-b8n`,
  change `add-local-file-discovery-root`, roadmap P0.1/Milestone A)** —
  `catalog discover --file <path>` now starts a session from an arbitrary local
  image with no known source: the file's verified md5/sha256, dimensions, MIME
  type, and size are recorded as a `discovery_file_seeds` row with file
  provenance — no stub post, no synthetic platform (migration `0026` widens the
  candidate-lookup-run seed rule to a third kind via the established CHECK
  rebuild). The verified hash drives the existing `verified_md5` strategy on
  every declaring provider, and a first hit fans out inside the same bounded
  session: the hit post is fetched and persisted, then its normalized
  references (source URLs, external ids, declared hashes) become one further
  generation of deduped reverse lookups and source fetches, hard-capped at a
  single follow-up wave under the existing request/time budgets. Session
  reports gain an additive `generations` breakdown and the file seed's
  intrinsic identity; operator paths stay out of reports.

### Fixed

- **Bare-file fan-out corrections from the deferred reviewer pass** — the
  first-hop fetch targeted the local surrogate `post_id` instead of the
  provider-native id (so a live wave-A fetch retrieved the wrong post and
  starved the follow-up wave; now the hit join reads `posts.native_post_id`,
  and hits from every generation-0 run of the session's seed fan out, not
  just the run recorded first on a step); `--url` + `--file` attachment
  worked again (the new input guard had rejected the pair the spec pins);
  interrupted sessions resume cleanly (planned fetch steps route through the
  follow-up executor instead of crashing the lookup-strategy parser); the
  follow-up post accumulator resets per execution; wave B plans one step per
  query material (digest-keyed) instead of duplicating a material's runs
  per value. Re-accepted live: e621 hash hit fetches true native post 5155635
  and its declared-md5 reference hits a further e621 post in the same
  session.
- **Lookup-snapshot deadlock** — discovery provider steps left their step-outcome
  writes uncommitted, and the lookup planner's catalog snapshot (`sqlite3
  backup`) blocks forever on an open write transaction; step outcomes now
  commit immediately (found live: sessions hung with zero CPU on the third
  provider).
- **Gelbooru response envelopes rejected cookies** — the envelope guard raised
  on any `set-cookie` response header, but Gelbooru's DAPI sets one on every
  response, making the whole surface unusable; the adapter now keeps only the
  public operational headers (content-type, retry-after, x-rate-limit),
  matching the danbooru/e621 convention.

## [2026-11-03]

### Added

- **Offline golden fetch scenarios from the 21-URL live batch (Bead
  `data-processing-h74`, roadmap P0.5)** — the recorded raw payloads of the
  2026-11-02 live validation batch (danbooru 6, e621 6, sankaku 6, pawchive 3)
  now live as per-scenario fixtures under `tests/fixtures/golden_fetch/`
  (secret-scanned, each under 20 KB), replayed by a parametrized test that
  runs the real fetch pipeline offline — resolver, shared factory, adapter,
  sync, persistence — over a mock transport that serves the recorded payload
  and refuses any request the live run did not make. Each scenario pins the
  persisted platform, native id, media-occurrence count, declared MD5 where
  present, and the e621 negative downvote counts; the sankaku replay sinks
  the credential exchange with a throwaway token. Wire-shape drift of the
  kinds the live batch caught (wrapped envelopes, clamped negatives, naive
  timestamps) now fails CI before it can surprise a live run.

### Fixed

- **`catalog fetch` now exits nonzero on a failed or paused sync (Bead
  `data-processing-uls`)** — the fetch command runs the same sync service as
  the metadata family but was absent from the exit-code policy, so a failed
  or paused fetch printed `status: failed` and still exited 0; it now exits 2
  exactly like `metadata`/`library`/`lookup`. `--resolve-only` is unaffected;
  a budget-paused run (progress persisted, resumable via `--resume-from`)
  exits 2, matching the metadata family's identical rule.

### Changed

- **CLI split into command-family modules (Bead `data-processing-c30`)** —
  `cli.py` shrank from 1,607 lines to a ~90-line entry (parsing, rendering,
  exit-code policy, family dispatch); parser fragments and handlers now live
  together in `media_catalog/cli_commands/` (admin, discovery, ingest, media,
  metadata, lookup, export, relationships, maintenance, library, plus a shared
  support module). The five near-identical metadata sync blocks collapsed into
  one factory helper. Pure structure change: every command, flag, default, and
  per-command output byte is unchanged (the only visible difference is the
  top-level help listing regrouping stats/search ahead of fetch/discover with
  their family), and a new drift-guard test pins that each family's declared
  command table matches the registered parser. Test monkeypatches repointed
  from `cli` to the family modules that now resolve those symbols.

## [2026-11-02]

### Added

- **CI workflow (Bead `data-processing-sd4`, roadmap P0.5 first leg)** —
  `.github/workflows/ci.yml` runs the repo's own gates on every push and PR to main:
  `ruff check`, `ruff format --check`, `ty check src`, the full pytest suite (migrations
  exercised via fresh test catalogs), `catalog adapter-doctor` offline (the 11-surface
  fixture replay — deliberately network-free), and a package build. Late formatting
  drift in three files caught by the new gate itself and fixed. Live golden scenarios
  stay out of CI by design (network flake); they remain a later offline-fixture unit.

### Changed

- **CLI adapter construction unified on the shared factory** — every live
  metadata/enrichment/lookup/library command block now builds its adapter through
  `media_catalog.adapter_factory.adapter_construction` (the same path link-driven fetch
  and discovery use), eliminating the last hand-rolled constructions that could drift on
  credentials, instances, or pacing floors; the gelbooru lookup path now resolves
  through the same factory fallthrough instead of its own construction. Offline replay and the adapter doctor keep
  their refuse-transport constructions by design, and pixiv keeps its context-manager
  lifecycle. CLI tests updated to patch the factory instead of constructors.

## [2026-11-01]

### Added

- **Pawchive metadata adapter (Bead `data-processing-629`, change
  `add-pawchive-metadata-adapter`)** — first-class anonymous metadata support for
  pawchive.pw, the kemono API family's only maintained instance (per the
  kemono-family investigation): `pawchive-profile`/`pawchive-post`/`pawchive-list` CLI
  surfaces, a single-instance family registry, migration `0023`, and
  `SOURCE_OPERATIONS` at ten keys. Contracts are live-captured (2026-11-01): flat post
  detail with string ids, bare-array listing pages with offset continuation embedded in
  the durable request target (replayed pages normalize terminally), name+path media
  occurrences with stable thumbnail URLs while expiring signed original URLs are never
  retained (the stable-path originals host 404s anonymously), and brace-string tags.
  A 4 MiB response ceiling absorbs the server-fixed 50-entry pages (observed at
  1.5 MiB). Reviewer pass caught and fixed an offline-replay failure mode for full
  listing pages.

- **Adapter doctor (Bead `data-processing-dm3`, change `add-adapter-doctor`)** — new
  `catalog adapter-doctor` command answering "do all adapters still work?": offline it
  replays every committed fixture suite under the current adapters (11 surfaces, 59
  cases — version agreement, expected outcomes including normalized deleted/unavailable
  states, post/account id membership, platform attribution), and with `--live` it probes
  each provider once through the real adapter (metadata-only, pacing-floored, creds from
  the established env files; credential-gated platforms skip with a named reason).
  Per-surface failure reporting with case names and reasons, `--json`, `--platform`
  filter, nonzero exit on any failure. Its first run caught a real fixture bug:
  `gelbooru_html.json`'s `html_not_found` recorded status 200 against its own expected
  `unavailable` outcome (the family test had been forcing 404 to mask it) — corrected to
  404. Reviewer pass fixed six doctor defects (phantom gelbooru-html probe case, vacuous
  pixiv probe, uncontained transport/normalizer exceptions, unused danbooru credentials,
  double-printed report, registration-failure semantics).

- **Catalog doctor surfaces adapter health (Bead `data-processing-lvc`, change
  `compose-doctor-adapter-summary`)** — `catalog doctor` now composes the adapter
  doctor's offline replay summary (overall ok, per-surface status, named failures)
  alongside storage integrity, so one command answers "is everything healthy"; full
  per-case detail and `--live` probing stay on `catalog adapter-doctor`. The report's
  top-level ok keeps its storage-only meaning (pinned by comment, spec, and test).

- **Link-driven ingest (Bead `data-processing-qz2`, change `add-link-driven-ingest`)** —
  `catalog fetch <catalog> <url>` closes the loop the maintainer asked for: paste a
  post URL from any of the ten platforms and its metadata syncs through the
  platform's real adapter path (credentials from the established environment,
  pacing floors, sync budgets, resume). A pure `link_resolution` module maps each
  platform's URL grammar — including pasted variants (`www.`/`en/`/`.json`,
  `rule34.xxx`/`www.`/`api.` hosts, `sankaku.app`/`chan.sankakucomplex.com`,
  pixiv's legacy `member_illust.php` form) — to platform+target offline, failing
  with actionable errors on unsupported links; `--resolve-only` resolves without
  touching the catalog. Gelbooru-family links use the DAPI transport and need that
  family's credentials (the HTML transport stays an explicit command). **Fixed:**
  live end-to-end fetch exposed that pawchive serializes zoneless timestamps the
  temporal layer must reject — the adapter now qualifies them as UTC (the gelbooru
  HTML adapter's shipped interpretation); verified live against the real catalog
  on e926 and pawchive. Reviewer pass hardened the variant test, tightened the
  pawchive service grammar, and pinned the DAPI-credential decision in design.

- **Development roadmap adopted (docs/plans/priority.md)** — maintainer-provided
  roadmap: project goal and target workflow, honest foundation inventory, P0/P1/P2
  backlog (discovery orchestration, external index search, targeted remote discovery,
  multi-method reconciliation, integration/CI; organization + acquisition; downstream
  projections, scaling, temporal knowledge, enrichment, expansion), delivery milestones
  A–D with required demonstrations, a persistent reference acceptance scenario, and
  architectural constraints (reuse the provenance kernel; discovery produces evidence,
  reconciliation produces conclusions; generalize only when justified). Milestone A
  (unified multi-source discovery) is the active priority; first unit bead opened
  (`v28`, P0.1 discovery orchestration). Existing beads reconciled against it:
  `2ai` → P2.3, `cyp` → P1, `qi7` deferral ratified by P0.4.

- **Discovery orchestration, first Milestone A unit (Bead `data-processing-v28`, change
  `add-discovery-orchestration`)** — `catalog discover` turns one input (a supported-site
  URL, or an existing post/account record) into a bounded discovery session inside the
  existing discovery package (`discovery/orchestration.py`): URL inputs materialize
  through the operator seed path (idempotent, same identity as manual seeding), the
  planner reports every (source, method) pair as planned / skipped-with-reason /
  excluded-with-why across the local catalog and the four lookup-capable providers, local
  steps execute offline always, and provider steps execute only under `--live` through
  the candidate-lookup machinery under session request + wall-clock budgets with
  per-step failure containment (missing gelbooru credentials become that step's typed
  outcome, not a crash). Sessions and steps persist and re-report by id. Supporting
  moves: the real adapter construction extracted to a shared `adapter_factory` (fetch and
  discovery delegate; metadata commands migrate incrementally), and the seed/link URL
  recognizer extended to every registered platform — aibooru, e926, rule34, safebooru
  (query grammar), sankaku, and pawchive URLs were unrecognized, a registry drift the
  external-link-discovery spec now forbids. Reviewer pass caught offline outcomes being
  rolled back on close (now committed and pinned by a reopen test), silent planner drops
  of undeclared-and-unmaterial pairs, mutating re-reports, missing deadline exactness,
  and unbounded CLI budget flags.

- **Live link-fetch validation batch (21 URLs across 4 platforms)** — all landed in the
  real catalog: danbooru 6/6 (images + animated, anonymous), e621 6/6 (after fixes),
  pawchive 3/3 (first fanbox-service URLs), sankaku 6/6 (images + animated, credentialed).
  The batch caught three live-wire defects, all fixed and pinned: locale-prefixed post
  URLs (`/en/posts/…`) now resolve and recognize (sankaku + danbooru family); e621's
  current wire reports negative downvote counts, rejected by both the adapter validator
  and the migration-0009 `CHECK (score_down >= 0)` — validator and record layer fixed,
  migration `0025` rebuilds the table with the check relaxed, and a live-captured
  fixture case (post 6577789: wrapped envelope, negative down) pins the contract.

## [2026-10-31]

### Added

- **KohakuGBC evaluated on the local stack (Bead `data-processing-dhb`)** —
  `docs/plans/kohakugbc-evaluation.md`: 12 maintainer-selected images through the GBC program
  with the VLM on llama-swap (`llama.cpp` flavour) and detectors on the RTX 3090 — OWLv2 pass
  25.5 s/image (median 16/24/36 vertices/captions/edges), SAM 3.1 pass 41.5 s/image (median
  28/51/49; the scene layer and object sub-structure OWLv2 misses), both 12/12 graphs with
  zero retries once inflight was throttled (the unthrottled first attempt wedged the server
  with fault-swallowed empty graphs). Gated models (EmbeddingGemma-300m, sam3.1) load from
  local snapshots under `eval-input/models/`; maintainer quality review of the graphs
  pending. Evaluation only — no product surface changes.
- **KohakuGBC maintainer review recorded, bead closed (Bead `data-processing-dhb`)** —
  graphs judged mostly okay with two findings: the served VLM mostly ignores NSFW content
  (coverage limitation for this corpus), and `ComfyUI_03874_.png` is confirmed
  full-scene confabulation — a single-character image consistently described as a
  two-character interaction across the run and two independent probes, so the same model
  cannot self-verify. Verdict: usable on this stack with throttled inflight and
  cross-model/human verification; SAM 3.1's structural advantage confirmed by review.

- **Batch A instance adapters: e926 and rule34 (Bead `data-processing-2e5`, change
  `add-e926-rule34-instances`)** — the e621 engine gains its SFW sibling through a new
  `E621_INSTANCES` registry (e926.net, `e926-json-v1`, anonymous, lookup deliberately
  undeclared until captured fixtures exist), and the gelbooru 0.2 family gains rule34.xxx
  as a credentials-required instance on `api.rule34.xxx` (`rule34-json-v1`; the www host
  serves a CAPTCHA wall). Both land with live-captured fixtures (post 6823045; post
  19210742 + notes XML 11899541 — rule34's dapi notes serve XML too, matching the r4y
  finding). Platform rows are migration-seeded (`0022`), `SOURCE_OPERATIONS` grows to nine
  keys, and CLI surfaces select instances explicitly. **Fixed:** live verification against
  both e621.net and e926.net proved the singular post endpoint now wraps payloads in
  `{"post": ...}` — the e621 adapter normalizes both the wrapped wire and the archived
  bare-post fixture shape.
- **Kemono-family investigation recorded (pointer: Anzhc/kemono-browser)** —
  `docs/plans/kemono-family-investigation.md`: the Electron app itself is not adopted
  (interactive media downloader, single hardcoded pawchive instance), but it is recorded
  as a third reference implementation of the Kemono `/api/v1` contract alongside gallery-dl
  and Grabber — including the post-detail `server`-backfill quirk, the file/img CDN split,
  and the `Accept: text/css` spoof. Live probe: `pawchive.pw` serves `/api/v1/creators`
  anonymously (200, 15.8 MB) and `.st` 301s to `.pw`. Assessed as a viable future adapter
  family (maintainer note: only pawchive itself is currently maintained — kemono.su and
  coomer.su are dead or stale by months to a year, so a future adapter ships pawchive
  alone); nothing built.

## [2026-10-30]

### Added

- **Togeari architectural investigation recorded (Bead `data-processing-164`)** —
  `docs/plans/togeari-investigation.md`: the out-of-order KIR machine mapped (lanes, engine
  contract B1–B7, dual Python/Rust cores, replay conformance), the bead's engineering-idea
  attribution corrected (paged KV / CUDA graphs / Triton kernels live in KohakuvLLM and
  kohakugbc_models, not Togeari), and the verdict: no adoption now — it fits a future
  in-repo branching multi-model enrichment lane, not the bounded single-request metadata sync
  the catalog runs today; the kernel bookkeeping boundary stands. Revisit trigger: the
  KohakuGBC evaluation (`dhb`) revealing a concrete pipeline need.

## [2026-10-29]

### Added

- **Sankaku metadata adapter (Bead `data-processing-4ly`, change
  `add-sankaku-metadata-adapter`)** — new provider family speaking Sankaku's API v2
  (live-verified host `sankakuapi.com`; the historical `capi-v2` host refuses this client):
  `sankaku-post` via the `/v2/posts` id-range query and `sankaku-list` via `/v2/posts/keyset`
  with `next`-cursor continuation, both under the bounded-run contract. Credentials
  (`SANKAKU_LOGIN`/`SANKAKU_PASSWORD`) are exchanged once per process for a bearer token that
  exists only in HTTP headers — one re-exchange on an invalid-token signal, no persistent token
  cache, and token/credential absence from all durable material is test-enforced with sentinels.
  Migration `0021` seeds the platform row and `SOURCE_OPERATIONS` admits `sankaku`. Contract is
  capture-verified only: the fixture suite carries live credentialed captures (post
  `wvaemE6YDaz` — opaque base62 string ids, ruby-Time `created_at`, embedded typed tags
  (kernel categories land typed; studio/genre/medium stay unknown), signed expiring media URLs —
  plus a `rating:g` keyset page), scanned for login/password/token before commit. Typed
  per-post tag fetching, notes, pools, and the Idol instance remain deferred.

## [2026-10-28]

### Fixed

- **Gelbooru dapi note contract verified live: XML, not JSON (Bead `data-processing-r4y`)** —
  a credentialed capture of the dapi note index (`s=note`) shows the endpoint serves XML
  regardless of `json=1`, disproving the synthetic JSON-wrapper fixture; post 953320 carries no
  notes, so the fixture subject is post 15172350 (two active notes, captured bytes retained in
  `gelbooru_notes_15172350.xml`). The enrichment parser now reads the XML notes document with
  strict attribute typing (any violation still classifies the whole response
  `malformed_response`); the synthetic fixture and the spec's provisional clause are gone; the
  capture utility gained `capture_gelbooru_dapi_notes`.

### Added

- **Crop-matching next-experiment direction recorded (Bead `data-processing-qi7`)** —
  maintainer guidance appended to `docs/plans/matching-crop-resistant-evaluation.md`: SIFT +
  RANSAC first (ORB deprioritized; learned features only if SIFT struggles; custom tiled
  matching last), a per-pair metric set (RANSAC inliers/ratio, spatial coverage, scale/rotation,
  reprojection error, crop-rectangle containment, symmetric test) instead of raw match counts,
  and the Lowe-ratio + homography pipeline shape. Nothing implemented; the opencv dependency
  decision stays open.
- **Gelbooru-engine adapter family: safebooru.org as the first family instance (Bead
  `data-processing-x5w`, change `extend-gelbooru-family-instances`)** — `GelbooruInstance`
  generalizes to a registered multi-instance family (`GELBOORU_INSTANCES`) with per-instance
  platform key, canonical base URL, credential envs, dapi schema version, and credential
  policy. `SAFEBOORU` (anonymous dapi, `safebooru-json-v1`) ships with a live-captured fixture
  suite: post 7272295 proves the bare-array gelbooru 0.2 generation (no wrapper, no created_at,
  `hash` instead of `md5`, null score) — pinned as contract facts, never synthetic. The dapi
  normalizer lands `created_at` only when the instance supplies it; `SOURCE_OPERATIONS` admits
  `safebooru`; gelbooru dapi CLI commands gain `--instance` (default `gelbooru`); reprocess
  accepts `safebooru`; the capture utility honors per-instance credential policy. rule34.xxx
  stays deferred until credentials allow a live capture.

### Added

- **Replay-stamp repair (Bead `data-processing-3qq`)** — `scripts/repair_replay_stamps.py`
  (dry-run by default) repairs the damage the 2026-10-08 pre-fix reprocess runs left: fact rows
  whose timestamp equals a reprocess run's `started_at` with an identical-facts earlier twin are
  deleted via trigger surgery (6 metadata, 1 snapshot, 172 post-tag observations on the audited
  catalog — every replay row had a twin, zero orphans), occurrence timestamps are restored from
  their retained raw observations, and current-projection fields (3 posts, 55 tags, 87 post_tags,
  2 accounts) are recomputed from the surviving history. Verified end to end on a copy of the
  real catalog: zero replay-stamped rows remain anywhere, foreign keys clean, originals restored.

## [2026-10-26]

### Added

- **Source-scoped anchorless identity + repair path (Bead `data-processing-7o0`; OpenSpec change
  `source-scoped-anchorless-identity`)** — migration 0019 replaces 0018's anchorless partial
  unique indexes with platform-scoped ones: byte-identical payloads from the same source share one
  observation (blessed by decision at the candidate-lookup and library-probe call sites), while
  different sources never fold — 0018's key conflated danbooru/aibooru lookups returning
  identical bodies (two real-catalog collisions verified). Anchorless retention now requires a
  declared source platform. `scripts/repair_anchorless_observations.py` (dry-run by default)
  performs the 0018-comment trigger surgery under the strict definition — keep the earliest row,
  dynamically re-point referencing rows, delete unreferenced members, recreate triggers verbatim,
  verify foreign keys and zero remaining groups — reporting same-platform and cross-platform
  folds separately; proven against a copy of the real catalog (5 folds: 3 same-platform, 2
  cross-platform), which then migrates through 0019 cleanly. A kernel requirement now names the
  identity rule (anchor-scoped or source-scoped content addressing).

## [2026-10-25]

### Added

- **Endpoint-kind generalization decided: conscious deferral (Bead `data-processing-9h6`,
  non-media-consumer spike F3)** — `ENDPOINT_KINDS` stays media-closed until a non-media
  family needs typed linking; when it does, the vocabulary extends by addition, never via a
  generic `object` endpoint. Policy recorded at the declaration in
  `src/media_catalog/records/relationships.py`.
- **Seeding boundary decisions recorded (Bead `data-processing-2mq`)** — quote/reply stay
  provider import discourse facts in `post_relations` (join the typed relationship vocabulary by
  addition only when a consumer needs typed discourse linking), and danbooru variant-level
  thumbnail linking defers to Phase D occurrence-variant objects rather than flattening
  `variants_json` roles into occurrence relations. Policies recorded at `RELATIONSHIP_KINDS` and
  in the thumbnail seeder.

### Changed

- **Per-source remote-run operation registry (Bead `data-processing-6y1`,
  non-media-consumer spike F2)** — `RemoteRunRecord` now validates its operation against
  `SOURCE_OPERATIONS`, a per-platform registry: shipped media platform keys map to the shared
  media set (behavior unchanged for media runs), unregistered platform keys are refused, and a
  platform cannot declare another family's operations. `validate_remote_operation` (requests and
  checkpoints, which carry no platform) validates against the registry union. A non-media family
  registers its own operation names when it lands, widening the SQL CHECK constraints by
  migration.
- **Repost seeding reports dropped source URLs (Bead `data-processing-2mq`)** — the
  `reposted_from` seeding pass now counts `source_url` references that have no resolvable
  platform reference instead of dropping them at the JOIN, reporting skip reasons typed as
  `source_url_unresolved` / `target_post_unresolved` / `self_reference` under `skipped_reasons`
  (`skipped` remains the total).
- **Anchorless raw observations dedup on re-intake (Bead `data-processing-40x`, spike F4)** —
  migration `0018` gives anchorless observations (no import run, no remote run/request) a
  content-addressed identity — object kind, native id when present, payload bytes — via two
  disjoint partial unique indexes. `store_raw` targets them with typed conflict clauses, so
  byte-identical re-intake resolves to the earliest observation instead of appending duplicates;
  anchored rows keep the pre-existing identity.

## [2026-10-24]

### Added

- **Crop-resistant hashing evaluated — negative result (Bead `data-processing-qi7`, remaining
  scope)** — the established library's segmentation-based `crop_resistant_hash` was added to the
  matching-spike harness and measured over the full fixture set: crops land inside the negative
  distribution under library defaults (crop p50 ≈ 4.5 vs negative p50 6–7; zero-FP threshold
  ≈ 1.1 rejects nearly every crop), and parameter sensitivity probing (segment threshold, minimum
  segment size, segmentation resolution — six configurations) rescues none of it. Two families are
  now eliminated for crop detection on this corpus: whole-image hashing and segmentation-based
  region matching. Feature-based (ORB/SIFT-class) methods remain the untested candidate and need
  an opencv-class dependency — a maintainer decision. Findings and probe table in
  `docs/plans/matching-crop-resistant-evaluation.md`; the spike evidence doc cross-links it.
- **Multi-size hash storage decision recorded (Bead `data-processing-yn1`)** — no schema change
  now: phash@16 stays a matching-research fact until a concrete metadata consumer needs finer
  fingerprints; when one does, it lands as a new fingerprint kind (never an `phash` algorithm
  version, which would blur the legacy @8 lineage). Recorded in
  `docs/plans/matching-spike-evidence.md`.
- **Mirror-vs-live strategy recorded (Bead `data-processing-6cu`)** — `docs/plans/mirror-vs-live.md`
  sizes the provider-metadata problem from live counts (danbooru 12,386,307 posts) and measured
  per-post footprint (1,669 B/post, raw payloads 62%), splits query classes into local-served
  (offline joins over the retained corpus) and live-served (bounded point lookups and
  enumeration), and records the decision: stay selective — local is the retained evidence layer,
  live is the bounded surfaces, no full-provider mirror (~21 GB + ~62 k-request refresh sweeps
  for danbooru alone) — with explicit revisit triggers (a provider-wide offline capability,
  retained fraction > ~10%, or a blessed bulk dataset).
- **Commentary and notes enrichment (Bead `data-processing-vus`; OpenSpec change
  `add-commentary-and-notes`)** — four opt-in metadata commands enrich one retained post at a
  time (`danbooru-commentary`, `aibooru-commentary`, `gelbooru-dapi-notes`, `e621-notes`) under
  the pool-fetch run contract: the run commits before the fetch, every response retains its raw
  report, provider faults end `failed`, and transport errors leave auditable runs. Commentary
  (original/translated title and description; provider-empty strings normalized to absence) and
  notes (body, position, e621 version) land as append-only, digest-deduplicated observations —
  unchanged re-observation is idempotent, any text/position/version change lands a new row — and
  nothing derives tags, attribution, or relationships from the text. Migration 0017 adds the two
  tables and rebuilds the remote-operation tables for `fetch_commentary`/`fetch_notes` (verified
  lossless on a copy of the real catalog). Real fixtures captured for danbooru and e621; the
  gelbooru dapi note fixture is synthetic per the documented shape pending a credentialed capture
  (follow-up bead). Default sync paths are untouched.

## [2026-10-23]

### Added

- **Danbooru-family pool collection (Bead `data-processing-cq0`; OpenSpec change
  `add-danbooru-pool-collection`)** — `mcat metadata danbooru-pool` (and `aibooru-pool`) fetches a
  single pool by id under the bounded run contract and records its provider-declared membership
  order as evidence: one digest-deduplicated pool observation (unchanged pools re-observe
  idempotently; any membership or order change lands as a new observation) with ordered member
  observations carrying every native id and position, post links only for already-retained posts,
  and post-view membership through the existing surface. `fetch_pool` joins the closed operation
  vocabularies (migration 0016 rebuilds the three remote-operation tables following the 0010
  idiom, preserving every row); nothing creates work-grouping conclusions. Real fixture captured
  from pool 17001 plus a reordered variant; storage-immutability enforced from the first migration.

- **Evidence dependence modeled as graph-derived lineages (Bead `data-processing-4ry`;
  OpenSpec change `model-evidence-dependence`; GitHub issue #9)** — observation count is
  now formally distinct from independent-corroboration count: the relationship vocabulary
  is classified into descent, equivalence, and structural kinds, and a new
  `lineage_components` derivation computes connected components over a stated dependence
  edge set (descent + equivalence kinds, conclusion-grade epistemic statuses, rejected
  edges excluded) joined through post/occurrence/work anchoring. Dependence is expressed
  only as typed relationships carrying epistemic status — no lineage stamps on evidence or
  observation rows — so a mirror chain keeps four observations but resolves to one lineage,
  and inferred proposals or rejected edges do not merge. Design decisions and a generated
  worked mirror-chain example live in `docs/plans/evidence-dependence.md`; kernel and
  work-relationship requirements bind corroboration to lineages and make independence
  assumptions opt-in.
- **Second non-media consumer spike executed (Bead `data-processing-vyc`; GitHub issue #4)** — a
  bounded PyPI package-metadata intake (`scripts/package-watchlist-spike/`: fetch → intake →
  project) exercised the kernel end to end outside media: source identity via `platforms`,
  append-only source reports, a mirrored bounded run with storage-immutable inputs, typed package
  records, evidence through the shared ledger, and a rebuildable as-of projection reusing the
  projection-spec machinery verbatim. Findings in `docs/plans/non-media-consumer-spike.md`: the
  run-operation vocabulary is media-closed while bending it is possible (`fetch_tag` on a pypi run
  validates), relationship endpoint kinds are media-closed, and anchorless `store_raw` re-intake
  duplicates observation rows under a NULL identity key. Follow-ups filed as beads
  `data-processing-6y1`, `data-processing-40x`, `data-processing-9h6`.

## [2026-10-21]

### Added

- **Temporal as-of semantics named and first surface landed (Bead `data-processing-2ai`;
  OpenSpec change `add-as-of-semantics`; GitHub issue #7)** — the five-timestamp vocabulary
  (source observation, provider-claimed, acquisition, interpretation, review) is mapped to
  its columns in a tracked design doc with fixed as-of reconstruction rules (filter by
  source observation time, re-resolve under the stated policy; review state from the latest
  decision at or before the cutoff; deleted/unavailable objects appear through observations,
  never by absence). A kernel requirement binds the distinction; every export manifest now
  records its evidence cutoff (`as_of`, participating in the spec digest); and
  `post-field-sources` accepts `--as-of` for cutoff-restricted, re-resolved field
  histories. No schema changes, no event-sourcing layer; follow-on surfaces (as-of on
  current-column kinds, change reports, timelines) tracked on the bead.

- **Per-field source export projection (Bead `data-processing-1oi`, final slice; OpenSpec
  change `per-field-source-export`; GitHub issue #6)** — the `post-field-sources` kind emits
  one row per post with retained metadata observations, carrying every observed field's
  complete value history (value, observation time, raw-observation evidence pointer) with
  the newest observation's value marked current under the stated
  newest-observation-wins-all-values-retained policy. Nulls assert nothing and never erase;
  posts without retained observations and limit overflow are excluded with counted reasons.
  Offline, read-only, manifest/digest contracts unchanged. This closes bead 1oi: framework,
  assets/posts/works/attribution-disagreements/post-field-sources kinds all delivered.

### Added

- **Attribution-disagreement export projection (Bead `data-processing-1oi`, second slice;
  OpenSpec change `attribution-disagreement-report`; GitHub issue #6)** — the
  `attribution-disagreements` kind emits one row per retained post-level relationship
  (`reposted_from`, `same_work`) whose ends both carry artist attribution (artist/author
  participants plus tag-implied attribution entities) with no cross-pair joined by a
  confirmed identity membership: the review worklist for attribution, not a verdict. Rows
  carry both ends' identities with review states, the linking relationship, and a
  `name_match` exact-casefolded hint marked as weak evidence; confirmed-join pairs,
  attribution-missing ends, rejected relationships, and limit overflow are excluded with
  counted reasons. Offline, read-only, report-only; rides the existing manifest and digest
  contracts unchanged.

## [2026-10-18]

### Added

- **Confirmed candidates materialize into relationships (Bead `data-processing-zaf`;
  OpenSpec change `add-reviewed-candidate-materialization`)** — `catalog relationships
  materialize` turns confirmed post match candidates into reviewed relationship rows under
  a fixed mapping (`sourced_from`/`repost_of` → `reposted_from` post↔post;
  `same_work`/`variant_of`/`derived_from` → work↔work through the posts' deterministic
  anchors), attaches the candidate's entire evidence bundle through the shared ledger, and
  records a review decision naming the candidate as source. Idempotent via the
  deterministic relationship key with evidence top-up on re-runs; pending/rejected
  candidates, `unresolved` kinds, reference-only targets, and missing work anchors are
  refused with typed reasons; the candidate ledger is never written; nothing ever
  materializes automatically from a score. Materializing onto an already-seeded
  (observed, pending) relationship upgrades it: the confirmation decision lands, the
  status moves to `reviewed` with the prior status retained in history, and an
  already-confirmed row gains only the new evidence.

## [2026-10-16]

### Added

- **`parent_of` joins the deterministic relationship seeder (Bead `data-processing-zaf`
  audit follow-up; OpenSpec change `seed-parent-of-relations`)** — `catalog relationships
  seed` now materializes `parent_of` (post↔post, `observed`) from retained
  provider-declared post parent relations, citing provider-declaration evidence and linked
  raw observations; idempotent via the deterministic relationship key. `quote`/`reply`
  stay in `post_relations` pending a vocabulary decision.

- **Work entities and the typed relationship model — kernel Phase D schema half (Bead
  `data-processing-t08`; OpenSpec change `add-work-relationship-model`; GitHub issues #2 and
  #3)** — migration 0015 adds works (minimal deterministic anchors, one per post with
  occurrences, no media vocabulary), work representation links, one uniform
  typed-relationship table (polymorphic endpoints, closed fifteen-kind vocabulary, epistemic
  status, canonical orientation with deterministic relationship keys), evidence attachment
  through the existing match-evidence ledger, append-only reversible review decisions, and
  append-only status-transition history — with trigger-enforced immutability tiers from day
  one (anchor identity and links immutable; relationship identity immutable with only state
  fields updatable; evidence links, decisions, and history fully immutable; nothing
  deletable). `catalog works materialize` and `catalog relationships seed|list|show|review`
  land the deterministic surfaces: same_bytes from SHA-256 content dedup (verified),
  thumbnail_of from provider-declared variant roles (observed), and reposted_from from
  provider-declared source URLs (observed) — all offline, idempotent, evidence-citing, and
  never establishing identity, authorship, or same-work. A `works` export projection kind
  groups variant families per work under a stated policy excluding thumbnail roles and
  preferring the upstream original then the largest verified area. The design carries the
  gh#2 semantic decision table and the gh#3 lifecycle model; the records/persistence surface
  contracts were consciously updated (47 record signatures, 60 writer methods).

### Changed

- **Kernel plan mapping updated after Phase D** — the provenance-kernel plan's mapping
  table now records the landed work/relationship surfaces (`works`, `relationships`,
  migration 0015) and names the remaining `post_relations` absorption decision, replacing
  the stale "not built" / "partial, scattered" rows.

## [2026-10-09]

### Added

- **Export projections: bounded, reproducible JSONL/CSV views over the evidence layer (Bead
  `data-processing-1oi`; OpenSpec change `add-export-projections`; GitHub issue #6)** —
  `catalog export plan|run` previews and writes projection kinds `assets` (one row per
  verified asset, exact byte-duplicates collapsed by content identity with representation
  counts) and `posts` (current facts with their evidence pointer, occurrence summary,
  participants with review states, optional platform filter) as JSONL and/or CSV plus a
  manifest sidecar. The manifest is the full recipe per gh#6: kind and projection schema
  version, six stated policies, source schema and tool versions, generation timestamp,
  per-file row counts and content digests, inclusion/exclusion counts with bounded reasons,
  stable evidence-layer identifiers, and deterministic `spec_digest`/`selection_digest` —
  re-runs on unchanged evidence reproduce digests and byte-identical files. Execution is
  offline and read-only (no-write snapshot open), output is deny-by-default allowlisted (no
  storage paths, credentials, signed URLs, or raw payloads; URLs emit origin and path only),
  and exports are bounded with `excluded_by_limit` reporting. Remaining on the bead:
  attribution-disagreement report, per-field source exports, variant-family grouping (Phase D).

## [2026-10-08]

### Fixed

- **Reprocess review fixes: source observation time and schema-drift planning (Bead
  `data-processing-qoa`; GitHub issue #8 review)** — replayed facts now land at the retained
  raw's original observation time instead of the replay wall-clock (which runs only on the
  reprocess run), so a replayed older raw can no longer outrank genuinely newer source
  observations in current-projection resolution (`posts.last_seen_at` guards, tag/attribute
  last-observed upserts, post metadata observation ordering); and `reprocess plan` treats
  schema-version drift (or a NULL schema version) as stale alongside adapter-version drift,
  matching the (payload, adapter version, schema version) normalization identity instead of
  relying solely on the adapter-version-bump discipline. Both are conformance restorations of
  the synced `remote-metadata-sync` reprocessing requirement; two regression tests reproduce
  each defect against the pre-fix code.

### Changed

- **README and user-facing terminology restructured around the three layers (Bead
  `data-processing-n7l`; GitHub issue #1)** — the top-level README now presents the
  provenance/data-gathering kernel, the media/social domain family, and the current
  `x-likes`/`catalog` workflows as distinct layers, with a terminology table naming what stays
  intentionally legacy or domain-local (no code or CLI renames) and a "what this can become"
  section framing future surfaces as evidence-layer projections that do not exist yet. The
  roadmap date/state coherence was restored for the 2026-10-05 through 2026-10-08 capability
  work (matching evidence, materialize-a-seed, e621 content facts, Pixiv engagement,
  reprocessing), and a duplicated changelog line in the 2026-10-07 entry was removed.

### Added

- **Retained raw now reprocesses offline under newer normalizers (Bead `data-processing-uru`,
  OpenSpec change `add-reprocessing-contract`; GitHub issue #8)** — `catalog reprocess
  plan|run` replays retained provider responses through the current adapter with zero
  provider requests: the reconstructed envelope normalizes and commits through the shared
  page writer under a `reprocess`-origin remote run (migration 0014 extends the origin-kind
  vocabulary), the retained payload is never modified, identical facts dedup by observation
  digest, replaying the same raw under the same versions is skipped, and malformed
  historical payloads fail as typed retentive outcomes. Establishing the contract surfaced a
  real gap: this week's normalizer changes had shipped without version bumps, so all four
  provider adapters now carry `-v2` versions (fixture manifests and pinned literals follow,
  with a guard test keeping them in lockstep). Verified live: the six retained danbooru
  post raws replayed complete offline, a re-run skipped, and six zero-request reprocess
  runs recorded. Retained lookup responses and import raws have no metadata-operation
  linkage and stay out of scope.

## [2026-10-07]

### Added

- **Pixiv engagement totals normalize (Bead `data-processing-cyp`, partial; OpenSpec change
  `extend-pixiv-engagement-facts`)** — artwork details emit bookmark and comment counts
  (from `total_bookmarks`/`total_comments`) that persist as post metadata observations
  through the shared page writer, reprocess-able from retained raw. The audit records the
  remaining scope precisely: `total_view` and the classification fields have no persistence
  homes; series membership has no representable object kind today (the same constraint that
  defers e621 sets — waits on the typed relationship model, bead `data-processing-t08`);
  and a related-works operation needs a new `AdapterOperation` value whose CHECK
  constraints on `remote_runs`/`remote_requests` require deliberate table rebuilds.

- **e621 post content facts normalize (Bead `data-processing-8jj`, OpenSpec change
  `extend-e621-post-content-facts`)** — description content lands as post text
  (`posts.text_content` — live-verified e621 descriptions embed the artist's original
  "From source:" caption, i.e. retained source content), the top-level seconds float
  lands as the occurrence's `duration_ms`, and URL-bearing `sample.alternates` enrich the
  variant metadata under `alternate:*` names with dimensions, extension/MIME, fps, and
  codec. Malformed shapes fail closed. Findings recorded in the audit: `locked_tags` and
  `change_seq` stay raw-retained (no persistence home), and the sets surface is verified —
  `/sets.json` does not exist; the real endpoint `/post_sets.json` returns 403 anonymously,
  so set membership needs the authenticated transport plus the typed grouping model
  (Bead `data-processing-t08`).

- **Materialize-a-seed gains the local-bytes phase (Bead `data-processing-8b2`, completed;
  OpenSpec change `add-materialize-seed` archived)** — `catalog seed create --file` ingests
  the file the operator holds: its content hash joins the bundle identity (changed bytes are
  a new seed), a declared MD5 is verified against the bytes before any write, and the file
  adopts through the existing managed-storage machinery into the designated `--media-root`,
  yielding verified SHA-256/MD5, detected dimensions, and a recorded perceptual hash linked
  to the stub's occurrence. The stub therefore seeds `external_post_id`, `declared_md5`, and
  `verified_md5` lookup planning exactly like a recorded post — requirement 1's non-recorded
  half now works end to end with innate image metadata preferred, per the decided design.

## [2026-10-06]

### Added

- **Non-recorded items gain a materialize-a-seed entry point (Bead `data-processing-8b2`,
  phase 1, OpenSpec change `add-materialize-seed`)** — the decided design's first half:
  `catalog seed create` ingests the operator's evidence bundle (one or more URLs where the
  item was found, optional note, optional declared MD5; all URLs must resolve to stable,
  pairwise-consistent post identities) and materializes a provenance-recorded stub post —
  the bundle retained as raw `operator_seed` import evidence, availability `unknown`, every
  URL as a `source_url` link and typed `provider_id` reference. The stub is an ordinary
  lookup seed (`external_post_id` planning accepts it exactly like a synced post),
  materialization is idempotent and decides nothing, and later real syncs enrich the stub
  in place. The local-bytes phase (hashing a held file into verified asset facts) remains
  open on the bead.

- **Gelbooru gains bounded reverse lookup and relationship normalization (Bead
  `data-processing-o6y`, OpenSpec change `add-gelbooru-bounded-lookup`)** — the last
  adapted provider with zero lookup capability now declares `source_post_url`,
  `declared_md5`, and `verified_md5` (rendered as exact credentialed DAPI `tags=` queries
  with digest-only request identities and pid page continuation under the shared limits;
  the HTML transport stays lookup-free), and the CLI accepts `--provider gelbooru` for
  plan/run/resume. Single-post DAPI fetches request `fields=tag_info`, so detail
  observations land typed tag categories (`tag`→general, `metadata`→meta, undocumented →
  unknown) instead of flat `unknown`; post `parent_id` normalizes as a directional
  `parent_of` relation and `title` lands on the post projection. The audit's
  favorites-dispute is resolved from references: gallery-dl's DAPI JSON `s=favorite&id=`
  works; Grabber's JSON path only refuses generic favorites syntax. Requirements 1 and 2
  are no longer blocked for gelbooru.

## [2026-10-05]

### Added

- **Danbooru-family post and artist fact normalization catches up (Bead
  `data-processing-unp`, OpenSpec change `extend-danbooru-post-artist-facts`)** — the
  adapter now emits fields the persistence layer already supported but no provider fed it:
  post score components (danbooru's negative `down_score` translated to the neutral
  downvote count), favorite count, and status flags as post metadata and flag
  observations; per-variant dimensions from `media_asset.variants` including the
  provider-native intermediate sizes (180x180/360x360/720x720) on the occurrence's
  variant metadata; and artist `group_name`/`is_banned`/created/updated on attribution
  snapshots. Malformed shapes for the new fields fail closed. Findings recorded in the
  metadata audit: danbooru post payloads carry no pool ids (pool grouping split out to a
  dedicated pools-surface bead), and `tag_count_*`/`has_children` are derivable from
  already-normalized tags and relations.

- **The identification-bridge hardening unit is completed (Bead `data-processing-zos`)** —
  e621's `external_post_id` now renders both known pixiv source URL spellings (bare and
  `/en/`) as separate bounded requests walked by the existing alias continuation, pinned by
  adapter tests and verified live through the mirrored control (danbooru post 12320097 →
  pixiv 150422897 → e621: two distinct requests, honest zero — not mirrored).
  `source_post_url` is demoted to weak evidence with the 0/10 probe result in the catalog
  guide's strategy-strength note, and the non-recorded-seed entry point is decided as a
  materialize-a-seed operation that ingests the full evidence bundle available at the time
  (innate image metadata first, supplied references at declared/asserted status) — recorded
  in the catalog plan §12 and the metadata audit.

- **Discovery-found references now seed stable-ID lookups (Bead `data-processing-zos`,
  partial)** — lookup planning read only sync-written `post_external_references`, so a
  pixiv URL discovered in a bookmark's text was invisible to the `external_post_id`
  strategy; the material query now unions the discovery chain
  (`link_observations` → `external_link_references` → `platform_references`), with a
  regression test. The live positive control then completed the first end-to-end
  identification hop: an X bookmark → discovery-found pixiv reference → Danbooru
  `pixiv_id:` metatag search → one result, landing as a pending review candidate.

### Fixed

- **The hosted-source metadata audit is delivered (Bead `data-processing-a3t`)** —
  [docs/plans/metadata-audit.md](docs/plans/metadata-audit.md) consolidates, per provider
  (danbooru/aibooru, gelbooru, e621, pixiv, X), what each source exposes (mined from
  gallery-dl and Grabber) against what the repo retains and normalizes, with every gap
  classified reprocess-able vs refetch. Headline findings: the strongest identification
  bridge (danbooru's first-class `pixiv_id` field and `pixiv_id:` metatag lookup) is
  already wired but never exercised; gelbooru has zero lookup capability despite
  server-side md5/source/id/parent search support; danbooru's adapter skips
  score/flag/pool fields the persistence layer already accepts; pixiv series and
  related-works are unnormalized relationship surfaces. Worklist filed as six beads.

### Fixed

- **e621 candidate lookups no longer reject the provider's response envelope (Bead
  `data-processing-7lt`)** — e621's `/posts.json` search wraps results in a `{"posts":
  [...]}` object while the lookup parser accepted only bare lists, so every e621 post lookup
  reported `malformed_response` regardless of results. The parser now unwraps the envelope
  (tag and alias endpoints keep their bare-list shape); fixture tests cover empty and
  populated envelopes, and the live probe seed that previously failed now returns a clean
  bounded page.

- **Link discovery no longer aborts on metadata-sync-attached links (Bead
  `data-processing-815`)** — discovery's end-of-run garbage collection deleted
  `external_links` that lacked discovery observations, but metadata sync legitimately
  attaches links through `post_external_references` and `account_external_links` without
  observations; after any provider metadata sync the whole `discover-links` run failed with
  a foreign-key violation. The collection now spares links referenced by any attach point,
  verified by a regression test and on the live catalog.

### Added

- **The supervised matching research spike is delivered (Bead `data-processing-8nj`)** —
  a bounded, manifest-driven research harness under `scripts/matching-spike/` (seeds,
  manifest builder, host-allowlisted fetcher, measurement runner) with private fixtures
  under `private-exports/matching-spike/`, and the redacted
  [matching spike evidence](docs/plans/matching-spike-evidence.md): 133 labeled pairs
  measured from real data — positives at phash@8 distance ≤ 10, negatives ≥ 22, two
  byte-identical cross-provider mirrors, thumbnails visually identical to originals at
  phash@8, and an empty same-artist false-positive class flagged as the key gap. Per the
  maintainer decision recorded in the evidence document, these measurements are research
  evidence only: catalog hashes remain identification metadata, and no similarity
  mechanism enters a product surface unless a generic, evidence-backed one is proven.

## [2026-10-04]

### Added

- **The audit-immutability sweep is completed (Bead `data-processing-5de`)** — migration 0013
  adds deletion guards for the pre-0012 update-only surfaces (expansion plans, probes,
  executions, and post associations; candidate-lookup requests; media-acquisition attempts),
  full immutability for acquisition verification records and source-report payloads (payloads
  previously protected only transitively; verifications previously unguarded), and primary-key guards on the recreated 0006/0007
  immutable-inputs triggers, matching 0012's stronger pattern. The mutation sweep again found
  zero delete statements on every guarded surface; the full suite passes under the triggers.

- **Kernel storage enforcement is closed (Bead `data-processing-ts5`)** — migration 0012 brings
  every audit surface the provenance-kernel spec names under storage-level enforcement: source
  reports, post-tag observations, provenance-event revisions, and review decisions are immutable
  and undeletable; provenance events, adoption attempts, candidates, evidence rows, and evidence
  links are never deleted but keep their legitimate current-field updates (event projection
  refresh, attempt re-recording, review state, rematerialized digests); remote requests are
  undeletable and immutable after insert except attaching — never swapping or detaching — their
  retained source report; and remote-run declared inputs (including transport identity) are
  immutable while state and counters advance. The change is archived as
  `close-kernel-storage-enforcement-gaps` with its requirement synced into the main
  provenance-kernel spec. A
  two-part writer audit (mutation statements and upserts) shaped the enforcement strengths so no
  audited write path breaks — the full suite passes under the triggers. Known consequence: a
  future purge/redaction feature must supersede or tombstone rows rather than delete history.

- **The export-projections milestone candidate is filed (Bead `data-processing-1oi`)** — bounded
  JSONL/CSV export projections over the evidence layer, an attribution-disagreement report, and
  per-field-source exports. A gap analysis against `docs/plans/raw_future_plan.md` found the
  catalog CLI has no export surface today and named this the highest-leverage non-Phase-D work
  toward the raw plan.

### Changed

- **The roadmap names the work and relationship model (kernel Phase D) as the leading next
  milestone**, with practical workflows free to take priority. A gap analysis against
  `docs/plans/raw_future_plan.md` split the milestone into independently landable halves: the
  schema half (artifact/work entities and the typed-relationship model, Bead
  `data-processing-t08`) and the supervised matching research spike, which gates only fuzzy
  matcher proposals and is rescoped to its own lower-priority bead (`data-processing-8nj`, P3).

## [2026-10-03]

### Added

- **The reviewed-target workflow lands (kernel Phase C)** — OpenSpec change
  `generalize-reviewed-target-workflow`: a new offline `catalog library capabilities` view reports
  the enumeration operations (or explicit unsupported markers) for any stable account or
  attribution target; target resolution now reports pending/rejected candidates as ineligible
  with their review state instead of silently filtering them; `catalog assets download-plan
  --library-plan` resolves acquisition selections from a committed expansion's associations
  offline under a fixed criteria set (variant, availability, eligibility, item limit), reporting
  `details_required` posts and `excluded_by_limit` counts, with the preview matching an equivalent
  explicit `--select` plan; and provider-path proof is complete for all four registered
  capabilities — new Danbooru and AIBooru checkpoint/resume coverage plus a per-provider
  pause/resume matrix test alongside the already-proven Pixiv and e621 paths. Upgrade note:
  resolution now emits `review_state_*` exclusions for unconfirmed candidates, which changes
  replan digests for seeds with such candidates — paused expansions created before the upgrade
  fail closed as stale on resume and must be re-planned and re-run.

- **The provenance-kernel direction is adopted** — a new `docs/plans/provenance-kernel.md` defines
  the domain-neutral vocabulary (source, source object, observation, provenance event, blob,
  representation,
  assertion, relationship, evidence, acquisition, run, review, projection) with uniform epistemic
  statuses (`observed`, `verified`, `derived`, `inferred`, `reviewed`), and maps every concept onto
  the existing catalog schema with status and action. The kernel is latent in today's tables, so
  this is a naming, spec, and boundary change — no data migration is planned. Milestone tracked as
  Bead `data-processing-u1d`.

- **The provenance-kernel capability spec is implemented** — OpenSpec change
  `add-provenance-kernel-spec` adds a standalone `provenance-kernel` capability with twelve
  requirements covering source identity, append-only source reports, provenance events,
  content-addressed blobs, declared/verified comparisons, typed relationships with epistemic
  status, the evidence ledger, append-only reversible review, the bounded run contract,
  storage-enforced audit immutability, projections, and kernel-invariant preservation. A
  schema-accuracy review corrected enforcement overstatements in the spec and the kernel plan's
  verified-mapping claims (immutability triggers cover only
  the listed tables; `remote_runs` inputs are immutable by convention today; acquisition runs use
  item/byte budgets with partial-based resume), added a precedence statement over domain-altitude
  capability specs, and neutralized media vocabulary in the provenance-event requirement;
  remaining storage-enforcement gaps are filed as Bead `data-processing-ts5`. The change is
  archived with the spec synced into the main specs, and the roadmap records the architectural
  pass complete.

### Changed

- **All adoption SQL now lives in StorageWrites** — the `adoption_items` read moved off the
  CatalogWriter facade into the persistence component (Bead `data-processing-v4i`); the facade
  method now delegates and no callers changed.

- **Single-family vocabularies and validators colocate with their record family modules** —
  acquisition, lookup, library (minus the cross-family origin-kind pair), and storage/adoption
  vocabulary-validator pairs moved from `records.common` into their family modules with the
  facade re-export surface unchanged (Bead `data-processing-ee0`); `records.common` now holds
  only cross-family primitives.

- **The roadmap's goal broadened** from a cross-platform media catalog to a source-aware gathering
  and provenance system with media as the first data family. The next milestone is the bounded
  provenance-kernel architectural pass (per-table mapping verification, an OpenSpec kernel
  capability spec, and cheap boundary re-homing absorbing the two ready persistence follow-ups);
  the reviewed-target workflow milestone follows it. Two principles were added: the durable
  database is the evidence layer with projections on top, and domain-neutral extraction requires a
  second consumer or a concrete workflow.
- **The media catalog plan is annotated** as the media-family domain plan under the kernel framing;
  its vocabulary remains authoritative for the media family.

## [2026-10-02]

### Added

- **The Gelbooru OpenSpec change is archived with specs synced** — the 10 delta requirements were
  merged into the main specs (new `gelbooru-metadata-adapter` capability spec with its seven
  requirements, one persistence-neutrality requirement into `media-catalog-core`, and transport-
  identity plus ephemeral-query-credential requirements into `remote-metadata-sync`), strict spec
  validation passes for all 14 capabilities, and the change moved to
  `openspec/changes/archive/2026-10-02-add-gelbooru-metadata-adapter/`.

- **Gelbooru DAPI continuations are fully scope-validated (task 3.4)** — listing continuations now
  carry every enumeration dimension — operation, listing target, query scope (unfiltered only, so a
  continuation claiming a tag query fails closed), sort (`id-desc`, the only pid-stable DAPI order),
  transport, direction (`forward`), page boundary (`pid`, `last_pid`, `limit`, and the last-seen
  post id for drift audit), and continuation/adapter/schema versions — and resume validates all of
  them before any network access. The continuation version bumped `gelbooru-pid-v1` → `gelbooru-pid-v2`
  so legacy unscoped checkpoints fail closed with a clear version error, the listing request
  identity/target embed the scope (`listing:<target>:id-desc:forward:<pid>:<limit>`), and boundary
  consistency requires `pid == last_pid + 1`. Thirteen new tests pin each dimension's rejection plus
  fail-safe handling of legacy request-target material; `gallery-dl`'s Gelbooru extractor (pid
  stepping and `sort:id`/`id:<N` ordering evidence) was used as the interaction reference.
- **The Gelbooru DAPI JSON adapter is implemented** — `GelbooruAdapter` renders explicit authenticated
  requests for single-post fetch (`id=`), tag metadata (`name=`), and bounded post listings (`pid`/`limit`),
  normalizes fixture-proven response shapes (list, dict, bare-array, missing-key empty, three error
  envelope forms) into provider-neutral `NormalizedItem` pages covering posts, accounts, uploader
  participants, unknown-category tags, media occurrences with original/sample/preview variants,
  and source references; `_gelbooru_timestamp` handles both ctime-like and `YYYY-MM-DD HH:MM:SS`
  timestamp formats observed in live captures.
- **Gelbooru DAPI adapter tests verify request shapes, typed outcomes, and normalization** — 27
  injected-transport tests pin exact rendered request parameters, the 100-entry page ceiling, status
  code-to-outcome mapping (401/403/404/429/5xx/error-envelope/malformed), response-first raw
  retention, continuation validation, listing continuation with pid increment, idempotent
  normalization against fixture data, zero media-host requests, and all three DAPI response shapes.
- **The Gelbooru anonymous HTML adapter is implemented** — `GelbooruHtmlAdapter` performs exactly one
  unauthenticated GET to the canonical post page with no login, cookies, or media requests;
  fail-closed parsing requires `<title>` and `<img id="image">` markers, detects challenge pages
  via missing tag-list and statistics, and normalizes fixture-proven fields (title, source, uploader,
  rating, score, declared hash, dimensions, tag-category classes, original/sample/preview references).
- **Gelbooru HTML adapter tests verify bounded parsing and typed outcomes** — 22 tests cover
  single-request behavior, canonical request identity, marker extraction, category preservation,
  no secondary requests, no media access, no credentials or cookies, and fail-closed handling of
  missing title, missing image, challenge pages, 404, 403, empty payloads, and non-UTF8 responses.
- **Gelbooru metadata flows through the shared remote-sync stack** — both adapters now expose the
  provider pacing floor for the bounded executor and emit score facts in the mapping form the page
  writer persists; HTML tag categories map onto the neutral vocabulary (`metadata` → `meta`), and
  a six-test synchronization suite drives real catalog persistence over injected transports to
  prove raw-first retention before normalization, atomic page commits with checkpoint/resume for
  `pid` listings, DAPI/HTML observations coexisting as separate transport-identified raw records
  under one reconciled post identity, challenge denial without normalized writes, and rollback
  that keeps the retained raw attempt when a page commit fails midway.
- **Gelbooru tag-category and attribution policy is proven in persistence** — four more
  synchronization tests pin uncategorized DAPI tags keeping their native spelling under neutral
  `unknown`, HTML categories carrying only the fixture-proven neutral values, the uploader
  participant staying distinct from artist/creator attribution (no attribution entities are
  invented), and metadata runs writing zero liked/bookmarked activity observations; the shared
  page writer's fallback for a post tag without a category changed from `general` to `unknown` so
  a provider that stays silent is never recorded as claiming the tag is general.
- **The Gelbooru current-projection and metadata-only policies are pinned** — a later HTML
  observation never erases DAPI-proven facts (original URL, declared MD5, dimensions, post
  status all survive omission), a later DAPI observation fills the gaps an HTML-only view
  lacked, a disagreeing rating resolves to the newer observation while both raw payloads keep
  the audit trail, and returned media URLs stay browseable metadata-only variants with declared
  MD5 as a provider assertion and zero asset or acquisition rows after synchronization.
- **The Gelbooru acceptance matrix reconciles all five real posts across transports** — five
  parametrized tests verify each captured post ID (12370900, 11605534, 10720246, 10791439,
  10791440) synchronizes through both DAPI and HTML, produces stable post reconciliation under
  a shared numeric identity, and retains independent observation histories; the three variation
  records each maintain distinct/pair semantics with two transport-identified raw observations
  per post.
- **Gelbooru privacy and network-isolation tests cover result objects and endpoint contact** —
  sync result objects, run metadata, and database rows are scanned for credential sentinels and
  contain no authenticated URLs; adapter-level tests prove only gelbooru.com is contacted with
  exactly one request per transport and no secondary media-host requests.
- **Gelbooru budget, resilience, and transport-mismatch tests use real catalog persistence** —
  budget exhaustion halts at the record boundary with raw retention but no committed page;
  database reopen and resume produces no duplicate posts; re-observation is idempotent while
  growing raw history; malformed DAPI responses produce typed `malformed_response` outcomes;
  transport mismatch is rejected before any network access.
- **Provider regression suites for Pixiv, Danbooru, AIBooru, and e621 pass** — existing
  adapter and metadata-sync test suites for all four providers confirm Gelbooru integration
  does not declare or trigger unrelated capabilities.
- **Disabled-by-default live smoke tests require explicit operator authorization** — one DAPI
  post and one HTML post smoke test are guarded by `GELBOORU_LIVE_SMOKE=acknowledged` and
  external credential environment variables, with hard request/body/record/time limits and
  assertions that no media host is contacted.

### Changed

- **Gelbooru schema audit timestamp corrected** — live captures use ctime-like format with timezone
  offset (`Wed Jul 30 10:16:34 -0500 2025`); the adapter normalizes to UTC ISO, and schema audit
  and adapter test expectations now match the actual normalized timestamps.

### Fixed

- **Scoped-continuation review: validation errors are never transient provider faults** — the
  shared request gate no longer wraps adapter `ValueError`s as `transient_provider`; local
  request-contract failures (incompatible continuation version or scope, malformed target, absent
  credentials) now propagate so the sync service records the run failed with the root cause in its
  diagnostic instead of masking it as a retryable provider fault. A stale pre-bump `gelbooru-pid-v1`
  checkpoint resume is pinned by a service-level test: permanent failure, truthful message, no
  transient classification. The DAPI post parser also now filters non-dict entries from wrapped
  `post` lists (matching the bare-array shape) so a garbage trailing entry can never crash
  continuation production with an untyped `AttributeError`. Two formerly untested scope branches
  (in-value continuation and adapter version material) gained rejection tests.
- **Gelbooru adapters harden typed failures after a three-angle review** — DAPI post records with
  missing or unparseable `created_at` now raise `malformed_response` instead of crashing with
  `KeyError`/`ValueError`; malformed listing continuation payloads are rejected with a clear
  `ValueError` before network access; oversized response bodies raise the new
  `response_too_large` outcome (matching the pinned fixture contract) in both DAPI and HTML
  transports; httpx transport exceptions are re-raised as `transient_provider` with credential
  values scrubbed from the message; the HTML challenge check now runs before the identity-marker
  checks so well-formed challenge pages yield `authorization_denied` instead of
  `malformed_response` while truncated markup without a title still fails as malformed; and HTML
  post items carry an explicit null `status` for shape consistency with DAPI observations. Nine
  new injected-transport tests pin these behaviors. Two review findings were verified as false
  alarms (the Source regex is bounded by the opening tag; the malformed fixture is valid JSON),
  and one — sample-versus-original dimensions — was already handled by preferring the `Size:`
  statistic.

## [2026-10-01]

### Added

- **The Gelbooru schema audit proves the neutral schema needs no migration** — a fixture-driven
  round-trip suite persists every proven Gelbooru fact (platform seed, posts with ratings and
  declared hashes, uploader participants, unknown-category tags with native numeric codes,
  transport-identified raw observations and remote runs) while exercising foreign-key,
  origin-immutability and vocabulary triggers, idempotent re-upserts with stable IDs, rollback
  cleanliness, and doctor checks; tag ambiguity stays recoverable through retained raw payloads.
- **The reviewed Gelbooru fixture contract is documented** — a provider contract record now covers
  observed request and response shapes, post/tag field types, envelope variants, page-number
  pagination semantics, tag-category evidence, media variants, status-to-outcome mapping, pacing
  and redaction decisions, and every unresolved provider assumption, split by provenance
  (observed, reference-corroborated, synthetic, deferred).
- **Gelbooru error and tag fixtures pin typed outcomes** — observed shapes (numeric-type tag
  records, count-zero not-found envelopes, anonymous 401 with empty body) plus
  documentation-derived synthetic 403/5xx/oversized/malformed envelopes cover every typed DAPI
  and HTML failure mode except rate limiting, which stays deferred until actually observed; the
  rate-limit gap is recorded in the fixture manifest.
- **Reviewed Gelbooru fixtures pin the documented post examples** — live credentialed DAPI and
  anonymous HTML captures of the five planned posts (including the text/clean variation pair and
  the distinct third image) are committed as redacted contract fixtures with derived expected
  summaries, stripped inline scripts and session token values, marker-region HTML reduction, and
  tests asserting the variation relationships from the example plan.
- **Gelbooru credential material is scrubbed by a shared redaction boundary** — DAPI credentials
  now join query parameters only through a single final-boundary helper, and a reusable scrubber
  removes credential values and credential-bearing URLs from transport exceptions and any durable
  record, diagnostic, or output surface, pinned by sentinel-based tests.
- **Focused compatibility tests pin catalog writer idempotency and errors** — repeat upserts across
  account, post, media, observation, link-observation, and asset writes now assert the
  inserted/existing/updated outcomes with stable row identifiers, and the exact texts of platform,
  discovery, observation, raw-observation, and remote-run validation errors are asserted through
  the facade.

### Changed

- **The roadmap tracks the active Gelbooru milestone** — the completed e621 verification handoff
  milestone is retired with e621 capabilities marked complete, and the current milestone now names
  the bounded Gelbooru metadata adapter together with its explicit live-capture authorization
  gate.
- **Discovery and core-catalog writes moved behind internal persistence components** — the three
  discovery run/link-observation methods and the seven account, post, participant, observation,
  relation, media-occurrence, and asset-link methods now live in
  `media_catalog.persistence.discovery.DiscoveryWrites` and `...catalog.CatalogWrites`, with
  `CatalogWriter` delegating identically on the caller's shared transaction.
- **Tag, attribution, and external-reference writes moved behind an internal persistence
  component** — tag, tag-alias, post metadata/pool/flag, attribution, and external reference/link
  write methods now live in `media_catalog.persistence.metadata.MetadataWrites` together with the
  attribution-name and reference-URL helpers only they use, delegated identically by
  `CatalogWriter`.
- **Remote synchronization writes moved behind an internal persistence component** — raw
  observation storage and the remote run, request, and checkpoint write methods now live in
  `media_catalog.persistence.remote.RemoteWrites`, delegated identically by `CatalogWriter` with
  transport-identity checks preserved.
- **Candidate-lookup and library-expansion writes moved behind internal persistence components** —
  the five lookup run/request/checkpoint/result methods and four library plan/probe/execution/post
  methods now live in `media_catalog.persistence.lookup.LookupWrites` and
  `...library.LibraryWrites`, with identical public signatures delegated by `CatalogWriter`; the
  platform-identity lookup became a shared support helper the facade and components both use.
- **Acquisition writes moved behind an internal persistence component** — the nine acquisition
  plan, run, run-item, attempt, partial, verification, and quarantine write methods now live in
  `media_catalog.persistence.acquisition.AcquisitionWrites` with identical public signatures
  delegated by `CatalogWriter` on the caller's shared transaction.
- **Managed-storage and adoption writes moved behind an internal persistence component** — the
  eight root, asset-location, occurrence-source, fingerprint, and adoption write methods now live
  in `media_catalog.persistence.storage.StorageWrites`, with `CatalogWriter` keeping identical
  public signatures as explicit delegations on the caller's shared transaction; the root-upsert
  compatibility alias is preserved.

## [2026-09-30]

### Added

- **Catalog persistence gains an internal shared-support package** — `media_catalog.persistence`
  now provides the connection, timestamp, inserted-id, and write-result helpers that extracted
  writer components will share; `writer.py` imports them while keeping its public surface
  unchanged, and a guard test forbids any component from committing, executing scripts, or
  opening its own connection.

### Changed

- **Catalog record types are organized into domain modules behind the existing import surface** —
  `media_catalog.records` is now a package with discovery, core catalog, remote-sync, metadata,
  storage/adoption, acquisition, candidate-lookup, and library-expansion families re-exported
  compatibly, so existing imports, constructors, validation, and public names are unchanged.
- **The persistence compatibility suite pins the record surface more completely** — characterization
  coverage now also locks record fields and defaults, frozen/slots behavior, annotation resolution,
  per-family validation, and defining module paths, alongside the existing constructor, name, and
  writer-signature digests and the cross-domain rollback test.
- **Agent instruction files corrected** — quality-gate examples in CLAUDE.md and AGENTS.md now
  reference the `media_catalog/records` package instead of the removed single-module path.

## [2026-08-13]

### Added

- **e621 metadata can be synchronized through the catalog** — added a native adapter for bounded
  post, artist, tag, alias, and artist-tag listing requests with descriptive identification,
  optional external Basic-auth credentials, conservative pacing, typed failures, raw-response
  provenance, and resumable ID-keyset pagination without requesting media bytes.
- **e621 provider facts have neutral queryable persistence** — added versioned storage for native
  tag identities and categories, aliases, attribution details, post scores and counts, flags, and
  pool observations while preserving uploader roles, artist attribution, and locally verified
  asset facts as distinct concepts.
- **The metadata CLI supports explicit e621 workflows** — added post, artist, tag, alias, and
  bounded listing commands with finite budgets, stable human and JSON output, checkpoint resume,
  credential privacy, and no implicit media acquisition.
- **e621 evidence can feed bounded lookup and library expansion** — added source-URL, external-ID,
  declared/verified-MD5, exact-name, and approved-alias strategies; stable artist-tag expansion
  with retained-count estimates, opaque `b<ID>` resume, target-scoped browsing, and no fuzzy search
  or automatic identity/authorship conclusions.
- **Selected e621 variants can enter verified acquisition** — added explicit original/sample/preview
  handoff from browse selectors, a bounded `static1`–`static9` host and redirect policy, original-only
  claim comparison, derivative claim separation, quarantine, and CAS reuse without metadata-triggered
  downloads.
- **The catalog guide documents e621 operations and boundaries** — added external credential and
  pacing guidance, dynamic category and alias provenance, privacy/troubleshooting notes, and the
  disabled-by-default live-smoke limitation; Gelbooru and cross-database alias mapping remain future
  work.

### Changed

- **Remote synchronization admits continuation pages before requesting them** — request, page,
  record, and time boundaries now stop unadmitted work before the next provider call, including
  tag and alias pages, while retaining committed checkpoints for safe restart.

## [2026-08-12]

### Added

- **Reviewed or explicitly selected artists can seed bounded library expansion** — added offline
  target resolution, ambiguity handling, Pixiv count probing, Pixiv and Danbooru-family metadata
  enumeration, durable resume lineage, and explicit expansion-to-post provenance without inferring
  identity from handles, names, tags, aliases, or uploaders.
- **Expansion results feed the existing media and acquisition workflow** — added redacted
  list/show inspection, incomplete-detail reporting, target-scoped occurrence browsing, and stable
  variant selectors while keeping metadata enumeration separate from detail hydration and media
  download.
- **The repository now has an evolving project roadmap** — documented the overall goal, working
  pipeline, completed capabilities, current state, next artist-library milestone, future provider
  and operations work, and later supervised similarity research without duplicating Beads tasks or
  the detailed architecture plan.
- **The catalog can perform bounded cross-platform candidate lookups** — added explicit plan, run, resume, list, and show workflows for provenance-rich Danbooru and AIBooru source-URL, platform-ID, hash, artist-name, and alias searches without treating results as identity or authorship proof.
- **Candidate lookups are durable, finite, and review-oriented** — added immutable limits, sanitized request attempts, retained raw observations, checkpoints, typed provider outcomes, result associations, and evidence integration with the existing manual match-review ledger.

### Changed

- **Python quality tooling now has a blocking type-check gate** — added ty as a development
  dependency with Python 3.13 and vendored-code boundaries, resolved the first-party diagnostic
  baseline, expanded Ruff with explicit formatting, comprehension, and absolute-import policy, and
  documented the applicable test, lint, format, and type-check commands for agents.
- **Managed asset code now has a cohesive package layout** — moved content-addressed storage mechanics, local-file adoption, integrity verification, and read-only inspection into `media_catalog.storage` while keeping remote downloads under the separate acquisition boundary.
- **Remote page execution now has a reusable bounded loop** — metadata synchronization and candidate lookup share request, retention, normalization, commit, continuation, and budget semantics without coupling provider adapters to catalog persistence.

## [2026-08-11]

### Added

- **Selected remote media can be acquired into verified managed storage** — added explicit planning and execution, provider-aware request policy, resumable bounded transfers, exact hashing, inspection, quarantine, CAS publication, occurrence linking, and durable run and attempt history.
- **Catalog media occurrences can be browsed without direct SQL** — added bounded read-only list and detail queries with platform, author, post, availability, and asset-link filters plus stable occurrence and variant selections for download planning.

### Changed

- **Declared provider metadata remains distinct from locally verified facts** — acquisition preserves both claims and their provenance, and media browsing reports eligibility and linked assets without exposing remote URLs, credentials, raw payloads, or private paths.

## [2026-08-10]

### Added

- **Existing local media can be adopted into a content-addressed store** — added safe offline planning and execution, descriptor-relative path handling, SHA-256 and MD5 verification, raster inspection, versioned perceptual hashes, atomic publication, exact deduplication, reconciliation, and durable per-file outcomes.
- **Pixiv and Danbooru-family metadata adapters provide bounded synchronization** — added Pixiv profile, artwork, listing, multi-page, tag, and Ugoira normalization together with Danbooru and AIBooru post, artist, uploader, tag, relation, source, hash, and pagination metadata.
- **Remote metadata runs preserve auditability without downloading images** — added strict request, page, post, and time budgets; resumable checkpoints; raw response provenance; typed failures; redacted fixtures; and disabled-by-default live smoke tests.

### Changed

- **Legacy X media paths are occurrence-level provenance rather than managed storage** — imported paths remain non-owning source references until their bytes pass the catalog-owned adoption and verification workflow.

## [2026-08-09]

### Added

- **Offline cross-platform discovery turns retained links into reviewable evidence** — added extraction and canonicalization for profile and post URLs, typed platform references, unresolved-link retention, account and post candidates, deterministic evidence scores, and append-only review history.
- **Confirmed matches have explicit conservative semantics** — added reversible identity membership and post relations while keeping account identity, post equivalence, authorship, work grouping, and image variation as separate claims.

### Changed

- **Discovery responsibilities are split behind the stable service facade** — scanning, candidate generation, queries, review, identity rebuilding, and manual post matching live in focused collaborators without changing CLI or result contracts.

### Fixed

- **URL aliases no longer replace semantic platform-reference associations** — normalized links and references use many-to-many persistence, identifier kinds distinguish stable IDs from handles, slugs, hashes, and opaque values, and mutable X handles cannot materialize identities by themselves.

## [2026-08-05]

### Added

- **A platform-neutral media catalog now complements the X-specific tool** — added a migration-managed SQLite model for platforms, accounts and snapshots, posts, observations, media occurrences, assets, raw records, and import provenance together with initialization, integrity, statistics, and search commands.
- **Existing X likes and xarchive bookmarks can be imported idempotently** — added immutable-source importers that preserve likes and bookmarks as distinct observations, retain unknown provider data, reconcile overlapping exports, and report inserted, updated, existing, skipped, and failed counts.
- **The customized xarchive utility is maintained in-tree** — incorporated the locally extended bookmark parser as repository-owned code for stable bookmark JSON production and integration.

## [2026-08-04]

### Added

- **Each repository tool has a dedicated usage guide** — added the documentation index and a detailed `x-likes` guide covering setup, archive import, enrichment, optional media downloads, hashing, output, and operational caveats.

## [2026-08-03]

### Changed

- **X enrichment retains more accurate saved account and post information** — expanded provider normalization and database updates while preserving unavailable records and improving repeated enrichment behavior.

## [2026-08-02]

### Added

- **The first local-first tool imports and enriches X likes** — added archive parsing, SQLite persistence, provider enrichment, optional image downloading, MD5, SHA-256 and perceptual hashing, CLI commands, and focused tests under `x_likes`.
