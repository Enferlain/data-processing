## ADDED requirements

### Requirement: Shared-work portfolio overlap produces reviewable artist-identity evidence

The system SHALL aggregate cross-platform posts that share work identity and carry
artist-category tags on both sides into artist-pair lineages: one lineage per
platform-pair and artist-tag-pair, its corroboration counting DISTINCT works —
never observations, posts, or tag rows. A lineage whose sides resolve to retained
attribution entities SHALL produce or corroborate `same_identity` attribution
candidates with `artist_pair_lineage` evidence naming the distinct-work count and
both raw tag spellings, rung-independent. Artist-identity verdicts SHALL record
only through candidate review — never as work verdicts, never automatically.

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
