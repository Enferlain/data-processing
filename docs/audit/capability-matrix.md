# A — Master capability matrix

Status vocabulary: **Complete** · **Operational with limitations** ·
**Partially implemented** · **Implemented but disconnected** · **Implemented but
unvalidated** · **Missing** · **Deferred by design** · **Unknown**. Every live
number is measured (see [live-baseline.md](live-baseline.md)); source claims are
cited by file. A machine-readable companion is [capability-matrix.json](capability-matrix.json).

## Area 1 — Data acquisition

| # | capability | status | one-line assessment |
| --- | --- | --- | --- |
| 1.1 | Import existing collections (archives, likes DBs, folders) | Operational | xarchive proven at scale (3,147 events); x-likes-db + folder ingest implemented, test-pinned, unused live; idempotent with source provenance |
| 1.2 | Accept items not already recorded | Operational with limitations | `seed create` + bare-file discovery proven (24,160 hashed local files live); seed URL must resolve to a supported platform post |
| 1.3 | Individual retrieval (post/account/artist/tag metadata) | Operational | 35 `metadata` subcommands + `fetch`; 10,276 live remote runs with honest outcomes |
| 1.4 | Enumerate portfolios | Operational with limitations | sankaku keyset at scale (762 checkpoints, 150k posts), pixiv, X timelines; offline `_pixiv_estimate()` now reads HTTP 200 `pixiv-app-v1` `profile.total_illusts` (live `account:4495` → `count: 338`; 7 historical executed plans stay immutable) |
| 1.5 | Discover additional posts/refs/sources | Operational | 14 discovery passes (217k scanned), artist leads → 252 promotions, pool search, link discovery at 250k links |
| 1.6 | Acquire original media + variants | Operational | 1,036 runs / 1,142 downloaded; role-named variants; claim verification caught 40 mime mismatches; byte dedup total |
| 1.7 | Provider coverage & auth | Operational with limitations | 9 live providers + 4 registered-unused; `sankaku` admitted to `lookup` CLI & `LOOKUP_PROVIDERS`; `x.com` single-post retrieval wired via `adapters/x/` (`FETCHABLE_PLATFORMS = RESOLVED_PLATFORMS`, live-verified); `mastodon` corrected as grammar-only; `safebooru`/`rule34` retrieval-capable, untested live; Sankaku refresh follow-up documented in [provider-matrix.md](provider-matrix.md#b4-dedicated-follow-up--sankaku-signed-url--refresh-strategy-p47) |
| 1.8 | Pagination, continuation, retry, interruption | Operational | versioned continuations, provider-namespaced checkpoints, per-item containment, occurrence-level cooldowns, budget-pause/resume; `remote-reconcile` covers both `remote_runs` and `candidate_lookup_runs` (2 stale runs reconciled 2026-12-23; 0 running) |
| 1.9 | Bulk vs selective acquisition | Operational | crosscheck batches (7), `download-fresh` identity scoping, known-md5 skip, budgets |
| 1.10 | Reuse retained data | Operational | re-runs idempotent (discovery run 14: 534 new of 217k), checkpoints resume, reprocess replay |
| 1.11 | Detect incomplete/outdated metadata | **Operational** | `catalog holdings [--since DATE] [--platform KEY]` reports coverage classes (`file_verified`, `local_pickup_present`, `declared_md5_verified_elsewhere`, `metadata_only`, `listed_without_occurrence`), unanchored works, unmatched seeds, pickup staleness, and changes since `DATE` (`2.224 s` live) |

Key evidence: `remote_runs` distributions (D.5); acquisition ledgers; `adoption_*` = 0
rows; `library_expansion_plans` (7, pixiv only, estimates unknown).

## Area 2 — Data organization

| # | capability | status | one-line assessment |
| --- | --- | --- | --- |
| 2.1 | Represent sources/accounts/artists/posts/works/assets/occurrences/tags | Complete | 112 tables, 26.3M rows; every entity populated and readable |
| 2.2 | Stable identifiers & namespaces | Complete | platform:native everywhere; handle vs stable-id references distinguished; provider-namespaced continuations |
| 2.3 | Normalize across sources, retain provider-native detail | Operational | neutral `NormalizedItem` shapes + verbatim raw payloads (56,972) + typed observation tables (metadata 210k, flags 101k, tags 12M) |
| 2.4 | Duplicate prevention & cross-channel convergence | Operational | recency-guarded upserts; bookmark↔timeline convergence test; assets: 1,074 rows = 1,074 unique hashes |
| 2.5 | Content-addressed storage & byte dedup | Complete | CAS 2.94 GB managed; verification claims checked at publication; one asset two locations, zero duplicates |
| 2.6 | Metadata completeness & enrichment | Partially implemented | booru occurrences complete; x occurrences lack mime/dims/hashes (3,441); enrichment passes exist for x/pixiv/sankaku; no completeness surface |
| 2.7 | Historical observations, updates, deletions | Complete | 52,496 snapshots; append-only `post_revisions`/`media_occurrence_revisions`/`occurrence_source_revisions` + chronological `*_revision_observations` (schemas 57–58, 61); unified keep-latest live rows, out-of-order replay coalescing, `A → B → A` latest-observation ordering, `occurrence_asset_revisions`, tombstone revisions; `location_checks` (47,047 `local_pickup` rows + `managed_cas`/`remote_*`/`api_refresh` writers wired in `publication.py`, `service.py`, `adoption.py`, `remote_sync/persistence.py`) |
| 2.8 | Search indexes & external datasets | Operational | 4 lookup-v1 indexes registered (e621×2, danbooru×2); 16,989 leads consumed; `discovery_index_hits` channel nearly unused (14); incremental FTS5 (`post_search`, `attribution_search`, `tag_search`) populated and trigger-maintained as of 2026-12-23 |
| 2.9 | Works & representations layer | **Complete** | **195,315/195,315 (100%)** posts with occurrences anchored as of 2026-12-23 (`149,484` created + `45,831` existing, `150,229` representations linked); ongoing consistency hooked in `CatalogWrites.upsert_media()` |
| 2.10 | Utilization of retained layers | Operational with limitations | identity chain, `pools`, `post_relations`, `attribution_urls.url_kind` (7,900 classified, 0 NULL), `location_checks`, and source revisions consumed in dossier/holdings; commentary/notes tables remain 0 rows |

## Area 3 — Cross-referencing and matching (deterministic)

| # | mechanism | generates | decides | downstream | live volume | status |
| --- | --- | --- | --- | --- | --- | --- |
| 3.1 | Exact hashes (declared/verified) | candidates via lookup | as evidence | known-md5 harvest skip, W5 lookup | 75,607+75,603 crosscheck items; 206 declared_hash + 16 verified_exact evidence | Operational |
| 3.2 | Source URLs | link observations → candidates | R1/R2 | resolution, dossier | 196,083 official_link evidence; 839 R1/R2 decisions | Operational |
| 3.3 | Stable IDs | references + candidates | R3 bindings; e621 artist-id bridge | identity membership | 881 stable-id refs; 36 R3 decisions | Operational |
| 3.4 | Names/aliases (lexical ladder, artist_exact_name) | leads + candidates | R1/R6/R7 | dossier, promotion | 67 lexical evidence; 2 live name lookups; 15,356+1,633 leads | Operational with limitations |
| 3.5 | Explicit/reciprocal links | candidates | R1/R2/R7 | resolution | 288 reciprocal evidence | Operational |
| 3.6 | Handle/profile claims | bindings | R3/R6/R7 | identity accounts | 436 binding decisions; 764 temporal_window evidence | Operational |
| 3.7 | Shared works/attribution | candidates | R9 | portfolio, harvest scoping | 272 lineage evidence; 239 R9 decisions | Operational |
| 3.8 | Byte-identical autoconfirm | pair labels (same) | auto (calibrated) | work components | 18,797 auto labels; 22 reversals | Operational |
| 3.9 | Cross-DB lookup, recorded + unrecorded | lookup results → candidates | evidence attach | review, resolution | 45,911 results; 24,160 file seeds | Operational with limitations |
| 3.10 | Collected-but-unused evidence | — | dossier & holdings | `post_relations` 20,848; pools 433/8,991; url_kind 7,900 classified; commentary/notes 0 | **Operational with limitations** |

**Verdict**: the deterministic matching core is genuinely operational — 1,513
policy decisions across 6 rules, zero manual bindings, every decision provenance-recorded.
Gaps are integration gaps (3.10), not mechanism gaps.

## Area 4 — Relationships

| # | capability | status | one-line assessment |
| --- | --- | --- | --- |
| 4.1 | Schema (typed, epistemic, reviewable, append-only) | Complete | migration 0015 + triggers; canonical orientation |
| 4.2 | Materialized relationship graph | **Operational** | **20,850** rows live (`20,784` `parent_of`, `65` `same_bytes`, `1` `same_work`) as of 2026-12-23; ongoing sync hooked in `publication.py`, `adoption.py`, `remote_sync/persistence.py`, and `discovery/review.py` |
| 4.3 | Read-time work components | Operational | union-find over all posts; consumed by portfolio/corpus/labeling/harvest |
| 4.4 | Pair-label channel | Operational | 19,558 labels carry work identity; review queue + UI |
| 4.5 | Artists↔accounts / artists↔works / accounts↔posts | Operational | identities (433/501/669), attribution (tag links), participants with role discipline |
| 4.6 | Identical files across sources | Operational | 58 md5 groups → 42 copy components AND **65** materialized `same_bytes` relationships (maintained incrementally on `link_asset`) |
| 4.7 | Originals/samples/thumbnails & provider-declared versions | Operational with limitations | variant roles retained (e621 role-named); `parent_of` 20,784 materialized & surfaced in dossier; pools enriched (`member_count=None` when unbacked) |
| 4.8 | Historical aliases/account changes | Operational with limitations | snapshot history + R4 evidence materialized; **R4 has never fired**; conflicts table 0 rows |
| 4.9 | Downstream consumption of confirmed relationships | Operational with limitations | portfolio/corpus consume components + labels; dossier consumes `relationships` (`same_bytes`, `same_work` disagreements, `parent_of`); `exports/works.py` fixed to include `'downloaded'`/`'reference'` assets (was `'exact_bytes'` only) |

## Area 5 — Verification, provenance, integrity

| # | capability | status | one-line assessment |
| --- | --- | --- | --- |
| 5.1 | Raw observation preservation | Complete | 89,270 observations / 56,972 payloads; append-only triggers (migrations 0012/0013, 32 triggers); honest failure statuses |
| 5.2 | Declared/observed/inferred/verified separation | Operational | vocabulary-enforced (records), epistemic statuses, review states |
| 5.3 | File verification & integrity | Operational | publication-time claim comparison (4,389 checks, 40 catches); CAS inspection; `asset_fingerprints` 3,216 |
| 5.4 | Conflicting observations | Partially implemented | disagreements projection implemented; identity-conflict table 0 live rows |
| 5.5 | Temporal validity | Operational | five timestamp kinds; as-of/change/timeline proven live |
| 5.6 | Decision history & reversibility | Operational | append-only decisions + provenance; pair-label reversals (22), handle release, plus `catalog identity undo` (latest active decision guard) and atomic `catalog identity split` |
| 5.7 | Repair/replay/reprocess | Operational | reprocess (6 runs), historical repair scripts, remote-reconcile |
| 5.8 | Backups & restoration | Operational | verified schema-61 backup `20261223T145110Z.sqlite3` (6.12 GiB compacted, SHA-256 `944f7498...`, 2026-12-23) plus schema-60 `20261223T111150Z.sqlite3` and pre-migration schema-54 `20261223T085337Z.sqlite3`; `restore_catalog` uses zero-copy read + `shutil.copyfile`; `doctor` reports non-failing lag/age warnings (default retention schedule still open) |
| 5.9 | Storage consistency checking | Implemented but unvalidated live | verification surface implemented + tested; no recorded live run; adoption path unused |
| 5.10 | Conventions vs enforced contracts | Operational with limitations | enforced: triggers, CHECKs, digest UNIQUEs; conventions: digest formats, monotonicity, directionality, lazy-import placement, single-writer assumption (details: maintainability findings) |

## Area 6 — Automation and workflow integration

| # | finding | status |
| --- | --- | --- |
| 6.1 | Intent-driven workflow drivers (`catalog workflow archive|file|url|hash|subject|expand|review`) compose existing services in-process: `--auto` fixed, `file` scopes linking by `session_id`, `url` preserves `"partial"`, `hash` searches revisions/fingerprints/index hits with latest-status `local_pickup_present`, `subject` reports identity-scoped portfolio + candidates, `expand` adds `--live`/`--resume-from`, `review` surfaces paused/failed runs and deferred steps | **Operational** |
| 6.2 | Browsing/inspection surfaces execute on live 6.38 GiB schema-61 catalog via zero-copy transactional `mode=ro` (`open_read_only_query` / `read_connection`; `immutable=True` strictly opt-in for verified offline backups) — `media list` 0.48 s, `search` 0.58 s, `hash` 0.56–0.64 s, `holdings` 2.72 s, `expand` 2.83 s, `subject` 7.38 s, `review` 76.69 s | **Operational** |
| 6.3 | Account-candidate automated resolution (`R10_official_account_link`) hardened (unavailable-target guard + profile/self-link/rejection/conflict guards), stratified-validated (`528` audited; `cid=507` returned to `pending` via append-only undo decision `529`, preserving `505`/provenance `2018` and detaching unavailable `pixiv:9153585` from `identity:224`; `25` pending account refs remain) | **Operational with limitations** |
| 6.4 | Offline Pixiv expansion estimates read HTTP 200 `pixiv-app-v1` `profile.total_illusts` (live `account:4495` → `count: 338`, `executable: true`; 7 historical executed plans stay immutable) | **Operational** |
| 6.5 | Name/alias/tag search coverage | **Operational** | FTS5 tables (`post_search`, `attribution_search`, `tag_search`) maintained by `rowid`-keyed incremental triggers; zero per-query rebuild; live `search butterchalk` runs read-only in 0.546 s / 57.7 MiB RSS finding attribution artists, tags, and linked posts |
| 6.6 | Interruption recovery strong on bounded paths AND chunked `discover-links` (`0060_discovery_run_checkpoints.sql`, keyset pagination, per-batch commits, concurrency guards, exact `max_batches` cutoff) | **Operational** |

Details and per-workflow traces: [workflow-assessment.md](workflow-assessment.md).

## Area 7 — Practical usability

| # | capability | status | one-line assessment |
| --- | --- | --- | --- |
| 7.1 | Search by id/name/alias/tag/URL/hash | Operational with limitations | URL resolve ✅; posts, author snapshots, attribution names/aliases, and tags all searchable via incremental FTS5 (`0.47–0.55 s` live, read-only, zero sidecars); hash search works via `assets list --sha256` |
| 7.2 | Browse artists/accounts/posts/occurrences/works | Operational | dossier, portfolio, occurrence/asset/run browsing, `observations` (0.515 s), and `raw list|show` (0.46–0.49 s, redacted/bounded) all execute live with zero sidecars |
| 7.3 | Inspect provenance/evidence | Operational | `match-show`, `as-of`, `timeline`, `dossier`, `resolve report` (0.657 s live), and `raw list|show` (redacted, size-bounded) all execute read-only live |
| 7.4 | View holdings & missing content | **Operational** | per-identity portfolio coverage + catalog-wide `catalog holdings [--since DATE] [--platform KEY]` (`2.224 s` live) |
| 7.5 | Select works/representations for acquisition | Operational with limitations | plan preview + scoping work; scoping needs internal identity IDs |
| 7.6 | Organize personal collections/imported preferences | Operational with limitations | likes/bookmarks retained as evidence with provenance; `catalog observations` provides paginated collection browsing with provenance (0.515 s live) |
| 7.7 | Review ambiguous cases & correct errors | Operational with limitations | queue + localhost UI work (76 s live); account queue missing; corrections append-only (22 reversals proven) |
| 7.8 | Export useful structured datasets | Operational | `export plan` and `export run` execute live on 6.38 GiB schema-61 catalog with full spec/selection digests; `works` export fixed to surface `'downloaded'`/`'reference'` assets (verified live `work_id=99` → `4f69664c2e27...`) |
| 7.9 | Surfaces | Partially implemented | CLI (45 commands) + localhost review UI; no general web UI (deferred by design) |

## Area 8 — Maintainability and architecture

| # | finding | status |
| --- | --- | --- |
| 8.1 | Package boundaries & README accuracy | Operational with limitations (2 README dependency omissions; residuals catalogued) |
| 8.2 | Dependency direction: 2 documented cycles; `tests/test_import_order.py` guards 27 smoke imports + 8 documented lazy edges in isolated subprocesses | **Operational** |
| 8.3 | Residual duplication: zero-copy `read_connection` consolidation done (3 duplicate open-rule copies removed) and `_IMAGE_MEDIA_SQL` hoisted to `persistence/support.py` | Complete (Phase 1 scope) |
| 8.4 | Terminology: vocabulary centralized; 2 dormant credential resolvers explicitly documented contract-only (`remote_sync/credentials.py`, `acquisition/policies.py`) | **Operational** |
| 8.5 | Legacy/compat surfaces | Complete (all intentional, documented, fail-closed) |
| 8.6 | Tests: flat 144 files, offline-by-default, env-gated live, 4 subsystem-sliced docs | Complete (per-file helper duplication deferred, documented) |
| 8.7 | Docs accuracy | Operational with limitations (link-checked; archive overstatement found) |
| 8.8 | Performance/scaling: transactional zero-copy `mode=ro` read path + no per-item snapshots (0.94 ms/item live) + migrations `0055`–`0061` (+20.34 MiB partial case-insensitive hash indexes & `occurrence_asset_revisions`) + incremental FTS5 + chunked `discover-links` + O(N + M) `holdings` (`2.72 s` live) + `locations/` subpackage split; remaining: backup retention schedule and Sankaku batched refresh follow-up | Operational with limitations |
| 8.9 | Operational complexity: operator-driven loops; interruption recovery uneven | Operational with limitations |

## Matrix-level conclusions (updated 2026-12-23, schema 61)

1. **Phases 0–6 foundational work completed**: verified schema-60 backup
   (`20261223T111150Z.sqlite3`, 6.10 GiB compacted, SHA-256 verified), stale
   lookup runs reconciled, `doctor` green (zero FK violations, 12/12 adapters,
   zero stray sidecars), zero-copy read-only access, incremental FTS5 search,
   100% anchored `works` (`195,315/195,315`) + ongoing consistency hooks,
   `20,850` materialized `relationships`, append-only source revisions &
   chronological observations (`A → B → A`, schemas 57–58), transient
   `location_checks` (`47,047` linked sightings, 0 source roots registered,
   0 bytes copied), `R10` applied live (`528/528`, `865` identities, `0`
   conflicts), `identity undo|split`, `sankaku` lookup CLI, `x.com` URL
   resolution, offline Pixiv estimates, chunked resumable `discover-links`,
   `catalog holdings` (`2.224 s`), 7 intent-driven `catalog workflow` drivers,
   import-order guards, and contract-only credential documentation.
2. **Remaining intentional follow-ups (explicitly open)**:
   - `P0.5`: default backup retention schedule (`backup --keep` remains explicit).
   - `P4.7`: Sankaku batched/TTL-bounded refresh & retrieval strategy (148,895
     occurrences with signed URLs).
   - Optional backfill of the 3,148 historical NULL-platform `raw_observations`
     (`3,147` `xarchive` → `x`, `1` `operator_seed` → `e926`; writers fixed).
   - Account-candidate interactive review lane (`24` unresolved refs pending).
   - Commentary/notes tables (0 live rows), `mastodon` adapter (grammar-only),
     live smoke captures for `safebooru`/`rule34`.
