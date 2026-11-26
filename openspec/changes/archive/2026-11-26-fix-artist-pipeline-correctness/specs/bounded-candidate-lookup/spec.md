## ADDED requirements

### Requirement: e621 artist lookups carry the artist record without promoting name retrieval

e621 artist-strategy lookups SHALL resolve tag identity on their first
bounded page (unchanged), and when the tag resolves SHALL fetch the
provider's matching artist record as a continuation page whose normalized
result carries the record's URLs and other names **on the attribution
entity** (persisted attribution evidence), not as account-candidate
material. Name-retrieved artist-record URLs SHALL NOT create account
identity candidates at lookup time; they surface through the entity's
attribution claims in the reviewed link pass. Each page SHALL be a real
provider response retained independently as a raw observation, the bounded
budget SHALL count every page, and a paused run SHALL resume at its
continuation.

#### Scenario: exact-name lookup retains a URL-bearing record page

- **WHEN** an e621 `artist_exact_name` lookup resolves an artist-category tag
  and the provider's artist record for that name carries URLs
- **THEN** the lookup's results include the tag-keyed attribution and a
  record-keyed attribution whose entity retains the record's URLs, and no
  account candidate is created from the name-retrieved URLs

#### Scenario: no artist record exists

- **WHEN** the tag resolves but the provider returns no artist record for the
  name
- **THEN** the lookup completes with the tag result only, without error
