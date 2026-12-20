# Tasks

## 1. Corpus derivation module

- [x] 1.1 Create `src/media_catalog/corpus.py` with `similarity_corpus_report(connection, list_limit)` — one linear pass over `work_components` building per-component asset facts (verified hash → assets → platforms → posts) and emitting: `byte_identical_cross_platform_copies` (asset-keyed), `cross_platform_components` (component-keyed, differing hashes across platforms), `version_components` (≥2 distinct hashes), `multi_page_works` (single post, ≥2 verified assets), `identity_negative_pools` (per-identity verified component counts + C(n,2) pair counts via the portfolio's two attribution channels). Every category carries exact totals; listings sorted by key and capped at `list_limit` with the cap stated.
- [x] 1.2 Pin module behavior with seeded-catalog tests (`tests/test_corpus_report.py`): each category's minimal shape, the differing-hash cross-platform component vs the byte-identical copy distinction, the multi-page post, the identity pool pair arithmetic, cap + remainder counts, and determinism (two runs, identical dicts).

## 2. CLI surface

- [x] 2.1 Add the `corpus` command family to the CLI (`src/media_catalog/cli_commands/corpus.py`): `catalog corpus report <catalog> --json [--list-limit N]`, offline read-only, no provider request, documented like the portfolio command.
- [x] 2.2 CLI test: the command runs against a seeded catalog and returns the module's structure verbatim (catalog path, categories, totals).

## 3. Verification and documentation

- [x] 3.1 Run the report over the live catalog and record the measured corpus state (category totals) in the plan doc's session section; cross-check totals against the 2026-12-20 scratch measurement where the catalog is unchanged.
- [x] 3.2 Whole-tree gates: `uv run ruff check .`, `uv run ruff format --check .`, `uv run ty check src`, `uv run pytest`; CHANGELOG entry; archive the change and sync the spec delta into `openspec/specs/similarity-corpus-report/`.
