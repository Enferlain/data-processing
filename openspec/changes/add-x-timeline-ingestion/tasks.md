# Tasks

## 1. Provider channel

- [x] 1.1 `FxTwitterClient.fetch_statuses` — one bounded statuses page with cursor and
      `expected_author_id` verification, foreign-author (repost) skipping, 404-tombstone
      vs retryable-5xx classification; `_get_json` gains request params
- [x] 1.2 x operation registry admits `list_account_posts` (no migration; the shared SQL
      CHECK already contained the value)

## 2. Ingestion pass

- [x] 2.1 `remote_sync/x_timeline.py` — page-bounded ingestion with per-page remote runs,
      per-attempt ledger rows, account-scoped raw retention, standard-writer
      materialization (account/post/occurrences + author participant), per-post failure
      containment, and local-failure run closure (never a stuck `running` row)
- [x] 2.2 `catalog x-enrich timeline` CLI subcommand (native id, budgets, json)
- [x] 2.3 Twitter-format timestamp conversion to ISO-8601 (unparseable → NULL, never a
      failed post)

## 3. Tests

- [x] 3.1 Wire contract: request path (`id:<rest_id>` form), count param, author
      verification, repost skip-and-count, cursor following, end-of-timeline stop, page
      budget stop
- [x] 3.2 Failure classification: 404 tombstone (never an absence verdict), retryable
      5xx with the per-attempt ledger rows, unknown account fails closed before any
      request
- [x] 3.3 Idempotent re-invocation with no identity/binding/candidate side effects;
      normalized catalog shapes (post row, occurrence, participant)

## 4. Verification

- [ ] 4.1 Live-captured fixture for the statuses wire shape (blocked on the backend's
      measured flapping — the audit's capture and synthetic tests pin the contract until
      a live 200 lands during a work session)
- [ ] 4.2 Bounded live smoke: butterchalk's account timeline ingested end to end
      (same external blocker)
- [x] 4.3 Full gates: pytest, ruff check, ruff format, ty
