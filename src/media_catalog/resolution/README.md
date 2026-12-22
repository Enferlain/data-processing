# resolution

Automated identity resolution: materializes the evidence the policy rules need, evaluates
rule gates R1-R9 over candidate propositions, and reports resolution state. The directive
is `docs/plans/automated-resolution.md`; decisions are policy-authored with full machine
provenance (migration 0054: `decision_provenance` with author/policy_version/rule_id/inputs).

## What belongs here / what does not

- Belongs: rule evaluation, evidence materialization for the rules, resolution
  reports, the policy version constant.
- Does not: candidate generation (`discovery/`, `candidate_lookup/`), review UI and
  queues (`labeling/`, `projections/review_queue.py`), the review-decision write path
  (`discovery/review.py`).

## Module organization

- `policy.py` — the rule engine: R1 declared-link alias, R2 reciprocal link, R3 current
  handle bind, R4 historical window, R6/R7 profile aliases/reciprocal, R9 shared-work
  portfolio overlap; `POLICY_VERSION`.
- `evidence.py` — materializes alias-agreement, reciprocal-link, and temporal-window
  evidence rows (delegating the shared ledger mechanics to `persistence/evidence.py`);
  `EVIDENCE_FORMAT_VERSION` is format-locked into every evidence digest.
- `report.py` — read-only resolution state report.

## Contracts

- A rule confirms a proposition only through `MatchReviewService` decision writes; every
  machine decision records its author, policy version, rule id, and inputs.
- Evidence digests embed `EVIDENCE_FORMAT_VERSION`; changing the row format bumps it and
  re-materializes deliberately.

## Dependencies

`discovery/review` (decision service), root `lexical`/`scoring`/`work_graph`,
`projections/handle_resolution` (corroboration), `persistence/support`, and
`persistence/evidence.py` (materialization writes through the shared ledger).

## Associated tests

`tests/test_resolution_policy.py` (89 KB — the rule matrix), `test_handle_resolution.py`,
`test_temporal_asof.py`/`test_observation_asof.py` (as-of semantics from
`docs/decisions/temporal-semantics.md`).
