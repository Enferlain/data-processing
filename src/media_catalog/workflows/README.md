# workflows

Intent-driven in-process workflow drivers composing existing catalog services across the
seven audited input types without adding a competing orchestration framework.

## Drivers

| Workflow | Function | Execution & dry-run behavior |
| --- | --- | --- |
| `archive` | `run_archive_intake` | Imports `xarchive` or `x-likes-db`, runs chunked `discover-links`, then dry-run or applied resolution (`--apply-resolve` or `--auto`) |
| `file` | `run_file_intake` | Seeds a single bare file (never sweeps `path.parent`) or folder into transient seeds and links **only that session** via `link_discovery_file_seeds(session_id=...)` (no CAS copy, no `managed_roots`) |
| `url` | `run_url_intake` | Resolves URLs into fetchable vs grammar-only (`x`) vs invalid; `--live` executes bounded discovery and preserves `"partial"` status when budgets stop early |
| `hash` | `run_hash_intake` | Read-only lookup across `assets`, `media_occurrences`, historical `media_occurrence_revisions`, `discovery_file_seeds`, `location_checks`, `asset_fingerprints`, and `discovery_index_hits` with concrete mirror/lookup next actions |
| `subject` | `run_subject_workflow` | Resolves an artist into dossier, identity-scoped pending candidates, and `identity_portfolio()` coverage summary (never mislabeling catalog-wide totals as subject-scoped); optional `--apply-resolve`/`--auto` |
| `expand` | `run_expansion_workflow` | Inspects holdings, builds an offline expansion plan, and with `--live` (and optional `--resume-from`) executes or resumes `ArtistLibraryExpansionService` within budget |
| `review` | `run_review_summary` | Read-only summary of resolution state, review queue, conflicts, unanchored posts, unmatched local seeds, paused/failed `remote_runs`, and deferred `discovery_steps` |

## Contracts

- `contracts.py` defines `WorkflowBudget`, `WorkflowStepResult`, and `WorkflowSummary`.
- Read-only invocations (`hash`, offline `url`, offline `expand`, `review`) use
  `read_connection` (transactional `mode=ro`, zero full-DB copy).
- CLI entry point: `src/media_catalog/cli_commands/workflow.py` (`catalog workflow <intent>`).

## Associated tests

`tests/test_phase5_holdings_workflows.py`, `tests/test_import_order.py`.
