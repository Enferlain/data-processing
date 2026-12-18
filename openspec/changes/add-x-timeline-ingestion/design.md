# Design

## Context

butterchalk's confirmed X account (identity 2, stable id 1749932993085358080) holds zero
ingested posts. The channel audit (plan doc section 14) enumerated every viable timeline
channel; the winner is FxTwitter's `GET /2/profile/{account}/statuses`: zero auth, the host
this repo has trusted for months, cursor pages of at most 100, verified live against
@MerrowLover (371 statuses, 133 media, author id exactly matching the account). The same
afternoon the endpoint flapped 500/404 across seven attempts — the measured profile-backend
blind spot — so failure classification is part of the design, not an afterthought.

## Decisions

- **Provider**: `FxTwitterClient.fetch_statuses(account, count, cursor, expected_author_id)`
  added to `src/x_likes/provider.py` — one bounded page, the shared retry/backoff policy
  (`_get_json` gains a `params` argument; per-attempt telemetry keeps feeding the existing
  ledger convention). Rows normalize through the existing `normalize_fxtwitter` status
  shape; `expected_author_id` verifies every row's author against the account's stable id
  (reposts of foreign authors are skipped and counted, never materialized). `account` may
  be a handle or the stable `id:<rest_id>` form — the pass uses the stable form.
- **Ingestion**: `src/media_catalog/remote_sync/x_timeline.py`,
  `catalog x-enrich timeline <catalog> <native_id> --max-pages --posts-per-page --max-posts`.
  Each page records a `list_account_posts` remote run (the operation was already in the
  shared SQL CHECK; the x registry in `records/common.py` widens to admit it) with
  per-attempt request rows and account-scoped raw retention, reusing the x_enrichment
  `_begin_run`/`_ledger_fetch`/`_transport_report` helpers under a distinct
  `x-enrichment-timeline` origin label. Materialization goes through the standard writer
  (upsert account/post/occurrences + author participant) — the xarchive-proven path — so
  re-invocation is idempotent and no identity, binding, or candidate state changes.
- **Failure classification**: a 404 body is the profile-backend miss — a tombstone for the
  pass (`timeline_not_found`), never an absence-of-works verdict; 5xx and transport errors
  stay retryable (`transient_provider`). A local materialization failure finishes its run
  as `local_persistence` (never leaves a `running` row) and propagates; a single malformed
  row is contained per post with bounded examples, and the page keeps its ledger.
- **Timestamps**: timeline rows carry Twitter's own date format
  (`Wed Dec 16 07:09:24 +0000 2026`); `_twitter_timestamp` converts to the catalog's
  ISO-8601, and an unparseable value lands as NULL (never fails the post).
- **Registry**: `records/common.py` x operation set widens from three to four operations
  (`list_account_posts` joins `fetch_account`, `fetch_post`, `check_existence`). No
  migration — the shared SQL CHECK already admitted the value.

## Risks / Trade-offs

- The endpoint's measured flapping means a bounded pass may record `provider_error` or a
  tombstone through no fault of the request; accepted — the classification is honest, a
  later invocation retries, and the oEmbed existence pass independently covers the
  account's liveness.
- Timeline payloads carry `media.videos` and external URLs beyond the x-media policy's
  photo-host admission; only photos materialize as occurrences now — video hosts join
  after a live capture shows them (the stated family convention), as their own change.
- Retweets-with-comment (quote posts by the author) materialize as the author's own post
  (their row is self-authored); the quoted foreign post is not fetched — no recursive
  expansion.

## Open Questions

None. The live-capture fixture task stays open until the backend serves a page during a
work session (the wire contract is currently pinned by synthetic tests derived from the
audit's live capture; the repo convention blesses response contracts only through the
captured fixture suite).
