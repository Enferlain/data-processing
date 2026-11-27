## Purpose

Seed the neutral catalog from the user's existing X likes database and xarchive bookmark exports
while retaining source fidelity, distinct user actions, and repeatable reconciliation evidence.

## Requirements

### Requirement: Import legacy x-likes databases
The system SHALL import posts, accounts, account metadata, media occurrences, fetch state,
unavailable state, locally verified hashes, occurrence-level local file references, and raw JSON
available in a supported `x_likes` SQLite database without modifying that source database.

#### Scenario: Import an enriched likes database
- **WHEN** the user imports a supported `x_likes` database containing enriched posts and accounts
- **THEN** the catalog stores equivalent X-namespaced records and a liked observation for each source post

#### Scenario: Import unavailable content
- **WHEN** a legacy post is marked unavailable or tombstoned and has partial raw data
- **THEN** the catalog preserves its stable identifier, status, reason, observation, and raw data

#### Scenario: Import verified legacy hashes
- **WHEN** a legacy media row has MD5, SHA-256, or perceptual hashes calculated from a downloaded file
- **THEN** the catalog identifies them as locally verified values rather than provider-declared hashes

#### Scenario: Equal bytes came from different local paths
- **WHEN** two legacy media rows have the same SHA-256 but retain different local file paths
- **THEN** each media occurrence preserves its own source-file reference while both may reference the shared asset

#### Scenario: Local file has no legacy SHA-256
- **WHEN** a legacy media row contains a local file path but no SHA-256
- **THEN** the occurrence-level source reference remains eligible for later byte verification without fabricating an asset

#### Scenario: Author metadata recovered from the retained raw
- **WHEN** a legacy account row's structured handle or display-name columns are empty but its retained raw JSON carries the author object
- **THEN** the imported account snapshot records the author's profile fields from the raw, and repeated imports derive the same snapshot content

### Requirement: Import xarchive bookmark exports
The system SHALL parse supported xarchive bookmark JSON, store the export's posts, authors, profile
metadata, media occurrences, engagement metadata, unavailable state, and raw records, and add a
bookmarked observation for each bookmark entry.

#### Scenario: Bookmark with complete author metadata
- **WHEN** an xarchive entry includes a stable author identifier, handle, display name, biography, and profile links
- **THEN** the catalog stores the stable account and a timestamped profile snapshot with those values

#### Scenario: Bookmark with incomplete author metadata
- **WHEN** an xarchive entry contains an author identifier but omits a real handle or display name
- **THEN** the catalog retains the account identifier without fabricating `User <id>` or `user_<id>` values

#### Scenario: Bookmark contains multiple media items
- **WHEN** an xarchive post contains multiple images or other media entries
- **THEN** the catalog preserves every occurrence in its source order with its available URLs and metadata

### Requirement: Retained X raws backfill account identity observations
The system SHALL recover author profile observations (handle, display name, biography,
location, website and profile URLs, avatar and banner URLs, follower and following counts,
verification) from retained X raw payloads into account snapshots as temporal observations
at each payload's original observation time. Recovery SHALL record a new snapshot only when
the account's profile content changes across its observations, SHALL repair in place a
snapshot whose bound raw observation was imported with all profile fields empty, and SHALL
leave populated observations untouched. The backfill SHALL be idempotent under repetition,
SHALL treat the numeric author id as the account's only stable anchor, and SHALL populate a
missing account canonical URL from the account's latest profile-bearing or handle-bearing
snapshot without overwriting an existing canonical URL or any account's last-seen time.

#### Scenario: Handle history recovered with observation times

- **WHEN** retained raws show an account under one handle at an earlier
  observation time and a renamed handle at a later time
- **THEN** both snapshot states are recorded at their respective original
  observation times, and the account's latest snapshot carries the renamed
  handle

#### Scenario: Repeated identical observations add no rows

- **WHEN** many retained raws carry the same author profile content for an
  account
- **THEN** the backfill records the state once and skips the repeats

#### Scenario: Empty import extraction repaired in place

- **WHEN** a snapshot row bound to a raw observation holds empty profile
  fields and the raw carries the author object
- **THEN** that row is repaired in place with the recovered content and no
  duplicate row is created for the same raw observation

#### Scenario: Populated observations never rewritten

- **WHEN** a snapshot row bound to a raw observation already carries
  populated profile fields that differ from the recovered extraction
- **THEN** the row is left untouched and the observation is skipped

#### Scenario: Canonical URL filled only where missing

- **WHEN** an X account has no canonical URL and its snapshots carry a
  handle or profile URL
- **THEN** the canonical URL is populated from the latest such snapshot and
  accounts with a canonical URL are unchanged

#### Scenario: Backfill repeats change nothing

- **WHEN** the backfill runs a second time over the same retained raws
- **THEN** no additional snapshot rows are created and canonical URLs stay
  as populated

#### Scenario: Raw without author data is skipped

- **WHEN** a retained raw payload carries no extractable author object
- **THEN** the backfill skips it, counts it, and completes normally

### Requirement: Idempotent source imports
Each importer SHALL derive a stable import identity from the source kind, source-content digest, and
record identity so that retrying or repeating an import does not duplicate normalized records or
observations.

#### Scenario: Repeat the same file
- **WHEN** a user imports an unchanged source file more than once
- **THEN** the later run reports existing records and creates no duplicate posts, media occurrences, or observations

#### Scenario: Updated export overlaps an earlier export
- **WHEN** a later source file contains previously imported records plus new or updated records
- **THEN** existing records are reconciled and only new observations or snapshots are appended

### Requirement: Likes and bookmarks remain distinguishable
The system SHALL keep liked and bookmarked observations separately queryable even when both refer to
the same X post.

#### Scenario: Query only bookmarks
- **WHEN** the user requests statistics or search results filtered to bookmarked observations
- **THEN** liked-only posts are excluded and posts with a bookmarked observation are included

#### Scenario: Overlapping sources
- **WHEN** a post exists in both imported sources
- **THEN** source reconciliation counts one X post and two independently attributable observation types

### Requirement: Import runs are atomic and auditable
The system SHALL record an import run with source metadata, digest, start and finish state, per-entity
counts, warnings, and errors, and SHALL prevent a failed record batch from leaving unreported partial
normalized changes.

#### Scenario: Successful reconciliation
- **WHEN** an import completes successfully
- **THEN** the report includes source, accepted, inserted, updated, existing, skipped, and failed counts by entity type

#### Scenario: Malformed source record
- **WHEN** a record cannot be normalized safely
- **THEN** the importer records a bounded diagnostic tied to the import run and either rolls back its batch or reports the committed partial boundary

#### Scenario: Unsupported source schema
- **WHEN** the source does not match a supported schema or required identifier fields are missing
- **THEN** the importer exits without silently treating the source as empty and reports how it was rejected

### Requirement: Existing x-likes behavior remains compatible
Adding the catalog and importers SHALL preserve the existing `x-likes` console command, legacy
database layout, and current tests unless a future separately specified migration changes them.

#### Scenario: Run the existing CLI after installation
- **WHEN** the project is installed with the new catalog entry point
- **THEN** the `x-likes` command remains available with its existing import, enrichment, and optional download behavior
