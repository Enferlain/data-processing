# Tasks: add-identity-aware-resolution-gates

## 1. Identity-aware conflicts (bead `data-processing-hrh`)

- [x] 1.1 `_same_platform_competition`: claimants sharing a CONFIRMED identity are one artist, not a contest (live measurement before the fix: 4/4 competition-gated pending candidates were same-identity claimants — butterchalk 57/58 and the d-rex pair — 0 genuine)
- [x] 1.2 Rejected-prior expansion through identity peers in BOTH conflict shapes (account-target and entity-target): a rejection through one representation fails-close its siblings
- [x] 1.3 Tests: same-identity claimants resolve (butterchalk shape); a rejection through one representation blocks the sibling's full-evidence claim

## 2. R8 counts work components

- [x] 2.1 `WorkComponentIndex` (read-only, one build per run) in `work_graph.py`; R8 counts components, records count + binding kinds as provenance
- [x] 2.2 File-verified hash binding in the component machinery: declared and verified md5s of the same VALUE join one component (previously verified-only account posts never joined any component); binding kinds stay distinct
- [x] 2.3 Tests: 3 distinct works confirm with component provenance; a 3-page single work (however many hashes) counts once and abstains
- [x] 2.4 `POLICY_VERSION` → `resolution-policy-v6`; report band label updated

## 3. Validation and rollout

- [x] 3.1 Full policy suite green (28 tests); ruff/ty clean
- [x] 3.2 Live v6 dry-run + apply through the integrated workflow (digest `c527b0050544846f`): both butterchalk representations resolved to pixiv 89447404 under R1 (joining the merged identity 2) and the `@merrowlover` handle claim bound under R6; fixpoint verified (second `--auto` run fires nothing; 472 pending); CHANGELOG; commit
