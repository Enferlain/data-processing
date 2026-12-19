# Tasks

## 1. Provider channel

- [x] 1.1 `FxTwitterClient.fetch_statuses` — one bounded statuses page with cursor and
      `expected_author_id` verification, foreign-author (repost) skipping, 404-tombstone
      vs retryable-5xx classification; `_get_json` gains request params; 204 (nothing
      newer than `since`) reads as an empty page
- [x] 1.2 x operation registry admits `list_account_posts` (no migration; the shared SQL
      CHECK already contained the value)
- [x] 1.3 `RettiwtGuestClient.fetch_statuses` — the alternative provider (no FxTwitter
      dependency): rettiwt-api 7.2.0 guest-mode `user timeline` measured live (top-level
      PHOTO media, ISO createdAt, cursor `next` on public accounts), normalized to the
      shared `TimelinePage`; measured limitation recorded (guest credentials do not
      serve every account — an honest empty page reads as end-of-timeline for THAT pass);
      silent `undefined` stays retryable, never a tombstone

## 2. Ingestion pass

- [x] 2.1 `remote_sync/x_timeline.py` — page-bounded ingestion with per-page remote runs,
      per-attempt ledger rows, account-scoped raw retention, standard-writer
      materialization (account/post/occurrences + author participant), per-post failure
      containment, and local-failure run closure (never a stuck `running` row)
- [x] 2.2 `catalog x-enrich timeline` CLI subcommand (native id, budgets, `--source
      fxtwitter|rettiwt`, json)
- [x] 2.3 Wire date conversion for both providers (FxTwitter's Twitter spelling and
      rettiwt's ISO-8601); unparseable → NULL, never a failed post
- [x] 2.4 Progressive resumability: every completed page saves its continuation as a
      remote checkpoint (`{cursor}` mid-walk, `{exhausted}` at the end); a bounded
      invocation continues from the previous stop instead of restarting at the first
      page; an exhausted timeline switches to incremental `since` mode (only posts newer
      than the newest ingested one); a reposts-only page is NOT exhaustion while a
      continuation cursor exists
- [x] 2.5 Occurrence convergence: a post that entered the catalog through another channel
      (the bookmark import) keeps its existing occurrence row — the timeline
      representation converges on the prior row (matched by remote URL, then post +
      media index + photo kind) instead of writing a cross-channel duplicate

## 3. Tests

- [x] 3.1 Wire contract: request path (`id:<rest_id>` form), count param, author
      verification, repost skip-and-count, cursor following, end-of-timeline stop, page
      budget stop
- [x] 3.2 Failure classification: 404 tombstone (never an absence verdict), retryable
      5xx with the per-attempt ledger rows, unknown account fails closed before any
      request
- [x] 3.3 Idempotent re-invocation with no identity/binding/candidate side effects;
      normalized catalog shapes (post row, occurrence, participant)
- [x] 3.4 Resumability: foreign-only page continues through its cursor, cursor checkpoint
      resumes mid-walk, exhausted timeline runs incrementally with `since`
- [x] 3.5 Convergence: a bookmark-imported prior occurrence converges instead of
      duplicating
- [x] 3.6 Rettiwt provider: measured wire shape normalizes to the shared page, foreign
      rows skipped and counted, ingestion through the shared pass with the rettiwt
      ledger identity, honest empty guest page reads as end-of-timeline, non-JSON failure
      retryable

## 4. Verification

- [ ] 4.1 Live-captured fixture for the FxTwitter statuses wire shape (blocked on the
      backend's measured flapping — the audit's capture and synthetic tests pin the
      contract until a live 200 lands during a work session)
- [ ] 4.2 Bounded live smoke: butterchalk's account timeline ingested end to end through
      FxTwitter (same external blocker); rettiwt measured live: works for public
      accounts, butterchalk's adult-content account honestly reads as guest-limitation
- [x] 4.3 Full gates: pytest, ruff check, ruff format, ty
