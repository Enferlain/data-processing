"""Bounded X account timeline ingestion through FxTwitter statuses.

butterchalk's confirmed X account holds zero ingested posts — the operator
calls that an acquisition gap, not evidence of absence.  The channel audit
(plan doc section 14) measured the viable door: FxTwitter's
``GET /2/profile/{account}/statuses`` — zero auth, the host this repo has
trusted for months, cursor pages of at most 100.  The upstream endpoint is
also intermittently unavailable (a live account 200s in the morning and
404s that afternoon — the measured profile-backend blind spot), so a 404
classifies as a tombstone for THIS pass, never as an absence-of-works
verdict, and transport/5xx failures stay retryable.

The pass is explicit and bounded: one selected stable account, page after
page under page/post budgets, every page recorded as a
``list_account_posts`` remote run with per-attempt ledger rows and raw
retention (the x_enrichment conventions).  Only the account's OWN rows are
retained — each row's author id is verified against the account's stable
id, foreign rows (reposts) are skipped and counted — and materialization
goes through the standard writer path, so re-invocation is idempotent and
no identity, binding, or candidate state changes.

Progressive resumability (operator review): every completed page saves its
continuation as a remote checkpoint (``{"provider": …, "cursor": …}``
mid-walk, ``{"provider": …, "exhausted": true}`` at the end), namespaced by
provider — FxTwitter and rettiwt cursors are provider-specific and
incompatible, so a walk begun under one never resumes under the other, and
a checkpoint from another provider (or a legacy pre-namespace one) is
discarded in favor of a fresh walk, idempotent upserts containing the cost.
A post budget that interrupts a page mid-way re-anchors the checkpoint to
the cursor that FETCHED that page, so the page's unprocessed rows survive
the stop: the resumed walk refetches the page (upserts re-cover the
processed rows) and the unprocessed tail then lands.  The post budget
counts newly INGESTED posts only — already-materialized rows are idempotent
re-covers that must not consume it, or repeated sub-page-size budgets would
pin the walk on the same first row instead of traversing the page.
Exhaustion is marked only when a fully-processed page carries no
continuation cursor — a budget-interrupted final page is NOT exhaustion, or
incremental ``since``
mode would skip its unprocessed older rows forever.  Once the timeline has
been fully walked, later invocations run incrementally through the
endpoint's ``since`` parameter (only posts newer than the newest ingested
one).  A page whose retained rows are all foreign (a reposts-only page) is
NOT exhaustion while a continuation cursor exists.

Occurrence convergence (operator review): a post that entered the catalog
through another channel (the bookmark import) may already hold the same
photo's occurrence; the ingest converges on the existing row — same remote
URL, or same post + media index + photo kind — instead of writing a
cross-channel duplicate.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.support import caller_connection
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    AccountRecord,
    MediaOccurrenceRecord,
    PostRecord,
    RemoteCheckpointRecord,
)
from media_catalog.remote_sync.x_enrichment import (
    _begin_run,
    _ledger_fetch,
    _tombstone_outcome,
    now,
)
from x_likes.provider import ProviderError, ProviderUnavailable, TimelinePage

#: Checkpoint state provenance for the resumable timeline walk.  v2
#: namespaces the continuation state by provider (FxTwitter and rettiwt
#: cursors are incompatible) and re-anchors budget-interrupted pages to
#: their fetch cursor so unprocessed rows survive the stop.
_CHECKPOINT_ADAPTER = "x-timeline"
_CHECKPOINT_VERSION = "x-timeline-v2"


class TimelineClient(Protocol):
    """The timeline surface both providers implement: one bounded page per
    call plus the per-attempt telemetry the ledger records (rettiwt is a
    one-attempt transport, so its telemetry list may carry a single
    entry)."""

    last_request_attempts: int
    last_status_codes: list[int | None]
    timeline_provider: str
    timeline_adapter_version: str
    timeline_schema_version: str

    def fetch_statuses(
        self,
        account: str,
        *,
        count: int = ...,
        cursor: str | None = ...,
        since: int | None = ...,
        expected_author_id: str | None = ...,
        attempts: int | None = ...,
    ) -> TimelinePage: ...


def _account_ref(native_id: str) -> str:
    return f"id:{native_id}"


def _transport_report(client: TimelineClient) -> tuple[int, list[int | None]]:
    """What the last page fetch actually did on the wire: its total
    attempt count and one status code per attempt (None for transport
    errors) — the same honest per-attempt telemetry the ledger records,
    typed for the timeline surface."""

    attempts = max(1, int(getattr(client, "last_request_attempts", 1) or 1))
    codes = list(getattr(client, "last_status_codes", None) or [])
    return attempts, codes


def ingest_account_timeline(
    database: CatalogDatabase,
    client: TimelineClient,
    account_native_id: str,
    *,
    max_pages: int = 2,
    posts_per_page: int = 20,
    max_posts: int | None = None,
    minimum_interval_seconds: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Ingest one stable X account's own timeline posts, page-bounded and
    progressively resumable."""

    native_id = account_native_id.strip()
    if not native_id:
        raise ValueError("account native id must be a non-empty string")
    if max_pages <= 0:
        raise ValueError("max pages must be positive")
    if posts_per_page <= 0 or posts_per_page > 100:
        raise ValueError("posts per page must be between 1 and 100")
    if max_posts is not None and max_posts <= 0:
        raise ValueError("max posts must be positive when given")

    connection = caller_connection(database)
    writer = CatalogWriter(database)
    account_id = _resolve_account(connection, native_id)

    results: dict[str, Any] = {
        "account_native_id": native_id,
        "mode": "fresh",
        "pages": 0,
        "posts_new": 0,
        "posts_existing": 0,
        "posts_failed": 0,
        "media_new": 0,
        "media_existing": 0,
        "media_converged": 0,
        "reposts_skipped": 0,
        "stopped_reason": "pages",
        "failure_examples": [],
        "run_ids": [],
    }
    provider = client.timeline_provider
    resume_cursor, since = _load_timeline_state(connection, native_id, account_id, provider)
    cursor: str | None = resume_cursor
    if resume_cursor is not None:
        results["mode"] = "resumed_cursor"
    elif since is not None:
        results["mode"] = "incremental"
        results["since"] = since
    post_budget = max_posts

    for _page in range(max_pages):
        if post_budget is not None and post_budget <= 0:
            results["stopped_reason"] = "posts"
            break
        run_id = _begin_run(
            writer,
            "list_account_posts",
            native_id,
            account_id=account_id,
            request_budget=1,
            origin_label="x-enrichment-timeline",
        )
        connection.commit()
        results["run_ids"].append(run_id)
        started = now()
        try:
            page = client.fetch_statuses(
                _account_ref(native_id),
                count=posts_per_page,
                cursor=cursor,
                since=since,
                expected_author_id=native_id,
            )
        except ProviderUnavailable as error:
            fetch_attempts, status_codes = _transport_report(client)
            _ledger_fetch(
                writer,
                run_id,
                "list_account_posts",
                native_id,
                _tombstone_outcome(error.reason),
                started,
                error.raw,
                status="failed",
                attempts=fetch_attempts,
                attempt_status_codes=status_codes,
                raw_adapter_version=client.timeline_adapter_version,
                raw_schema_version=client.timeline_schema_version,
            )
            connection.commit()
            results["stopped_reason"] = f"tombstone:{error.reason}"
            return results
        except ProviderError as error:
            fetch_attempts, status_codes = _transport_report(client)
            _ledger_fetch(
                writer,
                run_id,
                "list_account_posts",
                native_id,
                "transient_provider",
                started,
                getattr(error, "raw", None),
                status="failed",
                attempts=fetch_attempts,
                attempt_status_codes=status_codes,
                raw_adapter_version=client.timeline_adapter_version,
                raw_schema_version=client.timeline_schema_version,
            )
            connection.commit()
            results["stopped_reason"] = "provider_error"
            return results

        budget_interrupted = False
        try:
            fetch_attempts, status_codes = _transport_report(client)
            _ledger_fetch(
                writer,
                run_id,
                "list_account_posts",
                native_id,
                "success",
                started,
                page.raw,
                status="complete",
                attempts=fetch_attempts,
                attempt_status_codes=status_codes,
                raw_adapter_version=client.timeline_adapter_version,
                raw_schema_version=client.timeline_schema_version,
            )
            for post in page.posts:
                if post_budget is not None and post_budget <= 0:
                    budget_interrupted = True
                    break
                if post.account is None:
                    # The client verified the row's author; a normalized
                    # row without an author object cannot be attributed.
                    results["reposts_skipped"] += 1
                    continue
                try:
                    observed_at = now()
                    account_result = writer.upsert_account(
                        AccountRecord(
                            "x",
                            post.account.account_id,
                            observed_at,
                            canonical_url=(
                                f"https://x.com/{post.account.handle}"
                                if post.account.handle
                                else None
                            ),
                            handle=post.account.handle,
                            display_name=post.account.display_name,
                        ),
                    )
                    post_result = writer.upsert_post(
                        PostRecord(
                            "x",
                            post.post_id,
                            observed_at,
                            canonical_url=post.post_url,
                            text=post.text,
                            created_at=_twitter_timestamp(post.created_at),
                        ),
                    )
                    if post_result.outcome == "inserted":
                        results["posts_new"] += 1
                        # The post budget counts newly INGESTED posts only.
                        # A resumed call re-fetches an interrupted page and
                        # its already-materialized rows are idempotent
                        # re-covers — charging them would pin the walk on
                        # the same first row forever (operator check
                        # 2026-12-21).  Failed rows are contained by
                        # max_pages the same way.
                        if post_budget is not None:
                            post_budget -= 1
                    else:
                        results["posts_existing"] += 1
                    writer.add_participant(post_result.id, account_result.id, "author")
                    for image in post.images:
                        if _convergent_occurrence(connection, post_result.id, image) is not None:
                            # The same photo reached the catalog through
                            # another channel (the bookmark import): the
                            # representations converge instead of
                            # duplicating.
                            results["media_converged"] += 1
                            continue
                        media_result = writer.upsert_media(
                            post_result.id,
                            MediaOccurrenceRecord(
                                f"fxtwitter-timeline:{image.index}",
                                image.index - 1,
                                "photo",
                                remote_url=image.source_url,
                                width=image.width,
                                height=image.height,
                                alt_text=image.alt_text,
                                observed_at=observed_at,
                            ),
                        )
                        if media_result.outcome == "inserted":
                            results["media_new"] += 1
                        else:
                            results["media_existing"] += 1
                except Exception as error:  # one malformed row never stops the page
                    # The row's own validation failure is contained; the
                    # run keeps its page ledger and the batch continues.
                    results["posts_failed"] += 1
                    if len(results["failure_examples"]) < 8:
                        results["failure_examples"].append(
                            {"native_post_id": post.post_id, "error": str(error)[:200]}
                        )
                # (budget consumption moved to the inserted branch above)
        except Exception as error:
            # The ledger or the page commit itself failed: finish the run
            # honestly (never leave it "running" on a local error), then
            # propagate — the caller cannot mistake it for a retryable
            # provider outcome.
            _ledger_fetch(
                writer,
                run_id,
                "list_account_posts",
                native_id,
                "local_persistence",
                started,
                None,
                status="failed",
                raw_adapter_version=client.timeline_adapter_version,
                raw_schema_version=client.timeline_schema_version,
            )
            connection.commit()
            raise RuntimeError(f"timeline page materialization failed: {error}") from error
        connection.commit()
        results["pages"] += 1
        results["reposts_skipped"] += page.foreign_author_rows
        if budget_interrupted:
            # The post budget stopped this page mid-way: its unprocessed
            # rows must not be lost.  Re-anchor the checkpoint to the
            # cursor that FETCHED this page — the resumed walk refetches
            # it, idempotent upserts re-cover the processed rows, and the
            # unprocessed tail then lands.  Exhaustion is never marked
            # here: the walk did not reach the end, whatever cursor_bottom
            # says — a since-mode skip would otherwise strand the
            # unprocessed older rows forever.
            _save_checkpoint(
                writer,
                run_id,
                native_id,
                {"provider": provider, "cursor": cursor},
            )
            connection.commit()
            results["stopped_reason"] = "posts"
            break
        if page.cursor_bottom is None:
            # No continuation: the timeline (or the ``since`` window) is
            # exhausted.  A page whose retained rows were all foreign is
            # NOT exhaustion — only the provider's missing cursor is.
            _save_checkpoint(writer, run_id, native_id, {"provider": provider, "exhausted": True})
            connection.commit()
            results["stopped_reason"] = "end_of_timeline"
            break
        if page.cursor_bottom == cursor:
            # A provider cursor that does not advance would loop forever.
            results["stopped_reason"] = "cursor_stalled"
            break
        _save_checkpoint(
            writer, run_id, native_id, {"provider": provider, "cursor": page.cursor_bottom}
        )
        connection.commit()
        cursor = page.cursor_bottom
        sleep(minimum_interval_seconds)
    return results


def _resolve_account(connection: Any, native_id: str) -> int:
    row = connection.execute(
        """SELECT a.account_id FROM accounts a
             JOIN platforms p USING(platform_id)
            WHERE p.platform_key = 'x' AND a.native_account_id = ?""",
        (native_id,),
    ).fetchone()
    if row is None:
        raise ValueError(
            f"no x account with native id {native_id!r}: materialize the account first"
            " (x-enrich claims or post-first recover it)"
        )
    return int(row[0])


def _load_timeline_state(
    connection: Any, native_id: str, account_id: int, provider: str
) -> tuple[str | None, int | None]:
    """Where a resumed invocation continues from.

    Checkpoint state is namespaced by provider: FxTwitter and rettiwt
    cursors are provider-specific and incompatible, so a walk begun under
    one never resumes under the other — the query reads only the current
    provider's own latest checkpoint, and interleaved walks keep
    independent states (an alternating schedule would otherwise shadow
    each other into permanent fresh walks).  Legacy pre-namespace
    checkpoints carry no provider key and never match: the walk starts
    fresh, idempotent upserts containing the one-time re-walk cost.
    Within the provider: a saved cursor continues the walk from that page
    (a bounded previous invocation stopped mid-timeline); the exhausted
    marker switches to incremental mode — only posts newer than the
    newest ingested one (the endpoint's ``since`` parameter, answered 204
    when nothing is newer).  No checkpoint: a fresh full enumeration from
    the top."""

    row = connection.execute(
        """SELECT rc.continuation_json
             FROM remote_checkpoints rc
             JOIN remote_runs rr ON rr.remote_run_id = rc.remote_run_id
            WHERE rc.operation = 'list_account_posts'
              AND rc.target = ?
              AND rr.origin_kind = 'x_enrichment'
              AND json_valid(rc.continuation_json)
              AND json_extract(rc.continuation_json, '$.provider') = ?
            ORDER BY rc.committed_at DESC, rc.remote_checkpoint_id DESC
            LIMIT 1""",
        (native_id, provider),
    ).fetchone()
    if row is None:
        return None, None
    try:
        state = json.loads(str(row[0]))
    except (TypeError, ValueError):
        return None, None
    if not isinstance(state, dict):
        return None, None
    if state.get("provider") != provider:
        # Defense in depth: the SQL filter already namespaced the row; a
        # mismatched state never resumes.
        return None, None
    if isinstance(state.get("cursor"), str) and state["cursor"]:
        return state["cursor"], None
    if state.get("exhausted"):
        return None, _newest_post_unix(connection, account_id)
    return None, None


def _newest_post_unix(connection: Any, account_id: int) -> int | None:
    """The account's newest ingested post's created_at, in Unix seconds —
    the incremental ``since`` boundary.  None when nothing is ingested
    (a fresh walk, not an incremental one)."""

    row = connection.execute(
        """SELECT MAX(p.created_at) FROM posts p
             JOIN post_participants pp ON pp.post_id = p.post_id
            WHERE pp.account_id = ? AND p.created_at IS NOT NULL""",
        (account_id,),
    ).fetchone()
    value = row[0] if row is not None else None
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return int(parsed.timestamp())


def _save_checkpoint(
    writer: CatalogWriter, run_id: int, native_id: str, state: dict[str, Any]
) -> None:
    writer.save_remote_checkpoint(
        RemoteCheckpointRecord(
            remote_run_id=run_id,
            operation="list_account_posts",
            target=native_id,
            continuation_adapter=_CHECKPOINT_ADAPTER,
            continuation_version=_CHECKPOINT_VERSION,
            continuation_json=json.dumps(state, sort_keys=True),
            committed_at=now(),
        )
    )


def _convergent_occurrence(connection: Any, post_id: int, image: Any) -> int | None:
    """An existing occurrence of the same photo on the same post, written
    by another channel (the bookmark import's ``xarchive`` rows): matched
    by remote URL, then by post + media index + photo kind.  Returns the
    occurrence id when the representations converge; None when the ingest
    should write its own row."""

    by_url = connection.execute(
        """SELECT media_occurrence_id FROM media_occurrences
            WHERE post_id = ? AND remote_url = ? LIMIT 1""",
        (post_id, image.source_url),
    ).fetchone()
    if by_url is not None:
        return int(by_url[0])
    by_index = connection.execute(
        """SELECT media_occurrence_id FROM media_occurrences
            WHERE post_id = ? AND media_index = ? AND media_type = 'photo'
            LIMIT 1""",
        (post_id, image.index - 1),
    ).fetchone()
    if by_index is not None:
        return int(by_index[0])
    return None


def _twitter_timestamp(value: str | None) -> str | None:
    """Timeline rows carry either of two wire date formats — FxTwitter's
    Twitter spelling (``Wed Dec 16 07:09:24 +0000 2026``) or rettiwt's
    ISO-8601 (``2026-12-15T22:59:07.000Z``); the catalog stores
    ISO-8601, and an unparseable value lands as NULL, never a failed
    post."""

    if value is None:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value)
        except (TypeError, ValueError):
            return None
    return parsed.isoformat()
