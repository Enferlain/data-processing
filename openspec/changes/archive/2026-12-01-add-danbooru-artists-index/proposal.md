## Why

The identifier-resolution index exists only for e621 (129,523 artist entries); danbooru is the
corpus's dominant matcher, and the audit's measured URL-join coverage — 0.5% (11 unique + 2
ambiguous of 2,418 x.com profile-URL probes) — is largely this gap (a24 backend B1).

## What Changes

- **Dataset investigation (documented in design.md)**: the danbooru data sources were
  evaluated on data availability and URL coverage — the local posts parquet (no artist data),
  the canonical daily `gs://danbooru_public` / BigQuery `danbooru1.danbooru_public` export,
  its downloadable HF mirror, and `/artists.json` sweeps. Chosen: the danbooru public dump
  (`artists.json` + `artist_urls.json`), 384,151 artists / 1,709,242 URLs (543,226
  twitter/x, 527,779 pixiv — verified by direct download and measurement).
- **Importer**: `import_danbooru_artists_dump` builds the SAME lookup-v1 artist projection
  the e621 artists exporter builds (artist_entries/artist_names/artist_urls, capability
  `artist_identifier`) from a dump tar.xz or extracted directory — no new projection kind,
  no new index format.
- **Lifecycle**: `catalog index import --provider danbooru --export artists --artifact
  <dump>` builds and registers target `danbooru-artists` with the same revision/freshness
  semantics (the snapshot revision carries the dump digest; re-import under a new revision
  replans).
- **Coverage delta**: the live URL-join measurement re-run against the new index, reported
  against the 0.5% baseline.

## Capabilities

### local-search-indexes
- Added: A danbooru artists dump builds the identifier-resolution projection
