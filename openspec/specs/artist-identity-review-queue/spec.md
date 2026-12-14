# artist-identity-review-queue Specification

## Purpose

A read-only projection that turns the pending artist-identity candidate
population into a prioritized, artist-grouped review queue: underlying
propositions with classified evidence, surfaced conflicts and temporal
uncertainty, and a representative ordering — consumed identically by the CLI
and the browser review interface.

## Requirements

### Requirement: Candidates group into underlying propositions

The review queue SHALL group pending identity candidates by their underlying
proposition — one subject attribution entity related to one target (a resolved
account, a resolved attribution entity, or an unresolved platform reference) —
so candidate rows that restate the same proposition appear as one reviewable
unit, and the queue SHALL report how many candidate rows each proposition
consolidates.

#### Scenario: Restated candidate rows collapse

- **WHEN** two pending candidate rows assert the same subject entity related
  to the same target reference
- **THEN** the queue presents one proposition carrying both rows, and the
  proposition reports the consolidated row count

### Requirement: Propositions group by artist

The queue SHALL group propositions by their subject artist (the attribution
entity, or the confirmed identity the entity belongs to), and SHALL report
each artist's proposition count so review can be worked in concentrated
artist batches.

#### Scenario: Artist concentration is visible

- **WHEN** one artist's entity is the subject of multiple pending propositions
- **THEN** the queue reports those propositions under one artist group with
  the group's proposition count

### Requirement: Evidence is classified by claim source and independence

Each proposition SHALL classify its supporting evidence into claim-source
kinds — unilateral directory claim (an artist-URL row), account self-claim
(the account's own profile observation), lexical name agreement, and
portfolio overlap — and SHALL distinguish evidence that restates one source
link from evidence arriving through independent claim directions.

#### Scenario: Directory claim and self-claim are distinguished

- **WHEN** a proposition's evidence includes an artist-URL row claiming an
  account handle and a bio-observation on that account
- **THEN** the proposition reports both claim-source kinds separately and
  counts its independent claim directions

### Requirement: Conflicts, bridges, and temporal uncertainty are surfaced

The queue SHALL flag each proposition by its risk shape, distinguishing
same-platform competition, cross-platform bridge, confirmed-identity merge
conflict, and handle temporal uncertainty from one another and from
unflagged propositions.

#### Scenario: Confirmed-identity merge conflict is flagged

- **WHEN** the subject entity and the target entity already belong to
  different confirmed identities
- **THEN** the queue flags their proposition as a merge conflict

#### Scenario: Same-platform competition is flagged

- **WHEN** multiple subject entities on the same platform claim one target
- **THEN** the queue flags each of those propositions with same-platform
  competition

#### Scenario: Cross-platform bridge is not mislabeled a conflict

- **WHEN** a danbooru artist entity and an e621 artist entity of the same
  artist both claim the same X handle
- **THEN** the queue flags the propositions as a cross-platform bridge, not
  as same-platform competition

#### Scenario: Historical handle corroboration flags temporal uncertainty

- **WHEN** a claimed handle is corroborated only by an account observation
  that postdates the claim observation
- **THEN** the queue flags the proposition with temporal uncertainty rather
  than treating the corroboration as independent support

### Requirement: The queue orders a representative review sequence

The queue SHALL order propositions for review: flagged propositions
(conflicts, competition, temporal uncertainty) first, then unflagged
propositions ranked by independent claim directions and name agreement
(the representative high-confidence set), then the remainder — and SHALL
expose the ordering, the flags, and the classification in one projection
result.

#### Scenario: Flagged propositions precede the clean head

- **WHEN** the queue contains both a merge-conflict proposition and an
  unflagged name-matched proposition
- **THEN** the merge-conflict proposition orders before the unflagged one,
  and the unflagged proposition's ranking inputs (independent directions,
  name agreement) are reported with it

### Requirement: The projection is read-only

The queue projection SHALL NOT record decisions, confirm candidates, bind
platform references, or mutate any candidate, review, or identity state; its
output is evidence for reviewed decisions made elsewhere.

#### Scenario: Queue construction leaves no review-state writes

- **WHEN** the projection is built against a catalog with pending candidates
- **THEN** no candidate state, decision row, reference resolution, or identity
  membership changes as a result

### Requirement: CLI and browser consume the same queue

The CLI queue command and the browser review interface SHALL consume the same
projection, producing identical proposition grouping, classification, flags,
and ordering for the same catalog state.

#### Scenario: Identical ordering across surfaces

- **WHEN** the queue is rendered by the CLI command and loaded by the browser
  review interface against the same unchanged catalog
- **THEN** both surfaces present the same propositions in the same order with
  the same flags and classification

### Requirement: The queue reflects policy abstentions and machine resolutions

The review queue SHALL present only candidates the resolution policy has not resolved: a candidate confirmed by the policy SHALL leave the pending queue exactly as an operator-confirmed one does, through the same projection refresh. The queue's proposition statements and reason text SHALL name when a sibling proposition of the same artist was resolved by policy (author `policy`, rule id) so the operator sees what automation already settled. Machine-resolved candidates SHALL remain inspectable — their decision ledger rows, provenance, and evidence — and an operator SHALL be able to reverse one by deciding the same candidate through the existing review flow.

#### Scenario: A policy-confirmed candidate leaves the queue

- **WHEN** the resolution policy confirms a candidate during an apply run
- **THEN** the next queue build excludes it, and no operator action is required for the resolution to stand

#### Scenario: The queue names policy-settled siblings

- **WHEN** an artist has one proposition resolved by the policy and another still pending
- **THEN** the pending proposition's queue page names the policy resolution of its sibling with the rule id

#### Scenario: An operator reverses a policy resolution

- **WHEN** an operator rejects a candidate that the policy previously confirmed
- **THEN** the identity component rebuilds from the remaining decisions and the queue reflects the reversal, while the machine decision row remains in the ledger as history
