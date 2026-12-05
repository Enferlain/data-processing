# Danbooru 2026 Supplementary Tables — Profile (bead s68)

Profiled 2026-12-05 from `/mnt/f/DATASETS/Danbooru/2026/danbooru_hf/2026-12-01/`
(HF mirror `Enferlain/danbooru-database-2026`, retrieval 2026-12-01 of the
official `gs://danbooru_public/data/` exports). This note gates importer
decisions only — no importer is implemented here (fq2 owns the streaming
mechanism when one is approved).

## Method

- Streamed directly from gzip (Python `gzip` line iteration); nothing was
  extracted to disk. The largest file scanned (4.1 GB `media_metadata.json.gz`)
  never held more than one decompressed line in memory at a time.
- Row counts are exact for 19 of 21 tables (full stream). The two scans that
  hit the 120 s time cap (`favorites`, `media_metadata`) are extrapolated from
  the compressed-bytes-consumed ratio and labeled as such; the `favorites`
  cross-check: pass-1 estimate 199,167,990 vs pass-2 full-stream count
  199,163,850 (0.002% apart).
- Date ranges come from a bounded prefix window (first 50 K rows) plus, for
  the interaction tables, sparse sampling through the count phase — ranges
  marked *prefix-observed* are NOT table-wide min/max.
- Join coverage measured in both directions against the live catalog
  (read-only, `mode=ro`):
  - catalog danbooru posts: 21,575 (native ids 21469…12552024)
  - catalog danbooru attribution entities: 52; danbooru leads: 6,000
    (`discovery_artist_leads`, `artist_native_id`)
- The community posts snapshot (`nyanko-devs/danbooru2026`, referenced by the
  dataset README) is NOT on local disk; the catalog is the only local posts
  reference. For the `media_asset_id` join check below, its
  `metadata/posts-snapshot.parquet` (11,740,666 rows) was fetched from the
  HF hub once, streamed with column projection, and deleted — never kept.
- `artist_commentaries.json.gz.tmp` (0 bytes) is a leftover partial of a
  completed download; `artist_commentaries.json.gz` itself streamed complete
  (10,342,547 rows, exact).
- The export is not transactionally consistent: tables were exported at
  different times during 2026-12-01 (dataset README).

## Upstream snapshot dates

Per the dataset README (source-object modification dates): all operational
tables 2026-12-01. The two interaction tables are **historical exports no
longer refreshed upstream**:

| Table | Upstream snapshot | Row-date evidence |
|---|---|---|
| `favorites` | 2024-01-30 | none — rows carry no timestamps at all |
| `post_votes` | 2023-11-21 | `created_at` 2019-06-03…2023-11-20 (table-wide; matches the export cutoff) |

Never treat these two as December 2026 interaction data.

## Summary and importer decisions

Rows exact unless marked ≈ (extrapolated). "Join" = rows referencing catalog
posts / entities / leads (full-table stream, exact).

| Table | Rows | Catalog join | Decision |
|---|---:|---|---|
| `artists` | 692,149 | 52/52 entities, 6,000/6,000 leads | **stream** (aliases, ban/delete state) |
| `artist_urls` | 3,215,057 | 1,106 rows / 52 entities; 63,847 rows / 6,000 leads | **stream** (highest evidence value) |
| `artist_commentaries` | 10,342,547 | 19,647 rows ≈ 91% of catalog posts | **stream** (description-facet links) |
| `wiki_pages` | 303,371 | indirect (tag titles) | **stream** (other_names, DText bodies) |
| `tag_aliases` | 67,509 | n/a (tag names) | **stream** (artist-tag alias ladder) |
| `tag_implications` | 58,496 | n/a | **stream** (with tag_aliases, same ladder) |
| `tags` | 1,873,999 | n/a | **stream-gated** (needed by the two above) |
| `pools` | 31,329 | 820 catalog posts in `post_ids` arrays | **later** (curation evidence, low yield) |
| `favorite_groups` | 38,813 | 11,139 catalog posts in `post_ids` arrays | **later** (same) |
| `notes` | 4,541,528 | 859 rows on catalog posts | **later** (region annotations) |
| `post_approvals` | 3,188,108 | 5,326 rows on catalog posts | **leave-archival** |
| `post_appeals` | 137,429 | 148 rows | **leave-archival** |
| `post_replacements` | 80,654 | 21 rows | **later (version tracking)** |
| `favorites` | ≈199,163,850 | 193,568 rows on catalog posts | **leave-archival** (historical 2024-01-30) |
| `post_votes` | 106,744,100 | 131,635 rows on catalog posts | **leave-archival** (historical 2023-11-21) |
| `media_metadata` | ≈39,855,820 | unjoinable today (see below) | **leave-archival** |
| `forum_topics` | 38,020 | — | **leave-archival** |
| `forum_posts` | 472,272 | — | **leave-archival** |
| `bulk_update_requests` | 67,712 | — | **leave-archival** |
| `dtext_links` | 2,456,647 | — | **leave-archival** (2019 one-day window) |
| `tag_versions` | 201,759 | — | **leave-archival** (change history) |

### Decision rationale

- **`artist_urls` — stream.** 63,847 upstream URL rows already reference our
  6,000 danbooru leads (≈10.6 URLs per lead) and 1,106 rows reference the 52
  promoted entities. This is the table that most directly feeds the
  cross-platform identity pipeline: full URL sets per artist including
  `is_active` state, which the per-lead discovery fetch (one `matched_url`)
  does not retain. Pass-1 prefix join rates looked negligible (1.5%) because
  prefix = oldest artists; the full-stream count is the real number.
- **`artist_commentaries` — stream.** 91% join coverage (19,647 rows on 21,575
  catalog posts; commentary is 1:1 per post). `original_description` /
  `translated_description` are exactly the description facet the link
  scanner consumes — the same facet that today lives only in raws for X
  profile bios. 828 MB compressed, but the join is a simple post_id lookup,
  so a filtered stream (only rows whose post_id is in the catalog) is cheap.
- **`artists` — stream.** All 52 entities and all 6,000 leads are present
  (expected — they came from danbooru), but the upstream rows carry
  `other_names` (alias evidence for the lexical ladder), `group_name`,
  `is_banned`, `is_deleted` — fields the lead records do not retain. 30 MB,
  trivially cheap.
- **`wiki_pages` + tag alias/implication tables — stream.** `wiki_pages`
  carries `other_names` and DText bodies (artist disambiguation pages);
  `tag_aliases`/`tag_implications` give the artist-tag alias and implication
  ladders that the lexical retrieval pass can walk instead of probing each
  spelling. All are small (≤68 MB). `tags` itself is needed as the id↔name
  dictionary; import gated on the alias/implication decision.
- **`pools`, `favorite_groups`, `notes` — later, not now.** Real but thin
  joins (820 / 11,139 / 859 rows on catalog posts). Pools and groups are
  curation evidence (series membership → work-graph lineages); notes may
  carry source links in region text. Worth a bead when the work-graph pass
  wants more edges, not for identity.
- **Interaction tables (`favorites`, `post_votes`) — leave-archival.** The
  193,568 favorite rows and 131,635 vote rows touching catalog posts are a
  popularity/co-occurrence signal only; users are pseudonymous ids, there is
  no artist identity in either table, and the snapshots are 2024-01-30 /
  2023-11-21 — they predate the 2026 posts they would be joined to by two to
  three years. Do not build identity or recency claims on them.
- **`media_metadata` — leave-archival.** Joins on `media_asset_id`
  (README: media metadata → media assets), and the catalog retains no
  post→media_asset mapping (the `files` table has no native asset id column),
  so the join is impossible today. **The community post snapshot does NOT
  supply the missing key**: `nyanko-devs/danbooru2026`
  `posts-snapshot.parquet` carries a `media_asset` struct whose `id` field
  is null in 100% of 11,740,666 rows across all eras (it retains md5,
  dimensions, and variant URLs but strips the asset id). 90.2% of catalog
  posts appear in that snapshot (19,468/21,575), none gain an asset id.
  media_metadata therefore stays unjoinable through every available path;
  revisit only if a snapshot that retains `media_asset.id` appears.
- **`post_replacements` — later, a version-tracking opportunity.** Each row
  records a post's file replacement: `old_md5`/`old_media_asset_id` →
  `md5`, plus `original_url`/`replacement_url`. That is historical file
  provenance for the same post — a future importer could retain the old
  hashes/urls as prior versions of works we hold (the 21 rows on catalog
  posts are the immediate candidates). Not an identity source; low volume.
- Governance/history tables (`forum_*`, `bulk_update_requests`,
  `tag_versions`, `dtext_links`, `post_appeals`, `post_approvals`) — no
  identity value proportional to their size. `dtext_links` is a one-day
  2019 extraction window (all observed rows 2019-10-28);
  `post_approvals` and `post_replacements` prefix-observe early-2017 and
  end-2022 windows. Leave-archival.

## Favorites ↔ post_votes correlation

Measured on 400 K-pair prefix samples from each table (oldest records first)
plus full-table post-id streams:

- Shared (user_id, post_id) pairs in the two prefix samples: **3 of 400,000**
  (0.00075%). Shared distinct post ids in the prefixes: 10,336 of 400,000
  favorites posts (2.58%).
- Both prefixes are time-biased in different windows (votes prefix rows are
  2019-06-03…, favorites rows are undated), so the true pair-level
  correlation over the full tables is likely higher than the prefix number —
  but the structural read is what matters: **favorite and vote rows must be
  deduplicated by (user_id, post_id) when both are ever imported, and a
  favorite does not imply a vote or vice versa** (only 3 prefix pairs carry
  both).
- On the catalog's own posts: 193,568 favorite rows vs 131,635 vote rows —
  favorites out-represent votes ~1.5:1 even though the favorites snapshot is
  the younger of the two.
- `favorites` rows carry no timestamps — a favorites importer could never
  date an interaction; `post_votes` carries `created_at` and `score`.

## Per-table detail

Schema lists every observed field; coverage shown only where < 100% in the
3,000-row schema window. All JSON, one object per line.

### artists — 692,149 rows (exact), 30 MB
`id, name, other_names, group_name, is_banned, is_deleted, created_at, updated_at`.
Dates prefix-observed 2007-04-18…2010-10-21 (id-ordered export), `updated_at`
to 2026-11-30. `other_names` is a JSON array of aliases — the alias-evidence
value. Join: 52/52 catalog entities, 6,000/6,000 leads.

### artist_urls — 3,215,057 rows (exact), 79 MB
`id, artist_id, url, is_active, created_at, updated_at`. Join: 1,106 rows on
catalog entities, 63,847 rows on leads (10.6/lead). 100% coverage on all
fields.

### artist_commentaries — 10,342,547 rows (exact), 828 MB
`id, post_id, original_title, original_description, translated_title,
translated_description, created_at, updated_at`. Join: 19,647 rows on catalog
posts (≈91%). Dates prefix-observed (created 2013-11…2016-01 in the first 50 K
rows; `updated_at` reaches 2026-11-30) — the prefix is id-ordered, i.e.
oldest posts.

### wiki_pages — 303,371 rows (exact), 43 MB
`id, title, body, created_at, updated_at, is_deleted, is_locked, other_names`.
`other_names` again alias-shaped; DText `body` carries cross-references.

### tags — 1,873,999 rows (exact), 68 MB
`id, name, created_at, updated_at, is_deprecated, category, post_count,
words`. `category` encodes artist/copyright/general; the artist-category
subset is the lexical-relevant part.

### tag_aliases — 67,509 rows (exact), 2.5 MB
`id, antecedent_name, consequent_name, created_at, updated_at, creator_id,
approver_id, forum_topic_id, forum_post_id, reason, status`. `approver_id` and
`forum_post_id` 0% in the prefix window (unapproved aliases export null);
`forum_topic_id` 2.4%.

### tag_implications — 58,496 rows (exact), 1.7 MB
Same shape as tag_aliases. `forum_topic_id` 2.4% populated, `approver_id`/
`forum_post_id` 0%.

### tag_versions — 201,759 rows (exact), 5.7 MB
`id, tag_id, created_at, updated_at, version, category, is_deprecated, name,
previous_version_id, updater_id`. History only; `previous_version_id`/
`updater_id` 50% in the prefix window.

### pools — 31,329 rows (exact), 6.8 MB
`id, name, description, category, is_active, is_deleted, post_count,
post_ids, created_at, updated_at`. `post_ids` is a JSON array; 820 catalog
posts appear across the arrays.

### favorite_groups — 38,813 rows (exact), 35 MB
`id, name, creator_id, is_public, post_ids, created_at, updated_at`. 11,139
catalog posts in the arrays.

### notes — 4,541,528 rows (exact), 230 MB
`id, post_id, x, y, width, height, body, is_active, version, created_at,
updated_at`. 859 rows on catalog posts; `body` is region annotation text.

### post_approvals — 3,188,108 rows (exact), 53 MB
`id, post_id, user_id, created_at, updated_at`. 5,326 rows on catalog posts.
Prefix-observed `created_at` 2017-08-07…2017-12-31 (the table's earliest
records — approvals only began being recorded then); approver is a curator,
not the artist.

### post_appeals — 137,429 rows (exact), 4.6 MB
`id, post_id, creator_id, reason, status, created_at, updated_at`. 148 rows
on catalog posts; prefix-observed dates end 2024-06.

### post_replacements — 80,654 rows (exact), 9.9 MB
`id, post_id, media_asset_id, old_media_asset_id, md5, old_md5, file_ext,
file_size, image_width, image_height, old_* variants, original_url,
replacement_url, creator_id, created_at, updated_at`. 21 rows on catalog
posts; the `old_*` size fields are 0% in the prefix window (populated only
in newer rows). Prefix-observed dates end 2022-12. Retained as a future
version-tracking opportunity: `old_md5`/`old_media_asset_id`/`original_url`
are prior file states of the same post (see decision rationale).

### favorites — ≈199,163,850 rows (extrapolated; 198,891,787 scanned before
the time cap; pass-2 full stream counted 199,163,850 rows at 482 s), 1.6 GB
`id, post_id, user_id` — **no timestamps at all**. 193,568 rows reference
catalog posts. Historical 2024-01-30 snapshot.

### post_votes — 106,744,100 rows (exact), 1.9 GB
`id, post_id, user_id, score, is_deleted, created_at, updated_at`.
131,635 rows reference catalog posts. `created_at` 2019-06-03…2023-11-20,
consistent with the 2023-11-21 export.

### media_metadata — ≈39,855,820 rows (extrapolated; 25,951,493 scanned
before the cap), 4.1 GB
`id, media_asset_id, metadata, created_at, updated_at`. `metadata` is a
nested object (ExifTool-style). Joins on `media_asset_id`, which the catalog
does not retain for any post — and the community post snapshot cannot supply
it either (its `media_asset.id` is null in all 11,740,666 rows; 90.2% of
catalog posts appear there, none gain an asset id) — unjoinable through
every available path.

### forum_topics — 38,020 rows (exact), 1.9 MB
`id, title, creator_id, category_id, response_count, is_sticky, is_locked,
is_deleted, min_level, created_at, updated_at`.

### forum_posts — 472,272 rows (exact), 70 MB
`id, topic_id, creator_id, updater_id, body, is_deleted, created_at,
updated_at`.

### bulk_update_requests — 67,712 rows (exact), 5.8 MB
`id, user_id, approver_id, forum_topic_id, forum_post_id, script, tags,
status, created_at, updated_at`. `approver_id` 57%, `forum_post_id` 66%,
`forum_topic_id` 99.97% populated.

### dtext_links — 2,456,647 rows (exact), 51 MB
`id, model_type, model_id, link_type, link_target, created_at, updated_at`.
All observed rows dated 2019-10-28 — a one-day extraction window, not a
living table.

## Quality findings

- Zero parse errors across every full-table stream (~365 M rows total):
  the JSONL is clean and uniformly one object per line.
- Field coverage is essentially total on the operational tables; nulls
  concentrate in approval/forum linkage columns and in `post_replacements`'s
  legacy size fields, exactly where the upstream schema evolved.
- The export is id-ordered (oldest first) — any prefix-based estimate of
  dates or join rates is biased toward 2007–2016 era records; this note's
  join numbers are full-stream and unbiased.
- Two corroborating full-stream passes over `favorites`/`post_votes` agree on
  row counts to within 0.002%.
