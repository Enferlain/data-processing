# Spec Delta

## Purpose

Extend the automated identity-resolution policy with entity-to-entity acceptance: work-graph candidates (attribution entity to attribution entity) resolve from shared work components plus independent name corroboration.

## ADDED Requirements

### Requirement: Entity pairs resolve from shared works plus name agreement

The policy SHALL evaluate pending entity-to-entity candidates (both sides retained attribution entities) for automatic confirmation when ALL of the following hold: at least 3 distinct work components are shared between the two entities' attributed works (components derived through the work-equivalence machinery — never raw hashes, so mirrors and multi-page works cannot inflate the count), the two entities are retained on DIFFERENT platforms (a same-platform pair is one provider's own records and carries no independent corroboration), their retained names agree at a conservative lexical rung (exact or NFKC — the collaboration-collision guard: two distinct artists sharing collaborative works never share names), and no standing conflict exists (the entity-pair conflict shape, with identity-peer expansion). The confirm SHALL record decision author `policy`, the policy version, the rule id, the shared-component count, the component binding kinds, the agreement rung, and both matched names as provenance.

#### Scenario: Cross-platform pair with shared works and name agreement resolves

- **WHEN** a pending candidate pairs two attribution entities on different platforms, at least 3 distinct work components span both entities' attributed works, their retained names agree at exact or NFKC rung, and no conflict stands
- **THEN** the policy confirms the pair through the existing confirm machinery, joining both entities into one identity, with the component count and matched names recorded as provenance

#### Scenario: Same-platform pairs never resolve

- **WHEN** the two entities of a candidate are retained on the same platform
- **THEN** the policy abstains regardless of work overlap

#### Scenario: Work overlap without name agreement never resolves

- **WHEN** two entities share three or more work components but no retained name pair agrees at a conservative rung
- **THEN** the policy abstains — the collaboration-collision shape: shared works between distinct artists are corroboration only when the names corroborate the identity

#### Scenario: Below the component threshold abstains

- **WHEN** fewer than 3 distinct work components span the two entities' attributed works
- **THEN** the overlap is evidence and the candidate remains pending
