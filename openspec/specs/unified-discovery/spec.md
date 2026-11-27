# unified-discovery Specification

## Purpose
TBD - created by archiving change add-discovery-orchestration. Update Purpose after archive.

## Requirements

### Requirement: One input initiates a coherent discovery session
A URL (with optional held file and declared hash) or an existing record SHALL
initiate one discovery session that preserves the input's original identity and
provenance. URL inputs SHALL materialize through the operator seed path — the same
recognition, validation, and idempotent bundle identity as manual seeding — so
discovery and manual seeding can never disagree about identity. Session inputs,
steps, statuses, and outcomes SHALL be persisted and re-reportable by session id.

#### Scenario: URL input materializes once
- **WHEN** the same URL initiates discovery twice
- **THEN** the second session reuses the same seed post identity and records a new
  session against it

#### Scenario: Existing record input
- **WHEN** an existing post or account id initiates discovery
- **THEN** the session binds to that record without creating any new seed object

### Requirement: Account seeds probe artist identifiers from recovered profile URLs
Account-seeded discovery SHALL plan and execute `artist_identifier` index
probes from the seed account's own profile material: its canonical URL, the
profile URLs its snapshot history provides, and one profile URL per distinct
historical handle observed for the account (X accounts only, most recent
first, deduplicated). The planner and the executor SHALL derive the same
probe values from the same account material, and an account seed without
profile material SHALL exclude the method naming the missing material. This
material is independent of the operator search term, which SHALL remain the
only source for weak artist name strategies.

#### Scenario: Account seed with recovered handles probes the index

- **WHEN** an X account seed's snapshots carry its current handle and an
  earlier renamed handle
- **THEN** the planner plans `artist_identifier` steps probing a profile URL
  for each distinct handle, current first, without requiring a search term

#### Scenario: Executor resolves the planned probe values

- **WHEN** an account-seeded `artist_identifier` step executes
- **THEN** the step's query values are the account's profile URLs, matching
  the planner's planned evidence

#### Scenario: Account without profile material excludes the method

- **WHEN** an account seed has no canonical URL, no snapshot profile URL, and
  no observed handle
- **THEN** the `artist_identifier` method is excluded naming the missing
  material, and weak artist strategies are unaffected

#### Scenario: Search term strategies unchanged

- **WHEN** an account seed runs with an operator search term
- **THEN** artist name strategies use the term as before and identifier
  probes use only the account's profile material

### Requirement: The planner reports every method with availability, exclusion, or a plan
Planning SHALL be offline and SHALL consider the local catalog and every
registered lookup-capable provider. Each considered (source, method) pair SHALL
be reported as planned, skipped with the source's capability reason or a fresh
prior attempt named, or excluded with why — including exclusions caused by the
run's search policy (source not included, method filtered, active search
disabled). Provider plans SHALL be rendered only from strategies the provider
declares for the seed's resolved query material. Each planned step SHALL carry
its query-evidence digest so prior attempts are comparable.

#### Scenario: Undeclared strategy is skipped with reason
- **WHEN** a provider does not declare a strategy the seed material would allow
- **THEN** the step records skipped with that capability reason rather than
  disappearing

#### Scenario: No material for a method
- **WHEN** the seed carries no material a method requires
- **THEN** the method is excluded naming the missing material

#### Scenario: Fresh prior attempt is skipped with provenance
- **WHEN** a (source, method) pair has a fresh successful prior attempt for
  the same subject, evidence, and strategy version
- **THEN** the step records skipped naming that attempt instead of being
  planned, and the planner performs no network access

### Requirement: Execution is bounded, explicit about network, and failure-contained
Local steps SHALL execute offline as catalog queries. Provider steps SHALL
execute only under explicit live authorization, each through the bounded
candidate lookup machinery with its own budgets under a session-level request
budget. A provider failure SHALL be recorded as that step's typed outcome
without discarding other steps' results; without live authorization, provider
steps SHALL remain planned. Steps not started when a budget runs out SHALL be
deferred rather than reported as attempted failures. Every executed step SHALL
record its outcome and the requests it spent in the durable attempt ledger. A
dry-run session SHALL stop after planning.

#### Scenario: Offline by default
- **WHEN** a session runs without live authorization
- **THEN** local steps complete, provider steps stay planned, and no network access
  occurs

#### Scenario: Contained provider failure
- **WHEN** one provider's lookup fails during a live session
- **THEN** the session records that step's typed outcome and completes the remaining
  steps

#### Scenario: Budget boundary defers unstarted work
- **WHEN** the session budget is spent with steps still queued
- **THEN** those steps end deferred with a budget outcome and later runs may
  resume them

### Requirement: Discovery results are evidence, not conclusions
Local and remote step results SHALL be retained through the existing candidate,
evidence, and run machinery; the session SHALL link them without duplicating them,
and SHALL NOT create identities, relationships, or matches beyond what that
machinery already justifies. A step returning no results SHALL record its searched
scope without asserting global nonexistence.

#### Scenario: Scoped empty result
- **WHEN** a step completes with zero results
- **THEN** the step records the scope searched and asserts nothing about sources
  not searched

### Requirement: file input kind

`catalog discover` MUST accept `--file <path>` as a standalone mutually
exclusive input (alongside `--url`, `--post`, `--account`, `--session`).
Sessions started this way MUST record input kind `local_file`, MUST execute
the offline local md5 search against the seed's verified hash, and MUST
report `local_source_url` and `local_platform_identity` as excluded naming
the material a file cannot carry. `--file` MUST remain usable as an
attachment to `--url` seeds exactly as today.

#### Scenario: file-only session plans honestly offline

- **WHEN** `catalog discover <catalog> --file <path>` runs without `--live`
- **THEN** the local md5 step executes, provider steps report as planned, and
  the session status reflects that provider steps are pending
- **WHEN** the same session re-runs with `--session <id>`
- **THEN** the report is reproduced without new provider requests

### Requirement: generation-scoped reporting

The session report MUST expose per-generation step outcomes as an additive
field; existing report keys MUST NOT change shape. Every (source, method)
pair MUST appear exactly once per session across generations, with duplicate
discoveries of the same reference collapsing to the first planned step.

#### Scenario: report shape is additive

- **WHEN** a session with generations is reported
- **THEN** pre-existing report consumers keyed on the old fields observe the
  same values as a single-generation session, and the new generation field
  carries the per-generation breakdown
