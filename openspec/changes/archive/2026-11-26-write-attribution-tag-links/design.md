# Design

## Context

`attribution_tag_links` (0005): entity+tag+raw UNIQUE, no basis column, zero
writers. `upsert_attribution` (persistence/metadata.py:595-700) writes
entities/snapshots/names/urls only. `upsert_tag_record` binds
`tags.provider_tag_id` (platform+id unique). e621 tag items carry `tag_id`
in data (`_tag_record_items`); the r8b artist-record page result synthesizes
`data["provider_tag_id"]` (tag-keyed page 1 result) but the record-page
attribution item does not yet name the tag. Live: e621 tag 326944 `d-rex`
exists; entity 24584 is numeric-keyed (record fetch); danbooru tag 1845
`d-rex` has no provider id — the two basis cases respectively.

## Goals / Non-Goals

**Goals:** both bases land as links with visible distinction; the
record→tag bridge reaches entity 24584; the disagreements projection
surfaces the basis; append-only.

**Non-Goals:** re-labeling name-inferred links on later provider
declarations beyond preferring provider-declared in the writer's link
choice, alias propagation to other-name tags (jmo's alias evidence work),
schema changes to attribution_tag_links beyond the basis column.

### D1: `link_basis` via the replay-safe rebuild pattern

Migration `0042` rebuilds `attribution_tag_links` (0003/0041 idiom) rather
than a plain ALTER: repair flows rewind `user_version` and replay every
later migration, and a plain ADD COLUMN is not idempotent — the first
full-suite run failed exactly there (`duplicate column name: link_basis`).
The rebuild is idempotent in both directions; its one semantic asymmetry is
documented: a schema-rewind replay re-defaults link_basis to
`provider_declared` (production catalogs never rewind; synthetic repair
fixtures do, and the writer upgrades bases on the next provider-declared
observation anyway). Existing rows default to provider_declared.

### D2: The writer resolves the tag, one basis at a time

`AttributionRecord.provider_tag_id: str | None = None`. In
`upsert_attribution`, after entity upsert:
1. If `provider_tag_id` is set → resolve `tags` by
   `(platform_id, provider_tag_id)`; if found and category is
   artist-capable (`artist`), link with basis `provider_declared`.
2. Else → resolve by normalized name: `tags` on the platform with category
   `artist` and `name` (tags.name IS the normalized name) matching
   `primary_name` or any alias name (casefolded). Exactly one match → link
   with basis `name_inferred`; zero or many → no link (many is ambiguous,
   not silently chosen).
Insert `ON CONFLICT (entity, tag, raw) DO NOTHING`; when a link exists with
a different basis, a provider-declared re-observation upgrades the basis
(explicit UPDATE) — name-inferred never overwrites provider-declared.

### D3: e621 record page carries the tag id

The artist-record page's attribution item (r8b `_artist_record_results`)
gains `provider_tag_id` in its data — sourced from the page-1 tag result's
`provider_tag_id` passed through the continuation token payload is not
available (the token carries only the name), so the page-2 result carries
`provider_tag_id=None` and instead the LOOKUP INTERPRETER composes nothing —
no: simpler and honest — the two-page run's page-1 items already persist the
tag with its provider id; the record-page item sets `provider_tag_id` from
its own name only if the provider's artist record is itself the tag source
(it is not). Therefore: e621's FETCH_ATTRIBUTION `_attribution_item` cannot
know the tag id either. The bridge therefore resolves through the
NAME-INFERRED path for e621 record entities too — but with a stronger basis:
the record's `name` IS the tag's name by e621 construction (artist record
name == tag name, both provider-curated), so e621 record persistence passes
`provider_tag_id` when the caller knows it: the e621 adapter's
`fetch` path for FETCH_ATTRIBUTION attaches the artist's linked tag when the
artist payload names it (e621 `/artists/{id}.json` responses embed no tag
id) — so the honest resolution is: **e621 record→tag links are name-inferred
too, at exact artist-record-name equality, and that is documented** rather
than fabricated as provider-declared. The provider-declared basis stays
reserved for future callers that genuinely know the provider's tag id.

### D4: Projection surfaces the basis

`_tag_implied` gains `link_basis` on each entry (`PARTICIPANT_FIELDS`
extended); the disagreements report makes the evidential distinction
visible per the operator's constraint.

## Risks / Trade-offs

- [Name collisions link the wrong tag] → Name-inferred requires exactly one
  artist-category name match; ambiguity writes nothing (D2), and the basis
  marks the weakness everywhere it surfaces.
- [Basis upgrade races] → Single-writer persistence path, append-only
  ledger; the explicit upgrade UPDATE only fires provider→stronger.

## Migration Plan

Migration `0042` (additive column); one commit; existing test inserts
default correctly. Rollback is `git revert`.
