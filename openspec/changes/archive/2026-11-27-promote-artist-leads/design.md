## Context

Verified facts (scout + investigation):

- `discovery_artist_leads` (migrations/0033:8-26) — session-scoped, provider + artist_native_id
  + name/other_names + matched_url + snapshot_revision; written only by the identifier index
  step (discovery/orchestration.py:546-576, implausible URLs rejected since r8b); read by
  nothing. Live: 4 e621 leads, one duplicate pair (greengirdle, sessions 37/38), one legacy
  junk-URL lead (rmnarte → `x.com/i`, recorded before the plausibility gate).
- `MetadataSyncService.synchronize` (remote_sync/service.py:120-233) already gives a bounded
  FETCH_ATTRIBUTION run per artist id: `remote_runs` row with budgets and adapter/transport
  identity, per-request `remote_requests` + raw observations, single page by construction
  (`_continue_metadata_pages` follows continuations only for listings). The CLI
  `catalog metadata e621-artist` wraps exactly this.
- `RemoteSyncOrigin` (service.py:86-92) + the library-expansion precedent (library/service.py:
  136-191): `bind_run` writes an association row inside the run transaction; the run row also
  carries `origin_kind`/`origin_reference`.
- The page writer persists the fetched artist through `upsert_attribution` — entity, snapshot,
  names, URLs, and (since vnq) the name-inferred tag link when exactly one artist-category tag
  matches. Entities land with `instance_host=''` (the page writer's default; live entities
  confirm). The artist fetch's own provenance chain already runs
  entity → snapshot.raw_observation_id → remote_requests.remote_run_id.
- Budget/skip precedents: crosscheck stops at item boundaries under a command-level request
  budget with per-item state+reason; `artist_sweep._already_swept` skips per complete
  prior run; `run_import` reuses complete runs by identity.

## Goals / Non-Goals

**Goals:** one operator command promotes leads into retained entities with an unbroken
provenance chain; idempotent per lead and per (provider, artist id); request-budgeted;
honest report. Promoted entities participate in every later stage by construction.

**Non-Goals:** discovery-planned promotion (the index spec's "never plan fetch follow-ups"
stands — promotion is operator-gated only); multi-provider batching in one invocation;
deleting or rewriting leads; promoting post-`discovery_index_hits` (a different lane);
new fetch machinery (FETCH_ATTRIBUTION is reused as-is).

## Decisions

### D1: The association table is the chain's explicit link

Migration `0044` adds `discovery_lead_promotions` — `(discovery_artist_lead_id UNIQUE,
remote_run_id, attribution_entity_id, status ∈ (promoted, failed), reason ≤ 1000,
promoted_at)` — additive `CREATE TABLE IF NOT EXISTS`, replay-safe. `bind_run` inserts the
row inside the run's opening transaction with status `failed` + reason `run-incomplete`
(pessimistic: a crash leaves an honest row); after a successful sync the service resolves the
entity by `(platform_id, instance_host='', provider_attribution_id = artist_native_id)` and
updates the row to `promoted` with the entity id. The chain: promotion row → lead (with its
snapshot_revision and session) and → remote_run (requests, adapter/transport identity) →
raw observation → entity snapshot. The run also carries
`origin_kind='artist_lead_promotion'`, `origin_reference='lead:<id>'`.

### D2: Pair-level skip, lead-level uniqueness

Idempotence is two-layered: the UNIQUE(lead_id) constraint makes one promotion per lead a
schema fact, and the service skips any lead whose (provider, artist_native_id) already has a
`promoted` row — reporting the skip with the prior promotion and entity named (the live
duplicate greengirdle pair exercises exactly this). Skipped leads write no rows: the pair's
existing promotion row is the traceable record; the report is the surface for skip reasons.
Failed leads keep their row (status `failed`, reason = the sync's diagnostic) so re-running
retries them — a `failed` pair does not block.

### D3: Command-level request budget, lead-boundary stops

Each lead consumes one FETCH_ATTRIBUTION run under its own `SyncLimits` (defaults from the
fetch surface: 1 request / 1 page / 250 records / 60s). The command adds a crosscheck-style
total budget (`--max-requests`, default 10): after each lead the service sums the runs'
request counts and stops before starting a lead that cannot fit, with `stopped_reason`
naming the boundary. `--max-leads` caps the batch. A paused or failed run leaves the lead's
promotion row honest; re-invocation retries the failed and continues with the pending.

### D4: One provider per invocation, the metadata command's construction

`promote_artist_leads(database, adapter, provider=...)` takes a constructed adapter (the CLI
builds it per provider through `adapter_construction`, like `catalog metadata` — e621 with
`--instance`, danbooru/aibooru constants). Leads of other providers are reported as skipped
`other-provider` rather than silently ignored. The CLI lands in the discovery family
(`catalog leads promote`) beside the surface that records them.

## Risks

- The legacy junk-URL lead (rmnarte → `x.com/i`) promotes by artist id: the fetch persists
  the artist's REAL URLs; the junk matched_url remains lead provenance only. No special case.
- Re-promotion after a refreshed index revision: the pair-level skip still applies (the
  entity exists); re-fetching for freshness is metadata-sync's job, not promotion's.
