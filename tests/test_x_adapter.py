"""Tests for XAdapter (FxTwitter single-post adapter) and FETCHABLE_PLATFORMS wiring."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from media_catalog.adapters.contracts import (
    AdapterFailure,
    AdapterOperation,
    AdapterOutcome,
    AdapterRequest,
    ResponseEnvelope,
)
from media_catalog.adapters.factory import adapter_construction
from media_catalog.adapters.x import ADAPTER_VERSION, SCHEMA_VERSION, XAdapter
from media_catalog.database import CatalogDatabase
from media_catalog.link_resolution import FETCHABLE_PLATFORMS, resolve_link
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.remote_sync.persistence import NormalizedPageWriter


def _sample_status_payload(post_id: str = "1607560497536307200") -> dict[str, object]:
    return {
        "code": 200,
        "message": "OK",
        "tweet": {
            "id": post_id,
            "url": f"https://x.com/artist/status/{post_id}",
            "text": "Sample artwork post",
            "created_at": "Wed Dec 16 07:09:24 +0000 2026",
            "author": {
                "id": "424242",
                "screen_name": "artist",
                "name": "Artist Name",
                "description": "hello",
                "url": "https://x.com/artist",
                "website": {"url": "https://www.pixiv.net/users/12345"},
                "followers": 100,
                "following": 10,
                "avatar_url": "https://pbs.twimg.com/avatar.jpg",
                "banner_url": "https://pbs.twimg.com/banner.jpg",
                "raw_description": {
                    "text": "hello https://example.com/portfolio",
                    "facets": [
                        {
                            "type": "url",
                            "original": "https://t.co/abc",
                            "replacement": "https://example.com/portfolio",
                        }
                    ],
                },
            },
            "media": {
                "photos": [
                    {
                        "url": "https://pbs.twimg.com/media/abc.jpg?name=orig",
                        "width": 1200,
                        "height": 800,
                        "altText": "alt text",
                    }
                ]
            },
        },
    }


def test_x_in_fetchable_platforms_and_factory() -> None:
    assert "x" in FETCHABLE_PLATFORMS
    resolved = resolve_link("https://x.com/artist/status/1607560497536307200")
    assert resolved.platform == "x"
    assert resolved.operation is AdapterOperation.FETCH_POST
    builder, min_interval = adapter_construction("x")
    assert min_interval == 1.0
    with httpx.Client() as client:
        adapter = builder(client)
        assert isinstance(adapter, XAdapter)


def test_x_adapter_single_attempt_bare_client_and_roundtrip(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(
            200,
            headers={"content-type": "application/json", "x-rate-limit": "100"},
            content=json.dumps(_sample_status_payload()).encode("utf-8"),
        )

    transport = httpx.MockTransport(handler)
    # Bare client with NO base_url must work cleanly.
    with httpx.Client(transport=transport) as client:
        adapter = XAdapter(client=client, clock=lambda: "2026-12-23T12:00:00Z")
        envelope = adapter.fetch(
            AdapterRequest(operation=AdapterOperation.FETCH_POST, target="1607560497536307200")
        )
        assert len(calls) == 1
        assert calls[0] == "https://api.fxtwitter.com/2/status/1607560497536307200"
        assert envelope.request_target == "post:1607560497536307200"
        assert envelope.schema_version == SCHEMA_VERSION
        assert envelope.adapter_version == ADAPTER_VERSION
        page = adapter.normalize(envelope)

    types = [item.object_kind for item in page.items]
    assert types == ["post", "account", "post_participant", "media_occurrence"]
    post_item = page.items[0]
    assert post_item.data["created_at"] == "2026-12-16T07:09:24Z"
    acct_item = page.items[1]
    assert acct_item.native_id == "424242"
    assert len(acct_item.data["external_links"]) == 2

    from media_catalog.records import RawRecord

    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db, db.transaction():
        writer = CatalogWriter(db)
        raw_id = writer.store_raw(
            RawRecord(
                payload=b"{}",
                media_type="application/json",
                object_kind="post",
                native_id="1607560497536307200",
                observed_at="2026-12-23T12:00:00Z",
                platform="x",
                adapter_version=ADAPTER_VERSION,
                schema_version=SCHEMA_VERSION,
            )
        )
        count = NormalizedPageWriter(writer).write(
            page,
            observed_at="2026-12-23T12:00:00Z",
            raw_observation_id=raw_id,
            adapter_version=ADAPTER_VERSION,
        )
        assert count == 4
        checks = db.connection.execute(
            "SELECT location_kind, check_method, status FROM location_checks"
        ).fetchall()
        assert len(checks) == 1
        assert (checks[0][0], checks[0][1], checks[0][2]) == (
            "remote_direct",
            "api_refresh",
            "available",
        )


@pytest.mark.parametrize(
    ("status_code", "body", "expected_outcome"),
    [
        (404, {"code": 404, "message": "NOT_FOUND"}, AdapterOutcome.UNAVAILABLE),
        (401, {"code": 401, "message": "PRIVATE_TWEET"}, AdapterOutcome.UNAVAILABLE),
        (500, {"code": 500, "message": "ERR"}, AdapterOutcome.TRANSIENT_PROVIDER),
    ],
)
def test_x_adapter_tombstones_and_no_double_retry(
    status_code: int, body: dict[str, object], expected_outcome: AdapterOutcome
) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, content=json.dumps(body).encode("utf-8"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        adapter = XAdapter(client=client, clock=lambda: "2026-12-23T12:00:00Z")
        envelope = adapter.fetch(
            AdapterRequest(operation=AdapterOperation.FETCH_POST, target="1607560497536307200")
        )
        # Single unretried attempt so RequestGate owns retries and raw envelope retention.
        assert calls == 1
        assert envelope.status_code == status_code
        with pytest.raises(AdapterFailure) as exc:
            adapter.normalize(envelope)
        assert exc.value.outcome is expected_outcome


def test_x_adapter_rejects_mismatched_post_id() -> None:
    with httpx.Client() as client:
        adapter = XAdapter(client=client, clock=lambda: "2026-12-23T12:00:00Z")
        envelope = ResponseEnvelope(
            provider="x",
            instance="x",
            operation=AdapterOperation.FETCH_POST,
            request_identity="x:fetch_post:999999",
            status_code=200,
            headers={"content-type": "application/json"},
            payload=json.dumps(_sample_status_payload("1607560497536307200")).encode("utf-8"),
            observed_at="2026-12-23T12:00:00Z",
            adapter_version=ADAPTER_VERSION,
            schema_version=SCHEMA_VERSION,
            request_target="post:999999",
        )
        with pytest.raises(AdapterFailure, match="different post id"):
            adapter.normalize(envelope)
