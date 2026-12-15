# Spec Delta

## Purpose

Extend the automated identity-resolution policy with the portfolio-link acceptance rule: verified work overlap corroborating a provider-declared link.

## MODIFIED Requirements

### Requirement: The resolution policy resolves candidates from evidence combinations

The system SHALL evaluate pending identity candidates against a versioned resolution policy whose acceptance rules are defined over named evidence COMBINATIONS — provider-declared profile links, alias agreement between acquired profile metadata and retained entity names, reciprocal profile links, temporal handle-window evidence, and verified work overlap corroborating a provider-declared link — and SHALL NOT accept on a bare numeric score threshold alone. Every rule SHALL name the inputs it consumed, and a candidate SHALL resolve only when the rule's full combination holds. The policy version SHALL be recorded with every decision it makes.

#### Scenario: Declared link plus alias agreement resolves

- **WHEN** a pending candidate carries provider-declared `official_link` evidence, the linked account is materialized under a stable platform id with an observed snapshot, the account's observed handle or display name matches a retained entity name or alias at any lexical-ladder rung, no conflict exists, and the declaration is the entity's latest for that URL family
- **THEN** the policy confirms the candidate as same-identity through the existing confirm machinery, recording decision author `policy`, the policy version, the rule id, and the consumed evidence ids and observed values

#### Scenario: Declared link plus verified work overlap resolves

- **WHEN** a pending candidate carries provider-declared `official_link` evidence, its alias agreement does not reach any rule (renamed or unrelated metadata), no reciprocal declaration exists, and at least 3 distinct works attributed to the subject entity share file-verified md5s with the target account's author-participating posts, with no standing conflict
- **THEN** the policy confirms the candidate through the existing confirm machinery, recording decision author `policy`, the rule id, and the shared-verified-work count as provenance

#### Scenario: Work overlap below the threshold abstains

- **WHEN** fewer than 3 distinct works share verified md5s between the entity's attributed works and the target account's posts
- **THEN** the overlap materializes as weak portfolio evidence and the candidate remains pending; the count never substitutes for the combination

#### Scenario: Insufficient combination abstains

- **WHEN** a candidate's evidence does not satisfy any rule's full combination
- **THEN** the policy records an abstention with the reason and the candidate remains in the human review queue

#### Scenario: A bare score never resolves

- **WHEN** a candidate's calibrated score is high but its evidence rows do not satisfy a rule's combination
- **THEN** the policy does not confirm the candidate
