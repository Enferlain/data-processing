# Tasks: add-entity-portfolio-resolution

## 1. Entity materialization (operator item 3 prerequisite)

- [x] 1.1 Measure the gap: 460 distinct tags in deep (>=3-work) lineages, only 10 linked to entities; 248/261 deep lineages resolved to no entity on either side
- [x] 1.2 Targeted fetch through recorded id-carrying leads (danbooru 186/186, e621 65/66 — one transient; sankaku has no artist-fetch adapter, recorded as the honest limit): 251 artist records, metadata only, no media bytes
- [x] 1.3 Work-graph re-run: both-sides resolution 2 → 41; 37 new entity-entity candidates created through the reviewed contracts

## 2. R9 rule (bead `data-processing-b60`)

- [x] 2.1 `evaluate_r9`: >=3 shared work components (v6 `WorkComponentIndex`) + cross-platform pair + name agreement at exact/nfkc (the collaboration-collision guard) + conflicts gate (entity-pair shape, v6 peer expansion) → confirm
- [x] 2.2 Report wiring: chain after R8, band, entity-target-aware candidate labels; `POLICY_VERSION` → `resolution-policy-v7`
- [x] 2.3 Tests (4): cross-platform pair confirms through the reviewed machinery joining one identity with full provenance; same-platform abstains; no-name-agreement collision shape abstains; 2 works below threshold abstain

## 3. Validation and rollout

- [x] 3.1 Policy suite green (32 tests); ruff/ty clean
- [x] 3.2 Live v7 dry-run: 36 R9 accepts matching the measured eligible population exactly (zero conflict-gated; stratified examples clean — cafin 25 works, axianorange 9, Norankkori at NFKC, arrax, brikot); applied through the integrated workflow (digest `44ad37c283fadb1d`): 36 cross-platform pairs merged into one identity each with full provenance; fixpoint verified (second run fires nothing; 473 pending); numbers recorded on bead `data-processing-b60` + CHANGELOG; committed
