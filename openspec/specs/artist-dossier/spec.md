# artist-dossier Specification

## Purpose

One composed, read-only artist view: which retained facts about an artist
assemble into a dossier, how the six entry points resolve to one artist
through confirmed identity membership, and when an entry must return the
labeled choice list instead of a silent selection. A projection over
existing tables — no independent source of truth, no writes.

## Requirements

### Requirement: The artist dossier composes one artist from cited tables

The system SHALL provide a read-only artist dossier: one composed view per
artist assembling the retained facts about that artist — resolved identity
and membership, known names and historical aliases, member accounts and
provider attribution entities, platform presences, attributed posts and
distinct works, related works (labeled pairs, parent relations, pools),
pending identity candidates and attribution disagreements, eligible library
expansion targets, and discovery coverage with remaining unprobed
presences. Every section SHALL name the tables it derives from, and the
dossier SHALL NOT write any row: it is a projection over existing data with
no independent source of truth.

#### Scenario: A resolved artist renders every section

- **WHEN** the dossier renders for an artist with a confirmed identity,
  retained names, presences, attributed works, a pending candidate, and an
  executable expansion plan
- **THEN** each section reports its rows with exact totals under its bound,
  cites its source tables, and no row is created, modified, or deleted

#### Scenario: An artist without retained entities still renders

- **WHEN** the entry anchors on an artist tag with attributed posts but no
  retained entity or identity
- **THEN** the dossier renders the tag-anchored works and coverage gaps with
  the identity and entity sections empty but source-cited — never a
  placeholder or an error

### Requirement: Dossier entries resolve through six entry points

The dossier SHALL resolve an artist from any of six entry points: an
account, an artist tag, a provider attribution entity, a resolved identity, a
known work, or a free-text name. Entries SHALL expand through confirmed
identity membership into artist clusters — the member accounts and
attribution entities of one identity, or a lone anchor without identity.

#### Scenario: Identity membership merges entry points

- **WHEN** two provider representations of one artist are joined by a
  reviewed same-identity confirmation
- **THEN** dossier entries anchored on either representation, on the
  artist's name, or on the artist's tag resolve to the same merged cluster
  and report the shared identity and its members

### Requirement: Ambiguous entries return choices, never a selection

When an entry resolves to more than one artist cluster, the dossier SHALL
return the choice list — each cluster labeled with its names, platforms,
identifiers, and the reference that would select it — and SHALL NOT
silently select, merge, or approximate. Free-text names SHALL resolve
through the measured normalization ladder at the strongest rung producing
hits; a name reaching no cluster reports not found.

#### Scenario: A shared name returns the choice list

- **WHEN** a free-text name or an artist tag reaches two clusters that no
  confirmed identity joins
- **THEN** the response carries status `ambiguous` with one labeled choice
  per cluster and the reference selecting each, and no dossier is composed
  for a silently picked one

#### Scenario: A multi-artist work returns its artists as choices

- **WHEN** the entry is a work carrying attribution for two artists not
  joined by a confirmed identity
- **THEN** the response lists both artists as choices; the work's
  attribution never decides which artist the dossier renders
