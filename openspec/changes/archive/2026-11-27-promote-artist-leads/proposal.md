## Why

`discovery_artist_leads` is write-only: 4 live rows (e621 artists 115103, 119074, 79736) recorded
by the identifier index, anticipated in the migration's own comment as "operator inspection,
later artist search" — but that later step never existed (audit a24, wire W1). An artist id
known by URL today still has no catalog entity, so its URLs, names, and tags join nothing.

## What Changes

- **Lead promotion service**: a new operator-gated, bounded `promote_artist_leads` — for each
  un-promoted lead of one provider, one `FETCH_ATTRIBUTION` run (the proven
  `catalog metadata e621-artist` path) persisting the artist record as a retained attribution
  entity with URLs, names, and tag links. Promotion is a follow-up an operator invokes, never
  something discovery plans.
- **Provenance chain**: a `discovery_lead_promotions` association row binds each promotion to
  its lead, its remote run (which carries request, adapter/transport identity, and budgets),
  and the resulting attribution entity — every entity traceable back to the lead and the index
  snapshot revision that produced it (the lead row keeps its `snapshot_revision`).
- **Idempotence and budgets**: one promotion per lead; a lead whose (provider, artist id)
  pair already promoted skips with the prior promotion named; the command stops at a lead
  boundary when its request budget is exhausted, and re-running resumes (promoted pairs skip).
- **Not a terminal write**: promoted entities are ordinary attribution entities — their URLs
  flow into the link pass as attribution candidates, their names into lexical matching, their
  provider tags into tag links.
- **CLI**: `catalog leads promote <catalog> [--provider ...] [--max-requests N] [--max-leads N]`
  reporting promoted/skipped/failed counts with per-lead reasons.

## Capabilities

### local-search-indexes
- Added: Artist lead promotion fetches retained entities with provenance
