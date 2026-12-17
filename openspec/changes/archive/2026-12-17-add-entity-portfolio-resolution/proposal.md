# Proposal: add-entity-portfolio-resolution

## Why

Operator feedback item 3 (2026-12-15): audit automated resolution coverage across ALL candidate shapes. Work-graph discovery creates attribution-entity-to-attribution-entity candidates, but every confirm rule (R1/R2/R8) requires an account target — booru-to-booru evidence was structurally excluded from automatic acceptance. After the targeted entity materialization (251/252 artist records fetched behind deep work-graph lineage tags through their recorded id-carrying leads — danbooru 186/186, e621 65/66, one transient), both-sides lineage resolution jumped 2 → 41 and the work-graph pass created 37 new entity-entity candidates.

Live quantification of the acceptance surface: 36 pending entity-entity candidates satisfy the full combination below (zero conflict-gated) — the butterchalk shape (53 shared works, operator-merged in v6's investigation) at scale: cafin 25 works, axianorange 9, norankkori 6, brikot 3, ….

## What Changes

- **R9 `entity_portfolio`** (`resolution-policy-v7`): confirms an entity-entity candidate when ALL of: ≥3 shared work components between the two entities' attributed works (the v6 component machinery — declared/file-verified byte identity by hash value, anchors, reviewed relationships, labels; mirrors and multi-page works cannot inflate the count), the pair is CROSS-PLATFORM (same-platform pairs are one provider's own records; cross-provider overlap is the independent corroboration), name agreement between their retained names at a conservative rung (exact or NFKC) — the collaboration-collision guard: two distinct artists sharing collaborative works never share names — and no standing conflict (the entity-pair shape carries the v6 identity-peer expansion).
- Report: R9 band + entity-target-aware candidate labels in examples.
- Provenance: component count, binding kinds, agreement rung, both matched names.

## Impact

- Affected specs: `automated-identity-resolution` (new acceptance-combination requirement for entity pairs).
- Code: `resolution/policy.py` (`evaluate_r9`), `resolution/report.py` (chain, band, labels).
- Regression anchors: cross-platform pair with 3 shared works + exact name confirms through the reviewed machinery joining one identity; same-platform pair abstains; 3 shared works without name agreement (the collision shape) abstains; 2 shared works abstain below threshold.
