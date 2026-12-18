# Spec Delta

## Purpose

Provide explicit, bounded ingestion of one X account's own timeline posts through the FxTwitter statuses endpoint, so confirmed identities' X account members contribute their portfolio works to the catalog with full provenance and no user-activity attribution.

## ADDED Requirements

### Requirement: Timeline ingestion is explicit, bounded, and account-scoped
The system SHALL provide an explicit bounded operation that enumerates ONE selected X account's timeline posts through cursor pages of the provider's statuses endpoint. Selection SHALL be a stable account native id (or a handle resolved to one); the operation MUST verify every page's author id against the selected account's stable id before retaining anything, MUST skip posts whose row names a different author (reposts), and MUST stop at configured page, post, and request budgets. Each page request SHALL be recorded as a remote run with raw retention under the x-enrichment origin convention.

#### Scenario: butterchalk timeline page is verified before retention

- **WHEN** a statuses page lists posts whose author id equals the selected account's stable id
- **THEN** the operation materializes the author's own posts with media occurrences and author participants through the standard writer path, retaining the raw payload per page

#### Scenario: Reposts of foreign authors are skipped

- **WHEN** a page row is a repost naming a different original author
- **THEN** the operation skips that row without materializing it, and the skip is counted in the run report

#### Scenario: Author mismatch fails closed

- **WHEN** a page's author id differs from the selected account's stable id
- **THEN** nothing from the page is retained and the run records an author-mismatch failure

#### Scenario: Backend miss is a tombstone, not an absence verdict

- **WHEN** the statuses endpoint answers 404 for a live account (the measured profile-backend blind spot)
- **THEN** the run records the tombstone per the existing claim-resolution convention — it never treats the account as having no works

#### Scenario: Transient backend failure is retryable

- **WHEN** the statuses endpoint answers 5xx or returns a transport error
- **THEN** the run records a retryable failure, not a tombstone, and a later invocation retries

### Requirement: Timeline ingestion stays activity-free and idempotent
The operation SHALL NOT attribute liked or bookmarked activity to the account, SHALL NOT follow links to new accounts, and SHALL NOT create or alter identity decisions, bindings, or candidates. Re-invocation SHALL advance: already-materialized posts upsert idempotently and the pass continues from the provider's own newest-first order under the configured budgets.

#### Scenario: Re-invocation does not duplicate

- **WHEN** the pass runs again over posts a previous run already materialized
- **THEN** upserts leave one post row, one occurrence per representation, and one author participant each, while new posts continue to enter

#### Scenario: No identity or binding side effects

- **WHEN** the pass materializes posts for an account that belongs to a confirmed identity
- **THEN** no identity membership, binding decision, or match candidate changes
