# Spec Delta

## Purpose

Config-driven import of operator-defined record sources and local files: a rule
file declares where records come from, which fields hold the local file and the
linking key, and how the key is normalized, so items from sources without a
built-in adapter — including transcoded files that carry their origin's hash —
can be previewed and linked to catalog occurrences with honest provenance.

## ADDED Requirements

### Requirement: Rule files declare scope, extraction, and mapping

The system SHALL read a rule file as a JSON object whose `version` is 1 and that declares a rule identifier, the record reader (kind, input path, base directory for local files), the record field holding the local file path, and the linking-key field with its hash kind and expectation; an optional source label is free text. A rule file with an unknown key, a duplicate key, a missing required field, or an unsupported value SHALL be rejected before any record is read.

#### Scenario: A valid rule file is accepted

- **WHEN** the rule file declares `version` 1, identifier `jxl-manifest`, reader kind `jsonl`, input `manifest.jsonl`, base directory `jxl`, file field `file`, and key field `original_md5` of kind `md5`
- **THEN** the rule is accepted and the report names the identifier and the SHA-256 of the rule file bytes

#### Scenario: An unknown key is rejected

- **WHEN** the rule file contains a key that is not part of the rule schema
- **THEN** the command fails with a bounded diagnostic naming that key, and no record is read and no catalog row changes

#### Scenario: An unsupported value is rejected

- **WHEN** the rule file declares a `version` other than 1, or a reader kind, key kind, or expectation outside the supported set
- **THEN** the command fails with a bounded diagnostic naming the field and the unsupported value

#### Scenario: A duplicate key is rejected

- **WHEN** the rule file contains the same key twice in one object
- **THEN** the command fails with a bounded diagnostic instead of silently keeping one value

#### Scenario: A rule file cannot name executable behavior

- **WHEN** the rule file contains a command, script, module, or executable field
- **THEN** it is rejected as an unknown key

### Requirement: Record readers come from a closed offline registry

The system SHALL select the record reader from a closed built-in registry by the declared kind; this contract covers JSON Lines, where each non-blank line is one JSON object record. Reading SHALL be bounded by a record budget and by per-record and whole-input byte ceilings, and SHALL start no external process, run no shell, and open no network connection.

#### Scenario: JSON Lines become records in file order

- **WHEN** the input holds three non-blank JSON object lines
- **THEN** three records are read in file order, each tagged with its line number, and blank lines are skipped

#### Scenario: A malformed line is one invalid record

- **WHEN** a line is not a JSON object
- **THEN** that record is reported invalid with its line number and reading continues

#### Scenario: A record with a duplicate key is invalid

- **WHEN** a line is a JSON object that repeats a key
- **THEN** the record is reported invalid rather than keeping one of the values silently

#### Scenario: A record over the byte ceiling is invalid

- **WHEN** a line exceeds the per-record byte ceiling
- **THEN** the record is reported invalid as oversized and reading continues with the next line

#### Scenario: The record budget truncates reading

- **WHEN** the input holds more records than the record budget
- **THEN** reading stops at the budget and the report states that the input was truncated

#### Scenario: The whole-input ceiling fails before any write

- **WHEN** the input file exceeds the whole-input byte ceiling
- **THEN** the command fails with a bounded diagnostic before reading records or writing anything

#### Scenario: Processing is offline and process-free

- **WHEN** a rule file is previewed and applied while process creation and network connections are denied
- **THEN** both runs complete and no external process or network connection is attempted

### Requirement: Linking keys are normalized claims, never file identities

An extracted key SHALL be validated and normalized — stripped of surrounding whitespace and lowercased to hexadecimal of its declared kind (32 characters for MD5, 64 for SHA-256) — before the record's file is resolved; a missing, non-string, or malformed key makes the record invalid and its file is never read. The key SHALL be treated as a claim about the catalog and SHALL never be stored as the hash of the local file.

#### Scenario: A key is normalized

- **WHEN** a record carries an MD5 key in uppercase with surrounding whitespace
- **THEN** it is resolved as the lowercase 32-character value

#### Scenario: A malformed key is invalid

- **WHEN** a record's key is not hexadecimal of the declared length
- **THEN** the record is reported invalid, its file is neither read nor seeded, nothing is linked for it, and other records continue

#### Scenario: The key never becomes a file hash

- **WHEN** a record links a file whose own bytes hash differently from the key
- **THEN** the recorded file seed carries the hashes of the file's bytes and never the key

### Requirement: Local files are read-only and bounded to the base directory

Each record's file path SHALL be relative and SHALL resolve to an existing regular file beneath the rule's base directory whose resolved target remains beneath that directory. The file SHALL be opened read-only and hashed from its bytes within the seeding size ceiling. The system SHALL NOT modify, move, copy, or delete a source file; a missing, escaping, non-regular, or oversized file becomes a per-record outcome and does not abort the run.

#### Scenario: A contained file is hashed from its bytes

- **WHEN** a record names `a.jxl` and the file exists beneath the base directory
- **THEN** its MD5, SHA-256, and byte size are computed from the file's bytes and its resolved absolute path is kept for the stored rows

#### Scenario: An absolute or traversing path is refused

- **WHEN** a record's file path is absolute or contains a parent-directory segment
- **THEN** the record is reported invalid as an unsafe path and the file is never read

#### Scenario: A symbolic link escaping the base directory is refused

- **WHEN** a record's file path resolves through a symbolic link to a target outside the base directory
- **THEN** the record is reported invalid and the target is never read

#### Scenario: A missing file is one record's outcome

- **WHEN** a record's file does not exist
- **THEN** the record is reported `missing_file` and the other records are processed

#### Scenario: An oversized file is invalid

- **WHEN** a record's file exceeds the seeding size ceiling
- **THEN** the record is reported invalid as oversized and is not hashed

#### Scenario: Source files are unchanged

- **WHEN** an apply finishes
- **THEN** every source file keeps its bytes, size, and modification time

### Requirement: Linking keys resolve against retained declared hashes

A normalized key SHALL resolve to the media occurrences whose current or retained-revision declared hash of the same kind equals it. Exactly one current occurrence is `matched`; one occurrence reached only through retained revisions is `historical_only`; more than one occurrence is `ambiguous`; none is `unmatched`. Unlike byte-identical seed linking, `ambiguous` is exclusive: an ambiguous record is not also matched.

#### Scenario: One current occurrence matches

- **WHEN** exactly one occurrence currently declares the key's value
- **THEN** the record is `matched` naming that occurrence

#### Scenario: Only a replaced revision matches

- **WHEN** the key equals a declared hash that survives only in an occurrence's retained revisions
- **THEN** the record is `historical_only` naming that occurrence

#### Scenario: Several occurrences match

- **WHEN** two occurrences declare the key's value
- **THEN** the record is `ambiguous` and lists both occurrences as candidates

#### Scenario: Nothing matches

- **WHEN** no occurrence declares the key's value now or in its revisions
- **THEN** the record is `unmatched`

### Requirement: Same-bytes expectations are verified before linking

When the rule declares the `same_bytes` expectation, the file's own hash of the key kind SHALL equal the key; otherwise the record is `hash_mismatch` regardless of whether any occurrence declares the key. When it equals the key, a matched occurrence whose companion hash of the other kind (on its current row, or on its newest retained revision) differs from the file's own companion hash makes the record `conflicting`. Neither outcome SHALL be linked.

#### Scenario: Identical bytes are linked

- **WHEN** a `same_bytes` record's file hashes to the key and one occurrence declares it
- **THEN** the record is `matched`

#### Scenario: Bytes that differ from the key are a mismatch

- **WHEN** a `same_bytes` record's file does not hash to the key, whether or not an occurrence declares the key
- **THEN** the record is `hash_mismatch` and no sighting is recorded for it

#### Scenario: A contradicting companion hash is a conflict

- **WHEN** a `same_bytes` record's file hashes to the key but the matched occurrence declares a companion hash of the other kind that differs from the file's own companion hash
- **THEN** the record is `conflicting` and no sighting is recorded for it

#### Scenario: A historical-only match can be conflicting

- **WHEN** a `same_bytes` record matches only through retained revisions and the newest matching revision declares a companion hash that differs from the file's own companion hash
- **THEN** the record is `conflicting` and no sighting is recorded for it

### Requirement: Derived files keep their own bytes distinct from the linking key

When the rule declares the `origin_bytes` expectation (the default), the key names the bytes the file was derived from and is not compared with the file's bytes; the preview reports whether the file's own hash equals the key. A recorded sighting SHALL carry the file's own size and hashes as its observed values and SHALL place the linking key, expectation, and rule digest only in its bounded diagnostic.

#### Scenario: A transcoded file is sighted with its own bytes

- **WHEN** a JXL file whose own MD5 differs from the key is matched through the original PNG's MD5 and applied
- **THEN** the sighting's observed MD5, SHA-256, and size are the JXL file's own, its diagnostic names the original MD5, the expectation, and the rule digest, and no row claims the JXL bytes equal the occurrence's declared bytes

#### Scenario: An origin key equal to the file's own bytes is reported

- **WHEN** an `origin_bytes` record's file hashes to the key
- **THEN** the preview reports the file as byte-identical to the key and the sighting is the same one a byte-identical seed link records

### Requirement: Dry run previews outcomes without mutating the catalog

Without `--apply` the command SHALL open the catalog read-only and write nothing: no import run, discovery session, file seed, raw observation, location check, or managed root row. The report SHALL count every outcome (`matched`, `historical_only`, `ambiguous`, `unmatched`, `hash_mismatch`, `conflicting`, `invalid`, `missing_file`), the file seeds that would be new or existing, the sightings apply would insert, and SHALL list a bounded per-record preview.

#### Scenario: A preview writes nothing

- **WHEN** the command runs without `--apply` over records of every outcome
- **THEN** the report carries the outcome counts, the row counts of every written table are unchanged, and no journal file is created

#### Scenario: A preview lists each record's outcome

- **WHEN** the preview is rendered
- **THEN** each listed record shows its line number, file name, key, outcome, and matched occurrence ids, and the list is capped by the item limit

#### Scenario: An older catalog is refused without changes

- **WHEN** a preview opens a catalog that requires migration
- **THEN** the command refuses with backup and migration guidance and the catalog file's bytes are unchanged

#### Scenario: Private paths are redacted in reports

- **WHEN** a report is rendered as text or JSON
- **THEN** local files and directories appear by name only, while stored rows keep the resolved absolute path

### Requirement: Apply retains each mapping under one import run

With `--apply`, every mapping observation SHALL belong to one import run identified by the rule digest and the input digest and stamped with the rule engine version. One observation per record SHALL be retained under that run, holding the record as parsed with its line number, the key, the file's own byte identity, the outcome, the matched occurrence ids, the rule digest, and the optional source label. Re-applying the same rule and input SHALL reuse the completed run and add no observation.

#### Scenario: A mapping is retained

- **WHEN** an apply completes for a matched record from rule `jxl-manifest`
- **THEN** the import run is complete with per-entity counts and one raw observation under it holds the record's fields and line number, the original MD5 key, the file's own size and hashes, outcome `matched`, the occurrence id, and the rule digest

#### Scenario: Identical lines stay separate records

- **WHEN** two lines of the input are byte-identical and name one file
- **THEN** two mapping observations are retained, one per line

#### Scenario: Applying the same input again reuses the run

- **WHEN** the same rule file and input are applied a second time
- **THEN** the completed run is reused and no mapping observation is added

#### Scenario: A changed rule file is a new run

- **WHEN** the rule file changes and the same input is applied
- **THEN** a second import run retains the new mapping while the earlier observations remain unchanged

### Requirement: Retained records drop volatile URL parameters

Before retention, every string value in a parsed record that is an http(s) URL SHALL pass through the catalog's existing URL stripping, removing userinfo, fragments, and the known signing-parameter families; every other value SHALL be retained as parsed. The system SHALL NOT attempt to detect secrets outside URL values.

#### Scenario: A presigned URL is retained without its signature

- **WHEN** a record carries `https://media.example/post?X-Amz-Signature=abc&X-Amz-Credential=cred&id=7`
- **THEN** the retained record holds `https://media.example/post?id=7`

#### Scenario: A non-URL value is untouched

- **WHEN** a record carries a relative file path, a hash, and a free-text note
- **THEN** all three are retained exactly as parsed

### Requirement: Apply records file seeds and transient local pickup sightings

Apply SHALL materialize each hashed file as a discovery file seed carrying only its own verified hashes, and SHALL record one transient `local_pickup` sighting with status `present` for each `matched` or `historical_only` record, located by the file's resolved absolute path (the value a newly materialized seed stores) and carrying the file's own size and hashes. Seeds and sightings SHALL be reconciled on every apply; every other outcome produces no sighting.

#### Scenario: A matched record produces a seed and a sighting

- **WHEN** a matched record is applied
- **THEN** one file seed holds the file's own hashes and one `local_pickup` sighting on the matched occurrence has the file's resolved absolute path as its locator

#### Scenario: An ambiguous record links nothing

- **WHEN** an ambiguous record is applied
- **THEN** its file seed and raw observation exist, no sighting is recorded, and the candidates are listed

#### Scenario: An unmatched record links nothing

- **WHEN** an unmatched record is applied
- **THEN** its file seed and raw observation exist and no sighting is recorded

#### Scenario: A sighting is not duplicated

- **WHEN** a second rule file links the same file to the same occurrence
- **THEN** the sighting for that occurrence and file is recorded once

#### Scenario: A newly matching record is sighted on re-apply

- **WHEN** an occurrence declaring a previously unmatched key has since been imported and the same rule and input are applied again
- **THEN** a sighting is recorded for that record under the reused run and no mapping observation is added

### Requirement: Apply is atomic

The discovery session, file seeds, raw observations, and sightings of an apply SHALL commit together in one transaction under one import run whose row is recorded first. A failure during apply SHALL leave no session, seed, observation, or sighting row behind; the run SHALL be recorded as failed with a bounded diagnostic.

#### Scenario: A failure mid-apply leaves nothing partial

- **WHEN** a write fails part-way through an apply
- **THEN** no session, seed, observation, or sighting row from that apply exists and the failed run carries a bounded diagnostic

### Requirement: A completed run covers the whole input

Apply SHALL refuse an input that holds more records than the record budget, before writing anything, so a completed run always represents the whole input. The refusal SHALL name the budget; a preview of the same input SHALL still report the records within the budget and state that the input was truncated.

#### Scenario: A truncated input is refused on apply

- **WHEN** apply runs with a record budget lower than the input's record count
- **THEN** the command fails with a bounded diagnostic naming the budget and no run, session, seed, observation, or sighting row is written

#### Scenario: A sufficient budget applies everything

- **WHEN** the same input is applied with a record budget at or above its record count
- **THEN** every record is processed under one completed run

### Requirement: Custom sources are not presented as built-in adapters

The rule's optional source label and identifier SHALL be recorded only as free-text provenance on the import run and in the retained mapping. Apply SHALL NOT create a platform, platform reference, post, account, or remote run row, and reports SHALL name the origin as a custom rule file rather than a provider adapter.

#### Scenario: A source label is recorded as text

- **WHEN** a rule with source label `my-export` is applied
- **THEN** the label appears in the retained mapping and in the import run's source reference, and the report names the rule file as the origin

#### Scenario: No adapter identity is created

- **WHEN** any rule is applied
- **THEN** the platform, platform reference, post, account, and remote run tables are unchanged

### Requirement: Ephemeral local roots are never registered or copied

Apply SHALL record local files only as transient `local_pickup` sightings: it SHALL NOT register a managed root, adopt or copy bytes into managed storage, or create an asset. The report SHALL state zero registered source roots and zero copied bytes, and a later local-location verification SHALL re-check the sighting against the file's own bytes.

#### Scenario: No managed root or copy

- **WHEN** an apply completes
- **THEN** the managed root and asset tables are unchanged, the report states zero registered source roots and zero copied bytes, and no file appears in managed storage

#### Scenario: Verification re-checks the file's own bytes

- **WHEN** local-location verification with hashing runs after a derived file was sighted
- **THEN** the sighting's locator is opened, the file is re-checked against its own recorded size and hashes, and it is reported present
