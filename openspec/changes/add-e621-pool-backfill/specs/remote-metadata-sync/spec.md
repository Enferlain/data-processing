# Spec Delta

## ADDED Requirements

### Requirement: Retained e621 post raws backfill pool observations offline

The system SHALL provide a pool backfill pass for the e621 provider family that reads retained post raw observations of one instance and records one pool observation per pool id a payload declares, with the raw observation's own observation time and raw observation id as provenance. The pass MUST NOT contact the provider, modify retained payloads, or record a remote run.

#### Scenario: Pool ids land at the raw's observation time

- **WHEN** a retained e621 post raw declares `pools` and its post is retained
- **THEN** one pool observation is stored per pool id, stamped with that raw's `observed_at` and linked to it by `raw_observation_id`, with no provider request and no remote run

### Requirement: Pool backfill skips unusable raws and stays idempotent

The pass SHALL apply the adapter's `pools` shape rule to every payload. A payload that cannot be parsed, a `pools` value that is malformed or empty, and a post that is no longer retained MUST be skipped and counted rather than raised. An observation already stored under the same post, pool, and observation time MUST NOT be duplicated.

#### Scenario: Unusable raws are skipped and counted

- **WHEN** a retained raw has an unparseable payload, a malformed or empty `pools` value, or refers to a post that is not retained
- **THEN** the pass counts it under the matching skip counter and continues

#### Scenario: Repeat backfill is idempotent

- **WHEN** the backfill runs again over the same catalog
- **THEN** it inserts no rows and reports the already-stored observations as existing

### Requirement: Pool backfill is bounded, atomic, and previewable

The pass MUST run in a single transaction or not at all, MUST be bounded by a batch limit between 1 and 10,000, and MUST offer a dry run that writes nothing and reports the same counts the write would produce over the unchanged catalog.

#### Scenario: Dry run reports without writing

- **WHEN** the backfill runs with `--dry-run`
- **THEN** no observation is stored and the report's counts equal those of the subsequent write over the unchanged catalog

#### Scenario: Batch limit stops the walk

- **WHEN** the pass reaches its batch limit of raws that insert at least one row
- **THEN** it stops, reports that the limit was reached, and a later run resumes over the remaining raws without duplicating rows
