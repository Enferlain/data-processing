# Audit measurement scripts

The exact read-only SQL and CLI traces behind `live-baseline.md`,
`provider-matrix.md`, and `workflow-assessment.md`. Run order:

1. `measure_round1.py` — table counts, schema introspection, single-table
   distributions (`uv run python docs/audit/measurements/measure_round1.py`
   from the repository root; opens the catalog read-only).
2. `measure_round2.py` — per-platform joins, coverage, ledgers.
3. `measure_round3.py` — follow-up distributions and claim cross-checks.
4. `workflow_trace.sh` — the seven entry-point demonstrations on a throwaway
   fixture under `/tmp/audit-fixture` (never touches the live catalog; network
   steps run only in offline modes).

All scripts open `catalog-output/catalog.sqlite3` strictly read-only
(`file:...?mode=ro`, URI). SQLite read connections in WAL mode leave empty
`-wal`/`-shm` sidecars; remove them after measuring to restore the pre-audit
directory state.

Note: `workflow_trace.sh` carries the corrected fixture JSON (the session's first run used a Python-style `True` literal, which the importer correctly rejected as `cannot read xarchive JSON`; the recorded W6 conclusions — including re-import idempotency — come from the corrected script's run). The script's surface timings were ad-hoc in session and are recorded in workflow-assessment.md.
