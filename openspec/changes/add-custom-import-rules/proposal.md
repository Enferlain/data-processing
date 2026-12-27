# Proposal

## Why

Local collections increasingly hold files whose link to the catalog travels
through metadata rather than bytes: a JXL converted from a PNG keeps the
original PNG's MD5 in an embedded box, and one-off exports from sources with
no built-in adapter (JSON/CSV manifests, sidecars, custom fields) carry
identifiers and hashes that today need a bespoke Python importer before a
single link is recorded. Every existing local-file path (`workflow file`,
`ingest folder`, `locations link-seeds`) links by the file's *own* verified
hash, so a transcoded file matches nothing and its export is discarded.

## What Changes

- Add a declarative JSON rule file (`version` 1): a rule identifier, the
  record reader (kind, input path, base directory for local files), the
  record fields holding the local file path and the linking key, the key's
  hash kind and expectation (`origin_bytes` or `same_bytes`), and an optional
  source label. Unknown keys, duplicate keys, missing fields, and unsupported
  values are rejected before anything is read.
- Add one command, `catalog ingest custom <catalog> <rules.json>`, that
  previews by default and writes only with `--apply`; a preview may stop at
  the record budget, an apply refuses a truncated input so a completed run
  always covers its whole input.
- First slice — JSON Lines records mapping a local file to an extracted
  MD5/SHA-256 linking key:
  - each file is materialized as an ordinary discovery file seed carrying its
    **own** verified hashes, written from the identity the preview hashed;
    the key never becomes a file hash;
  - the key resolves against occurrences' declared hashes (current rows and
    retained revisions): `matched`, `historical_only`, `ambiguous`,
    `unmatched`; under `same_bytes` also `hash_mismatch` (decided first) and
    `conflicting` (a companion-hash disagreement with the matched occurrence);
  - on a unique hit (apply) one transient `local_pickup` sighting is recorded,
    located by the file's resolved absolute path, whose observed size and
    hashes are the file's own bytes, with the linking key, expectation, and
    rule digest in the bounded diagnostic; unlike byte-identical seed linking,
    `ambiguous` is exclusive — ambiguity links nothing and reports the
    candidate occurrences;
  - re-applying the same rule and input reuses the run and rewrites no
    observation, but still reconciles seeds and sightings, so a record that
    starts matching after the catalog grows is sighted by the next apply.
- Provenance: one `import_runs` row per rule + input digest stamped with the
  engine version; one retained raw observation per record (keyed by line
  number) holding the record as parsed with volatile URL parameters stripped,
  the extracted key, the file's own byte identity, outcome, matched occurrence
  ids, rule digest, and source label. A custom source is never registered as
  a platform or presented as a built-in adapter.
- Safety: standard-library readers from a closed registry (no shell, no
  subprocess, no network); file reads bounded to the rule's base directory
  and the seeding size ceiling; record, line, and input byte budgets; no
  `managed_roots` rows and no managed-storage copies.
- Follow-up phases, each proposed as its own change after this slice lands:
  1. **More readers** — CSV, filename regex, EXIF/XMP (Pillow only), and a
     JXL box reader. Acceptance: the same command links records produced by
     each reader; the JXL reader extracts the embedded original hash from a
     real converted file supplied by the operator and is tested offline
     against a committed minimal box fixture.
  2. **More key kinds** — provider/post identifiers and canonical URLs, plus
     declared-SHA-256/asset-hash keys resolving through `assets`. Acceptance:
     a record keyed by a stable post identity or canonical URL links to the
     catalog post without a hash; an unrecognized platform is reported as
     unresolved, never registered.
  3. **Richer observations** — tags, attribution, and timestamps mapped into
     raw observations under the custom source label. Acceptance: mapped
     fields are retained as observations with rule provenance and never
     write provider tag or attribution tables.
  4. **Derivation relationships** — typed `derived_from`/`transcoded_from`
     relationships between a derived local file and its origin occurrence.
     Acceptance: the relationship needs an endpoint decision for files that
     are only file seeds (endpoint vocabulary extended by addition), carries
     `observed` epistemic status, and cites the rule mapping as evidence.
  5. **Allowlisted external extractors** — an explicit executable allowlist
     with fixed arguments, output size and time caps, and no shell.
     Acceptance: a non-allowlisted executable is refused; an allowlisted one
     runs with a capped output and its raw output is retained.

## Capabilities

### New Capabilities

- `custom-import-rules`: config-driven import of operator-defined record
  sources and local files — rule-file validation, bounded offline record
  reading, linking-key normalization and resolution, dry-run preview, and the
  apply-time provenance, file seeds, and transient local pickup sightings
  that connect local items to catalog occurrences without claiming a
  built-in adapter or byte identity that was not verified.

### Modified Capabilities

(none)

## Impact

- Code: new `src/media_catalog/imports/custom_rules.py`; the `custom`
  subcommand in `src/media_catalog/cli_commands/ingest.py`; shared helpers
  extracted or extended without behavior change in `seeding/service.py` (file
  hashing; `materialize_file` accepting a planned identity),
  `locations/checks.py` (seed-match sighting digest), and
  `imports/common.py` (`run_import` identity parts, adapter version, source
  reference); new
  `tests/test_custom_import_rules.py`; `src/media_catalog/imports/README.md`
  and a new `docs/guides/custom-import-rules.md`.
- No schema changes, no migrations, no new dependencies.
- Existing linking behavior (`workflow file`, `ingest folder`,
  `catalog locations link-seeds`) is unchanged; a rule-derived sighting
  shares the seed-match identity, so it never duplicates a byte-identical
  seed link for the same occurrence and file.
