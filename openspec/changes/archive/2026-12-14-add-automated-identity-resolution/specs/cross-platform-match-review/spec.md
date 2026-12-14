# Spec Delta

## Purpose

Amend the cross-platform match-review capability: the review-only identity restriction is superseded by the calibrated resolution policy (`automated-identity-resolution`), with review reserved for what the policy abstains on.

## MODIFIED Requirements

### Requirement: Lexical name agreement produces reviewable evidence

The system SHALL generate reviewable identity evidence from lexical name agreement across the catalog's retained identifiers — provider artist tags, attribution entity names and aliases, and current and historical account handles and display names — using a measured normalization ladder (exact, NFKC-casefolded, separator-normalized, compact) whose keys are always derived alongside the raw spelling and never replace it. Lexical agreement SHALL flow through the existing candidate, evidence, and review contracts — evidence rows naming the rung and both raw spellings, scored under the calibrated policy as weak name evidence. The automated resolution policy MAY confirm a candidate when one of its rules' full evidence combinations holds and no conflict exists; in every other case the evidence SHALL remain reviewable and the candidate SHALL wait for an operator decision. Agreement between different providers over the same normalized key SHALL be reported as cross-provider agreement evidence, distinct from competing same-provider records (ambiguity). External index name hits SHALL record as session-scoped leads with the provider artist-page URL and the index snapshot revision, preserving the index's age and evidence provenance — never bulk-copied into the catalog — and re-running after an index refresh SHALL reproduce the measurement without implementation changes. An artist tag linked to several retained entities SHALL stand for all of them in the identifier pool — one link is never picked arbitrarily — and an artist's active status SHALL be read from the artist record, never from whichever alias name matched.

#### Scenario: A catalog artist tag matches both provider indexes

- **WHEN** the lexical pass probes a catalog identifier whose normalized key hits entries in both the e621 and danbooru artist indexes at the same rung
- **THEN** one lead records per provider with the artist-page URL and snapshot revision, and the measurement reports the pair as cross-provider agreement, not ambiguity

#### Scenario: Same-provider competition is reported as ambiguity

- **WHEN** one normalized key matches several distinct artists on the same provider index
- **THEN** the measurement reports the ambiguity with the candidate count and representative examples, and no lead is silently deduplicated away from review

#### Scenario: Entity-name agreement produces a candidate

- **WHEN** a retained attribution entity's name agrees with another retained entity's name or an account identifier at a rung
- **THEN** an attribution candidate records with evidence naming the rung and both raw spellings, scored as weak evidence, and stays pending until it is resolved by the policy's rules or reviewed

#### Scenario: The ladder never destroys spellings

- **WHEN** names carry qualifiers or provider-specific separators
- **THEN** normalized keys are derived per rung while every output carries the raw spelling, and re-normalizing is idempotent

#### Scenario: Per-rung measurement accompanies every run

- **WHEN** the lexical pass runs
- **THEN** the report carries per-rung pool sizes, hit counts, collisions, ambiguity distributions, candidate and lead yield, and representative examples

#### Scenario: A refreshed index re-measures unchanged

- **WHEN** an artist index re-imports under a new snapshot revision and the pass re-runs
- **THEN** leads and measurements regenerate under the new revision with no matching changes

#### Scenario: A tag linked to several entities stands for all of them

- **WHEN** an artist-category tag carries retained links to two attribution entities and its spelling matches an index artist
- **THEN** the pool item carries both entities, both participate in candidate generation, and no arbitrary single link is selected

#### Scenario: An inactive artist matched through an alias keeps its status

- **WHEN** an inactive index artist is reached through a matching alias name
- **THEN** the recorded lead carries the artist record's inactive status, not the status of the alias row that matched

#### Scenario: The resolution policy confirms a well-supported candidate

- **WHEN** a candidate's evidence satisfies a resolution rule's full combination and the conflict gates pass
- **THEN** the candidate is confirmed through the reviewed-confirm machinery with machine-decision provenance, and no operator action is required

### Requirement: Provider lookup evidence remains non-authoritative

The match-review system SHALL accept versioned evidence produced by bounded provider lookup while retaining the evidence's query strategy, seed direction, provider observation, and strength classification. Lookup evidence MUST NOT bypass typed candidate rules, stable-ID requirements for account targets, or append-only decisions. A candidate carrying lookup evidence is confirmed either by the automated resolution policy when one of its rules' full evidence combinations holds and no conflict exists, or by an operator decision through explicit confirmation. The resolution policy MUST NOT reverse or overwrite a recorded operator decision; an operator decision on a candidate previously resolved by policy takes precedence through the existing append-only replay and component rebuild.

#### Scenario: Source and hash evidence support one post candidate

- **WHEN** separate bounded lookups connect the same X and booru posts by canonical source URL and exact verified MD5
- **THEN** both evidence records support one stable post candidate and remain independently explainable

#### Scenario: Lookup result repeats after confirmation

- **WHEN** a later lookup observes evidence already attached to a confirmed candidate
- **THEN** the confirmation remains unchanged and no duplicate candidate, evidence, or decision is created

#### Scenario: Weak artist result has no stable account target

- **WHEN** lookup returns only a booru artist tag, alias, uploader, or similar display name
- **THEN** match review does not materialize an account or identity candidate from that result

#### Scenario: The policy abstains where a rejection stands

- **WHEN** a resolution rule's combination would otherwise hold for a candidate pair with a rejected same-identity prior
- **THEN** the conflict gate fails closed and the candidate remains in the human review queue
