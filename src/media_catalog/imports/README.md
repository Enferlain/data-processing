# imports

Idempotent import paths into the catalog: the historical x-likes database, xarchive
bookmark exports, X profile backfill, sidecar/hash imports, and bare-folder discovery
imports.

## What belongs here / what does not

- Belongs: reading external sources and turning them into catalog rows with import
  provenance, through the standard writer.
- Does not: seed materialization (`seeding/` — operator-held evidence bundles, not
  imports), enrichment (`remote_sync/`), the source formats' own tools (`x_likes`
  package is standalone; only its DB schema is read here).

## Module organization

- `common.py` — the shared import loop: report counts, `now` timestamp, error bounding.
- `x_likes_db.py` — the legacy x-likes SQLite reader (`legacy-v1` provenance strings
  are live vocabulary, not cruft).
- `xarchive.py`, `x_author.py` — bookmark export JSON and its author dialect.
- `backfill.py` — historical backfills.
- `sidecar.py`, `folder.py` — sidecar hash imports; bare-folder file discovery import.
- `x_profile_backfill` lives in `remote_sync/x_enrichment.py` (network passes); only
  offline imports live here.

## Contracts

- Idempotent: re-importing the same source changes nothing (provenance keys dedupe).
- Source data is never modified; failures are bounded per item and reported.

## Dependencies

`database`, `writer`, `records`, `output`; `persistence` for backfill joins; `seeding`
(folder import seeds file entries).

## Associated tests

`tests/test_x_likes_db_import.py`, `test_xarchive_import.py`,
`test_x_profile_backfill.py`, `test_folder_ingest.py`.
