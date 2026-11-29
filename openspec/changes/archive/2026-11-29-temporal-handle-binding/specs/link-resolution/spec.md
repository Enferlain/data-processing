## MODIFIED requirements

### Requirement: Handle references report temporal account evidence
The system SHALL report handle-kind account platform references joined against recovered
account snapshot handle history as review evidence, scoped to the reference's platform — a
handle is a platform-namespaced label, and accounts of other platforms never candidate. The
report SHALL emit, per reference, every candidate account on that platform whose snapshot
history shows the claimed handle, with the claim's observation time, the account's first and
last observation under that handle, the account's latest handle, the distinct-handle count,
and a rename flag; each corroborated row SHALL state whether corroboration is temporal (the
account already held the handle when the claim was observed) or historical (the account
acquired the handle only after the claim was observed, or the claim time is unknown), and the
row SHALL carry an ambiguity flag when more than one candidate account shows the handle. A
claim from an artist directory remains a unilateral attribution claim; corroboration means the
account itself was observed under the claimed handle. The report SHALL carry claim provenance
and SHALL be read-only.

#### Scenario: Directory claim matches observed handle history

- **WHEN** a handle-kind account reference is claimed by an attribution candidate and an
  account on the same platform shows that handle in its history
- **THEN** the report emits a candidate row with the first observation time of the claimed
  handle and the claim's observation time

#### Scenario: Temporal ownership distinguished from historical agreement

- **WHEN** the account's first observation under the claimed handle precedes the claim's
  observation time
- **THEN** the candidate row is marked temporal; and when the account only acquired the
  handle after the claim was observed the row is marked historical

#### Scenario: Ambiguous handle reuse is marked

- **WHEN** more than one account on the platform shows the claimed handle in its history
- **THEN** every candidate row for the reference carries an ambiguity flag

#### Scenario: Same-name accounts on other platforms never candidate

- **WHEN** an account on a different platform carries an equal-cased handle
- **THEN** it does not appear as a candidate for the reference

#### Scenario: Claimed handle matches no account

- **WHEN** a handle-kind account reference is claimed and no account on the platform shows
  that handle
- **THEN** the report emits one unilateral row for the reference with no candidate account

#### Scenario: Renamed account flags the historical handle

- **WHEN** the claimed handle was observed on an account at an earlier time and the
  account's latest snapshot carries a different handle
- **THEN** the candidate row carries a rename flag with both handles and the report proposes
  no merge

#### Scenario: Handle agreement never confirms identity

- **WHEN** the report emits corroborated rows for a handle reference
- **THEN** no platform reference is resolved, no attribution candidate changes state, and no
  identity is created or confirmed

## ADDED requirements

### Requirement: Handle references bind to accounts through reviewed decisions
The system SHALL provide an operator-gated binding of a handle-kind account reference to a
specific stable account using the recovered temporal evidence. A binding SHALL fail closed
unless the reference is an unresolved handle-kind account reference and the account's snapshot
history on the reference's platform shows the claimed handle; a binding decision SHALL be
recorded append-only with the evidence (handle first and last observed on the account, the
claim's observation time) and an optional note. Binding SHALL resolve the reference and
retarget pending attribution candidates to the account so the normal confirmation path can
proceed; releasing SHALL reverse the live state — the reference un-resolves and candidates
still pending against the binding un-retarget — while confirmed candidates keep their own
retained decisions. One live binding per reference; binding a different account requires
release first.

#### Scenario: Operator binds a corroborated claim

- **WHEN** the operator binds a handle reference to an account whose history shows the
  handle on the reference's platform
- **THEN** the reference resolves to the account, pending attribution candidates targeting it
  gain the account target while retaining the reference, and the append-only decision records
  the evidence

#### Scenario: Binding without evidence fails closed

- **WHEN** the operator binds a reference to an account whose history does not show the
  claimed handle, or shows it on another platform
- **THEN** the binding fails, nothing is written, and the diagnostic names the missing evidence

#### Scenario: Confirmation after binding joins the identity

- **WHEN** a binding retargets a pending attribution candidate and the operator confirms it
- **THEN** the confirmation follows the normal stable-id path and the entity and account join
  one identity without manual SQL

#### Scenario: Release reverses the live state only

- **WHEN** the operator releases a binding while its candidate is still pending
- **THEN** the reference un-resolves, the candidate loses its account target, and both
  decisions remain in the ledger; a candidate confirmed before release keeps its decisions and
  membership
