## Why

The artist identity audit (a24) measured X account snapshots at 3,147 rows with zero
handles or display names: the x-likes importer reads only the legacy database's
optional structured columns (empty in the live database) while the full author
objects survive verbatim in retained raw payloads. Consequences the audit traced live:
handle-kind platform references (d-rex's `x:D_rex_art`, `x:d_rex_too` from the e621
artist directory) can never resolve to the X accounts the operator's likes actually
contain, temporal handle resolution has no structured data to join, and account-seeded
discovery has no profile URLs to probe the artist identifier index with — the
account-to-artist-record transition is missing entirely.

## What Changes

- **Import fix**: the x-likes importer recovers author profile fields from the
  retained raw JSON when the structured columns are empty, so future imports retain
  identity as temporal observations (the xarchive path already does this).
- **Backfill**: a new `catalog backfill` maintenance command walks retained X raws
  (x-likes account and post payloads, xarchive bookmarks) in observation order and
  recovers author profile states into `account_snapshots` at each payload's original
  observation time — new rows only on state change, the importer's own all-empty
  rows repaired in place, idempotent on re-run. It then populates a missing
  `accounts.canonical_url` from the account's latest profile-bearing snapshot.
  The numeric user id stays the only stable anchor; handles and profile URLs are
  mutable labels.
- **Temporal handle resolution report**: a new `handle-resolution` projection joins
  handle-kind account references against the recovered handle history — candidate
  accounts with corroboration status (a directory claim alone is unilateral; an
  account observed under the claimed handle is corroboration), rename flags, and
  claim provenance. Report-only: nothing resolves, nothing confirms.
- **Account-seeded probes**: account seeds gain `artist_identifier` index probes
  from their recovered profile URLs (canonical URL, snapshot profile URLs, and
  historical handles), closing the missing account→artist-record transition
  without requiring an operator search term.

## Capabilities

### x-seed-import
- Modified: Import legacy x-likes databases (author recovery from retained raw)
- Added: Retained X raws backfill account identity observations

### unified-discovery
- Added: Account seeds probe artist identifiers from recovered profile URLs

### link-resolution
- Added: Handle references report temporal account evidence
