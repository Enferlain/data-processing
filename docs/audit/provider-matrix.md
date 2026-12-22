# B — Provider capability matrix

Built from source (metadata/lookup/doctor registrations, adapter packages) and
verified against the live ledger (remote_runs, lookup runs, index registrations;
all numbers measured 2026-12-22, see [live-baseline.md](live-baseline.md)).
Capabilities are per **operation** — support for one operation is never read as
support for the whole provider. Legend: ✅ implemented + exercised live ·
◐ implemented, live use limited or zero · — not implemented for this provider.

## B.1 Matrix

| capability | danbooru | aibooru | sharkgone | e621 / e926 | gelbooru (+safebooru/rule34) | sankaku | pixiv | pawchive | X (FxTwitter/rettiwt) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| post fetch | ✅ 25,497 raw obs | ✅ (lookup channel 1,059) | ◐ (lookup channel 168) | ✅ e621 65 post rows / e926 1 | ✅ 21,828 | ✅ 150,865 posts | ✅ 726 post fetches | ◐ 5 | ✅ via timeline (x posts 3,191) |
| account fetch | ✅ 20k snapshots | — | — | ◐ | ◐ 21,870 | — (no accounts at all) | ✅ 2,177 snapshots | ◐ | ✅ x-enrich fetch_account 2,555 |
| artist/attribution record | ✅ 429 entities | — | — | ✅ 69 | — | ✅ 207 | — | — | — |
| tag / tag-alias fetch | ✅ tags in post facts; tag_obs 2 | — | — | ◐ surfaces exist (tag, alias); tag_alias_obs 0 | ◐ dapi-tag surface | — | — | — | — |
| pool / commentary / notes | ✅ pools 433 + members 8,991; commentary/notes tables 0 rows | — | — | ◐ notes surface; 0 rows | ◐ dapi-notes; 0 rows | — | — | — | — |
| enumeration (list account posts) | ◐ via dapi-list | — | — | ◐ via e621-list | ◐ dapi-list | ✅ keyset scans — 762 checkpoints, the bulk of the catalog | ✅ account-artworks 9 checkpoints | ◐ list surface | ✅ timeline ingestion, resumable, 2 providers |
| bounded lookup (7 strategies) | ✅ all five used live (verified_md5 24.8k, declared_md5, source_post_url, external_post_id, artist_exact_name) | ✅ verified_md5/declared_md5/source_post_url/external_post_id live | ◐ lookup runs exist (147) | ✅ verified_md5 24.8k + others | ✅ verified_md5 24.8k + others | ◐ adapter serves lookup; **not on the `lookup` CLI** — 148 runs live via other lanes | — | — | — |
| media variants | ✅ file/large/preview + media_asset dims | ✅ same family | ✅ same family | ✅ role-named original/sample/preview | ✅ file_url/preview | ✅ asset URL | ✅ meta_pages originals | ◐ file entries | ◐ photo/animated_gif spellings |
| original-byte acquisition | ✅ 237 verified posts | ◐ 1 | — | ◐ 18 | ◐ 13 | ✅ 680 | ✅ 93 | — | — |
| authentication | optional login/api_key pair (blank→anonymous refused) | optional pair | optional pair | optional username/api_key | **DAPI: required pair for gelbooru; safebooru anonymous; rule34 pair; HTML surface anonymous** | login/password pair (required for artist-record fetch; keyset scan anonymous) | **required** (OAuth refresh-token flow; 3-way env) | anonymous | anonymous (FxTwitter public; rettiwt guest CLI) |
| pagination / continuation | page + keyset; versioned continuations | same family | same family | page/before-id; continuation versioned | page/pid; versioned | **keyset cursor, provider-namespaced** | offset + cursor; versioned | offset | cursor pages; provider-namespaced checkpoints |
| incremental updates | re-observation upserts; reprocess replay | ◐ | ◐ | ◐ | ◐ | ◐ | ◐ | ◐ | ✅ `since` mode from exhaustive pages |
| retries / interruption | shared typed outcomes (rate-limited w/ retry-after, transient, auth) + budget pauses (live: 570 paused runs resume from checkpoints) | ◐ | ◐ | ◐ | ◐ | ◐ (560 paused keyset scans) | ◐ | ◐ | ✅ budget-interrupted page re-anchor |
| external reference datasets | ✅ danbooru + danbooru-artists lookup-v1 indexes (registered) | — | — | ✅ e621 + e621-artists indexes (registered, refreshed) | — | — | — | — | — |
| index-driven lead generation | ✅ 15,356 leads (89% active) | — | — | ✅ 1,633 leads | — | — | — | — | — |
| tombstone semantics | deleted posts retained as availability=deleted (285 live) | ◐ | — | ◐ 112 unavailable | ◐ | ◐ | — | — | ✅ 404→tombstone vs 5xx→retry; silent guest failure never a tombstone |

## B.2 Notes and asymmetries

- **Coverage is deepest on danbooru/e621** (fetch + lookup + artist records + index
  datasets + pools), **widest on sankaku** (150k posts enumerated; artist records
  materialized), and **structural on pixiv/X** (account-centric: snapshots, timelines,
  engagement; pixiv series references retained).
- The **`lookup` CLI admits danbooru, aibooru, sharkgone, e621, gelbooru only** —
  sankaku has a lookup-capable adapter and 148 live lookup runs driven by discovery
  lanes, but no CLI surface (`cli_commands/lookup.py:50`). Pixiv has no
  lookup adapter at all.
- **Artist-name lookup was exercised twice live** (`artist_exact_name`), producing 4
  results — implemented and test-pinned, but essentially unused; name→identity flows
  mostly run through the lexical pass and artist leads instead.
- **mastodon, safebooru, rule34 are registered platforms with zero objects**; sharkgone
  holds only lookup-channel observations. The link recognizer supports them, so
  ingestion works the moment content is pointed at them — no missing machinery, just
  no live use.
- **kemono (pawchive's family) beyond pawchive** and any second-family provider:
  rejected/deferred by recorded decision (`docs/archive/kemono-family-investigation.md`).
- Provider-specific wire migrations are retained single-path (e621 `files`-object
  coercion; pixiv series `object_kind`) with fail-closed validation — the adapter layer
  has absorbed two live wire changes without schema damage.

## B.3 What this matrix does not capture

- Whether a capability is *usable end-to-end* (see [workflow-assessment.md](workflow-assessment.md)):
  e.g. lookup runs but its CLI provider set omits sankaku; enumeration works but
  expansion estimates were never executed (`estimate_state=unknown` ×7 plans).
- The X family is data-out only (no fetch of arbitrary X URLs; content enters via
  archive import, timeline ingestion, and existence checks — `link_resolution.py`
  has no x.com grammar).
- Provider auth limits surface as honest failures, not silent gaps (sankaku artist
  records: 131 failed fetches recorded).
