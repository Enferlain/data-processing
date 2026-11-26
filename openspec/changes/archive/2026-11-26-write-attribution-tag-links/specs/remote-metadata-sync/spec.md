## ADDED requirements

### Requirement: Attribution persistence links provider-declared tags

Attribution persistence SHALL write entity-to-tag links when the provider
declares the tag (record carries a provider tag id that resolves) and MAY
write links at exactly-one artist-category name matches, recording the
link's basis — provider-declared or name-inferred — so the two are never
conflated. Ambiguous or unmatched names SHALL write no link, and links
SHALL carry observation provenance.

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
