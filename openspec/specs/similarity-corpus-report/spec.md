# Similarity-Corpus-Report Specification

## Purpose

Offline, read-only derivation of the similarity-experiment material categories
from the verified corpus, so the deferred matching experiments always have a
stable, re-derivable inventory of copies, versions, and hard negatives.

## Requirements

### Requirement: The corpus report derives the experiment material categories offline

The system SHALL provide a bounded, offline, read-only corpus report that derives
similarity-experiment material CANDIDATES from retained facts alone — derived
work components, occurrence-to-asset links with verified hashes, and identity
attribution — and issues no provider request and writes no catalog state. The
report SHALL name every candidate by stable evidence-layer identifiers (asset
ids, work component keys, identity ids), never by ephemeral file paths. Every
derived pair is a CANDIDATE pending corroboration, never benchmark ground
truth: distinct work components are hard-negative candidates (not established
true negatives), and distinct hashes within one component are version
candidates (not established equivalent representations). The report SHALL
name each category's binding evidence — the retained fact that groups the pair
(byte identity, a reviewed operator label, a retained relationship, or a
shared declared/verified hash) — so downstream review can corroborate or reject
before any measurement treats the pair as a label.

#### Scenario: Byte-identical cross-platform copies

- **WHEN** one file-verified hash value is linked to occurrences of posts on two or
  more distinct platforms
- **THEN** the report lists the hash as a byte-identical cross-platform copy
  candidate with its asset ids, verified hash, the platforms it spans, and
  byte identity as the binding evidence

#### Scenario: Cross-platform same-work components

- **WHEN** one work component holds file-verified assets on two or more
  distinct platforms and those assets carry differing hashes (re-encodes,
  resized mirrors, sample-versus-original)
- **THEN** the report lists that component as a cross-platform copy candidate
  with the component key, each platform's asset ids, and the component's
  binding kinds as the binding evidence

#### Scenario: Version components

- **WHEN** one work component holds two or more file-verified assets with
  distinct hashes (alternate versions, samples, re-encodes of one work)
- **THEN** the report lists that component as a version candidate with the
  component key, the asset ids grouped by hash, and the component's binding
  kinds as the binding evidence

#### Scenario: Multi-page works

- **WHEN** a single post holds two or more file-verified page occurrences
- **THEN** the report counts that post as a multi-page work and names the post
  and its verified asset ids

#### Scenario: Per-identity hard-negative pools

- **WHEN** a confirmed identity holds two or more distinct file-verified work
  components
- **THEN** the report counts the identity's verified components and the
  distinct-work pair count derivable from them, presented as hard-negative
  CANDIDATE pairs pending corroboration that the components are truly
  distinct works (pairs of different works by the same artist are ranking
  hard-negative candidates)

#### Scenario: Distinct hashes are not asserted equivalent

- **WHEN** a version candidate groups two assets with differing hashes
- **THEN** the report names the binding evidence only and asserts no
  equivalence verdict between the assets — corroboration happens in review,
  never in the report

#### Scenario: Distinct components are not asserted true negatives

- **WHEN** a hard-negative candidate pool pairs two distinct components of one
  identity
- **THEN** the report presents the pair as a candidate and asserts no
  true-negative verdict — the components' distinctness is the current
  derivation, not a reviewed label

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
