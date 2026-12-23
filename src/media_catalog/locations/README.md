# locations

Append-only location observation tracking, transient local pickup verification, and
source-revision history queries.

## Design constraints

- Ephemeral local pickup folders (e.g. `/mnt/e/grabber`) are **never** registered in
  `managed_roots`; they are recorded only as `local_pickup` sightings in `location_checks`
  (enforced by SQLite `CHECK (managed_root_id IS NULL OR location_kind = 'managed_cas')`).
- Remote locators strip volatile signed-link parameters strictly by verified host or explicit
  presign family, leaving unknown-host query strings untouched.
- Re-checking a file or URL appends a new immutable observation row rather than mutating or
  deleting prior history.
- Source revisions separate content-deduplicated state (`*_revisions`) from chronological
  events (`*_revision_observations`) so `A → B → A` sequences stay reconstructable and
  ordered by latest observation time.

## Module organization

| Module | Responsibility |
| --- | --- |
| `__init__.py` | Public facade re-exporting all checks, pickup, and revision helpers |
| `checks.py` | Location vocabulary constants, diagnostic URL scrubbing, `record_location_check`, `list_locations` |
| `pickup.py` | `link_discovery_file_seeds` (optional `session_id` scoping; current + historical MD5/SHA-256 matching) and `O_NOFOLLOW` `verify_local_locations` |
| `revisions.py` | `list_source_revisions` (latest-observation ordering, `asset_hash_conflict` vs `matched_historical_revision`, `asset_revisions`) and cursor-batched `backfill_source_revisions` |

## Associated tests

`tests/test_locations_revisions.py`, `tests/test_phase5_holdings_workflows.py`.
