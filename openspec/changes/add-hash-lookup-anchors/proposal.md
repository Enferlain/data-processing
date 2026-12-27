# Proposal

## Why

`catalog workflow hash <catalog> <digest> --live --lookup-provider <provider>` refuses to search any provider when the digest matches no retained post and no discovery file seed, although a bare MD5 is usually passed precisely because the catalog has never seen those bytes. The refusal is structural: a candidate lookup run must be seeded by exactly one of an account, a post, or a file seed row, and a raw hash is none of those.

## What Changes

- A bare 32-character MD5 becomes its own lookup anchor: a hash seed row (value plus creation time, unique per value) that claims no local file, post, or platform identity.
- Candidate lookup runs gain a fourth mutually-exclusive seed kind pointing at that row; the run table is rebuilt by migration 0062 with every existing run, id, and child reference preserved.
- Planning accepts `hash:ID` seeds and yields exactly one `declared_md5` material: an operator-supplied hash is declared evidence, never locally verified bytes.
- `workflow hash --live --lookup-provider` records or reuses the hash seed when no post or file anchor exists, then plans and executes the bounded lookup. A SHA-256 digest with no retained anchor is refused with a reason, because no lookup strategy consumes SHA-256 material.
- Run inspection reports the true seed kind. File-seeded runs were previously reported as `post:<file seed id>`; they now report `file:ID`, and hash-seeded runs report `hash:ID`.
- Resume rebuilds the `hash:ID` seed string so a paused hash-seeded run continues like every other run.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `bounded-candidate-lookup`: new requirement admitting a bare operator-supplied MD5 as a lookup anchor with declared-evidence semantics, honest SHA-256 refusal, resumability, true seed reporting, and migration preservation of existing runs.

## Impact

- Code: `migrations/0062_hash_lookup_seeds.sql` (new table, `candidate_lookup_runs` rebuild), `records/lookup.py`, `persistence/lookup.py`, `candidate_lookup/{planning,service,queries}.py`, `workflows/drivers.py` (hash seed registration plus wiring), the `catalog lookup` seed help text.
- No provider adapter, discovery session, crosscheck, or library-expansion change: their seeds remain account, post, or file.
- Existing plan, material, and result digests for account/post/file seeds are unchanged; hash seeds get their own `provenance_kind` and revision digest.
- Tests: migration upgrade and constraint pins, planning, execution and resume, run inspection, and the `workflow hash --live` wiring.
