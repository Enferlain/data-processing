# Tasks

## 1. Candidate framing in the corpus report

- [x] 1.1 Extend `src/media_catalog/corpus.py`: every category entry names its `binding_evidence` (`byte_identity` for hash-spanning copies; the component's binding kinds for cross-platform/version candidates); rename the negative-pool category to `identity_negative_candidate_pools` (same shape); adjust `tests/test_corpus_report.py` and any callers to the renamed key.
- [x] 1.2 Extend the corpus tests: each category's binding-evidence field, and the candidate-framing pins (no equivalence/true-negative assertions — the report names evidence only).

## 2. Experiment-oriented acquisition selection

- [x] 2.1 Add the experiment selection tiers to `src/media_catalog/acquisition/interleaved.py`: E1 cross-platform mirrors, E2 reviewed-equivalence versions, E3 sample-variant pairs (experiment occurrence query admitting verified originals with unsatisfied sample variants; `_variant_key` prefers `sample` for them). `selection="missing_work"` default leaves the normal harvest untouched; experiment tiers are reported in the run result.
- [x] 2.2 CLI: `--selection {missing_work,experiment}` on the download-fresh command (`src/media_catalog/cli_commands/media.py`), threaded through to `acquire_fresh`.
- [x] 2.3 Tests in `tests/test_interleaved_acquisition.py`: each tier selects its expected post/variant (seeded catalogs: a component with a cross-platform verified member; an operator-labeled component with a verified member; a verified-original post with a sample variant — sample selected, original not re-downloaded); normal harvest unchanged without the flag; experiment tiers appear in the report.

## 3. Harness: offline corpus manifest

- [x] 3.1 Extract the transform application from `scripts/matching-spike/fetch.py` into a shared module both `fetch.py` and the new builder import (no behavior change to the network fetcher).
- [x] 3.2 Add `scripts/matching-spike/corpus_manifest.py`: read-only catalog connection; entries from `asset_locations` (CAS bytes copied offline, no network) with asset/post/platform lineage; pairs from the corpus categories with binding evidence and candidate labels; controlled transformations from verified originals (`derived_from` lineage, synthetic classes kept separate); per-identity pair caps for balanced artist diversity; deterministic work-level calibration/evaluation split recorded per pair; same manifest schema (`entries` + `pairs`) that `measure.py` consumes.
- [x] 3.3 Add a split filter to `measure.py` (mechanical: restrict the sweep to calibration or evaluation pairs).
- [x] 3.4 Smoke the builder over the live catalog: manifest generation + fixture materialization (offline), report category totals and split sizes; record the measurement in the research note.

## 4. Acquisition and verification

- [x] 4.1 Run bounded experiment harvests on the live catalog (cross-platform mirrors first) and record how many real-world pairs each tier completes.
- [x] 4.2 Re-run `catalog corpus report` after the experiment harvests; record the category growth in the plan doc session section.

## 5. Documentation and closure

- [x] 5.1 Whole-tree gates (`ruff check .`, `ruff format --check .`, `ty check src`, full `pytest`); CHANGELOG entry under today's date; plan doc section; beads (file/close); archive the change and sync the deltas into the main specs.
