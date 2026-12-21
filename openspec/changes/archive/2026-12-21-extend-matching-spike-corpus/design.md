# Design

## Context

The operator's 2026-12-21 feedback sets the corpus-prep milestone. The
existing framework: `scripts/matching-spike/` (manifest → bounded fetch →
measure), research-only per the 2026-10-05 maintainer decision (no similarity
mechanism in product surfaces), with fixture bytes under
`private-exports/matching-spike/` out of the tracked tree. The first spike
measured 239 files / 212 pairs from X bookmarks and gelbooru captures; the
crop-resistant note eliminated whole-image and segmentation hashing for
crops. The corpus report (`catalog corpus report`) derives the verified
corpus's pair candidates; the deferred experiments (feature-based methods)
need a much richer, balanced corpus: more cross-platform pairs,
provider-scale pairs, and artist-diverse negatives — as candidates with named
binding evidence, never ground truth.

## Goals / Non-Goals

Goals: candidate generation with named binding evidence; a bounded experiment
acquisition mode that completes real-world pair classes; offline controlled
transformations from CAS-resident verified originals; deterministic balanced
sampling with per-identity caps; a work-level calibration/evaluation split;
one harness (matching-spike), one manifest schema.

Non-Goals: no similarity computation in the catalog package (the standing
constraint holds); no model downloads or GPU inference; no benchmark verdicts
from derivations (corroboration stays a review act); no new network surface in
the harness (the corpus feed is fully offline).

## Decisions

- **Candidate framing in the report** (`corpus.py`): every category entry gains
  a `binding_evidence` field naming the retained fact that groups the pair —
  `byte_identity` for hash-spanning copies, the component's binding kinds
  (operator label, relationship, shared hash) for cross-platform/version
  candidates, and the pool scenario text already says "pending corroboration"
  in the spec. The negative-pool category renames to
  `identity_negative_candidate_pools` (same key shape; callers see the
  candidate framing in the name). No measurement treats these as labels.
- **Experiment selection as a mode, not a replacement**
  (`interleaved.py`): `acquire_fresh(..., selection="missing_work" |
  "experiment")`; CLI `--selection experiment`. The normal tiers are untouched
  when the mode is not requested (spec scenario). Three deterministic tiers:
  E1 cross-platform mirrors, E2 reviewed-equivalence versions, E3
  sample-variant pairs. E1/E2 reuse the existing post loop verbatim (they are
  unverified posts); E3 needs variant-level work because the loop's
  unverified-occurrence query excludes occurrences with assets.
- **E3 in the existing loop, minimally**: in experiment mode the batch loop's
  occurrence re-query admits occurrences with a verified original that expose
  an unsatisfied sample variant, and `_variant_key` prefers `sample` when the
  occurrence's original bytes are already file-verified. The planner already
  keys plan items per `(occurrence, variant)` and marks a completed sample
  acquisition satisfied — re-runs advance (the same budget discipline as
  `_satisfied_asset`).
- **Offline corpus manifest** (`scripts/matching-spike/corpus_manifest.py`):
  a second builder in the SAME harness writing the SAME manifest schema
  (`entries` + `pairs`), consumed by `measure.py` unchanged. Entries carry
  `source: "catalog"` with asset id, occurrence, post, and platform lineage;
  bytes materialize from `asset_locations` (CAS) by copy — no network, no
  host allowlist involvement. `fetch.py` stays the only network component.
- **Transforms reuse the harness vocabulary**: the derive step applies the
  existing `SYNTHETIC_TRANSFORMS` (crop, text overlay, color adjust, censor
  bars, transcodes) to CAS-resident originals — the transform code moves to a
  shared module both `fetch.py` and the corpus builder import (one
  implementation, no fork). Synthetic positives keep their `synthetic_*`
  class names, separate from real-world classes by construction.
- **Lineage retained end to end**: every manifest entry carries the original
  asset id, verified hash, post and platform; every derived (transformed)
  entry additionally carries `derived_from` (the source entry's key and
  transform name). A pair never forgets which retained facts bind it.
- **Balanced, deterministic sampling**: fixed seed; per-identity pair cap so
  butterchalk's 12k pair pool cannot dominate (target per-identity quota,
  e.g. 60 pairs, drawn deterministically from sorted (component_a, component_b));
  the sampled pools spread across every identity with ≥2 verified components.
- **Work-level calibration/evaluation split**: component keys are partitioned
  deterministically (seeded shuffle of the sorted keys) into calibration and
  evaluation sets; every pair (copies, versions, negatives, transforms)
  inherits its split from its component(s) — a component never straddles both
  sets, so no work leaks between calibration and evaluation. The manifest
  records the split per pair; `measure.py` gains a split filter (mechanical,
  no semantic change).
- **Crops and re-encodings, real and synthetic**: real-world re-encodes come
  from E1 acquisition (cross-platform pairs) and E3 (provider samples);
  synthetic crops/transcodes come from the derive step. The two stay in
  separate classes with separate provenance, per the feedback.

## Risks / Trade-offs

- **E3 admits already-asset-linked occurrences into the batch loop**: the
  experiment query is additive (unverified occurrences ∪ verified-original
  occurrences with unsatisfied samples); the normal-mode path never uses it,
  and the planner's per-variant satisfaction keeps re-runs advancing.
- **Corpus fixtures are CAS copies, not provider fetches**: provider-side
  re-hosted bytes (new encodes) are NOT captured by copies — the acquisition
  mode (E1/E3) is what produces fresh provider bytes; the manifest builder
  consumes whatever the catalog has verified. Both grow together.
- **Balance vs population**: per-identity caps shrink the total measurable
  pairs in favor of artist diversity — the deliberate trade the feedback
  asks for; the cap is a constant in the builder, adjustable without schema
  change.
- **The split is derived, not stored**: no new catalog state; the manifest
  records it and the builder reproduces it deterministically from the same
  seed and component keys.
