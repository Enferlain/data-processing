## ADDED requirements

### Requirement: A danbooru artists dump builds the identifier-resolution projection
The system SHALL build the same artist identifier-resolution projection the e621 artists
exporter builds — artist entries, artist names, and artist URLs in the lookup-v1 format,
serving exactly the `artist_identifier` method — from a danbooru public dump (the canonical
`danbooru_public` export or a mirror thereof): an archive or directory carrying an
`artists.json` and an `artist_urls.json`, each JSONL, joined by artist id. The import SHALL
canonicalize URLs with the existing export canonicalization, retain deleted artists with the
entry-active flag false, carry the dump's digest in the snapshot revision so a fresh dump
re-imports as a new revision, and register the projection under the provider's artists target
name alongside the posts target. An operator SHALL bound the import for testing.

#### Scenario: The dump builds a serving danbooru artists index

- **WHEN** the operator imports a danbooru artists dump for a provider-registered catalog
- **THEN** the `danbooru-artists` target serves `artist_identifier` lookups resolving
  canonicalized artist URLs to entries carrying name, other names, and the active flag

#### Scenario: A fresh dump is a new revision

- **WHEN** the operator re-imports a newer dump
- **THEN** the snapshot revision changes and prior identifier searches replan under the
  existing freshness semantics

#### Scenario: Deleted artists stay visible

- **WHEN** the dump marks an artist deleted
- **THEN** the entry imports with its active flag false rather than being dropped

#### Scenario: Bounded import for testing

- **WHEN** the operator bounds the import to the first N dump rows
- **THEN** the projection serves those entries and reports the bounded scope, never sharing a
  revision identity with the full import

#### Scenario: The posts target is unaffected

- **WHEN** the artists index registers
- **THEN** the provider's posts target and its methods remain unchanged
