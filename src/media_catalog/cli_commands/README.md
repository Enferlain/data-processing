# cli_commands

The `catalog` CLI's command families. Each family module registers a parser fragment and
executes its commands; `media_catalog.cli` owns registration order, argument parsing,
rendering, and exit-code policy.

## Module organization

- `__init__.py` — `FAMILIES`: the registration tuple (help-output order; keep stable).
  The family modules are imported here precisely because `FAMILIES` references them.
- Per-domain families (21): `admin` (backup/restore, doctor), `corpus`, `crosscheck`,
  `discovery`, `dossier`, `export`, `identity`, `ingest`, `inspect` (`search`, `observations`,
  `holdings`), `library`, `locations`, `lookup`, `maintenance`, `media`, `metadata`,
  `relationships`, `resolve`, `review`, `tags`, `workflow`, `x_enrichment`.
- `support.py` — shared argparse helpers (`add_json`, `add_sync_limits`, `utc_now`
  re-export) and per-provider credential guidance strings.

## Conventions

- A family exposes `COMMANDS: tuple[str, ...]`, `register(commands)`, and
  `execute(arguments) -> dict` (rendered by `cli.render_result`).
- Exit codes are policy in `cli.py` (lookup/partial-failure/doctor statuses), not per
  family.
- Family modules coordinate subsystem services; business logic does not belong here.
  The thin `cli_commands/<name>.py` alongside a subsystem module with the same name
  (e.g. `discovery.py` vs `discovery/`) is the standard impl-vs-CLI-wrapper split.

## Dependencies

Everything — this is the top of the dependency graph. Heavy imports inside command
bodies are lazy where they keep startup or import-time acyclicity stable
(`maintenance.py`'s block is load-bearing).

## Associated tests

`tests/test_catalog_cli.py` (the command surface), `test_catalog_credentials.py`,
`test_catalog_backup.py`, `test_doctor.py`, plus each subsystem's CLI-driven tests.
