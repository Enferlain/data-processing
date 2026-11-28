## 1. Library expansion composes mixed targets

- [x] 1.1 `_candidate_choices` account branch enumerates confirmed attribution-entity members
      as CONFIRMED targets via `_attribution_target` (capability gating, exclusion rows,
      candidate/decision reference)
- [x] 1.2 Tests: entity sibling appears as a CONFIRMED choice with provenance and plans an
      executable expansion; capability-less entity surfaces as an exclusion; multiple targets
      still require explicit selection

## 2. Disagreements confirmed-join spans member types

- [x] 2.1 `_confirmed_join` collects platform-qualified member keys (participant accounts,
      tag-implied entities) and checks account×account, entity×entity, and both mixed
      same-identity pairs; account joins platform-qualified
- [x] 2.2 Tests: entity×account mixed membership excludes the pair; entity×entity membership
      excludes the pair; pending (unconfirmed) membership keeps the pair listed; account join
      no longer matches native ids across different platforms

## 3. Verification and close

- [x] 3.1 Full gates: `uv run pytest`, `uv run ruff check .`, `uv run ruff format` (changed
      files), `uv run ty check src`
- [x] 3.2 Live: plan library expansion from an account seed against the live catalog — no
      confirmed identities exist yet (0 identities), so the plan reports zero entity-sibling
      targets (the honest empty surface); the disagreements projection still reports its live
      row set unchanged
- [x] 3.3 Record findings on the epic, archive the change, sync spec deltas, CHANGELOG entry,
      close bead, commit
