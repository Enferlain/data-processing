## MODIFIED requirements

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
