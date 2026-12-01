## MODIFIED requirements

### Requirement: Attribution candidates target attribution entities directly
The system SHALL support same-identity attribution candidates whose target is another
attribution entity, without any intermediary social account: candidate generation SHALL emit an
entity-targeted candidate when an attribution entity's recognized link observation resolves to
another provider's artist record (an artist-kind stable-id reference resolving to an
attribution entity), retaining the reference when the target is unresolved. Repeated discovery
of a resolved reference SHALL retain the candidate's reference alongside the account or entity
target — the claim provenance — so reference-scoped reversal keeps working. Confirmation of an
entity-targeted candidate SHALL join both entities directly into one identity membership with
candidate and decision provenance, create no account, and detect the same conflict families as
account targets (a rejected prior on the entity pair; the entities already in different
identities), recording conflicts append-only and failing closed. Reversal SHALL recompute the
identity component over account and attribution edges together, exactly as for account
targets. An entity's account-targeted and entity-targeted candidates SHALL coexist. Candidate
rows SHALL NOT be deletable (append-only storage enforcement); corrections flow through review
decisions.

#### Scenario: Cross-provider artist directory listing candidates directly

- **WHEN** an e621 artist entity's URLs include a danbooru artist-record URL and the link pass
  observes it against the retained danbooru entity
- **THEN** a pending same-identity candidate pairs the two attribution entities with the
  observation as evidence

#### Scenario: Re-discovery retains the claim reference

- **WHEN** a candidate's reference resolves (through a reviewed binding or direct resolution)
  and the link pass re-observes the same URL
- **THEN** the candidate keeps its reference column alongside the resolved target, so releasing
  the binding un-targets the candidate instead of stranding a confirmable target

#### Scenario: Confirmation joins two entities without an account

- **WHEN** the operator confirms an entity-targeted candidate and no contradicting evidence
  exists
- **THEN** both entities become members of one identity with the candidate and decision as
  provenance, and no account is created

#### Scenario: Cross-identity conflict fails closed

- **WHEN** the two entities already hold memberships in different identities
- **THEN** an append-only conflict row records the contradiction and the confirmation fails

#### Scenario: Reversal recomputes the component

- **WHEN** an entity-targeted confirmation is reversed
- **THEN** both entity memberships are removed when no other confirmed candidate holds them,
  the emptied identity is deleted, and the decision ledger is retained

#### Scenario: Unresolved artist references retain the reference

- **WHEN** an artist-kind reference targets an artist record not yet in the catalog
- **THEN** the candidate retains the reference as its target and later resolution retargets
  it, like account candidates

#### Scenario: Candidate rows are not deletable

- **WHEN** any deletion is attempted against the attribution candidate table
- **THEN** storage refuses it; candidate lifecycle changes flow through review decisions only
