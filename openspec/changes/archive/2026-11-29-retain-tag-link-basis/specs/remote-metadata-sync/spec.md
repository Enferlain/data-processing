## MODIFIED requirements

### Requirement: Attribution persistence links provider-declared tags

Attribution persistence SHALL write entity-to-tag links when the provider
declares the tag (record carries a provider tag id that resolves) and MAY
write links at exactly-one artist-category name matches, recording the
link's basis — provider-declared or name-inferred — so the two are never
conflated. Ambiguous or unmatched names SHALL write no link, and links
SHALL carry observation provenance. Each retained observation SHALL keep
its own basis: persistence SHALL NOT relabel an existing link row from a
different observation, and a provider-declared re-extraction of the same
raw observation may upgrade that row's basis only. Downstream consumers
SHALL project the strongest currently supported basis per entity-tag pair
from the retained observations without altering them.

#### Scenario: fetched artist record links its provider tag

- **WHEN** an attribution record carries a provider tag id and the
  platform's artist-category tag with that provider id exists
- **THEN** the entity carries a provider-declared tag link, and the
  tag-implied attribution channel and expansion estimates reach the entity

#### Scenario: name-matched tag links stay name-inferred

- **WHEN** a record without a provider tag id has exactly one
  artist-category name match on its platform
- **THEN** the link is recorded with the name-inferred basis, visibly
  distinct from provider-declared links in downstream projections

#### Scenario: no matching tag writes no link

- **WHEN** no artist-category tag matches the record by id or name, or the
  name matches several tags
- **THEN** no tag link is written and persistence completes normally

#### Scenario: observations keep their own basis

- **WHEN** an entity-tag pair already holds a name-inferred link from one
  observation and a later observation of different bytes carries the
  provider tag id
- **THEN** both rows are retained with their own bases and neither is
  relabeled

#### Scenario: same-observation re-extraction upgrades that row only

- **WHEN** the same retained raw observation is re-extracted with a
  provider tag id after a name-inferred extraction
- **THEN** that row's basis upgrades to provider-declared and no other row
  changes

#### Scenario: consumers project the strongest supported basis

- **WHEN** an entity-tag pair holds both name-inferred and
  provider-declared observations
- **THEN** projections report the pair once with the provider-declared
  basis while the stored rows stay per-observation
