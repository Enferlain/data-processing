## Purpose

Provide safe, resumable, and auditable metadata-only interaction with remote providers without
turning catalog enrichment into an unbounded crawl, an implicit media download, or a secret leak.

## Requirements

### Requirement: Remote operations are explicitly bounded
Every remote metadata operation SHALL require positive request, page, record, and elapsed-time
budgets, SHALL stop when the first budget is exhausted, and SHALL report which budget ended the
operation. Provider defaults MAY be stricter than user-supplied limits but SHALL NOT silently widen
them.

#### Scenario: Page budget is exhausted
- **WHEN** another continuation page exists after the configured page budget has been consumed
- **THEN** the run stops without requesting that page and reports the page-budget boundary

#### Scenario: Single-object request
- **WHEN** a user fetches one explicitly identified account or post
- **THEN** the operation still enforces request and elapsed-time budgets

### Requirement: Runs and checkpoints are durable and resumable
The system SHALL record a remote run independently of finite-file import runs and SHALL durably
retain its platform, instance, operation, canonical target, adapter version, budgets, counters,
status, continuation checkpoint, and timestamps. A continuation checkpoint SHALL advance only in
the same successful transaction that associates an already retained raw response with all
successfully persisted normalized records for that page.

#### Scenario: Process stops after committing a page
- **WHEN** a paginated run is resumed after its last page transaction committed
- **THEN** it starts from the committed continuation checkpoint without duplicating normalized
  records or provenance associations

#### Scenario: Page normalization fails
- **WHEN** a provider response is retained but validation or normalized persistence fails
- **THEN** the continuation checkpoint does not advance and the failure remains visible on the run

#### Scenario: Completed target is fetched again
- **WHEN** the same target and operation are run again with a new observation time
- **THEN** a new auditable run may be recorded while stable normalized identities remain idempotent

### Requirement: Remote responses retain complete provenance
For every provider response used by normalization, the system SHALL retain the unmodified response
bytes and associate them with the platform instance, canonical secret-free request identity,
adapter and response-schema versions, observation time, HTTP status, normalized object kind and
native identifier when known, and the run that requested it.

#### Scenario: Provider adds an unknown field
- **WHEN** a response contains a field the installed adapter does not normalize
- **THEN** the field remains recoverable from the retained raw response

#### Scenario: Equivalent requests contain credentials
- **WHEN** authentication is transported in a header, query parameter, cookie, or token exchange
- **THEN** the durable request identity excludes the secret while still distinguishing the
  provider operation and non-secret request parameters

### Requirement: Failures are typed and preserve retry information
The system SHALL distinguish unavailable, deleted, authentication-required, authorization-denied,
rate-limited, transient-provider, malformed-response, budget-exhausted, and local-persistence
outcomes. When a provider supplies a retry time or rate-limit state, the system SHALL retain its
non-secret value and SHALL NOT retry beyond the run's request or elapsed-time budget.

#### Scenario: Provider returns a rate limit
- **WHEN** a response indicates rate limiting and supplies a retry time
- **THEN** the run records the typed outcome and retry time without busy-looping or exceeding its
  budgets

#### Scenario: Response shape is incompatible
- **WHEN** required fields cannot be validated under the recorded adapter schema version
- **THEN** the raw response is retained, no invented normalized values are stored, and the run
  reports a malformed-response failure

### Requirement: Credentials remain external and secret
Remote credentials SHALL be obtained from an external configuration reference or environment,
SHALL NOT be accepted as literal command-line arguments, and SHALL NOT be stored in the catalog,
raw payloads, request identities, logs, diagnostics, or structured command output.

#### Scenario: Authentication fails
- **WHEN** a supplied credential is rejected by a provider
- **THEN** the diagnostic identifies the provider and authentication-required outcome without
  revealing the credential or authentication header

#### Scenario: No credential is configured
- **WHEN** an operation requires authentication but no credential reference resolves
- **THEN** the system fails before making the protected request and explains how to configure a
  credential reference

### Requirement: Metadata synchronization never downloads media
Remote metadata commands SHALL request only provider metadata responses and SHALL NOT fetch media
bytes, populate managed asset storage, or modify existing assets. Original, preview, sample, and
animation archive URLs SHALL be retained only as media-occurrence metadata.

#### Scenario: Artwork exposes original files
- **WHEN** an adapter receives original image URLs for an artwork
- **THEN** it stores metadata-only occurrences and performs no request to those URLs

### Requirement: Live provider tests are opt-in and bounded
The default automated test suite SHALL use redacted local fixtures and make zero network requests.
Live smoke tests SHALL require an explicit opt-in, external credentials when necessary, and hard
request, record, and elapsed-time limits.

#### Scenario: Default test execution
- **WHEN** the test suite runs without the live-test opt-in
- **THEN** no Pixiv, Danbooru, AIBooru, media-host, or OAuth endpoint is contacted

### Requirement: Provider request gates enforce e621-specific constraints
Remote metadata synchronization SHALL allow an e621 adapter to require a descriptive application
User-Agent, a minimum one-second request interval, a maximum page size of 320, optional external
Basic authentication, and ID-keyset continuations while preserving the existing generic budgets,
raw retention, typed outcomes, transactions, and resume semantics.

#### Scenario: Standalone e621 synchronization
- **WHEN** a user explicitly fetches or lists e621 metadata
- **THEN** the shared synchronization loop applies both its generic finite budgets and the stricter e621 request policy without changing standalone behavior for other providers

#### Scenario: Secret-free authenticated run
- **WHEN** an e621 request uses Basic authentication
- **THEN** only the names of credential references and a sanitized request identity are durable while the Authorization value remains ephemeral

#### Scenario: Keyset page commits
- **WHEN** an e621 listing page normalizes and persists successfully
- **THEN** its raw response, normalized records, and next ID-keyset continuation commit atomically through the existing page transaction

### Requirement: Remote synchronization preserves explicit provider transport identity
Remote metadata synchronization SHALL allow a provider operation to bind an explicit transport and
transport version into its plan, request identity, raw provenance, and resume compatibility. It
MUST NOT substitute a different transport after a committed plan or failed request.

#### Scenario: Gelbooru DAPI run is resumed
- **WHEN** a paused Gelbooru DAPI listing is resumed under compatible limits
- **THEN** the transport, target, adapter/schema versions, and continuation are revalidated before the next request

#### Scenario: Caller changes transport
- **WHEN** a resume or retry selects HTML for a run created with DAPI, or DAPI for a run created with HTML
- **THEN** synchronization rejects the incompatible operation before network access

### Requirement: Credential-bearing query authentication remains ephemeral
Remote synchronization SHALL support provider credentials carried in query parameters while
ensuring that secret values and rendered credential-bearing URLs exist only at the transport
boundary. Retained requests and public results SHALL expose only allowlisted non-secret operation
fields and credential-reference names.

#### Scenario: Gelbooru DAPI request is retained
- **WHEN** a credentialed DAPI response is stored before normalization
- **THEN** the raw response and sanitized request attempt remain auditable without the API key, user ID value, or rendered URL

### Requirement: Retained raw observations reprocess offline under newer normalizers
The system SHALL provide an explicit reprocessing operation that replays a retained raw
observation through the current adapter's normalizer without any provider contact. A
normalization attempt SHALL be identified by the source payload digest together with the
adapter and schema versions; adapters MUST bump their adapter version whenever normalization
behavior changes. Reprocessing MUST NOT modify the retained raw payload or erase prior
normalized interpretations — new facts land as observations under the existing
current-projection policy — and replaying the same raw under the same adapter/schema version
MUST be idempotent (skipped, not duplicated). Every reprocess execution SHALL be recorded as
a remote run with an explicit reprocess origin and zero provider requests, and malformed
retained payloads SHALL fail as typed outcomes that remain inspectable for a later retry.
Planning SHALL be read-only, bounded, and report which retained observations are stale under
the replay adapter before any commit.

#### Scenario: Plan reports stale retained raws without writing
- **WHEN** an operator plans reprocessing for a provider whose retained raws were normalized
  under an older adapter version
- **THEN** the plan lists them with operation, target, versions, and already-reprocessed
  skips, and writes nothing

#### Scenario: Replay materializes new facts offline
- **WHEN** a retained payload whose fields were previously raw-only is replayed under a newer
  normalizer
- **THEN** the additional typed facts materialize without network access, the original raw
  bytes are byte-identical, and the run records the reprocess origin with zero requests

#### Scenario: Repeat replay is idempotent
- **WHEN** the same raw is replayed again under the same adapter and schema version
- **THEN** the operation is skipped and no duplicate facts or runs are created

#### Scenario: Malformed retained payload stays inspectable
- **WHEN** a retained payload cannot be normalized under the current normalizer
- **THEN** the attempt records a typed malformed outcome without destroying the payload, and
  a later parser version may succeed on retry
### Requirement: Attribution persistence links provider-declared tags

Attribution persistence SHALL write entity-to-tag links when the provider
declares the tag (record carries a provider tag id that resolves) and MAY
write links at exactly-one artist-category name matches, recording the
link's basis — provider-declared or name-inferred — so the two are never
conflated. Ambiguous or unmatched names SHALL write no link, and links
SHALL carry observation provenance. Each retained observation SHALL keep
its own basis: persistence SHALL NOT relabel an existing link row from a
different observation, and a provider-declared re-extraction of the same
raw observation may upgrade that row's basis only. Downstream consumers
SHALL project the strongest currently supported basis per entity-tag pair
from the retained observations without altering them.

#### Scenario: fetched artist record links its provider tag

- **WHEN** an attribution record carries a provider tag id and the
  platform's artist-category tag with that provider id exists
- **THEN** the entity carries a provider-declared tag link, and the
  tag-implied attribution channel and expansion estimates reach the entity

#### Scenario: name-matched tag links stay name-inferred

- **WHEN** a record without a provider tag id has exactly one
  artist-category name match on its platform
- **THEN** the link is recorded with the name-inferred basis, visibly
  distinct from provider-declared links in downstream projections

#### Scenario: no matching tag writes no link

- **WHEN** no artist-category tag matches the record by id or name, or the
  name matches several tags
- **THEN** no tag link is written and persistence completes normally

#### Scenario: observations keep their own basis

- **WHEN** an entity-tag pair already holds a name-inferred link from one
  observation and a later observation of different bytes carries the
  provider tag id
- **THEN** both rows are retained with their own bases and neither is
  relabeled

#### Scenario: same-observation re-extraction upgrades that row only

- **WHEN** the same retained raw observation is re-extracted with a
  provider tag id after a name-inferred extraction
- **THEN** that row's basis upgrades to provider-declared and no other row
  changes

#### Scenario: consumers project the strongest supported basis

- **WHEN** an entity-tag pair holds both name-inferred and
  provider-declared observations
- **THEN** projections report the pair once with the provider-declared
  basis while the stored rows stay per-observation
