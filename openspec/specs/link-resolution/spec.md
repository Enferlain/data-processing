# link-resolution Specification

## Purpose
TBD - created by archiving change add-link-driven-ingest. Update Purpose after archive.

## Requirements

### Requirement: Supported-site URLs resolve offline to fetch targets
The system SHALL resolve a post URL from any registered platform to its platform
key, fetch operation, and adapter target by parsing alone — no network access and
no catalog state. Resolution SHALL accept the canonical URL form each platform's
normalizer emits plus the common pasted variants (`www.`/`en/`/`.json` forms,
equivalent family hosts, legacy query forms). Unsupported hosts, non-HTTPS
schemes, and malformed identifiers SHALL fail with an actionable message before
any request is made.

#### Scenario: Canonical URL round-trips
- **WHEN** a URL is resolved that a platform's normalizer itself would emit
- **THEN** the resolution reports that platform, the fetch-post operation, the
  adapter target, and the same canonical URL

#### Scenario: Unsupported link
- **WHEN** a URL's host is claimed by no registered platform
- **THEN** resolution fails naming the host without contacting it

### Requirement: Fetch composes resolution with the platform's real sync path
The fetch command SHALL sync a resolved link through the same adapter
construction, credential resolution, pacing floors, and budget limits as the
platform's dedicated metadata command, and SHALL support stopping after
resolution without opening the catalog. Its report SHALL name the resolved
platform, target, canonical URL, and the sync result.

#### Scenario: Link-driven fetch
- **WHEN** an operator fetches a supported post URL against a catalog
- **THEN** the metadata sync runs for the resolved platform and target and the
  run result is reported

#### Scenario: Resolve only
- **WHEN** the command runs with resolve-only
- **THEN** it reports the resolution and performs no catalog or network access

### Requirement: Handle references report temporal account evidence
The system SHALL report handle-kind account platform references joined against
recovered account snapshot handle history as review evidence. The report SHALL
emit, per reference, every candidate account whose snapshot history shows the
claimed handle — each with the first observation time of that handle, the
account's latest handle and its observation time, the count of distinct
handles in its history, and a rename flag when the claimed handle is not the
account's latest — and SHALL emit a row for a reference no account's history
shows, marked unilateral. A claim from an artist directory is a unilateral
attribution claim; corroboration SHALL mean the account itself was observed
under the claimed handle. The report SHALL carry claim provenance (claiming
attribution candidates and their subject entities) and SHALL be read-only: no
reference resolution, identity confirmation, or review state is written by
reporting.

#### Scenario: Directory claim matches observed handle history

- **WHEN** a handle-kind account reference is claimed by an attribution
  candidate and an account's snapshot history shows that handle
- **THEN** the report emits a row for the candidate account with a
  corroborated status and the first observation time of the claimed handle

#### Scenario: Claimed handle matches no account

- **WHEN** a handle-kind account reference is claimed and no account's
  snapshot history shows that handle
- **THEN** the report emits one unilateral row for the reference with no
  candidate account

#### Scenario: Renamed account flags the historical handle

- **WHEN** the claimed handle was observed on an account at an earlier time
  and the account's latest snapshot carries a different handle
- **THEN** the candidate row carries a rename flag with both handles and the
  report proposes no merge

#### Scenario: Handle agreement never confirms identity

- **WHEN** the report emits corroborated rows for a handle reference
- **THEN** no platform reference is resolved, no attribution candidate
  changes state, and no identity is created or confirmed

#### Scenario: Handle matching is case-insensitive

- **WHEN** a claimed handle and a snapshot handle differ only in case
- **THEN** the report joins them and the candidate row carries the snapshot
  spelling
