# Similarity-Corpus-Report Specification

## Purpose

Offline, read-only derivation of the similarity-experiment material categories
from the verified corpus, so the deferred matching experiments always have a
stable, re-derivable inventory of copies, versions, and hard negatives.

## Requirements

### Requirement: The corpus report derives the experiment material categories offline

The system SHALL provide a bounded, offline, read-only corpus report that derives
the similarity-experiment material from retained facts alone — derived work
components, occurrence-to-asset links with verified hashes, and identity
attribution — and issues no provider request and writes no catalog state. The
report SHALL name every category by stable evidence-layer identifiers (asset
ids, work component keys, identity ids), never by ephemeral file paths.

#### Scenario: Byte-identical cross-platform copies

- **WHEN** one file-verified asset is linked to occurrences of posts on two or
  more distinct platforms
- **THEN** the report lists that asset as a byte-identical cross-platform copy
  with its asset id, verified hash, and the platforms it spans

#### Scenario: Cross-platform same-work components

- **WHEN** one work component holds file-verified assets on two or more
  distinct platforms and those assets carry differing hashes (re-encodes,
  resized mirrors, sample-versus-original)
- **THEN** the report lists that component as a cross-platform copy candidate
  with the component key and each platform's asset ids

#### Scenario: Version components

- **WHEN** one work component holds two or more file-verified assets with
  distinct hashes (alternate versions, samples, re-encodes of one work)
- **THEN** the report lists that component as a version group with the
  component key and the asset ids grouped by hash

#### Scenario: Multi-page works

- **WHEN** a single post holds two or more file-verified page occurrences
- **THEN** the report counts that post as a multi-page work and names the post
  and its verified asset ids

#### Scenario: Per-identity hard-negative pools

- **WHEN** a confirmed identity holds two or more distinct file-verified work
  components
- **THEN** the report counts the identity's verified components and the
  distinct-work pair count derivable from them (pairs of different works by
  the same artist are ranking hard negatives)

### Requirement: Corpus report output is bounded and complete in counts

The report SHALL carry a total per category (the full derivable population),
and any listing SHALL be capped with the cap stated and the remainder counted —
no category silently truncates. Re-derivation over unchanged retained facts
SHALL produce identical output (deterministic, offline).

#### Scenario: Large pools report counts, not unbounded listings

- **WHEN** a category's population exceeds the listing cap
- **THEN** the report lists up to the cap, states the cap, and reports the
  total so the unlisted remainder is an explicit count

#### Scenario: Deterministic re-derivation

- **WHEN** the report runs twice over the same catalog state
- **THEN** the two outputs are identical
