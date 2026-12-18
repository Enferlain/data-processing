"""X account timeline ingestion through FxTwitter statuses (openspec change
add-x-timeline-ingestion).

Pins the channel contract: the wire request's path and pagination, per-page
author verification against the account's stable id, repost skipping, the
honest 404-tombstone vs retryable-5xx classification, idempotent
re-invocation, budgets, and the no-identity-side-effects guarantee.
"""

from __future__ import annotations

from pathlib import Path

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
        "created_at": "2026-12-16T10:00:00.000Z",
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
    misses in the JSON body)."""

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        index = len(requests) - 1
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
