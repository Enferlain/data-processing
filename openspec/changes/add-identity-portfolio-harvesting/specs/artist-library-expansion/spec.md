## ADDED Requirements

### Requirement: Identity portfolio holdings are reportable offline

The system SHALL provide an offline, read-only portfolio report for one or
more confirmed identities: it enumerates every member's works — attribution
entities' posts through retained tag links, accounts' posts through
participation — resolves them into work components, and classifies each
component's coverage as file-verified (some occurrence's bytes are verified),
metadata-only (occurrences exist, none verified), or listed-without-occurrence
(a member's post exists with no media occurrence). The report SHALL name, per
component, the member sides holding it, the acquisition-candidate occurrence
selection references for uncovered components, and per-identity totals; it
MUST issue no provider request and write no catalog state. A component whose
works are held only by other identities' members is not part of the identity's
portfolio and MUST NOT count toward its totals.

#### Scenario: butterchalk portfolio reads identity 2 end to end

- **WHEN** the operator requests the portfolio report for butterchalk's
  confirmed identity
- **THEN** the report enumerates the danbooru, e621, and sankaku entities'
  attributed works and the x and pixiv accounts' participating posts, groups
  them into work components, and classifies each as file-verified,
  metadata-only, or listed-without-occurrence, with per-identity totals

#### Scenario: Mirrors collapse into one component row

- **WHEN** several members hold byte-identical or reviewed-same copies of one
  work
- **THEN** the report counts one component naming every holding member side,
  not one row per copy

#### Scenario: Uncovered components carry acquisition references

- **WHEN** a metadata-only or listed-without-occurrence component has an
  occurrence with a remote URL
- **THEN** the report names that occurrence's stable selection reference so the
  existing acquisition planner accepts it without translation

#### Scenario: The report is offline and side-effect free

- **WHEN** the portfolio report runs
- **THEN** no provider request is issued and no catalog state changes
