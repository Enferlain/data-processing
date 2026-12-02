## ADDED requirements

### Requirement: Artist corroboration reads work identity without asserting it

Artist-identity corroboration over the work graph SHALL derive work identity at
read time from retained, reviewed facts only — byte-identical declared hashes,
equivalence relationships (`same_bytes`, `same_work`) in conclusion-grade
statuses, and reviewed `same` pair labels — joined through posts, their
occurrences, and their work anchors. Descent kinds SHALL NOT merge works for
artist corroboration: a variant or derivative is a different work, and collapsing
it would understate a portfolio. The derivation SHALL NOT stamp lineage or
correlation identifiers onto any retained row, SHALL NOT consume pending work
candidates as work identity, and SHALL keep the two decision domains separate:
artist-pair evidence never creates, reviews, or mutates a work relationship, and
no work verdict ever decides an artist identity.

#### Scenario: Byte identity and reviewed equivalence are the only work-identity edges

- **WHEN** artist corroboration derives work keys over posts sharing a declared
  md5, posts joined by a confirmed `same_work` relationship, and posts carrying a
  reviewed `same` pair label
- **THEN** each fact merges the works it proves equal, while a `variant_of` or
  `derived_from` relationship leaves the works distinct — both works count toward
  the portfolio if both carry the artist pair

#### Scenario: Pending proposals are never consumed

- **WHEN** a `same_work` relationship or candidate is pending, inferred, or
  rejected
- **THEN** it contributes no work-identity edge to artist corroboration, and the
  pending state itself is never changed by the corroboration pass

#### Scenario: Corroboration never writes the work domain

- **WHEN** the artist work-graph pass records a lineage, candidate, or evidence
  row
- **THEN** no relationship, pair label, work, or representation row is created,
  modified, or deleted, and re-running the derivation reproduces identical
  lineage keys
