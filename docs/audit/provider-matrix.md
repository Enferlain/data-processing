# B — Provider capability matrix

Built from source (metadata/lookup/doctor registrations, adapter packages) and
verified against the live ledger (remote_runs, lookup runs, index registrations;
baseline numbers measured 2026-12-22, updated 2026-12-23 for `adapters/x/`,
Sankaku lookup probe, and `mastodon`/`safebooru`/`rule34` classification; see
[live-baseline.md](live-baseline.md)).
Capabilities are per **operation** — support for one operation is never read as
support for the whole provider. Legend: ✅ implemented + exercised live ·
◐ implemented, live use limited or zero · — not implemented for this provider.

## B.1 Matrix

| capability | danbooru | aibooru | sharkgone | e621 / e926 | gelbooru (+safebooru/rule34) | sankaku | pixiv | pawchive | X (FxTwitter/rettiwt) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| post fetch | ✅ 25,497 raw obs | ✅ (lookup channel 1,059) | ◐ (lookup channel 168) | ✅ e621 65 post rows / e926 1 | ✅ 21,828 | ✅ 150,865 posts | ✅ 726 post fetches | ◐ 5 | ✅ single-post (`adapters/x`, live-verified) + timeline (x posts 3,191) |
| account fetch | ✅ 20k snapshots | — | — | ◐ | ◐ 21,870 | — (no accounts at all) | ✅ 2,177 snapshots | ◐ | ✅ x-enrich fetch_account 2,555 |
| artist/attribution record | ✅ 429 entities | — | — | ✅ 69 | — | ✅ 207 | — | — | — |
| tag / tag-alias fetch | ✅ tags in post facts; tag_obs 2 | — | — | ◐ surfaces exist (tag, alias); tag_alias_obs 0 | ◐ dapi-tag surface | — | — | — | — |
| pool / commentary / notes | ✅ pools 433 + members 8,991; commentary/notes tables 0 rows | — | — | ◐ notes surface; 0 rows | ◐ dapi-notes; 0 rows | — | — | — | — |
| enumeration (list account posts) | ◐ via dapi-list | — | — | ◐ via e621-list | ◐ dapi-list | ✅ keyset scans — 762 checkpoints, the bulk of the catalog | ✅ account-artworks 9 checkpoints | ◐ list surface | ✅ timeline ingestion, resumable, 2 providers |
| bounded lookup (7 strategies) | ✅ all five used live (verified_md5 24.8k, declared_md5, source_post_url, external_post_id, artist_exact_name) | ✅ verified_md5/declared_md5/source_post_url/external_post_id live | ◐ lookup runs exist (174: 172 complete, 2 failed) | ✅ verified_md5 24.8k + others | ✅ gelbooru only (safebooru/rule34 declare no lookup capabilities) | ✅ admitted to `lookup` CLI (MD5 keyset, auth required live; 175 runs live: 148 `declared_md5` + 27 `verified_md5`, 173 complete, 2 failed) | — (no lookup path) | — | — |
| media variants | ✅ file/large/preview + media_asset dims | ✅ same family | ✅ same family | ✅ role-named original/sample/preview | ✅ file_url/preview | ✅ asset URL | ✅ meta_pages originals | ◐ file entries | ◐ photo/animated_gif spellings |
| original-byte acquisition | ✅ 237 verified posts | ◐ 1 | — | ◐ 18 | ◐ 13 | ✅ 680 | ✅ 93 | — | — |
| authentication | optional login/api_key pair (blank→anonymous refused) | optional pair | optional pair | optional username/api_key | **DAPI: required pair for gelbooru; safebooru anonymous; rule34 pair; HTML surface anonymous** | login/password pair required for `_authorized_get` (bearer token exchange) | **required** (OAuth refresh-token flow; 3-way env) | anonymous | anonymous (FxTwitter public; rettiwt guest CLI) |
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
- The **`lookup` CLI admits danbooru, aibooru, sharkgone, e621, gelbooru, and sankaku**
  (`cli_commands/lookup.py` + `discovery/planning.py:LOOKUP_PROVIDERS`; sankaku
  supports MD5 lookup only and requires credentials when executed live). **Pixiv has no
  lookup adapter at all.**
- **Artist-name lookup was exercised twice live** (`artist_exact_name`), producing 4
  results — implemented and test-pinned, but essentially unused; name→identity flows
  mostly run through the lexical pass and artist leads instead.
- **Usable retrieval vs grammar-only classification (corrected 2026-12-23)**:
  - **`mastodon` is grammar-only** (`migrations/0002_cross_platform_discovery.sql`,
    `links.py`, `persistence/metadata.py`) — there is **no** adapter package, no
    `factory.py` entry, no `link_resolution`, no media policy, and no `doctor.py`
    contract. It cannot fetch or ingest.
  - **`safebooru` is retrieval-capable (anonymous DAPI, untested live)** via
    `GELBOORU_INSTANCES["safebooru"]`, `link_resolution.py`, `policies.py`, and
    `doctor.py`, with empty `LookupCapabilities(())` (no reverse lookup/discovery).
  - **`rule34` is retrieval-capable (credentialed `api.rule34.xxx`, untested live)**
    via `GELBOORU_INSTANCES["rule34"]`, `link_resolution.py`, `policies.py`, and
    `doctor.py`, with empty `LookupCapabilities(())` (no reverse lookup/discovery).
  - **`sharkgone`** holds only lookup-channel observations live.
- **kemono (pawchive's family) beyond pawchive** and any second-family provider:
  rejected/deferred by recorded decision (`docs/archive/kemono-family-investigation.md`).
- Provider-specific wire migrations are retained single-path (e621 `files`-object
  coercion; pixiv series `object_kind`) with fail-closed validation — the adapter layer
  has absorbed two live wire changes without schema damage.

## B.3 What this matrix does not capture

- Whether a capability is *usable end-to-end* (see [workflow-assessment.md](workflow-assessment.md)):
  e.g. `pixiv` offline expansion estimates now read retained `pixiv-app-v1`
  `profile.total_illusts` (preferring newer `retained_probe`), while the 7 historical
  executed plans stay immutable (`estimate_state='unknown'`).
- The X family resolves canonical status URLs in `link_resolution.py`
  **and is now backed by `adapters/x.XAdapter`** (wrapping `x_likes.provider.FxTwitterClient`
  with single unretried GETs, raw envelope retention for 404/401 tombstones, RFC-2822 UTC
  timestamp normalization, and `FETCHABLE_PLATFORMS = RESOLVED_PLATFORMS`). Live-verified
  end-to-end via `catalog fetch https://x.com/i/status/1607560497536307200` → `status: complete`,
  `remote_runs: 1`, `raw_observations: 1`, `posts: 1`, `accounts: 1`, `post_participants: 1`,
  `media_occurrences: 2`, `location_checks: 2` (`api_refresh`).
- Provider lookup availability limits surface as honest typed failures, not silent gaps
  (sankaku artist records: 131 failed `fetch_attribution` runs recorded with
  `termination_outcome='unavailable'` when no post embeds the artist tag record).
  Note: `SANKAKU` is now in `discovery/planning.py:LOOKUP_PROVIDERS`; live `discover`
  executions without Sankaku credentials fail closed with `AUTHENTICATION_REQUIRED`.

## B.4 Dedicated follow-up — Sankaku signed-URL & refresh strategy (P4.7)

Live catalog has **150,865** Sankaku posts and **148,895** `media_occurrences`
(**100%** have `declared_md5`, `remote_url`, and expiring signed params across
`s.sankakucomplex.com` [121,589] and `v.sankakucomplex.com` [27,306]; token TTL
~25–40 min). The general location model (`location_checks`,
`media_occurrence_revisions`, host-only `strip_volatile_url_params`) stays
provider-neutral. Future Sankaku-specific retrieval improvements should layer:

1. **Layer 0 (zero network)**: skip occurrences whose `declared_md5` is already
   verified in `assets` or `present` in `location_checks` (`local_pickup`).
2. **Layer 1 (windowed batch refresh — live-probed 2026-12-23)**:
   Authenticated probe on `/v2/posts/keyset` (via `load_credentials()`) proved:
   - `id_range:<id1>,<id2>,<id3>` returns **only 1 hit** (comma-separated `id_range` ignored after first ID).
   - `~id_range:<id1> ~id_range:<id2>` and `~md5:<m1> ~md5:<m2>` return **0 hits**.
   - **`md5:<m1>,<m2>` returns 2 hits in `0.17 s` (`['09az511LyMk', '09az1mKlMk6']`)!**
   Since 100% of the `148,895` live Sankaku occurrences carry `declared_md5`, batch
   signed-URL refreshes should use comma-separated `tags=md5:<m1>,<m2>,...` queries.
   Authenticated CLI lookup also verified live: `catalog lookup run post:166466 --provider sankaku --strategy declared_md5` → `candidate_lookup_run_id: 77334`, `status: complete`, `result_count: 1`.
3. **Layer 2 (cross-platform mirror preference)**: acquire unsigned mirrors
   (`danbooru`, `e621`, `gelbooru`) in the same work component before hitting
   Sankaku's signed CDN.
4. **Layer 3 (lightweight harvest ledger)**: allow one harvest run to record N
   item refreshes/downloads without creating N separate `remote_runs`.
