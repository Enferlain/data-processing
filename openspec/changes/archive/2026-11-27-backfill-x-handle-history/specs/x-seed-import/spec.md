## MODIFIED requirements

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

## ADDED requirements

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
