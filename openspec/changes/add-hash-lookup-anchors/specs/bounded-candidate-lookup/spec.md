# Spec Delta

## ADDED Requirements

### Requirement: Candidate lookup accepts a bare hash anchor

The system SHALL allow a bare 32-character MD5 supplied by the operator to anchor candidate lookup runs as its own seed kind, recorded as a hash seed that claims no local file, post, or platform identity. The anchored run MUST treat the hash as declared material: it MUST NOT be reported as locally verified bytes.

#### Scenario: Unretained MD5 seeds a live lookup

- **WHEN** `catalog workflow hash <catalog> <md5> --live --lookup-provider <provider>` is run for an MD5 with no retained post or file seed
- **THEN** a hash seed is recorded for the value, a resumable lookup run is persisted with that seed, and the provider is searched under the run's limits

#### Scenario: Hash anchor claims no local evidence

- **WHEN** a hash-seeded run and its results are inspected
- **THEN** the run reports seed kind `hash` with the declared-hash strategy, and no result carries a seed post, a file seed, or exact-byte evidence

#### Scenario: SHA-256 anchor is refused honestly

- **WHEN** the same command is run with a 64-character SHA-256 that has no retained anchor
- **THEN** no hash seed or run is created and the report states that no lookup strategy consumes SHA-256 material

#### Scenario: Paused hash-seeded run resumes

- **WHEN** a paused hash-seeded run is resumed with the same provider adapter
- **THEN** the continuation is reused under the recorded seed and committed results are not duplicated

#### Scenario: Existing runs survive the schema change

- **WHEN** a catalog holding account-, post-, and file-seeded lookup runs migrates to the hash-seed schema
- **THEN** every existing run keeps its id, seed, and status and the migration passes integrity and foreign-key checks

#### Scenario: Run inspection names the true seed kind

- **WHEN** a file-seeded or hash-seeded run is shown
- **THEN** inspection reports `file:ID` or `hash:ID` and never a post reference for it
