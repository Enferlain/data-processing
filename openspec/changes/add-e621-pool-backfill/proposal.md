# Proposal

## Why

e621 post responses carry `pools` on every post, but a catalog populated before pool observations were persisted holds those arrays only in stored raw payloads. Re-fetching every post would spend provider requests for data the catalog already retains.

## What Changes

- New offline pass `backfill_post_pools`: mines the `pools` array of every retained e621-family post raw into `post_pool_observations`, one row per pool id, stamped with the raw observation's own `observed_at` and linked to it by `raw_observation_id`.
- New subcommand `catalog reprocess pools <catalog> [--provider e621|e926] [--limit N] [--dry-run] [--json]`.
- Unusable raws (unparseable payload, malformed or empty `pools`, post no longer retained) are skipped and counted. The pass is idempotent, single-transaction, batch-bounded, and its dry run reports the exact counts the write would produce.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `remote-metadata-sync`: new requirements for the offline pool backfill pass, its skip and idempotency rules, and its bounds and dry run.

## Impact

- Code: `remote_sync/pools.py`, `remote_sync/__init__.py`, `cli_commands/maintenance.py`, `persistence/metadata.py` (`post_pool_observation_digest`, shared by the writer and the pass), tests in `tests/test_pool_backfill.py`.
- No migration and no remote run row: each mined observation carries its source raw observation id as provenance.
- Out of scope: an e621 `FETCH_POOL` adapter operation, danbooru pool discovery, UI, network, and any change to `reprocess plan|run`.
