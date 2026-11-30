## 1. Writer retention (finding 5)

- [x] 1.1 `_write_attribution_tag_link`: remove the cross-row relabel; same-raw upsert
      upgrades name_inferred → provider_declared only (provenance stays true)
- [x] 1.2 Tests: cross-raw provider-declared fetch leaves the name-inferred row untouched
      (both rows retained); same-raw re-extraction upgrades that row only

## 2. Strongest-basis projection

- [x] 2.1 `_tag_implied` projects one entry per (entity, tag) with the strongest basis
- [x] 2.2 Tests: entity with one name-inferred + one provider-declared row for the same tag
      reports provider_declared in the projection; per-observation rows unchanged in storage;
      multi-raw pairs deduplicate to one entry

## 3. Verification and close

- [x] 3.1 Full gates: pytest, ruff, format, ty
- [x] 3.2 Live: inspect the live tag links (entity 1, 2, 5) — bases stay per-observation;
      the disagreements projection unchanged (its live rows are unaffected — no provider-declared
      re-observations have run)
- [x] 3.3 Archive, sync specs, CHANGELOG, close bead f7c, commit
