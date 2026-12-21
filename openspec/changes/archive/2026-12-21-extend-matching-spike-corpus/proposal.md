# Proposal

## Why

The operator's corpus-prep milestone (2026-12-21 feedback) sets the framing:
the corpus report is candidate generation, not benchmark ground truth —
distinct components are hard-negative CANDIDATES and distinct hashes within a
component are version CANDIDATES, each pending corroboration. The two live
version groups and the butterchalk/d-rex-concentrated negative pools are
insufficient for a meaningful evaluation corpus: the experiments need more
real-world cross-platform pairs, provider-scale pairs, and artist diversity,
built on the existing matching-spike harness rather than a competing
framework.

## What Changes

- Reframe the similarity-corpus report as candidate generation: every derived
  pair carries its binding evidence (byte identity, operator label,
  relationship, shared declared hash), and the report never asserts
  equivalence or true-negative status.
- Add an experiment-oriented acquisition selection mode alongside normal
  missing-work harvesting: bounded batches that prioritize representations
  which would COMPLETE pair classes — cross-platform sides of components with
  a verified member on another platform, unverified sides of
  operator-relationship-bound components, and sample variants of
  file-verified originals (provider-scale pairs).
- Extend the matching-spike research harness with a catalog-fed, fully
  offline manifest builder: fixture bytes sourced from CAS-resident verified
  assets (no network), controlled CPU transformations derived from those
  originals (real-world and synthetic positives kept separate), and
  deterministic balanced sampling with per-identity caps and a work-level
  calibration/evaluation split.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `similarity-corpus-report`: the derived categories become candidate
  generation — each pair names its binding evidence and the report states
  that candidates are pending corroboration, never ground truth.
- `remote-media-acquisition`: a bounded experiment-oriented selection mode
  that prioritizes pair-completing representations alongside the normal
  missing-work tiers.

## Impact

- `src/media_catalog/corpus.py` (candidate framing + binding evidence),
  `src/media_catalog/acquisition/interleaved.py` (experiment selection tiers +
  sample-variant picking), `src/media_catalog/cli_commands/media.py`
  (`--selection experiment`).
- `scripts/matching-spike/` gains `corpus_manifest.py` (research harness,
  offline; no catalog package dependency on similarity mechanics — the
  standing constraint that similarity stays out of product surfaces holds).
- Tests for both product surfaces; harness smoke over the live catalog.
