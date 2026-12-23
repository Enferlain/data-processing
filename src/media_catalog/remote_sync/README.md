# remote_sync

Bounded remote metadata synchronization: runs, per-page execution with budgets and
request accounting, per-provider enrichment passes, and the read-side queries over the
retained run/request ledgers.

## What belongs here / what does not

- Belongs: the sync engine (budgets, request gate, executor, service), provider-specific
  bounded passes (metadata refresh, artist sweeps, pool discovery, reprocess, x
  timeline/enrichment), remote-run persistence, checkpoint resume, reconciliation.
- Does not: adapter wire logic (`adapters/`), the lookup lanes that share the budget
  machinery (`candidate_lookup/` — it composes the same gate), acquisition of media
  bytes (`acquisition/`).

## Module organization

- `budget.py`, `request_gate.py`, `executor.py`, `service.py` — the sync engine:
  `SyncLimits`/`BudgetTracker`, `RequestGate` (semantic request identity, retry
  classification), page execution with per-attempt ledger rows, the per-provider sync
  service with continuation resume through `remote_checkpoints`.
- `persistence.py`, `enrichment.py`, `reconcile.py` — run/request/observation writes
  (through `writer`), raw-retention policies, stale-run reconciliation.
- Provider passes: `artist_sweep.py`, `pixiv_enrichment.py`, `pool_discovery.py`,
  `pools.py`, `reprocess.py` (offline replay under newer normalizers),
  `lead_promotion.py` (operator-gated lead→entity fetch).
- X family: `x_enrichment.py` (FxTwitter profile-claim resolution, handle existence),
  `x_timeline.py` (status ingestion with provider-namespaced checkpoints — deliberately
  its own continuation encoding, see the 2026-12-19 changelog), `rettiwt.py`
  (guest-CLI second source; silent guest failures are never tombstones).
- `credentials.py` — `EnvironmentCredentialResolver` + redacted `SecretValue`
  (**contract-only**, no production consumer; active adapter auth uses
  `adapters/credentials.py`'s env pairs and `media_catalog/credentials.py`).
- `queries.py` — read-only inspection of remote runs, requests, checkpoints, and the
  retained observation ledgers (moved from the package root 2026-12-22).

## Contracts

- Every provider request is accounted: a run row, per-attempt rows, bounded budgets
  (request/page/record/time), honest terminal outcomes (`budget_exhausted`,
  `interrupted`, …).
- Raw responses are retained account- or target-scoped; credentials never reach any
  ledger or rendered output.

## Dependencies

`adapters`, `database`, `discovery`, `records`, `writer`, `persistence/support`,
`search_index` (index refresh), root `links`; `x_enrichment`/`x_timeline` import
`x_likes.provider` types (the only media_catalog→x_likes edge).

## Associated tests

`tests/test_remote_executor.py`, `test_remote_sync_safety.py`, `test_metadata_sync.py`,
`test_e621_metadata_sync.py`, `test_gelbooru_metadata_sync.py`,
`test_remote_metadata_persistence.py`, `test_remote_tag_operations.py`,
`test_remote_transport_identity.py`, `test_remote_reconcile.py`, `test_artist_sweep.py`,
`test_pixiv_profile_sweep.py`, `test_pool_discovery.py`, `test_pools.py`,
`test_x_enrichment.py`, `test_x_timeline_ingestion.py`, `test_rettiwt.py`,
`test_reprocess.py`, `test_commentary_and_notes.py`, `test_e621_neutral_schema.py`,
`test_live_metadata.py` (live-gated).
