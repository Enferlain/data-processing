# automated-identity-resolution Specification

## Purpose

Automated artist identity resolution: a conservative, explainable policy that resolves well-supported identity candidates without an operator decision, records machine decisions with full provenance, and reserves human review for what the policy abstains on.

## Requirements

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

### Requirement: Temporal ownership distinguishes current from historical handle claims

The policy SHALL distinguish current handle ownership (the claimed handle is the account's latest observed handle AND the claim time falls inside the account's observed handle window) from historical agreement (the account's history shows the handle only outside the claim window) and SHALL automatically bind only current-ownership claims. The observed window is SUPPORTING evidence for a reviewed, reversible bind — it is not proof of uninterrupted ownership between first and last observation. Historical-agreement claims SHALL materialize their temporal-window evidence and remain for review as TEMPORALLY UNRESOLVED: the window neither proves nor disproves ownership at claim time, and the policy SHALL NOT classify them as demonstrated renames, dead accounts, or squatters — a dead or renamed handle is never proof a claim was false.

#### Scenario: Current handle ownership binds automatically

- **WHEN** a claimed handle reference's case-insensitive spelling equals the latest observed handle of an account retained under a stable platform id, no other account's history shows the handle, and the claim time falls inside that account's observed handle window
- **THEN** the policy binds the reference to the account through the existing binding machinery with decision author `policy`, the temporal classification `temporal`, and the evidence window; the reference's retargeted candidates then re-evaluate under the identity rules

#### Scenario: Historical agreement never auto-binds

- **WHEN** the only corroboration for a claimed handle is an account that held the handle outside the claim window
- **THEN** the policy does not bind, records the temporal window as evidence, and the claim stays in the human review queue marked temporally unresolved — never classified as a demonstrated rename, dead account, or squatter

### Requirement: Current profile ownership resolves temporally-unresolved claims with independent corroboration

The policy MAY automatically bind a handle claim whose observed window does not contain the claim time when ALL of the following hold: exactly one account's history shows the claimed handle, that account's latest observed handle equals the claim (current ownership), and ONE of two independent artist-side corroborations holds — EITHER its current display name (a DIFFERING value from the claimed handle; the circularity guard) matches one of the subject entity's retained names at a conservative lexical rung (exact or NFKC), OR its retained external links resolve to one of the subject entity's own claimed platform records (a reciprocal declaration — the same evidence family the reciprocal identity rule confirms on). SELF-REFERENTIAL LINKS DO NOT COUNT as reciprocal declarations in any rule: a link resolving to the account's own identity — its platform's reference for its native identifier or latest observed handle, or any reference resolved to the account — restates the claim rather than corroborating it, and a squatter's profile satisfies it exactly as well as the artist's. Conflicts SHALL gate this rule as every other. The observed window remains SUPPORTING evidence — never proof of uninterrupted ownership — and the bind SHALL carry the window and the corroboration values (display name, matched name, and rung; or the reciprocal platform and identifier) as provenance.

#### Scenario: Current-profile alias agreement binds a temporally-unresolved claim

- **WHEN** the sole corroborating account currently holds the claimed handle but its observed window opened after the claim time, and the account's current display name differs from the claim and matches a retained entity name at a conservative rung
- **THEN** the policy binds the reference through the existing binding machinery with decision author `policy`, the retargeted candidate re-evaluates under the identity rules on the next run, and the provenance names the display name, matched name, rung, and window

#### Scenario: A restating display name never binds alone

- **WHEN** the current display name is absent or merely restates the claimed handle, and no reciprocal declaration exists
- **THEN** the policy abstains and the claim remains in the temporally-unresolved review band

#### Scenario: A reciprocal declaration binds where the display name cannot

- **WHEN** the sole corroborating account currently holds the claimed handle, its display name merely restates the claim or is annotated past conservative rung reach, and its retained links resolve to one of the subject entity's own claimed platform records
- **THEN** the policy binds the reference with decision author `policy` and the provenance names the reciprocal platform, identifier, and window; the retargeted candidate re-evaluates under the identity rules on the next run

### Requirement: Machine decisions are recorded with provenance and outranked by operators

Every policy-made decision SHALL be recorded in the decision ledger together with an append-only provenance row (the `decision_provenance` side table, keyed by ledger and decision id) naming decision author `policy`, the policy version, the rule id, and a JSON snapshot of the supporting evidence ids and observed input values; operator decisions need no provenance row — the ledger row itself is the operator record, so absent provenance means operator. Machine decisions SHALL write through the same confirm and binding machinery as operator decisions — identity membership, component rebuild, and downstream functionality SHALL be identical. Operator decisions SHALL deterministically outrank machine decisions through the existing append-only replay and component rebuild; reversing a machine-made identity SHALL require only an operator decision on the same candidate, and no machine decision SHALL ever overwrite a recorded operator decision.

#### Scenario: A machine resolution is reversible by an operator

- **WHEN** an operator rejects a candidate the policy previously confirmed
- **THEN** the identity component is rebuilt from the remaining confirmed decisions, the machine decision row remains in the ledger, and the new operator decision is the effective verdict

#### Scenario: Provenance distinguishes decision authors

- **WHEN** the decision ledger is queried
- **THEN** decisions joined to their provenance rows carry author `policy` with policy version, rule id, and inputs, decisions without a provenance row are unambiguously operator decisions, and provenance rows are append-only

### Requirement: Resolution evidence is materialized from acquired metadata

The system SHALL materialize machine-consumable evidence rows on candidates from signals it already retains: alias agreement between an account's observed handle/display name and the subject entity's retained names (with the lexical-ladder rung), reciprocal declarations from the target account's retained external links resolving to the subject entity's own platform record, and temporal handle-window classifications. Materialization SHALL be idempotent — repeated runs SHALL NOT duplicate evidence rows — and newly acquired evidence SHALL become available to the policy without requiring a separate operator instruction.

#### Scenario: Acquired profile metadata becomes alias evidence

- **WHEN** an acquisition pass materializes a target account's profile snapshot whose handle or display name matches the subject entity's retained names
- **THEN** the next resolution run records alias-agreement evidence on the candidate naming the rung and both raw spellings, without an operator instruction

#### Scenario: Reciprocal link becomes corroboration evidence

- **WHEN** the target account's retained external links contain a reference resolving to the subject entity's own platform record — other than a self-referential link resolving to the account's own identity, which restates the claim rather than corroborating it
- **THEN** the resolution run records reciprocal-link evidence on the candidate, and the identity rule for reciprocal corroboration may fire when all its other conditions hold

### Requirement: Resolution runs report a dry-run simulation before application

`catalog resolve run --dry-run` SHALL evaluate the policy over every pending candidate WITHOUT writing decisions and SHALL report: per-rule resolution counts, the abstention counts with reasons, representative examples per rule with their consumed evidence, and conflict cases. `--apply` SHALL write the decisions the dry-run shape describes, bounded per run, and SHALL be gated on the dry-run report's decision-shape digest — the operator's stratified-sample validation binds the apply to exactly the validated decision shape. This gate is the INITIAL-validation protocol: once the operator has validated the policy itself (stratified sample reviewed, digest acknowledged, first apply audited), the integrated workflow mode (`--auto`) SHALL evaluate and apply within one run without a per-batch acknowledgement — the report is still produced, decisions still carry provenance, conflict gates still fire, and reversal still costs one operator decision.

#### Scenario: Dry-run reports without deciding

- **WHEN** the operator runs the resolution in dry-run mode
- **THEN** no candidate state, decision row, identity, or binding changes, and the report lists what each rule would resolve with its evidence

#### Scenario: Apply is bounded and idempotent

- **WHEN** the operator applies the policy
- **THEN** each already-resolved candidate is skipped, the run is bounded by an explicit candidate count, and a re-run resolves nothing already resolved

#### Scenario: The integrated workflow applies per batch without per-batch approval

- **WHEN** a resolution run executes in integrated workflow mode after the policy's initial operator validation
- **THEN** the run materializes evidence, evaluates every rule, applies its accepted decisions through the reviewed machinery with provenance, and reports the same decision shape a dry-run would — no per-batch operator acknowledgement is required
