# Spec Delta

## Purpose

Amend the automated identity-resolution capability (operator feedback 2026-12-15): conflict and competition semantics become identity-aware — two provider representations of one artist are one claimant — and the portfolio-link rule counts distinct work components through the work-equivalence machinery, never raw hashes.

## MODIFIED Requirements

### Requirement: Conflicts always gate the policy

The resolution policy SHALL evaluate the same conflict families the reviewed confirm path enforces — rejected same-identity priors on the pair, the subject and target already belonging to different confirmed identities — plus same-platform competition and ambiguity among corroborating accounts, and SHALL fail closed: no rule SHALL fire on a candidate with any standing conflict. Conflict evaluation SHALL be identity-aware in both directions: a rejected same-identity prior recorded through ANY representation of the artist (any attribution entity sharing the subject's CONFIRMED identity) SHALL fail-close the pair, and a competing pending claim whose subject shares the CONFIRMED identity of the evaluated candidate's subject SHALL NOT count as competition — one artist in two provider representations is one claimant, not a contested target.

#### Scenario: Same-platform competition blocks resolution

- **WHEN** a candidate qualifies under a rule but another entity's candidate — an entity sharing no confirmed identity with the subject — competes for the same target account on the same platform
- **THEN** the policy abstains and the conflict is recorded in the simulation and apply reports

#### Scenario: Identity contradiction blocks resolution

- **WHEN** confirming a candidate would place its subject entity and target account into different already-confirmed identities
- **THEN** the policy does not confirm, and the abstention names the contradiction

#### Scenario: Same-identity claimants are not competition

- **WHEN** two pending candidates claim the same target account from subjects that share a confirmed identity (two provider representations of one artist)
- **THEN** neither blocks the other: each is evaluated on its own evidence, and the well-supported claim resolves

#### Scenario: A rejection through one representation blocks its siblings

- **WHEN** an operator rejected an artist-target pairing through one representation of the artist and the policy evaluates a claim to the same pairing made through another same-identity representation
- **THEN** the rejected-same-identity conflict fires and the claim does not confirm

### Requirement: The resolution policy resolves candidates from evidence combinations

The system SHALL evaluate pending identity candidates against a versioned resolution policy whose acceptance rules are defined over named evidence COMBINATIONS — provider-declared profile links, alias agreement between acquired profile metadata and retained entity names, reciprocal profile links, temporal handle-window evidence, and verified work overlap corroborating a provider-declared link — and SHALL NOT accept on a bare numeric score threshold alone. Every rule SHALL name the inputs it consumed, and a candidate SHALL resolve only when the rule's full combination holds. Work overlap SHALL be counted in distinct work components derived through the work-equivalence machinery (declared and file-verified byte identity by hash value, work anchors, reviewed relationships, operator labels) — never as distinct raw hashes, so multiple pages or re-encoded versions of one work cannot inflate a threshold. For the portfolio-link rule, a component SHALL count only when the overlap is file-verified on the account side: some hash value the component contains is BOTH declared on an entity-side post AND file-verified on an account-side post by the acquisition channel. Components bound only by declared hashes or structural edges (work anchors, reviewed relationships, operator labels) are corroborating evidence and SHALL NOT be counted or described as file-verified overlap. The policy version SHALL be recorded with every decision it makes.

#### Scenario: Declared link plus alias agreement resolves

- **WHEN** a pending candidate carries provider-declared `official_link` evidence, the linked account is materialized under a stable platform id with an observed snapshot, the account's observed handle or display name matches a retained entity name or alias at any lexical-ladder rung, no conflict exists, and the declaration is the entity's latest for that URL family
- **THEN** the policy confirms the candidate as same-identity through the existing confirm machinery, recording decision author `policy`, the policy version, the rule id, and the consumed evidence ids and observed values

#### Scenario: Declared link plus verified work overlap resolves

- **WHEN** a pending candidate carries provider-declared `official_link` evidence, its alias agreement does not reach any rule (renamed or unrelated metadata), no reciprocal declaration exists, and at least 3 distinct work components span the subject entity's attributed works and the target account's author-participating posts — each counting component carrying a hash value that is BOTH declared on an entity-side post AND file-verified on an account-side post — with no standing conflict
- **THEN** the policy confirms the candidate through the existing confirm machinery, recording decision author `policy`, the rule id, the file-verified shared-component count, the total shared-component count, and the component binding kinds as provenance

#### Scenario: Work overlap below the threshold abstains

- **WHEN** fewer than 3 file-verified shared work components span the entity's attributed works and the target account's posts (components bound only by declared hashes or structural edges do not count)
- **THEN** the overlap materializes as weak portfolio evidence and the candidate remains pending; the count never substitutes for the combination

#### Scenario: Declared-only and structural components are not file-verified overlap

- **WHEN** the entity's attributed posts and the account's posts share work components bound only by declared hash values (no verified bytes on either side) or only by structural edges (work anchors, reviewed relationships, operator labels)
- **THEN** the portfolio-link rule abstains and its abstention names the file-verified overlap count; those components remain corroborating evidence (portfolio-overlap materialization, entity-portfolio rules) and are never described as file-verified overlap

#### Scenario: One multi-page work counts once

- **WHEN** the only shared works are multiple pages or re-encoded versions of a single work (however many distinct hashes they carry)
- **THEN** they count as one work component and the candidate does not satisfy a 3-work threshold

#### Scenario: Insufficient combination abstains

- **WHEN** a candidate's evidence does not satisfy any rule's full combination
- **THEN** the policy records an abstention with the reason and the candidate remains in the human review queue

#### Scenario: A bare score never resolves

- **WHEN** a candidate's calibrated score is high but its evidence rows do not satisfy a rule's combination
- **THEN** the policy does not confirm the candidate
