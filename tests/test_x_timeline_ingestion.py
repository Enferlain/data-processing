"""X account timeline ingestion through FxTwitter statuses (openspec change
add-x-timeline-ingestion).

Pins the channel contract: the wire request's path and pagination, per-page
author verification against the account's stable id, repost skipping, the
honest 404-tombstone vs retryable-5xx classification, idempotent
re-invocation, budgets, and the no-identity-side-effects guarantee.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from media_catalog.database import CatalogDatabase
from media_catalog.remote_sync.x_timeline import ingest_account_timeline
from x_likes.provider import FxTwitterClient

NOW = "2026-12-18T00:00:00Z"
NATIVE_ID = "1749932993085358080"
HANDLE = "MerrowLover"


def _status_row(
    post_id: str,
    *,
    author_id: str = NATIVE_ID,
    handle: str = HANDLE,
    text: str = "a drawing",
    photos: int = 1,
) -> dict:
    media: dict = {"photos": [], "videos": []}
    for index in range(photos):
        media["photos"].append(
            {
                "id": f"m{index}",
                "url": f"https://pbs.twimg.com/media/ABC{index}?name=orig",
                "width": 1000,
                "height": 800,
                "altText": "artwork",
            }
        )
    return {
        "id": post_id,
        "url": f"https://x.com/{handle}/status/{post_id}",
        "text": text,
        # The wire's own date format, per the live capture.
        "created_at": "Wed Dec 16 10:00:00 +0000 2026",
        "author": {
            "id": author_id,
            "screen_name": handle,
            "name": "MermaidLover",
        },
        "media": media,
    }


def _page_payload(rows: list[dict], bottom: str | None = "cursor-2") -> dict:
    return {
        "code": 200,
        "results": rows,
        "cursor": {"top": "cursor-top", "bottom": bottom},
    }


def _client(handler) -> FxTwitterClient:
    return FxTwitterClient(
        client=httpx.Client(
            transport=httpx.MockTransport(handler),
            base_url="https://api.fxtwitter.com",
        )
    )


def _seed_account(database: CatalogDatabase) -> int:
    connection = database.connection
    platform_id = int(
        connection.execute("SELECT platform_id FROM platforms WHERE platform_key = 'x'").fetchone()[
            0
        ]
    )
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, canonical_url,
                                 first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?, ?)""",
        (platform_id, NATIVE_ID, f"https://x.com/{HANDLE}", NOW, NOW),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def _timeline_handler(
    pages: list[dict], requests: list[httpx.Request], *, statuses: list[int] | None = None
):
    """Serve the given page payloads in order; ``statuses`` overrides the
    HTTP status code per page (the FxTwitter backend also signals backend
    misses in the JSON body).  Each handler counts its OWN calls and
    appends to the shared request log, so two handlers can share one
    log across two invocations."""

    served = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal served
        requests.append(request)
        index = served
        served += 1
        if statuses is not None:
            code = statuses[index]
            body = pages[index] if index < len(pages) else {"code": 404, "results": []}
        else:
            code = 200
            body = pages[index]
        return httpx.Response(code, json=body)

    return handle


def test_wire_request_path_params_and_author_verification(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    page = _page_payload([_status_row("10"), _status_row("11", photos=2)], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page], requests)) as client,
    ):
        with database.transaction():
            _seed_account(database)
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)

        request = requests[0]
        assert request.url.path == f"/2/profile/id:{NATIVE_ID}/statuses"
        assert dict(request.url.params) == {"count": "20"}
        assert result["posts_new"] == 2
        assert result["posts_existing"] == 0
        assert result["media_new"] == 3
        assert result["reposts_skipped"] == 0
        assert result["stopped_reason"] == "end_of_timeline"
        # Remote-run ledger: one list_account_posts run, complete, with raw.
        connection = database.connection
        run = connection.execute(
            "SELECT operation, status FROM remote_runs ORDER BY remote_run_id DESC LIMIT 1"
        ).fetchone()
        assert tuple(run) == ("list_account_posts", "complete")
        raw = connection.execute(
            """SELECT object_kind, native_id FROM raw_observations
                ORDER BY raw_observation_id DESC LIMIT 1"""
        ).fetchone()
        # The page raw is account-scoped (a page of statuses, not one
        # post): account kind, no single post native id.
        assert raw is not None and str(raw[0]) == "account"
        assert raw[1] is None


def test_reposts_of_foreign_authors_are_skipped_and_counted(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    own = _status_row("10")
    foreign = _status_row("11", author_id="999", handle="SomeoneElse")
    page = _page_payload([own, foreign])
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page], requests)) as client,
    ):
        with database.transaction():
            _seed_account(database)
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)

        assert result["posts_new"] == 1
        assert result["reposts_skipped"] == 1
        connection = database.connection
        native_ids = {str(row[0]) for row in connection.execute("SELECT native_post_id FROM posts")}
        assert native_ids == {"10"}


def test_backend_404_is_a_tombstone_never_an_absence_verdict(
    tmp_path: Path,
) -> None:
    requests: list[httpx.Request] = []
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(
            _timeline_handler(
                [{"code": 404, "results": [], "cursor": None}],
                requests,
                statuses=[404],
            )
        ) as client,
    ):
        with database.transaction():
            _seed_account(database)
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=2)

        assert result["stopped_reason"] == "tombstone:timeline_not_found"
        assert result["posts_new"] == 0
        connection = database.connection
        run = connection.execute(
            "SELECT operation, status, termination_outcome FROM remote_runs"
            " ORDER BY remote_run_id DESC LIMIT 1"
        ).fetchone()
        assert tuple(run) == ("list_account_posts", "failed", "unavailable")


def test_transient_backend_failure_is_retryable(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(
            _timeline_handler(
                [{"code": 500, "results": [], "cursor": None}] * 4,
                requests,
                statuses=[500] * 4,
            )
        ) as client,
    ):
        with database.transaction():
            _seed_account(database)
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=2)

        assert result["stopped_reason"] == "provider_error"
        connection = database.connection
        run = connection.execute(
            "SELECT termination_outcome FROM remote_runs ORDER BY remote_run_id DESC LIMIT 1"
        ).fetchone()
        assert str(run[0]) == "transient_provider"
        # The ledger records every retried attempt, not one logical fetch.
        attempt_rows = connection.execute(
            "SELECT COUNT(*) FROM remote_requests WHERE remote_run_id ="
            " (SELECT MAX(remote_run_id) FROM remote_runs)"
        ).fetchone()[0]
        assert attempt_rows == 4


def test_pages_follow_the_cursor_until_the_end(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    page_one = _page_payload([_status_row("10")], bottom="cursor-2")
    page_two = _page_payload([_status_row("11")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page_one, page_two], requests)) as client,
    ):
        with database.transaction():
            _seed_account(database)
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=3)

    assert len(requests) == 2
    assert dict(requests[1].url.params)["cursor"] == "cursor-2"
    assert result["pages"] == 2
    assert result["stopped_reason"] == "end_of_timeline"
    assert result["posts_new"] == 2


def test_page_budget_stops_the_pass(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    page = _page_payload([_status_row("10")], bottom="cursor-2")
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page, page], requests)) as client,
    ):
        with database.transaction():
            _seed_account(database)
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)

    assert len(requests) == 1
    assert result["stopped_reason"] == "pages"


def test_reinvocation_upserts_idempotently_and_has_no_identity_side_effects(
    tmp_path: Path,
) -> None:
    page = _page_payload([_status_row("10"), _status_row("11")])
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page, page], [])) as client,
    ):
        with database.transaction():
            _seed_account(database)
        first = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)
        again = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)

        connection = database.connection
        identities = connection.execute("SELECT COUNT(*) FROM identity_accounts").fetchone()[0]
        memberships = connection.execute(
            "SELECT COUNT(*) FROM identity_attribution_entities"
        ).fetchone()[0]
        candidates = connection.execute(
            "SELECT COUNT(*) FROM attribution_match_candidates"
        ).fetchone()[0]
        assert first["posts_new"] == 2
        assert again["posts_existing"] == 2
        assert again["posts_new"] == 0
        # One post row per status, one author participant, one occurrence
        # per photo — the second pass added nothing.
        assert connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM post_participants").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM media_occurrences").fetchone()[0] == 2
        # No identity state moved.
        assert identities == 0
        assert memberships == 0
        assert candidates == 0


def test_unknown_account_fails_closed_before_any_request(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def fail(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("network contacted for an unmaterialized account")

    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(fail) as client,
        pytest.raises(ValueError, match="no x account with native id"),
    ):
        ingest_account_timeline(database, client, "123", max_pages=1)
    assert requests == []


def test_status_rows_normalize_the_catalog_shapes(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    row = _status_row("10", text="finished piece", photos=1)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([_page_payload([row])], requests)) as client,
    ):
        with database.transaction():
            _seed_account(database)
        ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)
        connection = database.connection
        post = connection.execute(
            "SELECT native_post_id, canonical_url, text_content FROM posts"
        ).fetchone()
        assert tuple(post) == (
            "10",
            f"https://x.com/{HANDLE}/status/10",
            "finished piece",
        )
        occurrence = connection.execute(
            "SELECT media_type, remote_url, width, height FROM media_occurrences"
        ).fetchone()
        assert tuple(occurrence) == (
            "photo",
            "https://pbs.twimg.com/media/ABC0?name=orig",
            1000,
            800,
        )


def test_foreign_only_page_continues_when_cursor_exists(tmp_path: Path) -> None:
    """A page whose rows are ALL foreign (a reposts-only page) is not
    exhaustion: the walk continues through the continuation cursor to the
    next page's own-author rows."""
    requests: list[httpx.Request] = []
    foreign_page = _page_payload(
        [_status_row("90", author_id="999", handle="Reposted")], bottom="cursor-2"
    )
    own_page = _page_payload([_status_row("10")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([foreign_page, own_page], requests)) as client,
    ):
        with database.transaction():
            _seed_account(database)
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=2)

        assert len(requests) == 2
        assert dict(requests[1].url.params)["cursor"] == "cursor-2"
        assert result["pages"] == 2
        assert result["posts_new"] == 1
        assert result["reposts_skipped"] == 1
        assert result["stopped_reason"] == "end_of_timeline"


def test_cursor_checkpoint_resumes_mid_walk(tmp_path: Path) -> None:
    """A bounded invocation stopped mid-timeline saves its continuation;
    the next invocation continues from that page instead of restarting at
    the first."""
    requests: list[httpx.Request] = []
    page_one = _page_payload([_status_row("10")], bottom="cursor-2")
    page_two = _page_payload([_status_row("11")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page_one], requests)) as first_client,
        _client(_timeline_handler([page_two], requests)) as second_client,
    ):
        with database.transaction():
            _seed_account(database)
        first = ingest_account_timeline(database, first_client, NATIVE_ID, max_pages=1)
        assert first["stopped_reason"] == "pages"
        connection = database.connection
        checkpoint = connection.execute(
            "SELECT continuation_json FROM remote_checkpoints"
        ).fetchone()
        assert checkpoint is not None and "cursor-2" in str(checkpoint[0])

        second = ingest_account_timeline(database, second_client, NATIVE_ID, max_pages=1)
        # The resumed invocation's first request continues at the saved
        # cursor, never at the top of the timeline.
        assert dict(requests[1].url.params)["cursor"] == "cursor-2"
        assert second["mode"] == "resumed_cursor"
        assert second["posts_new"] == 1
        assert second["stopped_reason"] == "end_of_timeline"


def test_exhausted_timeline_runs_incrementally_with_since(tmp_path: Path) -> None:
    """After a full walk, later invocations enumerate incrementally: only
    posts newer than the newest ingested one (the endpoint's ``since``
    parameter), answered 204 when nothing is newer."""
    requests: list[httpx.Request] = []
    full_page = _page_payload([_status_row("10")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([full_page], requests)) as first_client,
        _client(
            _timeline_handler(
                [{"code": 204, "results": [], "cursor": None}],
                requests,
                statuses=[204],
            )
        ) as second_client,
    ):
        with database.transaction():
            _seed_account(database)
        first = ingest_account_timeline(database, first_client, NATIVE_ID, max_pages=1)
        assert first["stopped_reason"] == "end_of_timeline"

        second = ingest_account_timeline(database, second_client, NATIVE_ID, max_pages=1)
        assert second["mode"] == "incremental"
        assert "since" in dict(requests[1].url.params)
        assert second["posts_new"] == 0
        assert second["stopped_reason"] == "end_of_timeline"


def test_occurrences_converge_with_prior_channel_rows(tmp_path: Path) -> None:
    """A post that already reached the catalog through another channel
    (the bookmark import) keeps its existing occurrence: the timeline
    representation converges on the prior row instead of duplicating it."""
    requests: list[httpx.Request] = []
    row = _status_row("10", photos=1)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([_page_payload([row])], requests)) as client,
    ):
        connection = database.connection
        with database.transaction():
            _seed_account(database)
            platform_id = int(
                connection.execute(
                    "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
                ).fetchone()[0]
            )
            cursor = connection.execute(
                """INSERT INTO posts (post_id, platform_id, native_post_id,
                                       first_seen_at, last_seen_at)
                   VALUES (1, ?, '10', ?, ?)""",
                (platform_id, NOW, NOW),
            )
            assert cursor.lastrowid is not None
            connection.execute(
                """INSERT INTO media_occurrences (
                       post_id, source_key, media_index, media_type, remote_url,
                       availability, observed_at)
                   VALUES (1, 'xarchive:0', 0, 'photo',
                           'https://pbs.twimg.com/media/PRIOR?name=orig',
                           'available', ?)""",
                (NOW,),
            )

        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)

        assert result["posts_existing"] == 1
        assert result["media_converged"] == 1
        assert result["media_new"] == 0
        occurrences = connection.execute(
            "SELECT COUNT(*) FROM media_occurrences WHERE post_id = 1"
        ).fetchone()[0]
        assert occurrences == 1


def test_photo_media_types_are_harvestable(tmp_path: Path) -> None:
    """The X vocabulary (photo, animated_gif) participates in harvest
    selection alongside image/* spellings — regression pin for the shared
    image predicate."""
    from media_catalog.acquisition.interleaved import _IMAGE_MEDIA_SQL

    assert "'photo'" in _IMAGE_MEDIA_SQL
    assert "'animated_gif'" in _IMAGE_MEDIA_SQL
    assert "LIKE 'image%'" in _IMAGE_MEDIA_SQL


def _rettiwt_payload(rows: list[dict], next_cursor: str | None = "DAAA") -> dict:
    return {"list": rows, "next": next_cursor}


def _rettiwt_row(
    post_id: str,
    *,
    author_id: str = NATIVE_ID,
    handle: str = HANDLE,
    photos: int = 1,
) -> dict:
    media = [
        {"id": f"m{index}", "type": "PHOTO", "url": f"https://pbs.twimg.com/media/R{index}.jpg"}
        for index in range(photos)
    ]
    return {
        "id": post_id,
        "url": f"https://x.com/{handle}/status/{post_id}",
        "fullText": "a drawing",
        # rettiwt's measured wire shape: ISO-8601 createdAt.
        "createdAt": "2026-12-15T22:59:07.000Z",
        "tweetBy": {"id": author_id, "userName": handle, "fullName": "MermaidLover"},
        "media": media,
    }


def _rettiwt_client(payloads: list[str | dict], commands: list[list[str]]) -> Any:
    from media_catalog.remote_sync.rettiwt import RettiwtGuestClient

    def runner(command: list[str]) -> str:
        commands.append(command)
        value = payloads[len(commands) - 1]
        return value if isinstance(value, str) else json.dumps(value)

    return RettiwtGuestClient(runner=runner)


def test_rettiwt_timeline_normalizes_to_the_shared_page() -> None:
    """The measured rettiwt wire shape (list/next, tweetBy, ISO
    createdAt, top-level PHOTO media) normalizes to the same
    TimelinePage both providers share."""

    commands: list[list[str]] = []
    client = _rettiwt_client([_rettiwt_payload([_rettiwt_row("10", photos=2)])], commands)
    page = client.fetch_statuses(NATIVE_ID, count=5, expected_author_id=NATIVE_ID)

    assert len(page.posts) == 1
    post = page.posts[0]
    assert (post.post_id, post.author_id, post.author_handle) == ("10", NATIVE_ID, HANDLE)
    assert post.created_at == "2026-12-15T22:59:07.000Z"
    assert [image.source_url for image in post.images] == [
        "https://pbs.twimg.com/media/R0.jpg",
        "https://pbs.twimg.com/media/R1.jpg",
    ]
    assert page.cursor_bottom == "DAAA"
    assert page.foreign_author_rows == 0
    # The CLI takes the bare rest id, no id: prefix; count is positional.
    assert commands[0][2:5] == ["user", "timeline", NATIVE_ID]
    assert commands[0][5] == "5"


def test_rettiwt_foreign_rows_are_skipped_and_counted() -> None:

    client = _rettiwt_client(
        [
            _rettiwt_payload(
                [
                    _rettiwt_row("90", author_id="999", handle="Reposted"),
                    _rettiwt_row("10"),
                ]
            )
        ],
        [],
    )
    page = client.fetch_statuses(NATIVE_ID, expected_author_id=NATIVE_ID)

    assert [post.post_id for post in page.posts] == ["10"]
    assert page.foreign_author_rows == 1


def test_rettiwt_ingests_through_the_shared_pass(tmp_path: Path) -> None:
    """A rettiwt-sourced page runs through the same ingest path: posts
    materialize with ISO created_at, and the ledger records the rettiwt
    identity, not fxtwitter's."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_account(database)
        client = _rettiwt_client([_rettiwt_payload([_rettiwt_row("10")], next_cursor=None)], [])
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)

        assert result["posts_new"] == 1
        assert result["stopped_reason"] == "end_of_timeline"
        connection = database.connection
        created_at = connection.execute("SELECT created_at FROM posts").fetchone()[0]
        assert str(created_at).startswith("2026-12-15T22:59:07")
        raw = connection.execute(
            "SELECT adapter_version, schema_version FROM raw_observations"
            " ORDER BY raw_observation_id DESC LIMIT 1"
        ).fetchone()
        assert tuple(raw) == ("rettiwt-guest-v1", "rettiwt-user-timeline-v1")


def test_rettiwt_empty_guest_page_reads_as_end_of_timeline(tmp_path: Path) -> None:
    """The measured guest limitation (an account the guest credential
    does not serve answers an empty list) is an honest end-of-timeline for
    THIS pass, never a tombstone and never an absence-of-works verdict."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_account(database)
        client = _rettiwt_client([_rettiwt_payload([], next_cursor="")], [])
        result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)

        assert result["stopped_reason"] == "end_of_timeline"
        assert result["posts_new"] == 0
        connection = database.connection
        run = connection.execute(
            "SELECT status FROM remote_runs ORDER BY remote_run_id DESC LIMIT 1"
        ).fetchone()
        assert str(run[0]) == "complete"


def test_rettiwt_non_json_failure_is_retryable_not_tombstone(tmp_path: Path) -> None:
    """The guest CLI's silent ``undefined`` failure is a retryable
    ProviderError (the module's honesty rules), never a tombstone."""
    import pytest as _pytest

    from media_catalog.remote_sync.rettiwt import RettiwtGuestClient

    with _pytest.raises(Exception, match="did not return JSON"):
        RettiwtGuestClient(runner=lambda command: "undefined\n").fetch_statuses(NATIVE_ID)


def test_post_budget_interruption_preserves_the_pages_unprocessed_rows(
    tmp_path: Path,
) -> None:
    """(work order 2026-12-20) A post budget that stops a page mid-way
    re-anchors the checkpoint to the cursor that FETCHED the page, so the
    page's unprocessed rows survive the stop: the resumed walk refetches
    the page (idempotent upserts re-cover the processed rows) and the
    unprocessed tail then lands.  Saving the page's cursor_bottom instead
    would strand those rows forever."""
    requests: list[httpx.Request] = []
    page_one = _page_payload(
        [_status_row("10"), _status_row("11"), _status_row("12")], bottom="cursor-2"
    )
    page_two = _page_payload([_status_row("20")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page_one], requests)) as first_client,
        _client(_timeline_handler([page_one, page_two], requests)) as second_client,
    ):
        with database.transaction():
            _seed_account(database)
        first = ingest_account_timeline(database, first_client, NATIVE_ID, max_pages=2, max_posts=2)
        assert first["stopped_reason"] == "posts"
        assert first["posts_new"] == 2
        connection = database.connection
        checkpoint = connection.execute(
            "SELECT continuation_json FROM remote_checkpoints"
            " ORDER BY remote_checkpoint_id DESC LIMIT 1"
        ).fetchone()
        state = json.loads(str(checkpoint[0]))
        # Re-anchored to THIS page's fetch cursor — the first page's
        # fetch cursor is null, not cursor-2: the page is refetched whole,
        # its unprocessed rows never skipped.
        assert state == {"provider": "fxtwitter", "cursor": None}

        boundary = len(requests)
        second = ingest_account_timeline(database, second_client, NATIVE_ID, max_pages=3)
        # The resumed walk refetches page one from the top (no cursor
        # param) — the interrupted page's rows are never skipped.
        resumed_request = requests[boundary]
        assert "cursor" not in dict(resumed_request.url.params)
        assert second["posts_existing"] == 2
        assert second["posts_new"] == 2
        assert second["stopped_reason"] == "end_of_timeline"
        native_ids = {str(row[0]) for row in connection.execute("SELECT native_post_id FROM posts")}
        assert native_ids == {"10", "11", "12", "20"}


def test_interrupted_final_page_is_never_marked_exhausted(tmp_path: Path) -> None:
    """(work order 2026-12-20) Exhaustion is only marked when a fully
    processed page carries no continuation cursor.  A post budget that
    stops the LAST page mid-way must not mark it — incremental ``since``
    mode would otherwise skip the unprocessed older rows forever.  Only
    after the page is fully walked does the marker land and since mode
    activate."""
    requests: list[httpx.Request] = []
    page = _page_payload([_status_row("10"), _status_row("11")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page, page, page], requests)) as client,
    ):
        with database.transaction():
            _seed_account(database)
        first = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1, max_posts=1)
        assert first["stopped_reason"] == "posts"
        connection = database.connection
        state = json.loads(
            str(
                connection.execute(
                    "SELECT continuation_json FROM remote_checkpoints"
                    " ORDER BY remote_checkpoint_id DESC LIMIT 1"
                ).fetchone()[0]
            )
        )
        assert state == {"provider": "fxtwitter", "cursor": None}
        assert "exhausted" not in state

        # The interrupted final page did NOT poison since mode: the second
        # walk refetches from the top (fresh), landing the missed row.
        second = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)
        assert second["mode"] == "fresh"
        assert second["posts_new"] == 1
        assert second["stopped_reason"] == "end_of_timeline"

        # Now the walk truly reached the end: since mode activates.
        third = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)
        assert third["mode"] == "incremental"
        assert "since" in third


def test_checkpoints_are_namespaced_by_provider(tmp_path: Path) -> None:
    """(work order 2026-12-20) FxTwitter and rettiwt cursors are
    provider-specific and incompatible: a walk begun under one never
    resumes under the other, and interleaved walks keep independent
    states — an alternating schedule must not shadow either provider's
    own continuation into permanent fresh walks."""
    requests: list[httpx.Request] = []
    commands: list[list[str]] = []
    page_one = _page_payload([_status_row("10")], bottom="cursor-2")
    page_two = _page_payload([_status_row("21")], bottom=None)
    rettiwt_client = _rettiwt_client(
        [_rettiwt_payload([_rettiwt_row("11")], next_cursor=None)], commands
    )
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page_one], requests)) as first_client,
        _client(_timeline_handler([page_two], requests)) as second_client,
    ):
        with database.transaction():
            _seed_account(database)
        first = ingest_account_timeline(database, first_client, NATIVE_ID, max_pages=1)
        assert first["stopped_reason"] == "pages"  # fxtwitter cursor checkpoint saved

        # rettiwt never resumes the fxtwitter cursor: its command carries
        # no cursor argument (fresh walk), and its own exhaustion is its
        # own state, namespaced apart.
        rettiwt = ingest_account_timeline(database, rettiwt_client, NATIVE_ID, max_pages=1)
        assert rettiwt["mode"] == "fresh"
        assert len(commands) == 1
        assert commands[0][-1] != "cursor-2"
        assert rettiwt["stopped_reason"] == "end_of_timeline"

        # The interleaved rettiwt walk did not shadow fxtwitter's own
        # continuation: the fxtwitter invocation resumes at ITS cursor.
        second = ingest_account_timeline(database, second_client, NATIVE_ID, max_pages=1)
        assert second["mode"] == "resumed_cursor"
        assert dict(requests[-1].url.params)["cursor"] == "cursor-2"
        assert second["posts_new"] == 1
        assert second["stopped_reason"] == "end_of_timeline"


def test_legacy_checkpoint_without_provider_namespace_is_not_resumed(
    tmp_path: Path,
) -> None:
    """Pre-namespace checkpoints carry no provider key: their channel is
    unknowable, so they never resume — the fresh walk is idempotent and
    re-anchors the state under the current provider."""
    requests: list[httpx.Request] = []
    page_one = _page_payload([_status_row("10")], bottom="cursor-2")
    page_two = _page_payload([_status_row("21")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(_timeline_handler([page_one], requests)) as first_client,
        _client(_timeline_handler([page_one, page_two], requests)) as second_client,
    ):
        with database.transaction():
            _seed_account(database)
        first = ingest_account_timeline(database, first_client, NATIVE_ID, max_pages=1)
        assert first["stopped_reason"] == "pages"
        connection = database.connection
        connection.execute(
            "UPDATE remote_checkpoints"
            " SET continuation_json = json_remove(continuation_json, '$.provider')"
        )
        connection.commit()

        second = ingest_account_timeline(database, second_client, NATIVE_ID, max_pages=1)
        assert second["mode"] == "fresh"
        assert "cursor" not in dict(requests[-1].url.params)
        assert second["posts_existing"] == 1
        assert second["stopped_reason"] == "pages"


def test_repeated_post_budget_calls_advance_through_the_interrupted_page(
    tmp_path: Path,
) -> None:
    """(operator check 2026-12-21) A post budget below the page size must
    still traverse the interrupted page across repeated invocations: a
    resumed call re-fetches the page and its already-materialized rows are
    idempotent re-covers, NOT budget consumption — only newly ingested
    posts count.  Otherwise every call would re-process the same first row
    and the walk would never pass it."""
    requests: list[httpx.Request] = []
    page_one = _page_payload(
        [_status_row("10"), _status_row("11"), _status_row("12")], bottom="cursor-2"
    )
    page_two = _page_payload([_status_row("20")], bottom=None)
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        _client(
            _timeline_handler(
                [page_one, page_one, page_one, page_two, _page_payload([], bottom=None)],
                requests,
            )
        ) as client,
    ):
        with database.transaction():
            _seed_account(database)

        # Four calls of max_posts=1 each ingest exactly one NEW post; the
        # walk advances through the interrupted page and then reaches the
        # timeline's end.
        seen: list[set[str]] = []
        for expected_new in (1, 1, 1, 1):
            result = ingest_account_timeline(database, client, NATIVE_ID, max_pages=3, max_posts=1)
            assert result["posts_new"] == expected_new
            connection = database.connection
            seen.append(
                {str(row[0]) for row in connection.execute("SELECT native_post_id FROM posts")}
            )
        assert seen == [
            {"10"},
            {"10", "11"},
            {"10", "11", "12"},
            {"10", "11", "12", "20"},
        ]
        final = ingest_account_timeline(database, client, NATIVE_ID, max_pages=1)
        assert final["stopped_reason"] == "end_of_timeline"
        assert final["mode"] == "incremental"
