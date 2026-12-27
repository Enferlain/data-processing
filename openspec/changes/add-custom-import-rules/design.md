# Design

## Context

See proposal.md — Why. Facts that shape the approach (verified in the current
source):

- No config-driven importer exists; every source format is a hand-written
  importer. All structured input and output in the package is JSON; no TOML
  or YAML reader is used or pinned.
- `catalog workflow file` and `ingest folder` turn local files into
  `discovery_file_seeds` through `SeedMaterializationService.materialize_file`
  (md5/sha256/size computed from bytes inside `_validate_file`, 128 MiB
  seeding ceiling, existing seed reused by hash pair, `source_path` stored as
  the resolved absolute path, `.jxl` already a media extension).
  `locations.pickup.link_discovery_file_seeds` then matches a seed's **own**
  hashes against `media_occurrences` and `media_occurrence_revisions`
  declared hashes and records `local_pickup` / `seed_match` / `present` rows
  through `locations.checks.record_location_check` (append-only,
  `managed_root_id` allowed only for `managed_cas`, URLs scrubbed and capped
  in `diagnostic`). A file whose bytes differ from what a catalog occurrence
  declares can therefore never link today — the JXL case.
- The seed linker's outcome semantics are not the ones this change needs:
  its `ambiguous_sightings` is a subset of `matched_sightings` and it records
  a sighting for every candidate; its `conflicting_seed_md5_groups` counts
  one MD5 mapping to several SHA-256 values across seeds. This change makes
  `ambiguous` exclusive (links nothing) and defines `conflicting` as a
  companion-hash disagreement between the file's bytes and the matched
  occurrence. The guide's outcome table states both differences.
- `seed_match` rows are idempotent on a digest over `(location_kind, locator,
  status, size, sha256, md5)` per occurrence; the seed id and diagnostic are
  deliberately excluded. `verify_local_locations` opens `Path(locator)`, so
  the locator must be the resolved absolute path the seed stores.
  `check_method` is a closed vocabulary enforced by a SQL `CHECK`; widening
  it means rebuilding an append-only table with abort triggers (precedent:
  migration 0041 for `platform_references`).
- `imports.common.run_import` is the import-run contract: one `import_runs`
  row per `(source_kind, source_digest)`, the row committed as `running`
  before the importer runs, completed runs reused without calling the
  importer, the importer body in one transaction, a failed run kept as
  `failed` with a bounded diagnostic. `source_reference` and the report's
  `source` are both `public_path(source)`. `SidecarStore` shows the
  evidence-on-a-seed pattern: a raw observation anchored to an import run
  with `object_kind` free text (`raw_observations.object_kind` has no
  `CHECK`; only `platform_references.object_kind` does — this corrects the
  earlier finding that a new `object_kind` needs a migration). Import-anchored
  observations are `UNIQUE (import_run_id, object_kind, native_id,
  raw_payload_id)` with `ON CONFLICT DO NOTHING`.
- Raw payloads are stored byte-for-byte; nothing under `persistence/` or
  `imports/` scrubs them. The only redaction on this path is
  `record_location_check`'s diagnostic scrub. `persistence.support`
  provides `strip_volatile_url_params` (userinfo, fragment, and the Sankaku /
  AWS v4 / CloudFront presign families; unknown hosts keep their query
  verbatim) and `strip_volatile_variants_json` (the same strip applied to
  known URL keys inside a JSON document).
- `run_hash_intake` is the read-only precedent for resolving a hash across
  `assets`, occurrences, revisions, seeds, and checks; `read_connection` /
  `open_read_only_query` give a strict-schema, journal-free read-only open
  that refuses an older schema with backup and migration guidance.
- Derivation relationships (`transcoded_from`, `derived_from`, `reencoded_from`)
  require `media_occurrence` or `work` endpoints; a bare file seed cannot be
  a relationship subject.
- Holdings rank any occurrence whose latest `local_pickup` check is `present`
  as `local_pickup_present`, without comparing observed and declared hashes.
  `verify_local_locations` re-checks a sighting against the latest
  `present`/`seed_match` row's own observed size and hashes.

## Goals / Non-Goals

**Goals:**

- One end-to-end slice: JSON Lines records → rule file → preview → apply, with
  seeds, retained mappings, and `local_pickup` sightings that stay truthful
  about derived bytes, and a completed run that always covers its whole input.
- Zero schema change, zero new dependencies, zero network or subprocess.
- Dry run and apply share one planner so their reports agree, on a fresh run
  and on a re-apply.
- Reuse the seed, import-run, raw-retention, and location-check contracts
  as they are; extract small shared helpers instead of copying logic.

**Non-Goals:**

- Any reader beyond JSON Lines (CSV, regex, EXIF/XMP, JXL boxes), non-hash
  key kinds, tag/attribution/timestamp observations, typed derivation
  relationships, external extractors — follow-up phases in proposal.md.
- Registering custom sources as platforms, or any platform-reference write.
- A new `location_checks.check_method` or any sighting-status vocabulary.
- Changing how byte-identical seed linking behaves.
- Detecting secrets that are not URL values.

## Decisions

- **D1 — Rule file is JSON, schema `version` 1, strictly validated.**
  Why: one parser already used everywhere, no dependency, natural for exports
  that are themselves JSON. `version` is required and must be 1 so a later
  schema can be told apart. Strictness is the safety property: unknown keys
  and duplicate keys are rejected (a duplicate is a copy-paste error that
  would otherwise silently win), so a rule file can only express the
  allowlisted vocabulary. Paths inside the rule (`input.path`,
  `input.base_dir`) resolve relative to the rule file's directory.
  Alternatives: TOML via `tomllib` (also stdlib, but a new convention in the
  package and awkward for nested keys); YAML (new dependency); Python DSL
  (executable config, rejected outright).
- **D2 — One reader in a closed registry: `jsonl`; records carry line
  numbers and reject duplicate keys.**
  Why: the manifest an operator's conversion or export tool produces is one
  JSON object per line; stdlib `json` suffices. The reader is looked up by
  name in a module-level mapping, so a rule can only name a shipped reader —
  there is no path from a rule file to a command, module, or shell. Each
  record keeps its line number, and a record that repeats a JSON key is
  `invalid` (the same strictness as the rule file).
  Alternatives: CSV in the first slice (more surface before the pipeline is
  proven); a plugin entry point (executable config); last-value-wins parsing
  for records (silently drops data the mapping would then claim to describe).
- **D3 — Key kinds are `md5` and `sha256`; the expectation is declared;
  byte mismatch is decided first.**
  Why: both are the hash kinds occurrences declare and the exact length makes
  normalization trivial (strip, lowercase, length + hex check). The
  expectation makes the honesty rule explicit: `origin_bytes` (default) — the
  key names the bytes the file was derived from, no byte comparison;
  `same_bytes` — the file's own hash must equal the key, else `hash_mismatch`,
  decided before the key is resolved so a record that both mismatches its
  bytes and matches nothing is still reported as the mismatch. Under
  `same_bytes` a matched occurrence's companion declared hash (sha256 for an
  md5 key, md5 for a sha256 key — from the current row, or from the newest
  retained revision when the current row has none) that differs from the
  file's own companion hash makes the record `conflicting`; a
  `historical_only` match can therefore be conflicting too.
  Alternatives: auto-detect derivation by comparing hashes (leaves the
  mismatch/conflict semantics undefined); no expectation field (would record
  an identical file as "derived" or a derived one as "same bytes"); resolving
  the key first (would report an unmatched mismatch as `unmatched`).
- **D4 — Run identity and provenance live on the import run plus inside
  every retained mapping; no new column.**
  Why: `import_runs` already carries `source_kind` (free text),
  `adapter_version`, `source_reference`, and `source_digest` under
  `UNIQUE (source_kind, source_digest)`. `run_import` gains three optional
  parameters: `identity` (extra parts folded into the digest), `adapter_version`
  (stored on the row), and `source_reference` (used for the row and for the
  report's `source` instead of `public_path(source)`). The call is
  `source_kind='custom_rules'`, `identity=(rules_sha256,)` (the source file's
  own sha256 is already folded in by `run_import`),
  `adapter_version='custom-rules-v1'`, and `source_reference` =
  `<rule id>:<input file name>`, plus `:<label>` when the rule declares a
  source label. The composite digest —
  `stable_digest('custom_rules', rules_sha256, input_sha256)` — is what the
  existing-run lookup, the row, and `ImportReport.source_digest` all use, so
  a changed rule file or input is a new run. The rule file's SHA-256 is also
  a field of every mapping payload and of every sighting diagnostic, so the
  exact rule text that produced a row is reachable from the row without
  joins. `import_run_counts` mirrors the report: `records` (source = records
  read, inserted = mappings stored, failed = invalid + missing),
  `file_seeds` (inserted = new, existing = existing), `sightings` (inserted =
  checks inserted, skipped = candidates already present).
  Alternatives: `import_runs.adapter_version` carrying the digest (overloads
  a version field with a hash); a `rule_digest` column on `raw_observations`
  (migration on an immutable table); rule digest only in the composite
  `source_digest` (not recoverable without the original files); overloading
  `source_reference` without a parameter (impossible — it is hard-coded).
- **D5 — One observation per record: the mapping envelope, keyed by line.**
  Why: `object_kind='custom_rules_mapping'`, anchored to the import run
  (anchored rows need no platform), `native_id` = the file's seed id when the
  file was hashed (existing or new — the evidence-on-a-seed pattern) or
  `line:<n>` when it was not. The payload is canonical JSON holding `line`,
  the record as parsed (see D6), `rules_id`, `rules_sha256`, `engine`, the
  optional `source_label`, the key, the file's own byte identity, the
  outcome, and matched occurrence ids. The line number is what keeps two
  byte-identical lines naming one file as two observations under the
  `(run, object_kind, native_id, payload)` identity. One row answers both
  "what did the rule map this record to" and "what did the source say". The
  mapping is frozen on the run that first processed the record: it documents
  what the rule did with the catalog state of that run, and a re-apply
  reuses it (D10).
  Alternatives: two observations per record (source + mapping; more rows, a
  join to answer one question); a new mapping table (migration); rewriting
  the mapping on every apply (append-only storage forbids it, and a new
  payload per apply would grow without bound).
- **D6 — Retained records drop volatile URL parameters; everything else is
  as parsed.**
  Why: the catalog stores provider raws byte-for-byte, but those come from
  adapters with captured contracts; a custom export is arbitrary operator
  data, and the tracking issue asks for secret and volatile-URL redaction on
  this path. The conservative default is to pass every http(s) string value
  in the parsed record (at any nesting depth) through
  `strip_volatile_url_params` before retention: userinfo, fragments, and the
  known presign families are removed, unknown hosts keep their query intact,
  and nothing that is not a URL is touched. Arbitrary secrets outside URLs
  are not detected; the guide says exports must not carry credentials.
  Alternatives: verbatim retention (simplest, but persists signed URLs and
  needs the operator's acceptance — Open Questions); key-based scrubbing like
  `strip_volatile_variants_json` (custom exports have no known URL keys).
- **D7 — The file is an ordinary bare-file seed, written from the planned
  identity.**
  Why: `materialize_file` already computes identity from bytes, reuses an
  existing seed by hash pair, and enforces the seeding ceiling — but it
  re-hashes the file itself, so an apply would read every file twice and a
  file changed between plan and write would yield a seed whose hashes differ
  from the sighting and mapping written in the same transaction. Instead
  `materialize_file` gains an optional `seed_file=` identity: the planner
  hashes once through `hash_seed_file`, and apply passes that identity in, so
  seed, sighting, and mapping agree by construction. The seed stays
  interchangeable with every other seed (search state, labels, seed linking
  all keep working), and `discovery_file_seeds` never holds a value the
  file's bytes do not hash to. The key never touches the seed.
  Alternatives: re-hash and fail the record on disagreement (double read of
  up to 128 MiB per file, and a spurious failure on a concurrent write);
  writing the key into the seed note (unqueryable, and a hash-looking string
  next to real hashes); a rule-specific seed kind (a second seed convention).
- **D8 — The sighting is `local_pickup` / `seed_match` / `present`, located
  by the file's resolved absolute path, with the file's own bytes; the key
  rides in the diagnostic.**
  Why: the issue's pickup constraint names exactly this row type, and
  `record_location_check` already enforces its safety (no managed root,
  scrubbed and capped diagnostic). `locator` is the record's resolved absolute
  path — exactly the value `hash_seed_file` resolves and a newly materialized
  seed stores as `source_path` (an existing seed found through another copy
  of the same bytes keeps its own first path) — because
  `verify_local_locations` opens `Path(locator)` and because the
  `seed_match` digest is taken over the locator; a relative
  locator would break verification and the identity shared with a
  byte-identical seed link. Redaction applies to reports only, never to
  stored rows. Observed size and hashes are the file's own, so verification
  re-hashes truthfully and `run_hash_intake` never reports the origin's bytes
  as locally present. The diagnostic is a compact key–value string:
  `custom_rules id=<id> key=md5:<hex> expect=<expect> same_bytes=<yes|no>
  rules_sha256=<hex>` (≈190–230 characters, under the 1000 cap).
  Alternatives: a relative locator (breaks verification outside the working
  directory); a new `rule_match` check method (queryable without parsing the
  diagnostic, but requires rebuilding the append-only `location_checks`
  table and its triggers — deferred, see Open Questions); `hash_md5` /
  `hash_sha256` with a mismatch status (would assert the file *is* the
  occurrence's bytes and failed); status `unknown` (the file is present;
  `unknown` would understate it).
- **D9 — Ambiguity links nothing; a historical-only match links.**
  Why: the key is a metadata claim, not verified bytes, so when it names
  several occurrences the engine must not pick; the candidates are reported
  for the operator. This differs from the byte-identical seed linker, which
  records a sighting for every candidate — correct for identical bytes,
  over-claiming for a derived or declared key. A match that survives only in
  an occurrence's retained revisions is still a match to that occurrence, and
  the seed linker already records such sightings, so that part is mirrored.
  Alternatives: link every candidate like the seed linker; link nothing for
  historical matches too (diverges from the existing seed-linking semantics
  without a reason).
- **D10 — One planner serves dry run and apply; apply has two paths.**
  Why: parity is a requirement, so the only difference between the modes is
  whether writes follow. `plan_custom_ingest(database_source, rules, limits)`
  reads rules and input, hashes files, resolves keys, and computes sighting
  digests through `read_connection` (a path opens read-only with the strict
  schema check; a live `CatalogDatabase` is queried in place). Apply then
  either (a) runs a fresh import run whose importer writes the discovery
  session, seeds, mapping observations, counts, and sightings from the plan
  in one transaction, or (b) finds the completed run and reuses it: no
  observation is rewritten, but seeds (with a session, only when a seed is
  new) and sightings are still reconciled from the fresh plan in one
  transaction. Path (b) is what lets a record that starts matching after the
  catalog grows be sighted by the next apply, while an unchanged catalog and
  unchanged files add nothing — the `seed_match` digest and the
  hash-pair-identified seed make both steps idempotent.
  Alternatives: a separate preview query path (drifts from apply); planning
  inside the write transaction (couples read and write and still needs the
  plan for the report); a reused run writing nothing (a catalog that grew
  later could never be linked without editing the rule file).
- **D11 — File paths are relative and contained with a resolve-then-open
  check; redaction is report-only.**
  Why: reject absolute paths and parent-directory segments, resolve, and
  require the resolved target to stay beneath the base directory (a symlink
  that escapes is refused). This is deliberately weaker than adoption's
  handle-relative, no-follow containment: the input is operator-local
  configuration, the file is only hashed (never adopted), and the
  resolve-to-open window is accepted. Hashing goes through the seed service's
  loop, extracted as `seeding.service.hash_seed_file(path)` (resolved path,
  size, sha256, md5, seeding ceiling) so the seed and the plan can never
  disagree about a file's identity.
  Alternatives: `dir_fd` / `O_NOFOLLOW` containment like adoption (the
  guarantee is about adoption's copy target, not about reading a file the
  operator named); accept absolute paths under the base directory (one more
  rule to explain); a private second hash loop (a third copy of the same ten
  lines).
- **D12 — Apply refuses a truncated input; only previews truncate.**
  Why: run identity is `(rules_sha256, input_sha256)` and `run_import` reuses
  completed runs, so an apply that stopped at `--max-records` would be marked
  complete and a later apply with a higher budget would write nothing — the
  input could never be completed. Refusing before any write keeps a completed
  run always equal to the whole input; the preview still shows the first N
  records and says `truncated`, and the refusal names the budget so the fix
  is one flag.
  Alternatives: fold `max_records` into the run identity (works, but one
  input yields overlapping runs per budget and re-hashes every file each
  time); a non-reusable truncated run (the closed run-status vocabulary has
  no state for "complete but partial", and `failed` would be dishonest).
- **D13 — Custom sources get no platform rows.**
  Why: `platforms`/`platform_references` would assert a provider identity the
  catalog cannot verify, and the constrained `object_kind` set would need a
  migration. The optional `source.label` is free text kept in the mapping
  payload and in `import_runs.source_reference` (the trailing label
  segment), and reports name the rule file as origin.
  Alternatives: register the label as a platform with `adapter_name=NULL` (a
  platform row with no adapter reads as a known source); a
  `platform_references` row with a new object kind (migration, and implies
  reference resolution that did not happen).
- **D14 — Small helper extractions instead of duplication.**
  `seeding.service.hash_seed_file` (from `_validate_file`) and
  `materialize_file(..., seed_file=)`; `locations.checks.seed_match_check_digest`
  (from `record_location_check`, so the planner can tell a new sighting from
  an already-present one without recomputing the writer's digest);
  `run_import(..., identity=(), adapter_version=None, source_reference=None)`
  (the defaults keep existing importers' digests, rows, and reports
  byte-identical). Why: the architecture notes say shared code never
  recomputes a caller's digest; these are the places the new module would
  otherwise copy from.
- **D15 — Budgets and bounds.** `--max-records` default 10,000 (record
  budget; a preview stops there and reports `truncated`, an apply refuses —
  D12), 1 MiB per record, 64 MiB whole input (fails before any write), the
  128 MiB seeding ceiling per file, `--max-items` default 50 for the
  per-record preview, and at most 200 `import_diagnostics` rows per run
  (every record is retained in its mapping regardless). Why: the bounded-run
  contract, sized for manifests rather than provider pages.
- **D16 — CLI: `catalog ingest custom <catalog> <rules.json>`, dry run by
  default, `--apply` to write.** Why: the `ingest` family already dispatches
  on a source-kind subcommand, and `--apply` is the existing write gate.
  `--note` is passed to the seed note like folder ingest. Exit-code policy in
  `cli.py` is untouched: per-record failures are reported outcomes; a fatal
  error (bad rule, oversized input, truncated apply) surfaces as a bounded
  error.
- **D17 — A rule-derived sighting counts as `local_pickup_present` in
  holdings.** Why: holdings answer "is something for this media here", and a
  derivative is something; the row's own hashes and diagnostic say what. A
  split coverage class is a holdings decision, not this slice's — the
  operator should confirm (Open Questions).

## Risks / Trade-offs

- [A wrong key in an operator export produces a wrong sighting, and location
  checks are append-only] → Dry run is the default; ambiguous keys link
  nothing; `same_bytes` verifies bytes before linking; the sighting's own
  hashes and diagnostic keep the claim inspectable, and re-running with a
  corrected rule adds a new mapping without duplicating the sighting.
- [Holdings cannot tell a derived pickup from a byte-identical one without
  reading `observed_*` or the diagnostic] → accepted for this slice; a
  dedicated check method is the escape hatch (Open Questions).
- [`seed_match` identity excludes the diagnostic, so a byte-identical seed
  link recorded first keeps its NULL diagnostic] → the sighting is then
  simply the byte-identical truth; rule provenance remains on the mapping
  observation and import run.
- [Operator exports carry absolute paths] → rejected as unsafe paths with the
  reason in the preview; the fix is a `base_dir` plus relative paths, stated
  in the guide.
- [Resolve-then-open leaves a window in which a path component can change] →
  accepted: the input is operator-local, files are only hashed, and adoption
  keeps its stronger containment.
- [A record's file changes between plan and write] → the seed is written from
  the planned identity (one read per file), so seed, sighting, and mapping
  always agree; a file that changes afterwards is caught by later
  verification, exactly as for any other seed.
- [URL stripping changes the retained record] → limited to http(s) values and
  to userinfo, fragments, and known presign families; a later re-derivation
  loses only expired tokens. Verbatim retention remains the operator's call.
- [Secrets that are not URL values] → not detected; the guide tells operators
  not to export credentials.
- [A reused run after the catalog grew] → sightings are reconciled, but the
  mapping observation keeps the outcome of the run that first processed the
  record; the sighting's diagnostic carries the key and rule digest.
- [Large manifests] → record, line, and input ceilings bound memory and time;
  an oversized input or a truncated apply fails before any write.
- [Two identical lines in one manifest] → kept as two records and two
  observations by line number; a record with a duplicate key is invalid.

## Migration Plan

No schema change and no migration. Single commit; rollout is the new
subcommand. Rollback is `git revert`; rows written by the feature are ordinary
seeds, anchored raw observations, and `local_pickup` sightings that remain
valid evidence under the existing contracts.

## Open Questions

- Operator: does the JXL converter already emit a JSONL manifest (file path +
  original hash)? If not, use case 1 waits on follow-up phase 1 (the JXL box
  reader) and on a real sample file naming the box the hash lives in.
- Operator: is dropping volatile URL parameters from retained records the
  right default, or should export records be retained verbatim (accepting
  that signed URLs persist)?
- Operator: should rule-derived pickups count as `local_pickup_present` in
  holdings, or should holdings split a derived class?
- Should rule-derived sightings get a dedicated `rule_match` check method so
  consumers can filter them without parsing diagnostics? Needs a rebuild of
  the append-only `location_checks` table (precedent 0041); decide when a
  consumer asks for it. Does not change this slice's specs or tasks.
