## Purpose

Provide an explicit, bounded workflow for expanding the local catalog from a reviewed or selected
artist target while preserving target type, authorization provenance, and separation from user
activity, media acquisition, and identity conclusions.

## Requirements

### Requirement: Expansion targets are typed and stable
The system SHALL represent every expansion target as either a stable provider account or a stable
provider attribution entity. It MUST NOT treat an artist tag, uploader, mutable handle, display
name, alias, or free-text query as a provider account identity.

#### Scenario: Pixiv account is eligible
- **WHEN** a catalog account has a stable Pixiv native account ID and the adapter supports account-work enumeration
- **THEN** the system exposes it as an account expansion target with its provider, stable native ID, and supported operation

#### Scenario: Booru artist remains attribution
- **WHEN** a Danbooru-family artist record or artist tag can enumerate attributed posts
- **THEN** the system exposes an attribution expansion target and does not materialize or relabel it as an account

#### Scenario: Mutable or unstructured value is rejected
- **WHEN** a requested target is only a handle, display name, alias, uploader record, or arbitrary text
- **THEN** the system excludes it from direct expansion with a bounded reason and performs no network request

### Requirement: Target selection retains its authority and provenance
The system SHALL allow expansion from a target supported by a confirmed review decision or from an
explicitly selected stable catalog target. It MUST retain the seed, selection mode, selected target,
applicable decision or evidence reference, and an optional bounded user note without treating an
explicit selection as identity or authorship confirmation. A confirmed identity SHALL resolve its
anchor's expansion targets across member types and seed directions: account seeds, attribution-entity
seeds, and post seeds enumerate confirmed identity members — account members and attribution-entity
members alike — under confirmed-decision provenance and the target's own capability gating. A member
whose membership came through an attribution decision SHALL cite a decision that actually connects
that member — for account members, a confirmed attribution candidate whose target is the account
and whose subject entity belongs to the same identity — never an unrelated identity decision. Post
seeds SHALL consider the resolved artist membership of their participant accounts and the
attribution entities implied by their artist tags through retained tag links, not only directly
observed attributions.

#### Scenario: Confirmed target uses review provenance
- **WHEN** the selected target is supported by a confirmed, current review decision
- **THEN** the expansion plan identifies that decision and the catalog entities that connect the seed to the target

#### Scenario: Confirmed attribution member is an expansion target
- **WHEN** a seed account's confirmed identity holds an attribution entity whose confirmation
  decision is current
- **THEN** planning enumerates the entity as a confirmed-identity target with the confirming
  candidate and decision as provenance, gated by the entity's own expansion capability

#### Scenario: Attribution entity seeds expansion
- **WHEN** an attribution entity holding confirmed identity membership seeds an expansion plan
- **THEN** the seed resolves as an explicit target and the identity's account and entity members
  enumerate as confirmed targets

#### Scenario: Member through attribution only still enumerates

- **WHEN** an account joined the identity exclusively through an attribution confirmation and no
  account candidate backs its membership
- **THEN** planning enumerates it citing the confirmed attribution candidate and decision that
  created the membership — the candidate targeting this account with its subject in the same
  identity

#### Scenario: Unrelated identity decisions are never cited

- **WHEN** an identity holds attribution decisions that do not connect a particular account
  member (for example an entity-to-entity pairing)
- **THEN** that account's provenance cites only a connecting candidate, or surfaces as a
  bounded exclusion when none exists

#### Scenario: Post seed consumes participant membership
- **WHEN** a post seed's participant account holds a confirmed identity whose members include
  capability-supported attribution entities
- **THEN** those entities enumerate as confirmed targets of the post seed

#### Scenario: Post seed consumes tag-implied attribution

- **WHEN** a post carries an artist tag linked (through a retained tag link) to an attribution
  entity
- **THEN** the entity surfaces as an observed-attribution target, and when it holds confirmed
  identity membership, that identity's members enumerate as confirmed targets

#### Scenario: Confirmed member without expansion capability
- **WHEN** a confirmed identity holds a member whose platform declares no expansion capability
- **THEN** the member surfaces as a bounded exclusion naming the reason rather than a target

#### Scenario: Explicit target does not create a review decision
- **WHEN** the user explicitly selects an otherwise eligible stable target without a confirmed relationship
- **THEN** the system records an explicit-selection provenance marker and does not create or alter an identity, authorship, source, or work review decision

#### Scenario: Ambiguous seed requires selection
- **WHEN** a seed resolves to multiple eligible expansion targets and none is selected explicitly
- **THEN** planning returns the bounded target choices and excludes execution until one target is selected
### Requirement: Expansion planning is offline, bounded, and deterministic
The system SHALL provide a read-only expansion plan before network execution. The plan MUST include
the selected target, provider capability, immutable request/page/record/time limits, retained count
or estimate provenance, exclusions, adapter and schema versions, a source revision, and a
deterministic plan digest. An unavailable retained estimate MUST be reported as unknown rather than
invented or obtained through implicit network access.

#### Scenario: Offline plan with retained estimate
- **WHEN** the catalog contains a current retained provider count for the selected target
- **THEN** planning reports the count, observation time, and source without contacting the provider or writing catalog state

#### Scenario: Offline plan with unknown estimate
- **WHEN** no retained count is available
- **THEN** planning reports an unknown estimate and still performs no network request or catalog write

#### Scenario: Unsupported target is explained
- **WHEN** the selected target type or provider lacks a compatible enumeration capability
- **THEN** planning returns an exclusion reason and no executable plan item

#### Scenario: Plan limits are finite
- **WHEN** a plan is requested with missing, zero, negative, or above-policy limits
- **THEN** the system applies documented finite defaults or rejects the invalid limits before any network request

### Requirement: Count probing is separate and explicit
The system SHALL treat a live provider count probe as a separate explicit network operation. A
probe MUST use an allowlisted adapter capability, immutable request/time limits, sanitized request
identity, raw-response retention, and typed provider outcomes. Probe results MUST be timestamped
provider observations and MUST NOT enumerate posts or download media.

#### Scenario: Supported count probe
- **WHEN** the user explicitly probes an eligible target whose provider declares count support
- **THEN** the system performs only the bounded count operation and retains the resulting count or typed failure

#### Scenario: Unsupported count probe
- **WHEN** the target provider does not declare a count capability
- **THEN** the system reports that the estimate remains unknown and makes no provider request

### Requirement: Expansion execution reuses bounded metadata synchronization
The system SHALL execute an accepted expansion plan through the existing adapter request gate,
raw-response retention, normalized page persistence, budget admission, checkpoint, and typed failure
contracts. It MUST reject a stale or altered plan before creating a provider request.

#### Scenario: Metadata-only enumeration succeeds
- **WHEN** an eligible current plan is executed
- **THEN** the system persists the discovered posts and any occurrence metadata supplied by the provider, associates those posts with the expansion target and underlying metadata run, and reports the committed limits, continuation state, and incomplete-detail count

#### Scenario: Stale plan is rejected
- **WHEN** the seed revision, target revision, capability, adapter version, schema version, or plan material differs from the accepted plan
- **THEN** execution creates no expansion run, metadata run, or provider request and reports a bounded stale-plan error

#### Scenario: Interrupted enumeration is resumable
- **WHEN** execution stops after one or more pages have committed
- **THEN** an explicit resume continues from the last compatible committed continuation without duplicating or skipping committed pages

### Requirement: Expansion does not silently broaden scope
The system MUST NOT recursively follow links, enumerate newly discovered accounts or attributions,
run candidate lookup, decide a review, download media, calculate similarity, select preferred
quality, or attach liked or bookmarked activity as a consequence of planning, probing, execution, or
resume.

#### Scenario: Newly discovered link remains inert
- **WHEN** an enumerated post contains another supported account or artist link
- **THEN** the link may be retained for later discovery but no new expansion is planned or executed automatically

#### Scenario: Discovered post has no user activity
- **WHEN** a post enters the catalog only through artist-library expansion
- **THEN** it has expansion and remote-observation provenance but no liked or bookmarked event unless independently imported from such a source

### Requirement: Expansion provides stable downstream handoffs
The system SHALL expose an offline expansion summary that identifies the discovered provider target,
underlying metadata run, stable discovered-post filter, available media-browse filter, eligible
occurrence selection references, and posts whose listing metadata lacks occurrences. It MUST NOT
infer target membership from names, tags, uploader roles, or source URLs, and MUST require a
separate explicit metadata-detail synchronization or acquisition operation where applicable.

#### Scenario: Browse only the expanded target
- **WHEN** an expansion has committed discovered works
- **THEN** its summary uses the durable expansion-to-post association to list only those works and any available occurrences without exposing private request material or raw payloads

#### Scenario: Listing metadata lacks occurrences
- **WHEN** a provider listing returns a post summary without media occurrence details
- **THEN** the expansion retains and reports the post as requiring explicit detail synchronization rather than inventing an occurrence or silently requesting one

#### Scenario: Selected occurrence feeds existing acquisition planning
- **WHEN** the user chooses one or more occurrence and variant references from expansion results
- **THEN** those references can be passed to the existing offline acquisition planner without creating a second download contract

### Requirement: Expansion history is durable, queryable, and redacted
The system SHALL provide bounded list and detail queries for plans, probes, executions, resumes,
targets, limits, counts, exclusions, outcomes, checkpoints, and downstream handoffs. Public and
human-readable output MUST omit credentials, cookies, authorization headers, signed URLs, raw
payloads, private paths, and private query material.

#### Scenario: Inspect completed and failed history offline
- **WHEN** the user lists or shows expansion history with network access disabled
- **THEN** the system returns deterministic bounded records for successful, paused, and failed work without modifying the catalog

#### Scenario: Sensitive provider data is retained privately
- **WHEN** an expansion response or request contains sensitive or private fields
- **THEN** durable private/raw storage may retain them under existing policy while normal expansion output exposes only allowlisted identifiers, digests, counts, states, and diagnostics

### Requirement: Stable e621 attribution can seed library expansion
An e621 attribution target SHALL be executable only when its artist tag identity is resolvable:
directly for ``tag:<ID>`` identities, or — for plain-numeric artist-record identities — through
exactly one distinct retained artist-category tag linked to the entity. An entity with no retained
tag link or with links to several distinct artist tags SHALL fail closed naming the reason, and
alias identities SHALL remain ineligible. Resolved targets SHALL carry the linked tag's canonical
name, current artist-category state, and availability.

#### Scenario: Numeric artist record resolves through its tag link

- **WHEN** an e621 attribution entity carries a plain-numeric identity and exactly one distinct
  artist-category tag is linked to it
- **THEN** the target is executable with that tag's identity and the linked tag's canonical name

#### Scenario: Numeric record without a tag link fails closed

- **WHEN** a plain-numeric e621 attribution entity has no retained artist tag link
- **THEN** the target is rejected naming the missing link

#### Scenario: Ambiguous links fail closed

- **WHEN** a plain-numeric e621 attribution entity links to several distinct artist-category tags
- **THEN** the target is rejected naming the ambiguity
### Requirement: e621 expansion estimates are evidence-bounded
The system SHALL report an exact retained e621 artist-tag `post_count` only when a current retained
tag observation unambiguously identifies the selected canonical artist tag. Arbitrary multi-tag or
filtered expansion counts SHALL remain unknown unless a later versioned provider capability proves
them; planning MUST NOT run a listing request merely to estimate size.

#### Scenario: Canonical artist tag has retained count
- **WHEN** the selected attribution maps unambiguously to a retained current artist-category tag with `post_count`
- **THEN** the offline plan reports that provider count, its observation time, source, and capability version

#### Scenario: Alias or filtered target lacks exact count
- **WHEN** the target depends on unresolved alias state, additional filters, or lacks a current exact tag observation
- **THEN** the plan reports an unknown estimate without network access

### Requirement: Target resolution reports review state and eligibility
The system SHALL resolve eligible expansion targets from a reviewed anchor — a confirmed identity's
member accounts, or an explicitly selected stable account or attribution — and report each
candidate target with its provider, stable native reference, target kind, applicable enumeration
capability, and current review state. Pending and rejected candidates SHALL be reported as
ineligible with their review state rather than silently omitted; explicit selection of an
otherwise eligible stable target remains governed by the existing target-authority requirement
and does not become a review decision. Resolution SHALL perform no network access and write no
catalog state.

#### Scenario: Confirmed identity anchors multiple providers
- **WHEN** a confirmed identity includes member accounts on two providers that both declare
  enumeration capabilities
- **THEN** resolution presents both as distinct eligible targets with their stable native
  references, capabilities, and review states

#### Scenario: Unconfirmed candidate is reported ineligible
- **WHEN** an account related to the anchor is only a pending or rejected match candidate
- **THEN** resolution reports it as ineligible with its review state instead of silently omitting
  it, and does not present it as confirmed; explicit selection of that stable target remains
  available under the existing target-authority requirement

#### Scenario: Resolution performs no network access
- **WHEN** target resolution runs
- **THEN** the system issues no provider request and writes no catalog state

### Requirement: Target capabilities are discoverable offline
The system SHALL expose, for any stable account or attribution target, the enumeration operations
currently supported — provider, capability key and version, operation, and adapter and schema
versions — together with explicit unsupported markers and reasons where a target kind lacks a
capability. Discovery SHALL be offline and derived from the current capability registry.

#### Scenario: Supported account target
- **WHEN** the user asks for capabilities of a stable Pixiv account
- **THEN** the system lists the account-artworks enumeration capability with its versions and no
  provider request is made

#### Scenario: Supported attribution target
- **WHEN** the user asks for capabilities of a stable e621 attribution entity
- **THEN** the system lists the artist-tag enumeration capability with its versions and no
  provider request is made

#### Scenario: Attribution target without a capability
- **WHEN** the user asks for capabilities of an attribution entity whose provider declares no
  enumeration capability
- **THEN** the system reports that target kind as unsupported for that provider with a bounded
  reason

### Requirement: Identity portfolio holdings are reportable offline
The system SHALL provide an offline, read-only portfolio report for one or more confirmed identities: it enumerates every member's works — attribution entities' posts through retained tag links, accounts' posts through participation — resolves them into work components, and classifies each component's coverage as file-verified (some occurrence's bytes are verified), metadata-only (occurrences exist, none verified), or listed-without-occurrence (a member's post exists with no media occurrence). The report SHALL name, per component, the member sides holding it, the acquisition-candidate occurrence selection references for uncovered components, and per-identity totals; it MUST issue no provider request and write no catalog state. A component whose works are held only by other identities' members is not part of the identity's portfolio and MUST NOT count toward its totals.

#### Scenario: butterchalk portfolio reads identity 2 end to end

- **WHEN** the operator requests the portfolio report for butterchalk's confirmed identity
- **THEN** the report enumerates the danbooru, e621, and sankaku entities' attributed works and the x and pixiv accounts' participating posts, groups them into work components, and classifies each as file-verified, metadata-only, or listed-without-occurrence, with per-identity totals

#### Scenario: Mirrors collapse into one component row

- **WHEN** several members hold byte-identical or reviewed-same copies of one work
- **THEN** the report counts one component naming every holding member side, not one row per copy

#### Scenario: Uncovered components carry acquisition references

- **WHEN** a metadata-only or listed-without-occurrence component has an occurrence with a remote URL
- **THEN** the report names that occurrence's stable selection reference so the existing acquisition planner accepts it without translation

#### Scenario: The report is offline and side-effect free

- **WHEN** the portfolio report runs
- **THEN** no provider request is issued and no catalog state changes
