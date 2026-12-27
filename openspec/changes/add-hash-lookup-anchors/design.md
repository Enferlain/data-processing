# Design

## Context

A candidate lookup run is seeded by exactly one of three columns (`seed_account_id`, `seed_post_id`, `seed_file_id`) under a table-level CHECK in migration 0026, made immutable by trigger, and mirrored in `CandidateLookupRunRecord` validation. Planning resolves a `account:ID`, `post:ID`, or `file:ID` seed string into per-strategy materials plus a seed revision digest; the plan digest folds the material digest, the seed revision, and the strategy. Execution rebuilds the seed string from the stored columns when resuming, maps the seed kind onto the three columns, and passes `seed_post_id` to the interpreter, which already treats a `None` seed post as "no post-match edge".

`workflow hash` picks its anchor from retained rows only (occurrence, then file seed, then asset-backed occurrence) and, when none exists and `--live --lookup-provider` was requested, stops with a next action instead of searching.

Constraints: the live table holds about 77k rows with children in `discovery_sessions`, `discovery_steps`, and the crosscheck batch tables; migrations run with foreign keys off inside one exclusive transaction followed by `foreign_key_check`; every migration file must be replay-safe; result digests for existing runs must not change.

## Goals / Non-Goals

**Goals:**

- An unretained MD5 reaches the existing bounded lookup path with provenance that says "operator-supplied hash".
- Plan, material, and result digests of account/post/file seeds stay byte-identical.
- The schema change is a normal forward migration that any catalog-opening process applies once.

**Non-Goals:**

- SHA-256 lookup material, or deriving an MD5 from a SHA-256.
- Letting a hash seed enter discovery sessions, crosscheck subjects, or library expansion.
- Linking a hash seed back to a post or file that is ingested later.
- Treating an operator-supplied hash as verified bytes.

## Decisions

1. **A referenced hash seed row, not a value column and not a file seed.** `discovery_hash_seeds(md5 COLLATE NOCASE UNIQUE, created_at)` is the FK target of a new `candidate_lookup_runs.seed_hash_id`. The row id keeps the `seed:ID` grammar, `PlannedLookup.seed_database_id: int`, and the `LookupPlanItem.seed_id` shape unchanged, and one value looked up on several providers reuses one row. A bare value column would force a non-integer seed id through planning and resume; overloading `discovery_file_seeds` would require a verified SHA-256, a byte size, and a source path the operator does not have.
2. **Rebuild the run table.** The exactly-one-seed CHECK cannot be ALTERed. Migration 0062 follows the 0026 pattern: create the new table, rebuild `candidate_lookup_runs` with the fourth column and a four-way CHECK, copy with `seed_hash_id = NULL`, drop the old table and trigger, rename, recreate the trigger with the new column, recreate the six named indexes. The self-reference is declared against the rebuild name so the rename rewrites it.
3. **Declared material only.** `_hash_materials` yields one `DECLARED_MD5` material with `provenance_kind="discovery_hash_seed"`. A file seed is `verified_md5` because the service hashed the bytes; nobody hashed these bytes. The interpreter therefore produces `same_work` candidates with declared-hash evidence, never `verified_exact_hash`/`exact_bytes`.
4. **The workflow registers the seed lazily, only under `--live`.** The offline scan stays read-only. With `--live --lookup-provider` and no post/file anchor, `run_hash_intake` inserts-or-gets the hash seed inside a transaction and continues with `hash:<id>` and `declared_md5`.
5. **SHA-256 is refused without writing.** No lookup strategy has SHA-256 material; a sha256 seed row would be an anchor nothing can use. The report names the reason as a next action.
6. **Inspection reports the real seed kind.** `_public_run` had a two-way account/post fallback; it now maps all four columns and formats `kind:id`. This fixes the existing `post:<file id>` misreport in the same lines the change touches.
7. **Seed revision is a pure function of the seed row.** `digest("hash_seed", id, md5)`; the row is immutable after insert, so a resumed or repeated run replans to the same digest.

## Risks / Trade-offs

- [77k-row rebuild under an exclusive lock] → One transaction, a straight copy, then `foreign_key_check`; precedent 0026/0048; no catalog-writing process may run while the migration file lands (migrations are live configuration for every process that opens the catalog).
- [A child table silently repointed by the rename] → The rebuild self-reference uses the `_rebuilt` name, children reference the final name; the migration test asserts run ids, statuses, child links, and `foreign_key_check` after upgrade.
- [Hash seeds accumulate] → One row per distinct value, bounded by operator lookups; no cleanup is attempted because runs reference them.
- [Declared strength looks weaker than a file seed for the same bytes] → Intended: strength follows who computed the hash. An operator who holds the file ingests it and gets the verified path.

## Migration Plan

1. Merge the migration with the code that reads `seed_hash_id`; a catalog opened at schema 62 by older code fails closed on the version check, as with every prior migration.
2. Rollback: restore from the pre-migration backup; no down-migration exists in this repo.

## Open Questions

- Should `workflow hash` offer an explicit `--strategy` override so an operator who computed the MD5 themselves can request `verified_md5`? Safe to add later; it does not change the schema or the seed grammar.
