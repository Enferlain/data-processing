# search_index

Local search indexes over retained catalog facts (lookup-v1): the projection that builds
index entries and the importers that bootstrap provider-scale data without live crawling.
Design: `docs/plans/search-indexing-design.md`; feature guide:
`docs/guides/local-search-indexes.md`.

## What belongs here / what does not

- Belongs: index projection (which rows become searchable and how they fold),
  provider-dump importers, bounded index downloads.
- Does not: live provider search (`candidate_lookup/`), metadata sync
  (`remote_sync/` — sync refreshes the underlying facts, not the index).

## Module organization

- `projection.py` — builds/refreshes the local index from retained facts; legacy
  handle spellings fold into one entry.
- `importers/` — `danbooru_artists_dump.py`, `danbooru_parquet.py`
  (`docs/research/booru-investigation.md` bootstrap), `e621_artists_export.py`,
  `e621_export.py`.
- `download.py` — bounded dump downloads.

## Contracts

- Index entries are derived data: rebuildable from retained facts, never a source of
  truth; pruning (`catalog index prune`) never touches evidence tables.
- Imported rows carry their dump provenance (source, version, date).

## Dependencies

`adapters` (download), root `links`, `output`. A leaf-adjacent subsystem.

## Associated tests

`tests/test_search_index.py`, `test_danbooru_artists_dump.py`.
