## Investigation (bead acceptance: documented decision)

The four candidate sources, evaluated on data availability and URL coverage:

| Source | Artist data | URL coverage | Access | Verdict |
|---|---|---|---|---|
| Local parquet (`nyanko-devs/danbooru2026`, already imported for posts) | **None** — ships only `metadata/posts-snapshot.{json,parquet}` (verified from the dataset's file tree; the importer's docstring confirms) | — | on disk | Rejected: no artist tables |
| Canonical export `gs://danbooru_public` / BigQuery `danbooru1.danbooru_public` | `artists` + `artist_urls` tables (the daily-updated dump; the forum topic and gwern's dataset page confirm daily updates) | full | GCS requester-pays / BigQuery auth | The fresh path — same artifact format as the chosen bootstrap |
| HF mirror of the same dump (`Crosstyan/danbooru-public`, ~2023 snapshot) | `artists.json` + `artist_urls.json` inside `artists.tar.xz` (36.8 MB, downloaded and measured) | **384,151 artists; 1,709,242 URLs; 543,226 twitter/x, 527,779 pixiv, 117k sketch.pixiv, 47k pawoo** | none (direct download) | **Chosen bootstrap**: zero credentials, reproducible, same JSONL layout as the canonical bucket |
| `/artists.json` API sweeps | yes (with nested urls) | same as live DB | auth + ~1,921 requests at limit 200 for 384k artists | Rejected for bootstrap: request-heavy, no offline reproducibility; viable for targeted refresh |

**Decision**: bootstrap from the danbooru public dump via the HF mirror (artifact retained beside
the projection, digest-pinned); the identical-format canonical drops from `gs://danbooru_public`
(or BigQuery exports) re-import through the same importer for freshness. The snapshot revision
carries the dump's digest, so a fresh dump is a new revision and replans automatically — the
existing index lifecycle unchanged.

## Decisions

### D1: The importer mirrors the e621 artists exporter, not a converter

The e621 exporter reads a gzipped CSV with per-artist `active_urls`/`inactive_urls` columns;
the danbooru dump is two JSONL tables joined by `artist_id` (URLs carry their own
`is_active`). Converting dump→CSV→import would add a lossy intermediate; the importer reads
the dump directly (tar.xz or extracted directory) and emits the same lookup-v1 projection
through `ProjectionBuilder` with `provider="danbooru"`,
`BUILDER_VERSION="danbooru-public-artists-v1"`, capability `artist_identifier`. Same tables
(`artist_entries`, `artist_names`, `artist_urls`), same URL canonicalization, same
scope/revision semantics — no new projection kind.

### D2: Artist fields map losslessly; deleted entries stay visible

`artists.json` → entry (id, name, other_names array, group_name, active flag from
`is_deleted`); `artist_urls.json` → URL rows (canonicalized, active flag). The e621 exporter's
optional columns absent here (`linked_user_id`, `is_locked`, `creator_id`) simply do not exist
in this projection format's row — the danbooru dump carries what it carries. Deleted artists
import with the entry-active flag false (visible, not hidden — the index reports `is_active`).

### D3: Registration and CLI

`catalog index import --provider danbooru --export artists --artifact <dump>` (the existing
`--export` flag, currently e621-only in help text, gains the danbooru artists route).
Target name `danbooru-artists` (the posts target stays `danbooru`). Default destination
`<catalog-stem>-indexes/danbooru-artists/lookup.sqlite`. `--max-records` bounds the import
for testing, as with e621.

### D4: Coverage measurement

The audit's probe class (x.com profile URLs from booru post source links, 2,418 probes) is
re-derived from the live catalog and matched against the new index with the same canonicalization
the lookup path uses; unique/ambiguous/unmatched counts and the delta against the 0.5% e621-only
baseline are reported in the change's tasks closeout and the changelog.
