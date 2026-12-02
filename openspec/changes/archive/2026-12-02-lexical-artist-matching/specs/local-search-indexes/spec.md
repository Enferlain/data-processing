## ADDED requirements

### Requirement: Lexical retrieval probes the artist indexes as leads
The system SHALL provide offline lexical retrieval over the registered artist identifier
indexes — probing catalog identifiers against each index's primary names and aliases through
the measured normalization ladder — recording hits as session-scoped artist leads carrying the
provider, artist native id, names, the provider artist-page URL, the active flag, and the
index's snapshot revision. Retrieval SHALL be read-only against the index projections, SHALL
run without network access, and SHALL treat cross-provider key agreement as evidence distinct
from same-provider ambiguity. A refreshed index (new snapshot revision) SHALL be probed by the
same retrieval unchanged.

#### Scenario: A name probe records a lead

- **WHEN** the lexical retrieval probes a catalog identifier whose rung key matches an index
  artist name
- **THEN** a lead records with the artist-page URL and the index's snapshot revision, awaiting
  operator promotion

#### Scenario: Index retrieval is offline and read-only

- **WHEN** lexical retrieval runs
- **THEN** no network access occurs and the index projection files are read unchanged

#### Scenario: Cross-provider agreement is visible

- **WHEN** the same catalog identifier matches entries on both provider indexes
- **THEN** the retrieval reports the agreement alongside per-provider hits
