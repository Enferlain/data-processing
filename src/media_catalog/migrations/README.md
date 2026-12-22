# migrations

The packaged SQL migrations — data only, no Python. `media_catalog/database.py` loads
this package **by name** (`resources.files("media_catalog.migrations")`); that string is
the one dynamic module reference in the codebase, so this package is alive even though
no static import exists.

## Conventions

- One file per migration: `NNNN_description.sql`, numbered contiguously from 1
  (`available_migrations()` enforces contiguity and rejects gaps).
- Storage-enforced invariants belong in the SQL (triggers, CHECKs) — the immutability
  guarantees are database-level, not application-level (see
  `tests/test_kernel_storage_enforcement.py`).
- Migrations never rewrite history: schema evolution is additive; the append-only
  evidence model is preserved.

## Dependency direction

Everything above sits on it; it depends on nothing.

## Associated tests

`tests/test_discovery_schema.py` (migration resource reading); schema-state tests rewind
`PRAGMA user_version` to build historical catalogs
(`tests/README.md`).
