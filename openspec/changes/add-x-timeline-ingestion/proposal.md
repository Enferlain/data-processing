# Proposal

## Why

butterchalk's confirmed X account (identity 2, @MerrowLover, stable id 1749932993085358080) has zero ingested posts — the operator calls that an acquisition gap, not evidence there is nothing to acquire. The audit (plan doc §14) found the viable channel: FxTwitter's `GET /2/profile/{handle}/statuses` — zero auth, same host the repo has trusted for months, cursor pages ≤100, verified live against @MerrowLover (371 statuses, 133 media, author id exactly matching the account). The upstream endpoint is also intermittently unavailable (200 this morning, 404/500 this afternoon — the measured profile-backend blind spot), so the channel needs retry-not-tombstone semantics and honest failure recording.

## What Changes

- `FxTwitterClient.fetch_statuses(handle, count, cursor)` — one bounded timeline page; 404 is the profile-backend miss (tombstone per existing convention), 5xx is retryable.
- `x-enrich timeline` — bounded ingestion pass for one account (native id or handle): enumerate pages, verify every page's author id against the account's stable id before retaining, skip reposts (foreign `reposted_by`), materialize original posts + media occurrences + author participants through the standard writer path with raw retention per page. Author posts only; no follows, no activity, no bindings.
- The pass records per-page remote runs (the x_enrichment origin convention), is resumable by re-invocation (already-materialized posts upsert idempotently), and stops at page/post/request budgets.

## Capabilities

### New Capabilities

- `x-timeline-ingestion` — bounded, provenance-recorded ingestion of one X account's own timeline posts through the FxTwitter statuses endpoint.

### Modified Capabilities

- `artist-library-expansion` — none (portfolio report landed separately in add-identity-portfolio-harvesting).
