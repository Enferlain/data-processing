# Tasks

## 1. Schema and writer

- [x] 1.1 Migration `0042`: `attribution_tag_links.link_basis` via the replay-safe rebuild pattern (CHECK both bases, default provider_declared; a plain ALTER broke repair-flow replays)
- [x] 1.2 `AttributionRecord.provider_tag_id` field + `upsert_attribution` link writer: provider-declared by id when carried; else name-inferred at exactly-one artist-category name match (primary or aliases, casefolded); ambiguous or no match writes nothing; provider-declared upgrades an existing name-inferred basis, never the reverse

## 2. Consumers

- [x] 2.1 `projections/attribution.py`: `_tag_implied` entries carry `link_basis` (PARTICIPANT_FIELDS extended)

## 3. Tests and gates

- [x] 3.1 Tests: provider-declared link when the tag id resolves; name-inferred link at unique name match (danbooru case); ambiguity writes nothing; basis upgrade direction; no-match no-link; projection surfaces basis
- [x] 3.2 Gates: `uv run pytest` (full), `uv run ruff check .`, `uv run ruff format` on touched files, `uv run ty check src`
- [x] 3.3 Live verification: the d-rex entity (24584) gains its e621 tag link (name-inferred, exact record-name equality) and the disagreements projection's tag-implied channel renders it with the basis

## Workflow follow-up

- Archive the change; sync the remote-metadata-sync delta
- CHANGELOG.md entry under Added
- Close bead `data-processing-vnq`; record findings on the epic
