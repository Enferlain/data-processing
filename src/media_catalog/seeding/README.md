# seeding

Seed materialization for items with no recorded source: an operator-held evidence bundle
(entry point for non-recorded items — raw requirement #1) plus optional local bytes become
a provenance-recorded stub post that plans lookups exactly like a recorded post
(Bead `data-processing-8b2`).

## Module organization

- `service.py` — `SeedMaterializationService`: validates the bundle, writes the stub
  post/occurrence rows through the standard writer, and registers local bytes with the
  storage CAS.

## Contracts

- A seed is provenance: the bundle's evidence is retained, never reclassified as a
  provider observation.
- Seeds participate in lookup planning identically to imported posts — no special-cased
  downstream paths.

## Dependencies

`database`, `links` (URL recognition for bundle references), `records`,
`storage/cas`, `writer`.

## Associated tests

`tests/test_seeding.py`, `test_bare_file_discovery.py`.
