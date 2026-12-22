# Repository reorganization and maintainability pass

Status: complete (2026-12-22) — all units A-I landed; verified by the full suite
(1691 passed, 9 skipped, identical to baseline), ruff, ty, and CLI/doctor smoke.
Archived here as the record of what moved, what consolidated, and what was
deliberately left.

Scope: structural reorganization of an accumulated repository (several hundred commits, ~6,100
root-module LOC, 18 subpackages, 144 flat test files / 1,700 tests, 33 planning/research docs).
Not a feature pass: behavior, CLI surface, database compatibility, retained data, and
regression coverage are preserved.

## What the inventory found

- `src/media_catalog/` (168 Python files) has 18 subpackages plus 22 root-level modules —
  several of those root modules are subsystem implementations that belong inside an existing
  subpackage, not at the package root.
- Zero dead modules (every file has a live inbound import; the only dynamically loaded module
  is `migrations/`, loaded by name from `database.py:12`). The genuinely dead material is:
  one private compat alias, ~190 `__init__` re-exports with no importers anywhere, one stray
  untracked operator-data JSON at the repo root, and module-name collisions that invite
  confusion (`work_graph.py` vs `discovery/work_graph.py` — distinct producer/consumer, not
  duplicates).
- Verified byte-identical duplication in: the read-connection helper (~10 copies), `now()`
  (~20 copies), the stable-digest trio, a re-implemented lexical rung comparator, adapter
  env-pair credential resolution (4 near-identical), `_stable_id` (4 copies), plain 429/5xx
  failure blocks (4 plain copies), `link_resolution.py`'s restatement of `links.py` host
  tables, and the evidence-ledger write mechanics (8 sites).
- Tests: flat but already ~90% subsystem-prefixed; live tests are env-var gated (no markers);
  fixture captures are per-provider by filename prefix; three test modules import helpers
  from a fourth (`test_review_queue` has become a de-facto shared helper module).
- Docs: 33 plan/research documents with completed investigations sitting in `plans/`,
  research notes in `plans/`, an unindexed newer roadmap superseding the indexed one, and
  stale claims in `README.md`, `ROADMAP.md`, and `provenance-kernel.md`.

## 1. Source package moves (8 root modules → their subsystems)

Each move is evidence-based: the module's only collaborators and consumers live in the
destination. All importers are rewritten (clean cutover, no re-export shims).

| Module | New home | Rationale |
| --- | --- | --- |
| `writer.py` | `persistence/writer.py` | It is `persistence`'s facade by its own docstring; pure delegation over the nine `*Writes` components. 69 importer files, mechanical rewrite. |
| `doctor.py` | `adapters/doctor.py` | 100% adapter surface replay (imports 7 adapter modules; only consumer is the `admin` CLI family). |
| `adapter_factory.py` | `adapters/factory.py` | The adapters' construction entry point (platform → constructor registry); consumers are adapter users. |
| `crosscheck.py` | `candidate_lookup/crosscheck.py` | Whole-catalog batch coordination over `CandidateLookupService`; imports candidate-lookup planning internals. |
| `remote_queries.py` | `remote_sync/queries.py` | The read side of the remote-run domain that `remote_sync/persistence.py` writes. |
| `temporal.py` | `projections/temporal.py` | Read-only as-of/change/timeline reports — the same shape as `dossier`/`review_queue`. |
| `corpus.py` | `projections/corpus.py` | Offline similarity-corpus report derived read-only from retained facts — a reporting projection. |
| `operator_labels.py` | `labeling/operator_labels.py` | Operator-invented label CRUD/assertions — the labeling domain; stdlib-only leaf, no new dependency edges. |

Root retains 14 files, each with a concrete reason: `__init__`/`__main__`/`cli.py` (entry
points), `database.py` (foundation, 194 importers), `credentials.py` (CLI bootstrap),
`output.py` (shared CLI + non-CLI rendering), `links.py` + `link_resolution.py` (lowest-layer
URL vocabulary used by `adapters`), `work_graph.py` (cross-subsystem read-time index, 5
subpackages), `lexical.py` (pure utility, 4 subpackages), `scoring.py` (shared candidate
scoring policy, 3 subpackages), `media_queries.py` (cross-domain read service),
`backup.py` (catalog-file lifecycle — no owning subpackage), `tombstone.py` (operator
curation write path; no natural home without inventing a tiny package).

Kept deliberately: no renames of `work_graph.py`/`lexical.py` vs their `discovery/`
consumers, no new layering packages, no speculative abstractions. `discovery/work_graph.py`
and `discovery/lexical.py` stay named for their passes (the producer/consumer split is
documented in READMEs instead of a rename).

## 2. Shared functionality consolidation (verified duplication only)

| Consolidation | Shared owner | Evidence |
| --- | --- | --- |
| Read-connection helper (`snapshot-or-readonly` open) + `DatabaseSource` alias + row/limit helpers (~10 byte-identical copies) | new `persistence/reads.py` | `media_queries`, `remote_queries`, `acquisition/queries`, `library/queries`+`planning`, `candidate_lookup/queries`+`planning`, `storage/queries`+`adoption`, inline in `acquisition/planning` |
| `now()` UTC-Z timestamp string (~20 byte-identical copies) | existing `persistence/support.now()`; adapters' 5 copies → `adapters/contracts` | preserves the existing owners; adapters never import the write-path package |
| `resolution/evidence._rung_of` re-implementation of the lexical ladder | existing `lexical.strongest_rung` | sibling `resolution/policy.py` already calls the shared one |
| Stable-digest helper (3 byte-identical copies) | `persistence/support.stable_digest` | `candidate_lookup/interpretation`, `candidate_lookup/planning`, `library/contracts` — byte-identical output, stored digests unchanged |
| Evidence-ledger write mechanics (INSERT evidence → fetch id → attach to candidate → rescore → update candidate; 8 sites) | new `persistence/evidence.py` | digest passed in, never recomputed; per-site digest composition untouched |
| Adapter env-pair credential resolution (4 near-identical `from_environment` bodies) | new `adapters/credentials.env_pair` + move `DanbooruCredentials`/`E621Credentials` into per-adapter `credentials.py` | exact error strings preserved (tests match on them) |
| `_stable_id` positive-decimal id normalizer (4 copies) | `adapters/contracts` | pixiv's `_numeric_id` stays separate (different contract) |
| Plain 429/5xx → `AdapterFailure` blocks (4 plain copies) | `adapters/contracts.status_failure` | e621/sankaku/pixiv keep their retry-at extras |
| `link_resolution.py` host-table restatement | import the tables from `links.py` | kills the re-declared `BOORU` host lists |

Deliberately NOT consolidated (meaningfully different contracts, documented in READMEs):
persistence upsert SQL idioms (recency-guarded CASE-WHEN per table — a builder would hurt
grep-ability), per-adapter response normalization (encodes provider wire shapes), the three
request-accounting layers (`remote_sync` gate/budget vs acquisition transfer budgets vs
service outcome mapping), acquisition-vs-storage verification (download-time claims vs
filesystem reconciliation), authorship join variants (different output contracts), digest
variants that differ by one byte (format-locked stored digests), and the x-timeline
checkpoint encoding (provider-namespaced continuation, deliberately separate).

## 3. Removals (lack of use established)

- `_variant_map` compat alias (`acquisition/planning.py:224`) — private, one in-file caller.
- Dead `__init__` re-exports (~190 names across 15 files) — verified zero importers via the
  package path in src/tests/scripts; each file re-verified at edit time. `media_catalog/__init`'s
  two-name public surface stays (declared public API).
- Stray untracked `2f73d265-*.json` at repo root (personal X bookmark export) → moved into
  gitignored `private-exports/xarchive/`; referenced by nothing.

## 4. Tests and fixtures

Tests stay flat in `tests/`: names already encode subsystem (~90%), subdirectory moves would
break the `test_review_queue` cross-imports and the ~20 fixture-path expressions
(`Path(__file__).parent / "fixtures"`), and flat discovery is the current guarantee. Instead:

- New `tests/support.py` absorbing the duplicated machinery: catalog/DB builders (17+
  fixture definitions + 5 `_catalog()` functions), migration-rewind builders (9),
  `_png` bytes (10), `_seed_post` (9 divergent signatures preserved where contracts differ),
  mock-transport factories (16). The de-facto shared helpers inside `test_review_queue.py`
  move there; the 3 cross-importing test files are migrated to import from `tests/support.py`.
- `tests/README.md`: how to run focused per-subsystem suites, the complete suite, and the
  live-test gating (env vars, no markers; live tests self-skip).
- Fixture tree unchanged (per-provider prefix organization is confirmed adequate).
- Discovery/coverage safety: `pytest --collect-only` count before/after must be identical
  (1,700), and every moved helper keeps its exact behavior (helpers are copy-equal, tests
  unchanged except import lines).

## 5. Documentation

```
docs/
  README.md          # single index with a Status column: current | active | decision | research | historical
  architecture.md    # NEW central map: layering, subsystem index linking every README, import rules
  tools/             # tool guides only: media-catalog.md, x-likes.md
  guides/            # feature guides: local-search-indexes.md (moved out of tools/)
  plans/             # active/current: provenance-kernel, cross-platform-media-catalog,
                     #   raw_requirements, search-indexing-design, automated-resolution,
                     #   gelbooru-fixture-contract
  decisions/         # landed records that still govern code: temporal-semantics,
                     #   evidence-dependence, mirror-vs-live, research-triage (TRIAGE),
                     #   raw-future-plan, matching-spike-evidence (cited standing constraint)
  research/          # open investigations: OPEN-INVESTIGATIONS(+v2), danbooru-table-profiling,
                     #   booru-investigation (gelbooru half open), storage-reference-data-agenda (renamed)
  research/library/  # external surveys (renamed kebab-case)
  archive/           # completed/superseded, verbatim with status banners: priority.md,
                     #   qi7-image-hash-study.md, matching-crop-resistant-evaluation.md,
                     #   metadata-audit.md, non-media-consumer-spike.md, kemono/kohakugbc/togeari
                     #   notes, test-list.md, open-investigations-findings-v1.md
```

All moves via `git mv`; every inbound link updated in the same unit; grep-verified. Stale
claims fixed in the same pass: `README.md` "projection surfaces do not exist yet"
(export-projections landed 2026-10-09), `ROADMAP.md` (stale since 2026-10-16 — 67 archived
changes and 20+ capabilities newer; refresh current-state, capability count, workflow list),
`provenance-kernel.md` "implementation pending" status line, a superseded-note on
`automated-resolution.md`'s 2026-12-13 audit numbers (migration 0054 added the provenance
columns), and archive-header on `docs/archive/priority.md` (delivered backlog; unindexed
roadmap superseded by ROADMAP.md).

## 6. Subsystem READMEs

Per substantial subsystem (adapters, acquisition, candidate_lookup, cli_commands, discovery,
imports, labeling, library, persistence, projections, records, relationships, remote_sync,
resolution, search_index, seeding, storage, migrations) + `src/media_catalog/README.md`
package map + `tests/README.md` + `scripts/README.md`. Each covers: purpose, what belongs /
does not, module organization, public entry points, dependencies, contracts and invariants,
associated tests/specs, known limitations. Central navigation: `docs/architecture.md`;
top-level README links it. No README for trivial directories.

## 7. Execution units (each: edits → focused tests → full gates → commit)

A. Root module moves (8) — dominated by the 69-file `writer` rewrite.
B. Low-risk consolidations (reads.py, now(), strongest_rung, stable_digest, links tables).
C. Evidence-ledger mechanics (`persistence/evidence.py`) — highest-risk unit; digest passed in.
D. Adapters consolidation (env-pair, _stable_id, status_failure, tag-category constant).
E. Dead re-export + alias removal (per-file re-verification).
F. Test support consolidation + tests/README.md.
G. Documentation reorganization + index + stale fixes + ROADMAP refresh.
H. READMEs + docs/architecture.md + top-level README.
I. Cleanup, CHANGELOG, final full gates.

## 8. Risks and invariants

- Import-time acyclicity is load-bearing via lazy imports (5 documented sites); no move adds
  a module-level edge that closes a cycle. The two existing subpackage-level SCCs
  (records↔adapters↔links; the orchestration tier) are documented, not "fixed" — collapsing
  them would require real design work, not reorganization.
- Stored digests, migration numbers, CLI command names, exit codes, and DB schema are
  untouched. Evidence helpers take digests as inputs; nothing recomputes them.
- Live tests self-skip (env-gated); the suite runs offline and must stay green after every unit.
