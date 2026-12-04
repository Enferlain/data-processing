## MODIFIED requirements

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
changes. An artist tag linked to several retained entities SHALL stand for all of them in the
identifier pool — one link is never picked arbitrarily — and an artist's active status SHALL be
read from the artist record, never from whichever alias name matched.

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

#### Scenario: A tag linked to several entities stands for all of them

- **WHEN** an artist-category tag carries retained links to two attribution entities and its
  spelling matches an index artist
- **THEN** the pool item carries both entities, both participate in candidate generation, and
  no arbitrary single link is selected

#### Scenario: An inactive artist matched through an alias keeps its status

- **WHEN** an inactive index artist is reached through a matching alias name
- **THEN** the recorded lead carries the artist record's inactive status, not the status of
  the alias row that matched

## ADDED requirements

### Requirement: Equivalent identity propositions converge on one reviewable candidate

Candidate identity SHALL represent the identity proposition being evaluated — a subject
attribution entity and its target — not the detector that discovered it. Matching passes SHALL
locate an existing `same_identity` candidate for the same proposition before creating one,
in either orientation for entity pairs, and SHALL attach their evidence to that candidate
rather than creating a duplicate row. Newly created candidates SHALL use canonical
proposition keys so that any writer converges on one row per proposition. Convergence SHALL
preserve evidence from every detector on the single row and SHALL NOT change a decided
candidate's state: a rejected or confirmed candidate gains evidence without being re-opened
or re-pended by the matching passes.

#### Scenario: Execution order does not decide convergence

- **WHEN** the lexical pass and the work-graph pass both hold evidence for the same entity
  pair, in either execution order
- **THEN** one candidate row carries both evidence kinds, and no second row exists for the
  proposition

#### Scenario: A URL-claim candidate absorbs lexical evidence

- **WHEN** a link-claim candidate already joins an entity pair and the lexical pass later
  records name agreement for the same pair
- **THEN** the lexical evidence attaches to the existing candidate and no duplicate is created

#### Scenario: Reversed orientation converges

- **WHEN** an existing candidate holds the pair with subject and target swapped relative to a
  new pass's discovery
- **THEN** the new evidence attaches to the existing candidate

#### Scenario: Decided candidates are never re-opened by convergence

- **WHEN** a rejected or confirmed candidate for the proposition exists and a matching pass
  records further evidence
- **THEN** the evidence attaches, the score recomputes, and the review state stays exactly as
  decided until an operator reviews again

### Requirement: Post-decision evidence surfaces reconsideration

When a decided candidate acquires evidence after its latest recorded decision, the review
surfaces SHALL report that fact: candidate detail SHALL carry a reconsideration block naming
the latest decision, the evidence generation at decision time, the current evidence
generation, and whether new evidence has arrived since; candidate listings SHALL flag decided
candidates whose evidence generation exceeds their latest decision's. The signal SHALL be
informational only — nothing re-opens, re-pends, or re-confirms a candidate without an
operator decision.

#### Scenario: New evidence after a decision is visible

- **WHEN** an operator confirms a candidate at evidence generation four and a matching pass
  later attaches evidence raising the generation to five
- **THEN** the candidate detail reports the last decision with its generation, the current
  generation, and a new-evidence-since-decision signal, while the candidate stays confirmed

#### Scenario: Undecided and unchanged candidates report cleanly

- **WHEN** a candidate has no decisions, or its evidence generation equals its latest
  decision's
- **THEN** the reconsideration block reports undecided or unchanged without implying action

### Requirement: Matching measurements cover the full population

Matching passes SHALL measure the full eligible population on every run regardless of lead or
candidate budgets: limits gate recording and creation only, never measurement, and a run that
stops creating SHALL still report complete population counts with its stop reason. Report
counts that bound display SHALL distinguish the complete total from the shown examples, and
queue reports SHALL carry the complete eligible total independently of how many entries are
displayed.

#### Scenario: A candidate limit does not truncate population statistics

- **WHEN** a matching run reaches its candidate budget mid-population
- **THEN** the report still counts every lineage, name-agreement class, resolution outcome,
  and queue member it would have counted unbudgeted, alongside the stop reason

#### Scenario: The alias-evidence queue reports its true size

- **WHEN** more name-disagreement lineages reach no retained entity than the display bound
- **THEN** the report carries the complete eligible total with the bounded shown examples
  distinguished from it

## MODIFIED requirements

### Requirement: Shared-work portfolio overlap produces reviewable artist-identity evidence

The system SHALL aggregate cross-platform posts that share work identity and carry
artist-category tags on both sides into artist-pair lineages: one lineage per
platform-pair and artist-tag-pair, its corroboration counting DISTINCT works —
never observations, posts, or tag rows — derived from work-equivalence components
(byte-identical declared hashes, equivalence relationships in conclusion statuses,
and reviewed same pair labels; never descent kinds). A lineage whose sides resolve to
retained attribution entities SHALL produce or corroborate `same_identity` attribution
candidates with `artist_pair_lineage` evidence naming the distinct-work count and
both raw tag spellings, rung-independent. Side resolution SHALL use two recorded
channels — retained tag links, and name agreement with entities of the same
platform as the side's tag — and SHALL NOT resolve a side through cross-provider
name matching, which restates the lexical signal instead of independently supporting
it. Artist-identity verdicts SHALL record only through candidate review — never as
work verdicts, never automatically.

#### Scenario: N works over one artist pair produce one lineage

- **WHEN** one artist-tag pair co-occurs across ten byte-identical cross-platform
  works
- **THEN** one evidence row records with a distinct-work count of ten — never ten
  rows — and the candidate it corroborates carries that single lineage row

#### Scenario: Mirror copies collapse into the works they restate

- **WHEN** two posts of the same work exist on one platform, or tag rows are
  copied across a mirror chain
- **THEN** the lineage still counts the work once, and the report carries the
  multi-post work count separately from the distinct-work count

#### Scenario: Collaborations split pairwise without set claims

- **WHEN** a work carries two artists on one platform and one on the other
- **THEN** two artist-pair lineages form, each counting the work once, and the
  evidence components name exactly the two spellings of that pair — never an
  artist-set equality claim

#### Scenario: Single-work lineages surface weak; nothing confirms

- **WHEN** a lineage rests on one distinct work — including a mis-tagged upload
- **THEN** its evidence records as weak, the candidate stays pending, no identity
  membership or pair label is written, and the operator decides

#### Scenario: Name disagreement neither blocks nor aliases

- **WHEN** a lineage's two raw spellings disagree at every rung and its sides
  resolve to retained entities
- **THEN** the evidence still records with both raw spellings; and when the sides
  resolve to no entities, the lineage joins the report-only alias-evidence queue
  — no candidate, no name-inferred link, no verified alias

#### Scenario: Resolution ambiguity blocks creation, never corroboration

- **WHEN** a lineage side resolves to more than one retained entity
- **THEN** no new candidate is created from the ambiguous set, while an existing
  `same_identity` candidate for a pair whose entities both appear in the side
  sets still gains the lineage evidence

#### Scenario: Cross-provider name agreement never resolves a side

- **WHEN** a lineage side's tag spelling matches the name of an entity registered
  on a different platform with no retained link to the side's tag
- **THEN** the side does not resolve through that name match, the cross-provider
  agreement remains lexical evidence for review, and any lineage the side strands
  is reported as unresolved rather than corroborated circularly

#### Scenario: Resolution channels are recorded and reported

- **WHEN** a lineage side resolves through tag links, same-platform name
  agreement, or both
- **THEN** the evidence components and the run report name the channels used, so
  name-channel corroboration stays visible to review

#### Scenario: Equivalent works beyond shared bytes produce lineages

- **WHEN** posts on two platforms depict the same work through a confirmed
  same-work relationship or a reviewed same pair label rather than shared bytes,
  with artist tags on both sides
- **THEN** the lineage forms with the component as one distinct work, and the
  report measures these components separately from the shared-md5 baseline

#### Scenario: Portfolio overlap compounds, never sums, with same-artist evidence

- **WHEN** `artist_pair_lineage` and `same_artist_overlap` evidence co-occur on
  one candidate's evidence rows
- **THEN** the calibrated policy combines them through their correlated group —
  per-kind maximum, compounded positives, additive negative discounts — and the
  post-level same-artist negative calibration remains unchanged

#### Scenario: Work verdicts and artist verdicts stay separate

- **WHEN** the work-graph pass runs
- **THEN** it reads work-identity facts without writing them: no pair label,
  relationship, or work row is created, and no work verdict decides an artist
  identity
