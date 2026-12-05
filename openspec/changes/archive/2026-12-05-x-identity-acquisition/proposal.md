# Proposal: X identity acquisition via FxTwitter (bead data-processing-57g)

## Why

The legacy `likes.sqlite3` (bead `data-processing-q71`, operator-blocked) is
the only current path to HISTORICAL X handle observations — but X identity
discovery was never actually gated on it. The live investigation (2026-12-04,
40 bounded requests, public API, no credentials) measured three independent
acquisition channels:

- **Post re-enrichment** (the priority): the catalog's 1,841 X accounts carry
  stable snowflake ids and 3,147 author-participant posts, but **zero handle
  observations** (the xarchive export dropped author fields). FxTwitter
  `/2/status/{post_id}` returns the live author with the same stable id plus
  the current handle: a 20-post sample showed **19/19 exact stable-id joins**
  at a 95% live rate — one bounded pass binds current handles to nearly the
  whole X account population with no legacy data.
- **Artist profile claims**: 99 distinct handle claims in `attribution_urls`
  (82 of the 189 x-family URLs are `x.com/i` route paths to exclude); a
  20-handle sample resolved 7 with 13 honest 404 tombstones, and resolved
  profiles carry stable ids, current handles, and **reciprocal website/description
  links** (d-rex's `d_rex_too` resolved to its stable id carrying a bsky
  link) — cross-platform discovery evidence.
- **Index-side** (corpus scale, later): 1,157,918 distinct x-family URLs in
  the artist indexes.

Nothing today exercises these channels: the two pending d-rex X candidates
(`attribution:1`/`2`, entity→handle-reference claims) sit on unilateral
claims because the catalog has no X handle observations at all.

## What Changes

- `FxTwitterClient` gains `fetch_profile(handle)` and a profile normalizer
  reusing the existing retry/backoff, Retry-After, tombstone classification,
  and full-raw retention (client extension — see D1).
- A bounded re-enrichment service (`remote_sync/x_enrichment.py`):
  - **`enrich_x_accounts`** — plans offline (author accounts WITHOUT handle
    observations, one post per author, most-connected first, most recent
    post first, bounded per-author fallback attempts), fetches through the
    client, **verifies the returned stable author id against the account's
    native id before retaining anything**, and writes account snapshots
    through the existing `upsert_account` digest-idempotent contract with
    the full response retained as a raw observation. Tombstones are counted,
    never retried hot; re-runs are no-ops unless a profile changed.
  - **`resolve_x_profile_claims`** — resolves the retained artist-URL handle
    claims (route paths excluded) through `/2/profile/{handle}`: 404 keeps
    the claim unilateral (a renamed/deleted account is an honest tombstone);
    resolution materializes the claimed account (stable id) with a
    today-observed snapshot and **extracts external profile links** (website
    + description URL facets) as cross-platform discovery evidence.
  - Both record remote runs/requests through the existing ledger with an
    explicit origin kind, honor a request budget and pacing, and report
    coverage, efficiency, tombstones, and remaining gaps.
- CLI: `catalog x-enrich posts <catalog> [--max-requests N] --json` and
  `catalog x-enrich claims <catalog> [--max-claims N] --json` — each
  invocation is the explicit network authorization.
- **Temporal semantics preserved structurally**: every write is a
  today-observed account snapshot bound by stable id, never by handle;
  current handle ownership never claims historical ownership; a claim whose
  handle resolves today still classifies as historical/unilateral-reuse-risk
  when the claim predates the first observation — exactly what the
  handle-resolution projection already encodes. No reference is silently
  bound; binding stays a reviewed `handle-bind` decision, and identity
  confirmation stays reviewed. Nothing auto-confirms.
- After the bounded validation batch: re-run the lexical pass (the pool now
  includes X handles), the handle-resolution report, and account-seeded
  discovery; exercise the two pending d-rex candidates honestly (one claim
  is a measured 404 tombstone).

## Capabilities

Delta homes finalized against the spec map; expected: the X-sources spec
(re-enrichment + claim resolution requirements), the handle-resolution home
(temporal classification statement), with the candidate/evidence surface
unchanged (existing contracts carry the new evidence).

## Impact

- New code: `x_likes/provider.py` (profile fetch + normalizer),
  `remote_sync/x_enrichment.py`, `cli_commands/x_enrichment.py`; one
  migration — `0049` widens the remote-run origin-kind vocabulary trigger
  (the 0014 pattern) for the `x_enrichment` origin; accounts, snapshots,
  raws, runs, and references all already exist.
- Live: a bounded 100-request batch over the operator catalog, then
  measurement — reported BEFORE any corpus-scale execution.
- No auto-confirmations; no bulk imports; the legacy import (q71) stays
  separately scoped for historical evidence.
