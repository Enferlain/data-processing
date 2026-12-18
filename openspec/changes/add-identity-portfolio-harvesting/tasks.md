# Tasks

## 1. Portfolio report

- [x] 1.1 Implement `library/portfolio.py`: identity member → posts resolution (tag links + participants), work-component grouping, coverage classification, acquisition-candidate selection references, per-identity totals
- [x] 1.2 CLI: `catalog library portfolio <catalog> --identity N [--identity M] --json`; document in `docs/tools/media-catalog.md`

## 2. Harvest selection + reporting fix

- [x] 2.1 `interleaved.py`: offline two-tier selection (uncovered components first), identity scoping (`--identity` repeatable), known-identical skip with `--include-known-md5` override; selection summary with reasons
- [x] 2.2 Reporting fix: `new_verified_md5s` + `new_work_components` (first-verified components via before/after verified-post sets), remove `distinct_new_works`; CLI flags registered
- [x] 2.3 Update docs: `download-fresh` section reflects both metrics and the selection contract

## 3. Tests

- [x] 3.1 Portfolio report: butterchalk-shaped multi-member identity — mirrors collapse to one component row, coverage classes, acquisition references, offline/no-write
- [x] 3.2 Selection: uncovered-first ordering, identity-scope restriction with reported exclusions, known-identical default skip + explicit include
- [x] 3.3 Reporting: mirror-of-known-work inflates file/hash counts but not `new_work_components`; both metrics on a fresh-work batch
- [x] 3.4 CLI dispatch tests for both commands

## 4. Demonstration + verification

- [ ] 4.1 butterchalk end-to-end: portfolio report over identity 2; bounded harvest over its members' uncovered components; post-acquisition discovery/resolution rerun
- [x] 4.2 Representative sample: portfolio report across N resolved identities; coverage distribution recorded in the plan doc
- [ ] 4.3 Full gates: pytest, ruff check, ruff format, ty
