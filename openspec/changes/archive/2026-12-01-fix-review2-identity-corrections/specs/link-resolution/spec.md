## MODIFIED requirements

### Requirement: Handle references report temporal account evidence
The system SHALL report handle-kind account platform references joined against recovered
account snapshot handle history as review evidence, scoped to the reference's platform — a
handle is a platform-namespaced label, and accounts of other platforms never candidate. The
report SHALL emit, per reference, every candidate account on that platform whose snapshot
history shows the claimed handle, with the claim's observation time, the account's first and
last observation under that handle, the account's latest handle, the distinct-handle count,
and a rename flag; each corroborated row SHALL state whether corroboration is temporal (the
account's observation window for the claimed handle contains the claim's observation time —
the account held the handle when the claim was observed) or historical (the window does not
contain the claim: the account acquired the handle only after the claim — handle-reuse risk —
or had renamed away before the claim was observed), and the row SHALL carry an ambiguity flag
when more than one candidate account shows the handle. A claim from an artist directory remains
a unilateral attribution claim; corroboration means the account itself was observed under the
claimed handle. The report SHALL carry claim provenance and SHALL be read-only.

#### Scenario: Directory claim matches observed handle history

- **WHEN** a handle-kind account reference is claimed by an attribution candidate and an
  account on the same platform shows that handle in its history
- **THEN** the report emits a candidate row with the first observation time of the claimed
  handle and the claim's observation time

#### Scenario: Temporal ownership requires the window to contain the claim

- **WHEN** the account's observation window for the claimed handle contains the claim's
  observation time (first observation at or before the claim, the handle's last observation
  at or after it)
- **THEN** the candidate row is marked temporal

#### Scenario: Historical agreement covers both sides of the window

- **WHEN** the account acquired the claimed handle only after the claim was observed, or the
  account's last observation under the handle precedes the claim (it renamed away before the
  directory claim was recorded)
- **THEN** the candidate row is marked historical, not temporal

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
