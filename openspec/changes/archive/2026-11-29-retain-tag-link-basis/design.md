## Decisions

### D1: The writer keeps per-observation rows and upgrades only same-raw

The cross-row `UPDATE` is removed. The link INSERT becomes an upsert on
`(entity, tag, raw_observation_id)`: on conflict (the same raw re-extracted), a
`name_inferred` row upgrades to `provider_declared` only when the new extraction carries the
provider tag id — the row's provenance stays truthful for the same bytes. Distinct raws keep
distinct rows with their own bases. (NULL-raw rows never conflict in SQLite — the known
test-only wart; live fetches always carry raw ids.)

### D2: The tag-implied channel projects the strongest basis per pair

`_tag_implied` groups by `(entity, tag)` and emits one entry per pair with
`MAX(link_basis)` — `provider_declared` sorts above `name_inferred` — so downstream consumers
see the strongest currently supported basis while the per-observation rows stay untouched.
Duplicate per-pair entries from multiple link rows (multiple raws) collapse; the entry carries
the pair's strongest basis.
