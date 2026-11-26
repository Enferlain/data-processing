# Proposal

## What

Bead `data-processing-vnq` (a24 wire W6, moved to slice 1): the missing
writer for `attribution_tag_links` — schema and reader exist, zero writers,
the disagreements projection's tag-implied channel is dead.

- `AttributionRecord` gains an optional `provider_tag_id`; when present and
  the platform's artist-category tag resolves by provider id, `upsert_attribution`
  writes the entity→tag link as **provider-declared** evidence (the record
  names the tag).
- The e621 artist-record page (r8b's two-page lookup) carries the tag id —
  the `/tags.json` page 1 already resolved it — so fetched/lookup records
  land linked through the explicit bridge: artist-record-id entity ↔
  canonical artist-tag-id.
- Name-inferred fallback: when no provider tag id is carried (danbooru
  FETCH_ATTRIBUTION records), `upsert_attribution` links the platform's
  artist-category tag whose normalized name equals the record's primary or
  alias names — recorded as **name-inferred** evidence, a distinct link
  basis never presented as provider-declared.
- Link basis distinguishes the two: `attribution_tag_links` gains a
  `link_basis` column (migration `0042`, `provider_declared` /
  `name_inferred`) with a default preserving existing rows; the
  disagreements projection surfaces the basis on tag-implied entries.

## Why

The e621 artist-record-id → canonical-tag-id bridge is what makes fetched
entities (like live entity 24584, d-rex) reachable by the tag-implied
attribution channel, library-expansion estimates (tag `post_count`), and
the disagreements report — the numeric-keyed entity is otherwise stranded.
The evidential distinction keeps weak name matches from masquerading as
provider declarations (operator review constraint).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `danbooru-family-metadata-adapter` (and e621 implicitly): attribution
  persistence writes provider tag links when the provider declares them.
  The requirement lands in `remote-metadata-sync` where attribution
  persistence is governed.

## Impact

- Code: `records/metadata.py` (record field), `persistence/metadata.py`
  (link writer + name-inferred resolution), `adapters/e621/adapter.py`
  (tag id on the record-page attribution item), migration `0042`
  (`link_basis` column), `projections/attribution.py` (basis surfaced).
- No behavior change to existing entities beyond the new column default.
