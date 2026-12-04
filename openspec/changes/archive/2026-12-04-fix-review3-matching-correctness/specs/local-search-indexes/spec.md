## MODIFIED requirements

### Requirement: Lexical retrieval probes the artist indexes as leads
The system SHALL provide offline lexical retrieval over the registered artist identifier
indexes — probing catalog identifiers against each index's primary names and aliases through
the measured normalization ladder — recording hits as session-scoped artist leads carrying the
provider, artist native id, names, the provider artist-page URL marked as generated or
observed, the active flag read from the artist record, and the index's snapshot revision.
Every lead SHALL retain its discovery provenance: the originating catalog identifier's kind
and stable reference, its raw spelling, the matched index name, the matched normalization
rung, and whether the match was against a primary name or an alias — one lead per provider
artist with every distinct supporting catalog match recorded on it, never a redundant lead per
match. Retrieval SHALL be read-only against the index projections, SHALL run without network
access, and SHALL treat cross-provider key agreement as evidence distinct from same-provider
ambiguity. A refreshed index (new snapshot revision) SHALL be probed by the same retrieval
unchanged, and lead promotion SHALL reference the lead so the discovery evidence stays
reachable from the retained entity.

#### Scenario: A name probe records a lead

- **WHEN** the lexical retrieval probes a catalog identifier whose rung key matches an index
  artist name
- **THEN** a lead records with the artist-page URL marked as generated, the index's snapshot
  revision, and an origin naming the probing identifier's kind, stable reference, raw
  spelling, matched index name, and rung, awaiting operator promotion

#### Scenario: Index retrieval is offline and read-only

- **WHEN** lexical retrieval runs
- **THEN** no network access occurs and the index projection files are read unchanged

#### Scenario: Cross-provider agreement is visible

- **WHEN** the same catalog identifier matches entries on both provider indexes
- **THEN** the retrieval reports the agreement alongside per-provider hits

#### Scenario: Multiple distinct matches retain without redundant leads

- **WHEN** two different catalog identifiers — a tag and an entity name, or two spellings —
  both match the same index artist
- **THEN** one lead records with two origin rows carrying each identifier's kind, reference,
  and raw spelling, rather than either discarding a match or recording two leads

#### Scenario: Primary and alias matches are distinguished

- **WHEN** a lead's match came through the index artist's alias rather than its primary name
- **THEN** the origin records which name kind matched, alongside the matched name itself

#### Scenario: Promotion keeps the discovery evidence reachable

- **WHEN** a promoted lead becomes a retained attribution entity
- **THEN** the promotion references the lead row, and the lead's origins remain queryable
  behind it
