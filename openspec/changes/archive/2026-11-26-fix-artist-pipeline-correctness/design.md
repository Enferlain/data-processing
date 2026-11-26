# Design

## Context

Live catalog: one confirmed `same_work` relationship (works 3208↔3210,
materialized from a post candidate); disagreements projection returns zero
rows (post-level filter). e621 lookup results carry `urls: []`
(`_lookup_artist_tag_result` data dict, adapter.py:609) while the provider
exposes `/artists.json?search[name]` (live-verified: d-rex → record 24584
with 9 URLs). One recorded lead matched `https://x.com/i` (intent page).
`works.origin_post_id` + `work_representations`→`media_occurrences` resolve
work members to posts (live-verified: 3208→{3281}, 3210→{3283}).

## Goals / Non-Goals

**Goals:** every existing surface reports truthfully; provider evidence the
API exposes reaches the lookup path; no schema or review changes.

**Non-Goals:** new candidate generation, entity merging, the record→tag
bridge (`vnq`, same slice), account creation, index changes.

## Decisions

### D1: Work endpoints resolve to member posts, evidence provenance preserved

`build()` scans `relation_kind IN ('reposted_from','same_work')` without
the subject/target kind filter. `_endpoint(kind, id)`: kind `post` → today's
behavior; kind `work` → member post ids =
`{origin_post_id} ∪ posts via work_representations`. The aggregated
endpoint keys on the anchor post (post_id/platform/native_post_id — the
allowlist's endpoint identity), but **every attribution entry carries its
`source_post_id`** — the member post whose evidence it is. Aggregated
attribution is never presented as the anchor post's own evidence
(operator review constraint 2026-11-25): `PARTICIPANT_FIELDS` gains
`source_post_id`, filled uniformly (post-level endpoints name their own
post). Dedup key includes source_post_id — the same artist tagged on two
member posts stays two provenance-distinct entries. Kind other than
post/work on these relation kinds is excluded as
`unsupported_endpoint_kind` (counted, not silent).

### D2: e621 artist lookups as two-page bounded runs, weak-retrieval guaranteed

Page 1: `/tags.json` / `/tag_aliases.json` exactly as today; the normalized
result keeps tag identity (`tag:`/`alias:` keys, `provider_tag_id`). When
the result resolves, `NormalizedLookupPage.continuation` carries an
artist-record continuation (opaque page token `artist-record:<canonical
name>`). The executor's standard page loop handles the rest within the
existing contract: budgets admit each page before it is requested, every
response is retained independently as its own raw observation through the
per-attempt retain path, request accounting counts every page, the
continuation persists in the run checkpoint so a paused run resumes at the
record page, and `_reusable_run` freshness keys (strategy + material
digest + versions) are unchanged. The adapter renders page 2 as
`/artists.json?search[name]=<name>&limit=1` (page validation accepts the
artist-record token for artist strategies only).

**Weak-retrieval guarantee** (operator review constraint 2026-11-25): the
page-2 result carries the artist record's URLs and other names **on the
attribution entity** — its `items` include the URL-bearing attribution
item, so `NormalizedPageWriter` persists them as `attribution_urls` where
the reviewed link pass consumes them — but the result's `data` deliberately
omits `urls`, the only channel `_artist_account_candidate` consumes to
create account candidates. Name-retrieved record URLs therefore cannot be
promoted into account-identity candidates at lookup time merely for
containing account URLs; they surface through the entity's attribution
claims via the existing reviewed link path instead. `data` records the
retrieval basis (`query_kind`, `page: artist-record`) for inspectability.
No record → no continuation emitted on page 1; the run completes after
page 1.

### D3: Lead URL plausibility at recording

`_run_index_step` validates each lead's matched URL before insert:
x/twitter hosts require a single path segment, not in the reserved set
(`i`, `intent`, `search`, `home`, `has`, `share`), ≤30 chars, handle
charset `[A-Za-z0-9_]`. Rejections counted and reported as
`implausible_matched_url` exclusions in the discovery session result.
Non-x/twitter URLs pass unchanged (the junk class observed is x intent
pages).

### D4: Name-fetch diagnostic at validation

The `_stable_id(target, "artist ID")` failure message gains the resolution
path: "artist fetch requires the numeric provider artist id; resolve a name
via `catalog lookup run --strategy artist_exact_name`". Applies to e621 and
danbooru `FETCH_ATTRIBUTION` validation.

## Risks / Trade-offs

- [Two entities per artist after page 2 (tag-keyed + record-keyed)] →
  Intentional: both representations already exist in the wild (FETCH path
  creates numeric; lookup creates tag:); `vnq` (this slice) links them via
  the bridge, and the disagreements projection's confirmed-join works
  across memberships.
- [Extra request per artist lookup] → Continuation page only when the tag
  resolves; bounded budget counts it; zero-result names cost one page as
  today.

## Migration Plan

Single commit; read-path and adapter changes only; rollback is
`git revert`.
