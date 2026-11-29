## 1. Report correctness (finding 1)

- [x] 1.1 `handle_resolution.py`: platform-scoped `_CANDIDATE_SQL`; corroboration
      `temporal`/`historical`/`unilateral` per D1; new fields `claim_observed_at`,
      `claimed_handle_last_observed_at`, `ambiguous`; allowlist/policies/docstring updated
- [x] 1.2 Regression tests: same-name account on a different platform never candidates;
      temporal vs historical ordering; multi-candidate ambiguity flag; unilateral unchanged

## 2. Binding (finding 2)

- [x] 2.1 Migration `0045`: `handle_binding_decisions` (append-only triggers, reference index)
- [x] 2.2 `MatchReviewService.bind_handle_reference` / `release_handle_reference` per D2 guards
- [x] 2.3 CLI `catalog handle-bind` (bind + release) in the review family
- [x] 2.4 Workflow test: renamed-account history + directory claim → pending candidate →
      report (temporal, renamed) → bind (candidate retargeted, decision recorded with
      evidence) → confirm → identity entity+account → release reverses live state; fail-closed
      guards (no history, wrong platform, already bound, double release)
- [x] 2.5 Test: binding decision ledger append-only

## 3. Verification and close

- [x] 3.1 Full gates: pytest, ruff, format, ty
- [x] 3.2 Live: bind-attempt d-rex's reference 3204 → fail-closed evidence diagnostic
      (no handle history on the live catalog yet — q71 unlocks the real workflow); report
      still shows the two unilateral rows with the new fields
- [x] 3.3 Archive, sync specs, CHANGELOG, close bead ql8, commit
