# Tasks: Work-graph artist matching

## 1. Derivation and aggregation

- [x] 1.1 Implement `media_catalog/work_graph.py`: read-time work-key union-find
      (declared md5, work anchors, `same_work`/`same_bytes` relationships in
      conclusion statuses, reviewed `same` pair labels; never descent kinds) and
      pure lineage aggregation over cross-platform pairs with artist tags both
      sides — one lineage per platform-pair/tag-pair, corroboration = distinct
      works.
- [x] 1.2 Tests for the aggregation invariants: N works one lineage; mirror
      copies collapse to one work; collaborations split pairwise without
      set-level claims; distinct works counted independently of observation or
      tag-row copies; canonical lineage ordering.

## 2. Candidate production and evidence

- [x] 2.1 Implement `discovery/work_graph.py` (`WorkGraphPass`): derive pairs →
      aggregate lineages → resolve sides to entity sets (tag links ∪ any-rung
      name agreement) → create candidates only on unique per-side resolution →
      corroborate existing pair candidates (either orientation) with
      `artist_pair_lineage` evidence (weak at 1 work, moderate at ≥2, components
      naming distinct works and both raw spellings, one row per candidate and
      lineage) → re-score through the shared policy.
- [x] 2.2 Register `artist_pair_lineage` in the `same_artist_overlap` correlated
      group in `scoring.py`; no `KIND_FAMILY` mapping, no calibration changes.
- [x] 2.3 Pass tests: creation, corroboration onto an existing candidate with
      score compounding, ambiguity blocks creation, strength tiers, rung-
      independent name-disagreement evidence, alias-evidence queue, idempotent
      re-run, and separation (no `pair_labels`/relationship/work writes; nothing
      auto-confirms).
- [x] 2.4 Scoring test: co-located `artist_pair_lineage` and
      `same_artist_overlap` compound (per-kind max, probabilistic-OR positives,
      additive negatives), never sum.

## 3. CLI, live run, measurement

- [x] 3.1 Add `catalog work-graph run <catalog> [--max-candidates N] --json`
      mirroring the lexical command's report contract.
- [x] 3.2 Live run on the operator catalog: reproduce the 710-pair / 283-lineage
      / 94-multi-work measurement; verify candidate 3 (the two d-rex
      representations) gains `artist_pair_lineage` evidence naming its 9
      distinct works and the compounded score; record yield, lineage counts, and
      the alias-evidence queue on the epic.

## 4. Closeout

- [x] 4.1 Full gates (`uv run pytest`, `uv run ruff check .`, `uv run ruff
      format` on changed files, `uv run ty check src`).
- [x] 4.2 Archive, sync specs, CHANGELOG, close bead jmo, record on epic, commit.
