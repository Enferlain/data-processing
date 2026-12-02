## ADDED requirements

### Requirement: Lexical name agreement produces reviewable evidence
The system SHALL generate reviewable identity evidence from lexical name agreement across the
catalog's retained identifiers — provider artist tags, attribution entity names and aliases, and
current and historical account handles and display names — using a measured normalization ladder
(exact, NFKC-casefolded, separator-normalized, compact) whose keys are always derived alongside
the raw spelling and never replace it. Lexical agreement SHALL flow through the existing
candidate, evidence, and review contracts — evidence rows naming the rung and both raw
spellings, scored under the calibrated policy as weak name evidence — and SHALL NOT
automatically confirm, resolve, or create any identity. Agreement between different providers
over the same normalized key SHALL be reported as cross-provider agreement evidence, distinct
from competing same-provider records (ambiguity). External index name hits SHALL record as
session-scoped leads with the provider artist-page URL and the index snapshot revision,
preserving the index's age and evidence provenance — never bulk-copied into the catalog — and
re-running after an index refresh SHALL reproduce the measurement without implementation
changes.

#### Scenario: A catalog artist tag matches both provider indexes

- **WHEN** the lexical pass probes a catalog identifier whose normalized key hits entries in
  both the e621 and danbooru artist indexes at the same rung
- **THEN** one lead records per provider with the artist-page URL and snapshot revision, and
  the measurement reports the pair as cross-provider agreement, not ambiguity

#### Scenario: Same-provider competition is reported as ambiguity

- **WHEN** one normalized key matches several distinct artists on the same provider index
- **THEN** the measurement reports the ambiguity with the candidate count and representative
  examples, and no lead is silently deduplicated away from review

#### Scenario: Entity-name agreement produces a candidate

- **WHEN** a retained attribution entity's name agrees with another retained entity's name or
  an account identifier at a rung
- **THEN** an attribution candidate records with evidence naming the rung and both raw
  spellings, scored as weak evidence, and stays pending until reviewed

#### Scenario: The ladder never destroys spellings

- **WHEN** names carry qualifiers or provider-specific separators
- **THEN** normalized keys are derived per rung while every output carries the raw spelling,
  and re-normalizing is idempotent

#### Scenario: Per-rung measurement accompanies every run

- **WHEN** the lexical pass runs
- **THEN** the report carries per-rung pool sizes, hit counts, collisions, ambiguity
  distributions, candidate and lead yield, and representative examples

#### Scenario: A refreshed index re-measures unchanged

- **WHEN** an artist index re-imports under a new snapshot revision and the pass re-runs
- **THEN** leads and measurements regenerate under the new revision with no matching changes
