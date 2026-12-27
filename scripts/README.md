# scripts

Standalone operator and research tooling. Nothing here is imported by `src/` (dependency
direction is scripts → src where noted); nothing here is on the CLI.

## maintenance one-offs (`repair_*.py`)

Historical data-repair operators for incidents whose damage class is now
migration-guarded (`repair_anchorless_observations.py` predates migration 0019's
impossibility guarantee). Dry-run by default, `--apply` to execute. Kept for provenance
with their incident beads (3qq, 7o0); tests pin them against the historical damaged
schema states (`tests/test_repair_*.py` load them by file path).

## `matching-spike/` — research harness (deferred experiments)

The supervised matching research (Bead `8nj`): corpus manifests built offline from
retained catalog facts, signal measurement, transform synthesis. **Research-only** per
the 2026-10-05 maintainer decision — deliberately outside the catalog package, not
importable by it, importing `media_catalog.work_graph` for derivation. Findings:
`docs/decisions/matching-spike-evidence.md`; current state in
`docs/plans/automated-resolution.md` §20. Do not develop further during organizational
passes; no product surface may consume it without a new decision.

## `package-watchlist-spike/` — second-consumer kernel spike

The non-media intake spike (PyPI package watchlists; `docs/archive/non-media-consumer-spike.md`).
Executed 2026-10-23; kept as the kernel's second-family reference. Same rules: no product
surface, not imported by `src/`.

## `storage-bench/` — storage engine benchmark harness

First measurement pass for the storage-layering question raised in
`docs/research/storage-reference-data-agenda.md`. `bench.py` streams the four gzip JSONL
Danbooru exports (artists, artist_urls, post_votes, media_metadata) up to a per-table row
bound — a bounded sample is always a table **prefix**, since the exports are id-ordered —
into an indexed SQLite lookup store, a zstd-compressed Parquet store (pyarrow) and a DuckDB
database, runs the same lookup, portfolio and scan workloads against each, and writes
`tmp/storage-bench/report.json`; the built stores are deleted at the end. DuckDB is
deliberately not a project dependency: run the leg with
`uv run --with duckdb python scripts/storage-bench/bench.py`; without the module the
harness skips it with an explicit report line. Research-only: not imported by `src/`,
touches no catalog data, makes no storage decision. Findings:
`docs/research/storage-engine-benchmark.md`.
