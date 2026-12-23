# D — Live catalog baseline (measured 2026-12-22)

> **Historical snapshot (2026-12-22, schema 54).** Preserved verbatim as the pre-remediation
> baseline. For current schema-61 state, see [README.md](README.md) and
> [completion-plan.md](completion-plan.md).

All numbers were measured read-only against `catalog-output/catalog.sqlite3`
(5.9 GB, schema 54) — every query was a SELECT/PRAGMA against the live file; the
catalog was not modified (append-only audit; the empty FTS tables and zero-row
ledgers reported below are the catalog's own state, not audit artifacts). Method:
`sqlite3.connect("file:...?mode=ro", uri=True)`, exact SQL recorded in the audit
session; where a number could not be derived in pure SQL (union-find derivations),
it is either measured via the catalog's own offline projection commands (timed,
read-only) or marked not-derived.

**Denominators.** "row" = table row; "entity" = `COUNT(DISTINCT <pk>)`; "post" =
unique `(platform_id, native_post_id)`; "occurrence" = one observed representation
row on a post; "asset" = unique `verified_sha256` (schema-enforced UNIQUE — asset rows
≡ distinct verified byte contents); "component" = read-time union-find work component
(`work_graph.py`), every post included, singletons included; "proposition" = one
match-candidate row.

## D.1 Population by platform

| platform | accounts | snapshots (rows) | posts | participants (rows) | occurrences | raw_obs | remote_runs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sankaku | 0 | 0 | 150,865 | 0 | 148,895 | 3,883 | 2,967 |
| gelbooru | 392 | 21,870 | 21,828 | 21,828 | 21,828 | 24,531 | 13 |
| danbooru | 1,346 | 20,116 | 21,575 | 19,773 | 17,799 | 25,497 | 1,146 |
| e621 | 563 | 3,003 | 3,553 | 3,019 | 3,019 | 24,873 | 137 |
| x | 2,238 | 5,321 | 3,191 | 3,147 | 3,441 | 3,528 | 3,610 |
| pixiv | 726 | 2,177 | 692 | 644 | 1,389 | 2,577 | 2,397 |
| pawchive | 2 | 4 | 4 | 4 | 35 | 5 | 5 |
| aibooru | 1 | 4 | 1 | 1 | 1 | 1,059 | 0 |
| e926 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| mastodon / safebooru / rule34 / sharkgone | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 / 168 | 0 |
| **total** | **5,269** | **52,496** | **201,710** | **48,417** | **196,408** | **89,270** | **10,276** |

Whole-catalog row total: **26,271,454 rows across 112 tables** (dominated by
`post_tag_observations` 11,999,620 and `post_tags` 10,855,590 over 162,771 distinct
tags; posts with ≥1 tag: 194,161 of 201,710).

Notes:
- **3,148 raw_observations (3.5%) carry no platform row** — all `object_kind=post`,
  `application/json`: the operator-seed import channel writes platform-less raw
  observations. Every per-platform raw-observation denominator silently misses them.
- Raw retention: 89,270 observations over **56,972 distinct payloads** (payload
  dedup); zero observations without a payload. Statuses retained honestly: 200 ×82,168,
  429 ×351, 404 ×53, 503 ×20, 403 ×2, NULL ×6,676 (import-channel rows).
- Occurrence availability: available 196,011; deleted 285; unavailable 112 (0.20% non-available).
- Attribution (artist entities) exist on **only 3 of 13 platforms**: danbooru 429,
  sankaku 207, e621 69 = **705**; names 3,156 (primary 719 / alias 2,437; every entity
  has ≥1 name — zero nameless entities); tag_links 695 (all `link_basis=name_inferred`);
  urls 7,900 (`url_kind` uniformly NULL — kind never classified); snapshots 719
  (exactly the entities with primary names).
- Participants: uploader 44,620 (boorus), author 3,791 (x+pixiv), creator 4 — the
  booru "uploader ≠ authorship" discipline holds in data. Sankaku has **zero accounts
  and zero participants** for 150,865 posts — its artist facts flow exclusively
  through attribution entities.

## D.2 Identity and attribution state

| measure | count | denominator |
| --- | ---: | --- |
| identities | 433 | entities (rows) |
| identity_accounts | 501 | 501 distinct accounts across 313 identities; every account in exactly one identity |
| identity_attribution_entities | 669 | 669 distinct entities across all 433 identities |
| membership mix | 313 both kinds / 120 entity-only / 0 account-only / 0 empty | |
| attribution candidates | 1,775 | pending 1,003 + confirmed 772 (`same_identity` only) |
| confirmed → membership | 772 confirmed | only 470 distinct `identity_attribution_entities.attribution_candidate_id` FKs — **Erratum (2026-12-23)**: verified via `catalog resolve report` that all 772/772 confirmed propositions have every endpoint in an identity (`confirmed_attribution_unmembered = 0`); see `completion-plan.md` P0.4 |
| account candidates | 552 | **all pending, all with evidence attached; account decisions table: 0 rows — never decided through any surface** |
| post candidates | 193,825 | pending `sourced_from` 193,636 + pending `same_work` 188 + confirmed `same_work` 1 |
| attribution decisions | 1,089 | 1,078 policy + 11 operator (operator decisions carry no provenance row by design, `discovery/review.py:43-44`) |
| handle binding decisions | 436 | 435 policy + 1 operator |
| pair-label decisions | 784 | labeling channel; 22 verdict reversals recorded |
| decision_provenance | 1,513 | **100% `decision_author='policy'`** (migration 0054 CHECK admits operator/policy; the policy engine writes provenance, operator clicks don't) |

**Policy rule reach** (decision_provenance by rule): R2 reciprocal link 438,
R1 declared-link alias 401, R7 current-profile reciprocal 243, R9 entity-portfolio 239,
R6 current-profile alias 156, R3 current-handle bind 36. R4 (historical window),
R5 (evidence-only by design), R8 (documented dormant) have **never fired live**.

**Evidence retained** (`match_evidence` 198,189 rows): by kind — official_link
196,083, temporal_window 764, alias_agreement 477, reciprocal_link 288,
artist_pair_lineage 272, declared_hash 206, lexical_name 67, verified_exact_hash 16,
provider_source_reference 7, shared_stable_external_id 5, same_artist_overlap 4.
By detector — link-discovery 196,083, resolution-policy 1,529, work-graph 272,
candidate-lookup 238, lexical-ladder 67.

## D.3 Works, relationships, collections

- `works` anchors: **45,831 posts anchored (22.7%) of 201,710** — gelbooru 100%,
  x 97.9%, e621 85%, danbooru 82.5%, **sankaku 0.04% (55 of 150,865), pixiv 0% (0 of
  692)**. The idempotent `materialize_works` pass has never been run to completion.
  Work kinds: single 45,689 / multi_page 142. `work_representations` 46,179 (348 works
  with >1 representation).
- **The typed `relationships` table holds exactly 1 row** (obs): work 3208
  `same_work` work 3210, reviewed/confirmed, 2026-11-04 — an operator pilot. The
  deterministic seeder (`relationships/seed.py` — same_bytes/thumbnail_of/reposted_from/
  parent_of) has **never been run**: zero seeded rows despite 1,135 occurrence→asset
  links and 20,848 provider-declared `post_relations` (parent_of 20,784, quote 62,
  reply 2) that could seed it.
- Work identity in practice rides on `pair_labels`: 19,558 rows (same 18,947 /
  different 443 / variant 167 / unsure 1), 18,797 auto ("identical md5" autoconfirm),
  761 decided, 22 reversals. These bind work components at read time; they are not
  materialized into `relationships`.
- Pools: `pool_observations` 433 (danbooru only), `pool_member_observations` 8,991,
  `post_pool_observations` 573 (danbooru 416 + e621 157). Series references: 4 platform
  references (`object_kind=series`), all unresolved. Commentary/notes observations:
  **0 rows** (tables implemented, never populated).

## D.4 Discovery, links, lookup

- Discovery runs: 14 total (2026-10-04 → 2026-12-21), all complete, 0 failed. Scanned
  counts: 6.4k (Oct–Nov, bookmark corpus) → 54.6k → 61.2k → 215,490 → 217,480 (Dec).
  Later passes re-scan ~215k subjects and observe only hundreds of new rows
  (idempotency works: run 14 observed 534 new of 217,480 scanned). Run 10 = 215,490
  scanned — matches the changelog claim exactly.
- External links 250,173: recognized 201,198 / unresolved 45,764 /
  redirect-required 3,210 / invalid 1. Link observations 218,719; account-level links
  1,374 (bio 402 / social 742 / website 230).
- Platform references 209,714: post stable-ids 206,088 (3,839 resolved to catalog
  posts), account references 3,621 (handles 2,740 + stable-ids 881; 969 resolved to
  catalog accounts). Post references are 98.2% unresolved by design — resolution
  happens lazily when a fetch lands the post.
- Artist leads 16,989 (danbooru 15,356 / e621 1,633; 89% active) from the local search
  indexes; lead origins 24,554; **promotions 253 (252 promoted, 1 failed)**.
  Index-assisted `discovery_index_hits`: **14 rows** — the local indexes' primary
  consumption is lead generation, not direct discovery.
- Candidate lookup: 77,333 runs (complete 77,125 / failed 135 / paused 71 / **running 2
  — stale since 2026-11-15**), 78,237 requests, 45,911 results, 993 checkpoints. By
  strategy: verified_md5 dominates (74,947 runs — crosscheck-driven), then
  source_post_url (1,412), declared_md5 (773), external_post_id (41),
  artist_exact_name (2 — the CLI surface for artist-name lookup is barely used).
- Crosscheck: 7 batches (2026-11-12 → 2026-11-23), 277,206 items — skipped 201,002
  (72.5%), matched 45,872, checked 30,222, failed 104, pending 6. All batches stopped
  on budget/interrupt; none completed its corpus.

## D.5 Remote and acquisition ledgers

- Remote runs 10,276 (complete 8,139 / failed 1,567 / paused 570) by operation:
  fetch_post 4,766, fetch_account 2,555, list_account_posts 1,459, fetch_attribution
  855, search_pools 381, check_existence 260. Honest terminal outcomes retained:
  success 8,074, unavailable 1,028, budget_exhausted 570 (569 page + 1 record),
  transient 353, rate-limited 175, local_persistence 39, malformed 17,
  auth-required 13, interrupted 3, denied 2, too-large 2. Origins: x_enrichment 3,610,
  lead promotions 257, library_expansion 7, reprocess 6, none (direct) 6,396.
- Failures concentrate: x fetch_account 735 + x fetch_post 434 (FxTwitter
  instability), pixiv fetch_post 203, sankaku attribution 131 (auth-gated artist
  records), sankaku list paused 560 (budget).
- Enumeration checkpoints 772: sankaku keyset 762, pixiv 9, x-timeline 1 — the live
  catalog's bulk (sankaku 150k posts) was enumerated through keyset scans.
- Media acquisition: 1,036 plans = 1,036 runs; 2,090 items — downloaded 1,136 (+
  6 exact-only), deferred/budget 443, policy-failure 429, authorization-denied 61,
  too-large 13, unavailable 1, timeout 1. Runs: complete 1,018 / partial 2 / failed 16;
  2.96 GB received (plus 0.32 GB failed-run bytes). Claim verification:
  4,389 checks — md5 949 matched, file_size 256 matched, mime 1,060 matched + **40
  mismatched (caught)**, width/height 1,036 matched + 6 not_comparable.
- **Assets: 1,074 = 1,074 distinct verified SHA-256 (byte dedup is total), all
  `storage_kind=managed`, all `verification_method=acquisition`**, phash on 1,068;
  sizes: <1MB 519, 1–10MB 503, 10–50MB 52; max 31 MB. Locations 1,075 (one asset with
  two managed locations), 2.94 GB total.
- **The adoption ledger (operator-held file intake) is empty: adoption_runs =
  attempts = items = 0.** The operator's local Grabber tree was hashed into
  `discovery_file_seeds` (24,160 seeds, every one with md5+sha256, from
  `/mnt/e/Grabber/...`) — the bytes were never adopted into CAS.

## D.6 Verified coverage (the key denominators)

- Occurrence→asset links (`occurrence_assets`): 1,135 rows, all
  `relationship=downloaded, verification_source=acquisition`, covering **1,084 distinct
  occurrences (0.55% of 196,408) and 1,074 assets**.
- Posts: 201,710 total; with ≥1 occurrence 195,315; **with verified bytes 1,083
  (0.54%)**. Per-platform file-verified posts: sankaku 680, danbooru 237, pixiv 93,
  x 41, e621 18, gelbooru 13, aibooru 1. Metadata-only: 187,451. The catalog is
  overwhelmingly a metadata catalog at the byte level.
- Cross-platform byte identity: **58 distinct verified MD5s span ≥2 platforms**
  (SQL-exact; one spans 4 platforms, one 3). The corpus report's own derivation —
  which additionally requires the copies to land in one union-find component — counts
  **42 byte-identical copy groups**; both numbers are live (the 2026-12-20 changelog
  snapshot of 5 has grown to 42 through continued harvesting).
- Measured offline derivations on the live catalog (timed, read-only):
  `corpus report` in 13s (byte-identical 42, cross-platform components 15, version
  components 16, multi-page works 1, identity pools 21 / 37,963 pairs);
  `library portfolio --identity 2` (butterchalk) in 3s: **493 components —
  file_verified 244 / metadata_only 100 / listed_without_occurrence 149, with 94
  acquisition-candidate references** (matches the changelog's claim of 493 and
  shows the harvest's effect: 3 → 244 verified since 2026-12-20);
  `artist-dossier identity:2` in 32s (full cross-platform view, works, labeled pairs,
  candidates, leads).

## D.7 Metadata completeness (measured)

- Occurrence fields are near-complete on the boorus (URL/mime/dimensions/declared
  md5 100% present; declared sha256 and duration uniformly NULL — not provided by
  those providers). **x occurrences lack mime/dimensions/declared hashes entirely**
  (3,441 rows); pixiv lacks declared hashes (1,389); e621 has 113 occurrences without
  remote_url; pawchive occurrences carry no metadata fields at all (35).
- Every account has ≥1 snapshot (0 snapshot-less accounts); every attribution entity
  has ≥1 name.

## D.8 Claim-vs-actual cross-checks

| Claim (dated) | Measured | Verdict |
| --- | --- | --- |
| identities ~430 (2026-12-20) | 433 | ✅ |
| R1 decisions 401 | 401 | ✅ exact |
| account memberships 501 | 501 across 313 identities | ✅ |
| sankaku 206 artists, tag-links 207 (2026-12-20) | 207 entities, 207 tag-links | ✅ |
| discovery run 10: 215,490 scanned, 0 failed | exact | ✅ |
| butterchalk portfolio 493 components (2026-12-21) | 493 (244/100/149 — verified grew 3→244) | ✅ |
| uploader involvement 44,622 rows (2026-12-21) | uploader rows 44,620 | ✅ (±2 bookkeeping) |
| corpus: 5 byte-identical copies (2026-12-20) | 42 now | ✅ consistent growth |
| pixiv detail batch 630/630 | 630 expansion posts, all details_required=1; pixiv fetch_post 726 complete / 203 failed | ◑ — 630 planned; 203 post-fetch failures mean some details were not fetched in the end |
| "loop three ... 183 policy decisions" (2026-12-19) | provenance rows exist across 6 rules, monotone with claims | ✅ no contradiction |

## D.9 Surprising findings (vs documentation/spec expectations)

1. **The live catalog's own browsing surfaces refuse it.** Every read/inspection
   command whose query layer receives a *path* fails instantly with "catalog exceeds
   the bounded read-only snapshot size" (512 MiB limit vs 5.9 GB): `media list/show`,
   `assets list/show/...`, `lookup runs/show`, `metadata runs/run-show`,
   `export plan/run`. The workhorse derivations that use the live connection
   (`corpus report` 13s, `portfolio` 3s, `as-of` 2s, `review queue` 76s,
   `artist-dossier` 32s) work. A full snapshot (measured) costs **64.9 s and 6.38 GB
   RSS** — feasible but never chosen by the CLI.
2. **The typed-relationship layer is a pilot** (1 row) and works anchoring is 22.7%
   complete — while the read-time union-find layer over ALL posts is what every real
   consumer uses. Two parallel work models exist; only one is populated.
3. **Account-candidate review has never happened** (552 evidence-carrying pending
   propositions, 0 decisions, no queue surface for them); all account memberships came
   from attribution-candidate confirmations and handle bindings.
4. **Search cannot reach most artist names, and running it on live is costly by
   design.** `catalog search` covers post text plus the author-role participant's
   handle/display name/bio (`database.py` `search` + `rebuild_search_index`), but not
   the attribution name/alias vocabulary (3,156 names over 705 entities) or tags — on
   this booru-heavy catalog (sankaku: zero participants; danbooru/gelbooru: uploaders
   only) most of the artist universe is attribution entities, invisible to search. The
   live FTS table is empty (0 rows measured) and the fts5 path rebuilds the whole index
   inside every query (DELETE + re-INSERT of all posts) — the audit therefore did not
   execute `catalog search` against the live catalog (it would have mutated the derived
   index); the fixture run confirmed search works on imported post text.
5. **~~302 confirmed propositions are not identity members~~ (Erratum 2026-12-23)** —
   the 302 figure counted distinct `identity_attribution_entities.attribution_candidate_id`
   FKs (470 of 772); verified via `catalog resolve report` that 772/772 confirmed
   propositions have every endpoint in an identity (`0` unmembered).
6. Backup capability is complete and tested, but **the newest backup is 2026-11-14
   (23 MB) — the catalog has since grown 280× with five weeks of unbacked-up decisions**.
7. The import/lookup channels are healthy, but `x.com` URLs are not resolvable by
   `fetch`/`discover` (X content enters only via archive import or the timeline
   channel), and `lookup run --provider` omits sankaku despite the sankaku lookup
   adapter existing (148 sankaku lookup runs were driven by other lanes).
8. Every cheap dated claim in the changelog that could be re-measured held exactly
   (D.8) — the operator's completion reporting is trustworthy as claims go; the gaps
   below are real but were never claimed otherwise.
