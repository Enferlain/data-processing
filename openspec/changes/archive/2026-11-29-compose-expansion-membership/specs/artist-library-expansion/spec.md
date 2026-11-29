## MODIFIED requirements

### Requirement: Target selection retains its authority and provenance
The system SHALL allow expansion from a target supported by a confirmed review decision or from an
explicitly selected stable catalog target. It MUST retain the seed, selection mode, selected target,
applicable decision or evidence reference, and an optional bounded user note without treating an
explicit selection as identity or authorship confirmation. A confirmed identity SHALL resolve its
anchor's expansion targets across member types and seed directions: account seeds, attribution-entity
seeds, and post seeds enumerate confirmed identity members — account members and attribution-entity
members alike — under confirmed-decision provenance and the target's own capability gating. A member
whose membership came through an attribution decision SHALL cite that decision's candidate and
decision identifiers; no provenance SHALL be fabricated. Post seeds SHALL consider the resolved
artist membership of their participant accounts, not only directly observed attributions.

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
- **THEN** planning enumerates it citing the attribution candidate and decision that created the
  membership

#### Scenario: Post seed consumes resolved membership
- **WHEN** a post seed's participant account holds a confirmed identity whose members include
  capability-supported attribution entities
- **THEN** those entities enumerate as confirmed targets of the post seed

#### Scenario: Confirmed member without expansion capability
- **WHEN** a confirmed identity holds a member whose platform declares no expansion capability
- **THEN** the member surfaces as a bounded exclusion naming the reason rather than a target

#### Scenario: Explicit target does not create a review decision
- **WHEN** the user explicitly selects an otherwise eligible stable target without a confirmed relationship
- **THEN** the system records an explicit-selection provenance marker and does not create or alter an identity, authorship, source, or work review decision

#### Scenario: Ambiguous seed requires selection
- **WHEN** a seed resolves to multiple eligible expansion targets and none is selected explicitly
- **THEN** planning returns the bounded target choices and excludes execution until one target is selected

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
