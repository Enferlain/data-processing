# Spec Delta

## Purpose

Amend the bounded candidate lookup capability: lookup results remain non-authoritative inputs, but a candidate they support may now be resolved by the automated identity-resolution policy under its evidence-combination rules, not only by an operator click.

## MODIFIED Requirements

### Requirement: Existing review decisions remain authoritative

Lookup SHALL feed compatible results into the existing typed account/post candidate and evidence ledger. It MUST preserve prior pending, confirmed, and rejected decisions, and MUST NOT recreate a rejected candidate under a new identity from unchanged evidence. A lookup-fed candidate is resolved either by the automated identity-resolution policy when one of its rules' full evidence combinations holds and no conflict exists, or by an operator decision through explicit confirmation; lookup itself never resolves, and the policy never overrides a recorded operator decision.

#### Scenario: Lookup strengthens a rejected candidate

- **WHEN** a later run adds new evidence to a previously rejected post candidate
- **THEN** the evidence generation advances while the rejection and its decision history remain intact for explicit reconsideration

#### Scenario: Lookup finds an artist profile URL

- **WHEN** a booru artist record contains a stable Pixiv account URL
- **THEN** that URL may produce a typed account reference and review candidate, while the artist record itself remains attribution evidence rather than an account

#### Scenario: The policy resolves a lookup-fed candidate only under its rules

- **WHEN** a lookup-fed candidate's evidence satisfies a resolution rule's full combination and no conflict exists
- **THEN** the policy confirms it through the reviewed-confirm machinery with machine-decision provenance; otherwise the candidate remains pending for operator review
