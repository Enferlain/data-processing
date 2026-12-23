# acquisition

Verified media acquisition: planning which occurrences to download under per-platform
request policies, executing transfers with byte budgets, verifying downloaded claims
against the managed-asset contract, and the interleaved refresh→download harvest.

## What belongs here / what does not

- Belongs: acquisition planning/eligibility, media request policies (per-platform
  retry/status classification), transfer execution with budgets, publication claim
  comparison, run persistence.
- Does not: CAS layout or on-disk reconciliation (`storage/`), metadata refresh
  (`remote_sync/` — composed, not owned, by the interleaved path), occurrence browsing
  (`media_queries.py`).

## Module organization

- `planning.py` — `PlannedAcquisitionItem` derivation (`PLAN_VERSION = "media-acquisition-plan-v2"`):
  occurrence eligibility, variant resolution (role-named variants preferred over generic
  `primary`), exclusion reasons, revision-aware satisfied-asset detection (excluding
  derivatives and stripping volatile URL params from `material_digest`), plan digests.
- `policies.py` — `MediaRequestPolicy` per platform, `RetryClassification`,
  `RequestRecipe`, and the **contract-only** acquisition `CredentialResolver`
  callable contract (no production consumer sets `credential_reference` or passes
  a resolver; `labeling.remote` fails closed when a recipe carries one).
- `service.py` — bounded execution: per-item failure containment, resume state,
  `location_checks` recording for remote availability/expiration/deletion outcomes,
  run summaries with the dual metrics (`new_verified_md5s` vs
  `new_work_components` — hashes and works are separate numbers).
- `transfer.py` — byte-level download accounting (`TransferLimits`/`TransferBudget`):
  a different budget dimension from remote_sync's request/page accounting.
- `publication.py` — `compare_declared_claims`: provider-declared vs inspected bytes
  (matched/mismatched/not_comparable; e621 non-original carve-out), `occurrence_asset_revisions`
  binding, derivative relationship mapping, and `location_checks` recording (`managed_cas`
  `download`/`cas_verify`, `remote_*` `hash_mismatch`).
- `interleaved.py` — the refresh→download harvest shape (sankaku tokens die in
  ~25-40 min; batched refresh fails wholesale — see plan doc §11) including the
  experiment selection mode.
- `queries.py` — read-only run/plan inspection through `persistence/reads.py`.

## Contracts

- Terminal failure cooldowns are occurrence-level, never post-level.
- Known-identical bytes (already-verified MD5s) are skipped by default and reported.

## Dependencies

`adapters`, `storage/cas`, `writer`, `records`, `remote_sync` (interleaved only — note
`acquisition/__init__` deliberately does not export `interleaved`, keeping that edge out
of package import time), root `work_graph`.

## Associated tests

`tests/test_media_acquisition_*.py`, `test_media_request_policies.py`,
`test_media_transfer.py`, `test_interleaved_acquisition.py`, `test_media_publication.py`,
`test_expansion_acquisition_planning.py`, `test_e621_media_acquisition_matrix.py`,
`test_live_media_acquisition.py` (live-gated).
