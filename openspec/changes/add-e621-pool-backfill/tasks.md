# Tasks

## 1. Pool backfill pass

- [x] 1.1 `remote_sync/pools.py`: `backfill_post_pools` — e621-family raw selection, post resolution from payload ids, `pools` validation, digest dedup, skips counted, one transaction, `limit`, `dry_run`; verify `uv run pytest tests/test_pool_backfill.py`
- [x] 1.2 Share the observation digest: `post_pool_observation_digest()` in `persistence/metadata.py` is used by `CatalogWriter.record_post_pool` and by the pass, so dry-run counts are exact; verify `uv run pytest tests/test_pool_backfill.py tests/test_e621_metadata_sync.py tests/test_pool_membership.py`
- [x] 1.3 Tests in `tests/test_pool_backfill.py`: rows at raw time with raw linkage, rerun inserts nothing, dry run writes nothing and reports write counts, skips counted, limit and resume, CLI offline

## 2. Surface

- [x] 2.1 Export `backfill_post_pools` from `media_catalog.remote_sync`
- [x] 2.2 CLI `catalog reprocess pools <catalog> [--provider e621|e926] [--limit N] [--dry-run] [--json]`; verify the CLI dispatch test in `tests/test_pool_backfill.py`

## 3. Verification

- [ ] 3.1 Gates: `uv run ruff check .`, `uv run ruff format --check` on touched files, and `uv run ty check src` pass; `uv run pytest` is green except two failures in `tests/test_interleaved_acquisition.py` that reproduce on `main` without this change
- [x] 3.2 CHANGELOG entry under Added

## Workflow follow-up

- A read-only probe of the live catalog on 2026-12-25 found no retained e621-family raw with a non-empty `pools` array, so the pass inserts nothing today; the maintainer decides whether to close the tracked issue's backfill half as delivered or re-scope it to a bounded re-fetch.
- Archive the change (`openspec archive add-e621-pool-backfill`).
