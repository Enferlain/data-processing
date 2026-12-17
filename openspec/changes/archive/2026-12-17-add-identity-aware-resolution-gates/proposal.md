# Proposal: add-identity-aware-resolution-gates

## Why

Operator feedback (2026-12-15, bead `data-processing-hrh`): two soundness holes in the automated resolution policy, both measured on the live catalog before fixing.

1. **The same-platform competition gate compared raw subject entity ids.** Two provider representations of ONE artist (operator-merged into a confirmed identity — danbooru `butterchalk` 218465 and e621 `butterchalk` 46060, merged through the work-graph candidate with 53 byte-identical shared works) blocked each other forever: each pending claim treated the other representation's claim as a contest. Live measurement: **all 4 competition-gated pending candidates are same-identity claimants; 0 are genuine competition.** Competition detection must trigger investigation of duplicate entities, not permanently prevent resolution.

2. **R8 counted distinct raw md5s, not distinct works.** A 3-page work mirrored page-per-post satisfies the 3-work threshold from ONE work. The work-equivalence machinery already existed (`media_catalog/work_graph.py`: declared-hash byte identity, work anchors, reviewed relationships, operator labels); R8 bypassed it.

## What Changes

- **Identity-aware competition gate**: claimants whose subjects share a CONFIRMED identity are one artist, not a contested target. Genuine cross-identity competition still fails closed.
- **Identity-peer rejected-prior expansion** (both conflict shapes — account-target and entity-target): a rejection recorded through one representation of the artist fails-close confirms through its same-identity siblings, so a rejected pairing cannot be re-entered through another provider's record of the same artist.
- **R8 counts distinct work components** through a new read-only `WorkComponentIndex` (one build per run), fed by the work-equivalence machinery — pages and versions of one work count once.
- **The machinery gained file-verified hash binding**: declared and verified md5s of the same VALUE join ONE component (previously verified-only account posts never joined any component, so the account side of an overlap was invisible). Binding kinds stay distinct in measurement (`md5`, `verified`, `relationship`, `label`).
- `POLICY_VERSION` → `resolution-policy-v6`.

## Impact

- Affected specs: `automated-identity-resolution` (conflict-gating and portfolio-link requirements).
- Code: `resolution/policy.py` (gate + R8 + index consumption), `discovery/review.py` (peer expansion), `work_graph.py` (verified binding + index), `resolution/report.py` (per-run index).
- Regression anchors: same-identity claimants resolve (the butterchalk shape); a rejection through one representation blocks its sibling; a 3-page single work counts as one component and does NOT satisfy the 3-work threshold.
