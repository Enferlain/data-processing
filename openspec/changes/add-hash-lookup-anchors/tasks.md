# Tasks

## 1. Schema

- [x] 1.1 Add `migrations/0062_hash_lookup_seeds.sql`: `discovery_hash_seeds` plus the `candidate_lookup_runs` rebuild with `seed_hash_id`, four-way exactly-one-seed CHECK, immutable-inputs trigger, and recreated indexes; verified by `uv run pytest tests/test_candidate_lookup_schema.py tests/test_catalog_database.py` and a fresh catalog reporting schema 62
- [x] 1.2 Migration tests: upgrade from schema 61 with account/post/file runs and child rows keeps ids, seeds, and statuses, then a rewound `user_version` replays with the same result; the CHECK rejects zero and multiple seeds; `foreign_key_check` and `integrity_check` are clean; verified by `test_hash_seed_upgrade_and_replay_preserve_runs_and_children` and `test_lookup_run_accepts_exactly_one_hash_seed` in `tests/test_candidate_lookup_schema.py`

## 2. Planning, persistence, and service

- [x] 2.1 `CandidateLookupRunRecord` gains `seed_hash_id` in the exactly-one-seed validation and `begin_candidate_lookup` writes it; verified by `test_run_record_and_inspection_cover_every_seed_kind` (hash-seeded run persists, zero-seed and two-seed records raise) and the re-pinned record-surface digests in `tests/test_persistence_compatibility.py`
- [x] 2.2 `_parse_seed` accepts `hash:ID`; `_hash_materials` yields one `declared_md5` material with the `discovery_hash_seed` provenance kind and a revision digest over the seed row; verified by `test_hash_seed_plans_declared_material_only` (read-only, single declared item, `verified_md5` excluded as missing material, stable digest across replans, unknown seed refused)
- [x] 2.3 `CandidateLookupService`: map `hash` seeds onto `seed_hash_id`, rebuild the seed string on resume through the shared `stored_seed()`, pass `seed_post_id=None` to the interpreter; verified by `test_hash_seed_lookup_persists_and_resumes_without_post_claims` (rate-limited pause, resume under the recorded run, `post_match` results with no candidate or evidence row)
- [x] 2.4 `_public_run` reports `kind:id` for all four seed columns and the `catalog lookup` seed help names every form; verified by the `file:ID` and `hash:ID` assertions in `test_run_record_and_inspection_cover_every_seed_kind`
- [x] 2.5 Fix the live-lookup provider check: `_run_bounded_lookup` compared the provider string with `LOOKUP_PROVIDERS`, a tuple of provider instances, so every `--live --lookup-provider` call raised; providers are matched by `platform_key`; verified by the refused-provider step in `test_workflow_hash_live_lookup_anchors_a_bare_md5` and by `test_workflow_hash_live_lookup_runs_the_real_service_on_a_mock_wire`

## 3. Workflow wiring

- [x] 3.1 Add the insert-or-get hash seed writer and use it in `run_hash_intake` only under `--live --lookup-provider` with no post/file anchor, after the provider check; SHA-256 without an anchor reports the missing MD5 strategy as a next action and writes nothing; verified by `test_workflow_hash_live_lookup_anchors_a_bare_md5` (seed reused on re-run, offline mode writes nothing and suggests the live command, anchored offline scan points at `catalog lookup plan hash:ID`), the mock-wire end-to-end test, and `test_workflow_hash_live_lookup_refuses_a_bare_sha256` in `tests/test_phase5_holdings_workflows.py`

## 4. Verification

- [ ] 4.1 Gates: `uv run ruff check .`, `uv run ruff format --check` on touched files, and `uv run ty check src` pass; `uv run pytest` is green except two failures in `tests/test_interleaved_acquisition.py` (`test_recent_terminal_failures_are_skipped_and_runs_advance`, `test_terminal_failure_cooldown_is_occurrence_level`) that reproduce on `main` without this change and are out of its scope
- [x] 4.2 Document the hash anchor in the lookup section of `docs/tools/media-catalog.md`; the offline `workflow hash` and `catalog lookup plan hash:ID` commands verified as written against a scratch catalog, the `--live` form verified on a mock wire (a real provider request needs operator authorization)

## Workflow follow-up

- Operator go for the first live open at schema 62 (take or verify a backup first; live table: 77,334 runs with request, result, and checkpoint children)
- Live smoke: `catalog workflow hash <catalog> <md5> --live --lookup-provider danbooru` (operator-authorized)
- Archive the change (`openspec archive add-hash-lookup-anchors`)
