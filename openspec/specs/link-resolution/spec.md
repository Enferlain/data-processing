# link-resolution Specification

## Purpose
TBD - created by archiving change add-link-driven-ingest. Update Purpose after archive.

## Requirements

### Requirement: Supported-site URLs resolve offline to fetch targets
The system SHALL resolve a post URL from any registered platform to its platform
key, fetch operation, and adapter target by parsing alone — no network access and
no catalog state. Resolution SHALL accept the canonical URL form each platform's
normalizer emits plus the common pasted variants (`www.`/`en/`/`.json` forms,
equivalent family hosts, legacy query forms). Unsupported hosts, non-HTTPS
schemes, and malformed identifiers SHALL fail with an actionable message before
any request is made.

#### Scenario: Canonical URL round-trips
- **WHEN** a URL is resolved that a platform's normalizer itself would emit
- **THEN** the resolution reports that platform, the fetch-post operation, the
  adapter target, and the same canonical URL

#### Scenario: Unsupported link
- **WHEN** a URL's host is claimed by no registered platform
- **THEN** resolution fails naming the host without contacting it

### Requirement: Fetch composes resolution with the platform's real sync path
The fetch command SHALL sync a resolved link through the same adapter
construction, credential resolution, pacing floors, and budget limits as the
platform's dedicated metadata command, and SHALL support stopping after
resolution without opening the catalog. Its report SHALL name the resolved
platform, target, canonical URL, and the sync result.

#### Scenario: Link-driven fetch
- **WHEN** an operator fetches a supported post URL against a catalog
- **THEN** the metadata sync runs for the resolved platform and target and the
  run result is reported

#### Scenario: Resolve only
- **WHEN** the command runs with resolve-only
- **THEN** it reports the resolution and performs no catalog or network access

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
