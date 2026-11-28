## ADDED requirements

### Requirement: Attribution confirmation resolves references and joins identities
The system SHALL, on explicit confirmation of a same-identity attribution candidate, resolve its
target like an account candidate: a stable-id account reference creates the metadata-empty
account from platform and native id when absent (without fabricating a handle or name), resolves
the reference, and records the account target on the candidate while retaining the reference as
claim provenance. Confirmation SHALL join one identity holding both the subject attribution
entity and the target account as members, with the candidate and decision recorded as membership
provenance; attribution entities SHALL hold membership directly, so two entities confirmed to the
same account share one identity without any social account acting as an intermediary. A
handle-kind reference SHALL NOT confirm: the attempt fails with an actionable diagnostic naming
the temporal handle-resolution path, records nothing, and the candidate stays pending.

#### Scenario: Confirm a stable-id directory claim

- **WHEN** a user confirms a same-identity attribution candidate whose target reference exposes a
  stable native account id not yet in the catalog
- **THEN** the metadata-empty account is created from the platform and native id, the reference
  resolves to it, and one identity holds the attribution entity and the account with the
  candidate and decision as provenance

#### Scenario: Two entities join one identity directly

- **WHEN** two attribution entities on different platforms are each confirmed to the same account
- **THEN** both entities are direct members of one identity alongside the account, and the
  account is a member, not a bridge

#### Scenario: Handle reference defers

- **WHEN** a user confirms an attribution candidate whose target reference is handle-kind
- **THEN** the attempt fails naming the temporal handle-resolution path, nothing is recorded, and
  the candidate remains pending

#### Scenario: Confirmed claim keeps its provenance

- **WHEN** an attribution candidate is confirmed
- **THEN** the candidate retains its target reference and the handle-resolution report continues
  to show the claim with its confirmed state

### Requirement: Attribution confirmation conflicts are recorded and fail closed
The system SHALL detect contradicting evidence before confirming a same-identity attribution
candidate: a rejected decision on another candidate pairing the same attribution entity with the
same account or reference, or the entity and target account already holding memberships in
different identities. Detection SHALL record an append-only conflict row naming the candidate and
the conflict, and the confirmation SHALL fail with the conflict named, leaving the candidate
pending with no decision recorded. Re-reviewing the same candidate after an earlier rejection
SHALL NOT conflict.

#### Scenario: Previously rejected pair

- **WHEN** a user confirms a candidate pairing an entity and account whose pairing was rejected on
  another candidate
- **THEN** an append-only conflict row is recorded, the confirmation fails naming the rejected
  claim, and the candidate remains pending

#### Scenario: Existing identities disagree

- **WHEN** the attribution entity and the target account already belong to different identities
- **THEN** an append-only conflict row is recorded and the confirmation fails without merging the
  identities

#### Scenario: Changing one's mind on the same candidate

- **WHEN** a user confirms a candidate they previously rejected and no other contradiction exists
- **THEN** the confirmation proceeds normally and the earlier rejection remains in history

### Requirement: Attribution membership reverses with the decision ledger retained
Reversing a confirmed attribution candidate SHALL recompute identity membership from the
remaining confirmed candidates, removing the entity's membership and the membership of any
account held only by the reversed claim, while account creation and reference resolution remain
retained facts and every decision remains in the append-only ledger. Identity recomputation SHALL
consider account and attribution confirmations together so that membership on either side is
never orphaned by a merge or reversal on the other.

#### Scenario: Un-confirm empties the identity

- **WHEN** a confirmed entity-account pair is reversed and no other confirmed candidate holds
  either member
- **THEN** both memberships are removed, the emptied identity is deleted, and the decision
  history is fully retained

#### Scenario: Residual component survives

- **WHEN** a reversed candidate's members are also held by other confirmed candidates
- **THEN** only the members losing all support are removed and the residual component keeps its
  identity

#### Scenario: Account-side merge keeps entity membership

- **WHEN** an account confirmation merges an identity that contains attribution entities into
  another identity
- **THEN** the entities remain members of the merged identity

#### Scenario: Confirmed entity is an expansion target

- **WHEN** an attribution entity holds a confirmed identity membership
- **THEN** it remains selectable as an explicit library-expansion target
