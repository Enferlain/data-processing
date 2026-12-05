# Design: X identity acquisition via FxTwitter

## Context (measured 2026-12-04, live catalog, schema 48)

- 1,841 X accounts, all with stable snowflake `native_account_id`s; **zero**
  handle observations (`account_snapshots` with handle: 0 x-platform rows).
- 3,147 x posts with author participants (44 without); post ids are stable.
- 189 x-family `attribution_urls`: 82 are `x.com/i` route paths, 99 are
  distinct handle claims; two handle-kind `platform_references` exist
  (d-rex's, unresolved).
- FxTwitter sample measurements: `/2/status` 19/20 live, 19/19 stable-id
  joins; `/2/profile` 7/20 resolved, 13 tombstone-404s; `d_rex_too` →
  stable id `1385825855339962369` with a reciprocal bsky website;
  `D_rex_art` → 404 (renamed/deleted).

## D1 — Client extension, not a first-class adapter (this unit)

Evaluated both; the acceptance asks for the decision to be recorded.

- **First-class adapter** (`AdapterRequest`/`NormalizedPage` through
  `MetadataSyncService`): fits full-page fetches — posts, occurrences,
  participants, media — where the page writer persists everything the
  adapter normalizes. The re-enrichment pass wants exactly ONE of those:
  the author. Routing a status response through the page pipeline would
  re-observe already-retained xarchive posts from a second dialect,
  duplicating post-shape observations the pass does not need and adding
  writer branches to suppress them.
- **Client extension** reuses every contract without the mismatch:
  `FxTwitterClient` already owns transport correctness (4-attempt
  retry/backoff, Retry-After, tombstone classification via
  `ProviderUnavailable`, and raw retention in every normalized result —
  the status path retains the full response envelope, the profile path the
  full user object; the profile envelope adds only transport code/message,
  which the run outcome records);
  `fx_author_fields` (imports/x_author.py) already maps BOTH FxTwitter
  dialects (status author and profile user — the website/verification
  nested dicts included); `CatalogWrites.upsert_account` is the
  digest-idempotent snapshot contract; `store_raw`/`begin_remote_run`/
  `record_remote_request`/`finish_remote_run` are the observation + run
  ledgers. The service is a thin bounded loop over them.
- The adapter path stays open and recorded: a future `fetch_account`
  operation over `/2/profile` through remote_sync is the natural upgrade
  if/when full X pages (not just authors) become worth persisting. Deferred
  with justification, not rejected on merit.

## D2 — Stable-id verification before any retention

The post id is immutable, so the live author of a retained post IS the
account the participant row names — the fetch verifies it anyway: the
returned author's stable id must equal the account's `native_account_id`.
A mismatch is counted and skipped, never written. The enrichment binds
nothing by handle: handles arrive only as snapshot fields on accounts
already identified by stable id. A 404/deleted/protected post is a
tombstone (`ProviderUnavailable`): the author stays unenriched this run,
counted, not retried hot.

## D3 — Temporal semantics (the operator's inviolable constraint)

Every write is an account snapshot observed **today**, bound by stable id.
Because `account_snapshot_digest` excludes `observed_at`:

- re-running the pass against an unchanged profile is a no-op (same digest
  → no new snapshot) — repeatable observations;
- a profile whose handle changed produces a NEW digest → a new snapshot at
  the new observation time — the account's handle history accumulates
  state-by-state, exactly what the temporal walk and the handle-resolution
  projection consume;
- **current ownership never claims historical ownership**: a claim observed
  before our first handle observation classifies as historical/
  unilateral-reuse-risk in the existing projection logic — today's
  enrichment cannot manufacture temporal corroboration. Only historical
  evidence (q71's legacy import) can.
- **No silent binding**: resolved profiles never touch
  `platform_references.resolved_account_id`; handle references bind only
  through the reviewed `handle-bind` decision path. Identity confirmation
  stays reviewed; nothing auto-confirms.

## D4 — Planning, priority, budgets, tombstones

- Plan (offline, deterministic): author accounts with NO handle-carrying
  snapshot, ordered by post count DESC then account id; per author, their
  most recent post first (snowflake ids are time-ordered), falling back to
  older posts on tombstone up to a per-author attempt cap (3) so dead
  recent posts don't burn the budget.
- Budget: `--max-requests` (default 100) counts EVERY network request
  including fallbacks; the loop stops at the boundary and reports it.
- Pacing: a configurable minimum interval (default 1.0s) between requests —
  polite against a free public API, mirroring the adapter floors.
- Claims channel: distinct handles only, `x.com/i`-family route paths
  excluded, deduped case-insensitively, ordered by first claim; budget
  `--max-claims` (default 100 — the current population is 99).

## D5 — Profile claims: materialize, extract, never bind

For each resolvable claim handle:

- the profile's stable id materializes (or re-observes) the account — an
  honest today-observation of a real account; the CLAIMED artist-to-account
  link remains a reviewed decision away (bind + candidate review);
- the snapshot carries the website (`website_url`) and the run report
  extracts the reciprocal links — website + `raw_description.facets` URLs —
  as cross-platform discovery evidence, with the claiming entity named;
- a 404 keeps the claim unilateral (renamed/deleted/suspended is an honest
  terminal state for the handle TODAY — the account may exist under a new
  name; availability is not touched on handle-404).

## D6 — Run ledger and reporting

Every fetch records its own remote run (operation
`fetch_post`/`fetch_account` — honestly what each request is — under the
`x_enrichment` origin kind, with the run row committed BEFORE the network
call and the request, raw, and finish committed together after), so a
crash mid-pass never erases the ledger of completed fetches. The report
carries: planned accounts, requests used, live/tombstone/error counts,
unique accounts enriched (including already-satisfied no-ops), per-author
fallback usage, claim resolution outcomes with extracted links, remaining
gaps, and the stop boundary. Measurement is complete regardless of the
budget (the plan is fully counted before fetching).

## Testing strategy

- Unit (client): profile normalization over fixture payloads (website dict,
  verification dict, missing fields, 404 tombstone); retry/tombstone
  classification reuse.
- Service: stable-id mismatch skips writes; tombstone falls back to the
  next post within the per-author cap; budget stops mid-plan with full
  counts; idempotent re-run produces no new snapshots (unchanged profile);
  a changed handle produces exactly one new snapshot; claim resolution
  materializes the account with today's snapshot and extracted links;
  route-path claims never reach the network; claim 404 leaves references
  and availability untouched.
- Temporal: an enrichment snapshot never modifies
  `platform_references.resolved_account_id`; the handle-resolution
  projection classifies a claim predating the first observation as
  historical (not temporal).
- Live: the bounded batch, then lexical + handle-resolution + account-seeded
  discovery re-runs with before/after measurements.
