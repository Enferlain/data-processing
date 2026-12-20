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
- **Timestamps**: timeline rows carry either provider's wire date format —
  FxTwitter's Twitter spelling (`Wed Dec 16 07:09:24 +0000 2026`) or
  rettiwt's ISO-8601 (`2026-12-15T22:59:07.000Z`); `_twitter_timestamp`
  parses both, converts to the catalog's ISO-8601, and an unparseable value
  lands as NULL (never fails the post).
- **Alternative provider (no FxTwitter dependency)**:
  `RettiwtGuestClient.fetch_statuses` in `remote_sync/rettiwt.py` — the
  pinned rettiwt-api 7.2.0 guest CLI's `user timeline <id> <count>
  [<cursor>]`, measured live (top-level PHOTO media, ISO createdAt, cursor
  `next` on public accounts), normalized to the same shared `TimelinePage`
  with its own ledger identity (`rettiwt-guest-v1` /
  `rettiwt-user-timeline-v1`). The CLI takes the bare rest id (no `id:`
  prefix) and has no incremental `since` mode — an exhausted timeline
  re-reads its top, and idempotent upserts contain the cost. Measured
  limitation recorded honestly: guest credentials do not serve every
  account (an adult-content artist answered an empty list while a
  high-volume public account enumerated fully) — an honest empty page
  reads as end-of-timeline for THAT pass, never a tombstone; the silent
  `undefined` guest failure stays a retryable `ProviderError`. The CLI
  flag `--source fxtwitter|rettiwt` routes the pass; both providers share
  the one ingestion implementation and its tests.
- **Progressive resumability** (operator review, refined 2026-12-20): every
  completed page saves its continuation as a remote checkpoint —
  `{"provider": …, "cursor": …}` mid-walk, `{"provider": …, "exhausted": true}`
  at the end — namespaced by provider: FxTwitter and rettiwt cursors are
  provider-specific and incompatible, so the checkpoint query reads only the
  current provider's own latest state (SQL `json_extract` on the provider
  key), a walk begun under one never resumes under the other, and interleaved
  walks keep independent states (an alternating schedule must not shadow
  either provider's continuation into permanent fresh walks). Legacy
  pre-namespace checkpoints carry no provider key and never match: the walk
  starts fresh, idempotent upserts containing the one-time re-walk cost. A
  bounded invocation resumes from the previous stop instead of restarting at
  the first page; after a full walk the pass switches to incremental `since`
  mode (only posts newer than the newest ingested one; the endpoint answers
  204 for nothing-newer, which reads as an empty page). A post budget that
  interrupts a page mid-way re-anchors the checkpoint to the cursor that
  FETCHED that page — the resumed walk refetches it (upserts re-cover the
  processed rows) so the unprocessed tail lands, never skipped. Exhaustion
  is marked only when a fully processed page carries no continuation cursor:
  a budget-interrupted final page is NOT exhaustion, or `since` mode would
  strand its unprocessed older rows forever. A page whose retained rows are
  all foreign (a reposts-only page) is NOT exhaustion while a continuation
  cursor exists — only the provider's missing cursor is.
- **Occurrence convergence** (operator review): a post that entered the
  catalog through another channel (the bookmark import) may already hold
  the same photo's occurrence; the ingest converges on the existing row —
  matched by remote URL, then post + media index + photo kind — instead of
  writing a cross-channel duplicate (`UNIQUE (post_id, source_key)` dedupes
  within a channel but not across channels).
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
captured fixture suite). The rettiwt guest limitation (accounts the guest credential
does not serve) is a measured external constraint, recorded honestly; the operator's
cookies would lift it (the upstream supports user auth), a future decision.
