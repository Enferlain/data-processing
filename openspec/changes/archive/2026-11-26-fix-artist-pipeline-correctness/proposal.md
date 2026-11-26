# Proposal

## What

Bead `data-processing-r8b` (a24 audit §5, operator-refined): four correctness
fixes so the artist pipeline's existing surfaces stop misreporting.

1. **Attribution-disagreements projection consumes the work-level graph.**
   `build()` filters `subject_kind='post' AND target_kind='post'`, but
   materialized candidates produce WORK-level relationships — the live
   catalog (one confirmed `same_work` work-pair) silently yields zero rows.
   The projection now resolves work-level endpoints to their member posts
   (`works.origin_post_id` + `work_representations`), aggregating each
   endpoint's post-level attribution evidence across members without losing
   per-entry platform namespaces — and every attribution entry carries the
   member post its evidence came from, so aggregated evidence is never
   presented as the endpoint anchor's own. Post-level relationships behave
   as today; unsupported endpoint kinds are counted exclusions.
2. **e621 artist lookups carry artist-record evidence, without name-retrieval
   promotion.** The `/tags.json` and `/tag_aliases.json` strategies
   synthesize attribution results with `urls: []`, so the provider's
   curated URLs (live-verified: `/artists.json?search[name]` returns the
   full record) never reach the lookup path. Artist lookups become two-page
   bounded runs under the existing continuation contract: page 1 resolves
   the tag/alias (unchanged, tag identity preserved for the expansion
   chain); when it resolves, a continuation page fetches the matching
   artist record. The record page's result is attribution-record-keyed with
   the record's URLs and other names **on the entity** (persisted as
   attribution evidence the reviewed link pass consumes) — and the result's
   `data` deliberately omits the `urls` channel, so name-retrieved record
   URLs cannot be promoted into account-identity candidates at lookup time.
   Each page is a real provider response retained independently; budgets
   count every page; paused runs resume at their continuation.
3. **Lead matched-URL plausibility.** `x.com/i` (an intent page) is
   recorded as an artist's matched URL; lead recording now validates
   x/twitter profile URLs are handle-shaped (single non-reserved path
   segment, bounded length/charset) and reports rejected implausible URLs
   as an exclusion instead of inserting them.
4. **Name→id artist fetch diagnostic.** `metadata *-artist` requires a
   numeric provider id (name-targeted runs 75/76 failed validation); the
   validation error now states the requirement and the resolution path
   (`catalog lookup run --strategy artist_exact_name`).

## Why

The a24 audit found each surface reporting empty or evidence-less results on
a populated catalog: the disagreement report's own input shape excludes what
the pipeline produces; e621 lookups drop the provider's identity evidence;
junk URLs poison leads; name fetches fail without guidance. These are lies of
the existing machinery — fixed before any new wiring (slice 1 of the `29i`
epic).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `export-projections`: the attribution-disagreements projection reads the
  work-level relationship graph with member-post evidence resolution and
  preserved per-entry provenance.
- `bounded-candidate-lookup`: e621 artist strategies carry the artist-record
  page as retained entity evidence without name-retrieval promotion.
- `local-search-indexes`: artist lead recording validates matched-URL
  plausibility.

## Impact

- Code: `projections/attribution.py` (work endpoint resolution + per-entry
  provenance), `adapters/e621/adapter.py` (artist continuation page + record
  result synthesis), `discovery/orchestration.py` (lead URL validation),
  the e621/danbooru adapter validation message (diagnostic).
- Tests: disagreements projection over a materialized work-level pair; e621
  two-page lookup workflow (real service stack) with URL-bearing entity
  evidence and no account-candidate promotion; junk-lead rejection;
  diagnostic message.
- No schema changes; no review-behavior changes.
