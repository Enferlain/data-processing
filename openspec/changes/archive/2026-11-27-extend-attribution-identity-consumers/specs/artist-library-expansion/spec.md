## MODIFIED requirements

### Requirement: Target selection retains its authority and provenance
The system SHALL allow expansion from a target supported by a confirmed review decision or from an
explicitly selected stable catalog target. It MUST retain the seed, selection mode, selected target,
applicable decision or evidence reference, and an optional bounded user note without treating an
explicit selection as identity or authorship confirmation. A confirmed identity SHALL resolve its
anchor's expansion targets across member types: account members and attribution-entity members
alike, each under confirmed-decision provenance and the target's own capability gating.

#### Scenario: Confirmed target uses review provenance
- **WHEN** the selected target is supported by a confirmed, current review decision
- **THEN** the expansion plan identifies that decision and the catalog entities that connect the seed to the target

#### Scenario: Confirmed attribution member is an expansion target
- **WHEN** a seed account's confirmed identity holds an attribution entity whose confirmation
  decision is current
- **THEN** planning enumerates the entity as a confirmed-identity target with the confirming
  candidate and decision as provenance, gated by the entity's own expansion capability

#### Scenario: Confirmed member without expansion capability
- **WHEN** a confirmed identity holds a member whose platform declares no expansion capability
- **THEN** the member surfaces as a bounded exclusion naming the reason rather than a target

#### Scenario: Explicit target does not create a review decision
- **WHEN** the user explicitly selects an otherwise eligible stable target without a confirmed relationship
- **THEN** the system records an explicit-selection provenance marker and does not create or alter an identity, authorship, source, or work review decision

#### Scenario: Ambiguous seed requires selection
- **WHEN** a seed resolves to multiple eligible expansion targets and none is selected explicitly
- **THEN** planning returns the bounded target choices and excludes execution until one target is selected
