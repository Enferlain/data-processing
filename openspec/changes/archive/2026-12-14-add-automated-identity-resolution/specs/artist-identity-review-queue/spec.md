# Spec Delta

## Purpose

Amend the artist identity review queue: after the automated resolution policy exists, the queue is the abstention surface — what the policy declined — and machine-made resolutions remain inspectable from the queue context.

## ADDED Requirements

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
