## Why

nw9 made attribution entities first-class identity members, but the two consumers still see
account members only: library planning's confirmed-identity sibling enumeration
(`_candidate_choices`) resolves an account seed to account targets alone, and the
disagreements projection's confirmed join (`_confirmed_join`) ignores tag-implied attribution
entities — a pair joined through entity membership stays on the review worklist, and
"everything confirmed to be artist X" cannot anchor library expansion across accounts AND
attribution entities (audit wire W3, the consumer side).

## What Changes

- **Library expansion composes mixed targets**: an account seed's confirmed identity now also
  enumerates the identity's attribution-entity members as CONFIRMED-authority targets
  (capability-gated through the existing attribution target resolution, with
  candidate/decision provenance), alongside account siblings.
- **The disagreements confirmed-join honors attribution membership**: a pair is excluded when
  any same-identity pair joins the ends — accounts with accounts (now platform-qualified, no
  cross-platform native-id false joins), attribution entities with attribution entities, or
  either mixed (a tag-implied entity on one end joined to a participant account on the other).

## Capabilities

### artist-library-expansion
- Modified: Target selection retains its authority and provenance (attribution members are
  confirmed-identity targets)

### export-projections
- Modified: Attribution disagreements project over linked posts (confirmed-join spans member
  types)
