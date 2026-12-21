from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from media_catalog.adapters import (
    AdapterFailure,
    AdapterOperation,
    AdapterOutcome,
    AdapterRequest,
    Continuation,
    ResponseEnvelope,
)
from media_catalog.adapters.contracts import (
    LookupQueryMaterial,
    LookupRequest,
    LookupStrategy,
)
from media_catalog.adapters.fixtures import load_fixture_suite
from media_catalog.adapters.sankaku import (
    ADAPTER_VERSION,
    API_SCHEMA_VERSION,
    CONTINUATION_VERSION,
    SANKAKU,
    SANKAKU_INSTANCES,
    SankakuAdapter,
    SankakuCredentials,
    SankakuInstance,
)

FIXTURES = Path(__file__).parent / "fixtures" / "metadata_adapters"
SUITE = load_fixture_suite(FIXTURES / "sankaku.json")
POST_CASE = next(case for case in SUITE.cases if case.name == "post_wvaemE6YDaz")
LISTING_CASE = next(case for case in SUITE.cases if case.name == "keyset_rating_g_first_page")
LOOKUP_SUITE = load_fixture_suite(FIXTURES / "sankaku_lookup.json")
MD5_HIT_CASE = next(case for case in LOOKUP_SUITE.cases if case.name == "md5_lookup_hit")
MD5_MISS_CASE = next(case for case in LOOKUP_SUITE.cases if case.name == "md5_lookup_miss")
ARTIST_SUITE = load_fixture_suite(FIXTURES / "sankaku_artists.json")
ARTIST_CASE = next(case for case in ARTIST_SUITE.cases if case.name == "artist_butterchalk")
HIT_MD5 = "7ac3fd7a5f668f44a3df7accb7d6572e"
NOW = "2026-10-29T00:00:00Z"
NEXT_CURSOR = json.loads(LISTING_CASE.response.payload)["meta"]["next"]

SENTINEL_LOGIN = "sentinel-login"
SENTINEL_PASSWORD = "sentinel-password"
SENTINEL_TOKEN = "sentinel-access-token-value"
CREDENTIALS = SankakuCredentials(SENTINEL_LOGIN, SENTINEL_PASSWORD)


def _token_response(token: str = SENTINEL_TOKEN, success: bool = True) -> httpx.Response:
    return httpx.Response(
        200,
        json={"success": success, "access_token": token if success else None},
    )


def _adapter(handler) -> SankakuAdapter:
    return SankakuAdapter(
        client=httpx.Client(transport=httpx.MockTransport(handler)), credentials=CREDENTIALS
    )


def test_instance_policy_and_registry() -> None:
    assert set(SANKAKU_INSTANCES) == {"sankaku"}
    assert SANKAKU.platform_key == "sankaku"
    with pytest.raises(ValueError, match="platform key"):
        SankakuInstance(platform_key="other")
    with pytest.raises(ValueError, match="canonical HTTPS"):
        SankakuInstance(base_url="http://sankakuapi.com")
    with pytest.raises(ValueError, match="minimum interval"):
        SankakuInstance(minimum_interval_seconds=0.5)
    with pytest.raises(ValueError, match="page size"):
        SankakuInstance(page_size=0)


def test_credentials_resolve_externally_and_stay_secret() -> None:
    for environ in ({}, {SANKAKU.login_env: "user"}):
        with pytest.raises(ValueError, match="configure both"):
            SankakuCredentials.from_environment(SANKAKU, environ)
    resolved = SankakuCredentials.from_environment(
        SANKAKU, {SANKAKU.login_env: "user", SANKAKU.password_env: "secret-value"}
    )
    assert resolved.secret_values() == ("user", "secret-value")
    assert "secret-value" not in repr(resolved)


def test_token_exchange_and_authorized_wire_request() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/auth/token":
            return _token_response()
        return httpx.Response(
            200,
            stream=httpx.ByteStream(POST_CASE.response.payload),
            headers={"content-type": "application/json"},
        )

    adapter = _adapter(handler)
    envelope = adapter.fetch(
        AdapterRequest(operation=AdapterOperation.FETCH_POST, target="wvaemE6YDaz")
    )
    token_call, data_call = requests[0], requests[1]
    assert token_call.url.host == "sankakuapi.com"
    assert json.loads(token_call.content) == {
        "login": SENTINEL_LOGIN,
        "password": SENTINEL_PASSWORD,
    }
    assert data_call.headers.get("Authorization") == f"Bearer {SENTINEL_TOKEN}"
    assert dict(data_call.url.params)["tags"] == "id_range:wvaemE6YDaz"
    # The bearer token never enters identities, targets, URLs, or the envelope.
    assert SENTINEL_TOKEN not in envelope.request_identity
    assert envelope.request_target == "post:wvaemE6YDaz"
    assert envelope.schema_version == API_SCHEMA_VERSION
    assert envelope.adapter_version == ADAPTER_VERSION
    assert adapter.normalize(envelope).items


def test_invalid_token_reexchanges_once() -> None:
    exchanges: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/token":
            exchanges.append(1)
            return _token_response()
        authorization = request.headers.get("Authorization", "")
        if "stale" in authorization:
            return httpx.Response(401)
        return httpx.Response(
            200,
            stream=httpx.ByteStream(POST_CASE.response.payload),
            headers={"content-type": "application/json"},
        )

    adapter = SankakuAdapter(
        client=httpx.Client(transport=httpx.MockTransport(handler)), credentials=CREDENTIALS
    )
    adapter._token = "stale-token"
    envelope = adapter.fetch(
        AdapterRequest(operation=AdapterOperation.FETCH_POST, target="wvaemE6YDaz")
    )
    assert len(exchanges) == 1  # exactly one re-exchange
    assert envelope.status_code == 200
    assert adapter.normalize(envelope).items


def test_refused_token_exchange_fails_before_data_requests() -> None:
    data_calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/token":
            return httpx.Response(401, json={"success": False})
        data_calls.append(request)
        return httpx.Response(200)

    adapter = _adapter(handler)
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.fetch(AdapterRequest(operation=AdapterOperation.FETCH_POST, target="wvaemE6YDaz"))
    assert exc_info.value.outcome == AdapterOutcome.AUTHENTICATION_REQUIRED
    assert data_calls == []


def test_listing_wire_request_and_cursor_round_trip() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/auth/token":
            return _token_response()
        return httpx.Response(
            200,
            stream=httpx.ByteStream(LISTING_CASE.response.payload),
            headers={"content-type": "application/json"},
        )

    adapter = _adapter(handler)
    first = adapter.fetch(
        AdapterRequest(operation=AdapterOperation.LIST_ACCOUNT_POSTS, target="rating:g")
    )
    assert dict(requests[-1].url.params)["tags"] == "rating:g"
    assert "next" not in dict(requests[-1].url.params)
    page = adapter.normalize(first)
    assert page.continuation is not None
    assert page.continuation.value == {
        "query": "rating:g",
        "next": NEXT_CURSOR,
    }
    second = adapter.fetch(
        AdapterRequest(
            AdapterOperation.LIST_ACCOUNT_POSTS,
            "rating:g",
            continuation=page.continuation,
        )
    )
    assert dict(requests[-1].url.params)["next"] == NEXT_CURSOR
    assert f":{NEXT_CURSOR}" in second.request_identity


def test_malformed_continuation_refused_before_network() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    for continuation in (
        Continuation("danbooru", CONTINUATION_VERSION, {"query": "rating:g", "next": "x"}),
        Continuation("sankaku", "other-v1", {"query": "rating:g", "next": "x"}),
        Continuation("sankaku", CONTINUATION_VERSION, {"query": "other", "next": "x"}),
        Continuation("sankaku", CONTINUATION_VERSION, {"next": "x"}),
    ):
        with pytest.raises(ValueError, match=r"continuation|different listing"):
            adapter.fetch(
                AdapterRequest(
                    AdapterOperation.LIST_ACCOUNT_POSTS,
                    "rating:g",
                    continuation=continuation,
                )
            )


def test_invalid_post_target_refused_before_network() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    for target in ("has space", "tag:one", "x" * 65):
        with pytest.raises(ValueError, match="opaque"):
            adapter.fetch(AdapterRequest(operation=AdapterOperation.FETCH_POST, target=target))


def test_captured_post_contract_normalizes() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    envelope = ResponseEnvelope(
        provider="sankaku",
        instance="sankaku",
        operation=AdapterOperation.FETCH_POST,
        request_identity=POST_CASE.request_identity,
        status_code=200,
        headers={"content-type": "application/json"},
        payload=POST_CASE.response.payload,
        observed_at=NOW,
        adapter_version=ADAPTER_VERSION,
        schema_version=API_SCHEMA_VERSION,
    )
    page = adapter.normalize(envelope)
    expected = POST_CASE.expected
    post = next(item for item in page.items if item.object_kind == "post")
    assert post.native_id == expected["post_ids"][0]
    assert post.data["rating"] == expected["rating"]
    assert post.data["status"] == expected["status"]
    assert post.data["created_at"] == "2026-10-29T11:56:36Z"
    # The provider reports the removed source as a sentinel, not a URL.
    assert post.data["source"] is None
    occurrence = next(item for item in page.items if item.object_kind == "media_occurrence")
    assert occurrence.data["declared_md5"] == expected["declared_md5"]
    assert (occurrence.data["width"], occurrence.data["height"]) == (
        expected["width"],
        expected["height"],
    )
    assert [variant["role"] for variant in occurrence.data["variants"]] == expected["variants"]
    categories: dict[str, int] = {}
    for item in page.items:
        if item.object_kind == "post_tag":
            categories[item.data["category"]] = categories.get(item.data["category"], 0) + 1
    assert categories == expected["tag_categories"]
    tag_items = [item for item in page.items if item.object_kind == "post_tag"]
    assert len(tag_items) == expected["tag_count"]


def test_repeated_invalid_token_body_classifies_authentication() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    envelope = ResponseEnvelope(
        provider="sankaku",
        instance="sankaku",
        operation=AdapterOperation.FETCH_POST,
        request_identity="sankaku:api_v2:post:x",
        status_code=200,
        headers={"content-type": "application/json"},
        payload=json.dumps({"success": False, "code": "access__invalid-token"}).encode(),
        observed_at=NOW,
        adapter_version=ADAPTER_VERSION,
        schema_version=API_SCHEMA_VERSION,
    )
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.normalize(envelope)
    assert exc_info.value.outcome == AdapterOutcome.AUTHENTICATION_REQUIRED


def test_unbounded_and_overflowing_values_classify_typed() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))

    def _envelope(payload: bytes) -> ResponseEnvelope:
        return ResponseEnvelope(
            provider="sankaku",
            instance="sankaku",
            operation=AdapterOperation.FETCH_POST,
            request_identity="sankaku:api_v2:post:x",
            status_code=200,
            headers={"content-type": "application/json"},
            payload=payload,
            observed_at=NOW,
            adapter_version=ADAPTER_VERSION,
            schema_version=API_SCHEMA_VERSION,
        )

    # A created_at far outside unix range stays typed, not an untyped crash.
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.normalize(
            _envelope(json.dumps([{"id": "ok", "created_at": {"s": 10**20}}]).encode())
        )
    assert exc_info.value.outcome == AdapterOutcome.MALFORMED_RESPONSE
    # A non-text tag name in the fuller array rejects the whole document.
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.normalize(_envelope(json.dumps([{"id": "ok", "tag_names": ["ok", 5]}]).encode()))
    assert exc_info.value.outcome == AdapterOutcome.MALFORMED_RESPONSE

    listing = ResponseEnvelope(
        provider="sankaku",
        instance="sankaku",
        operation=AdapterOperation.LIST_ACCOUNT_POSTS,
        request_identity="sankaku:api_v2:listing:x:start",
        status_code=200,
        headers={"content-type": "application/json"},
        payload=json.dumps({"data": [], "meta": {"next": "c" * 257}}).encode(),
        observed_at=NOW,
        adapter_version=ADAPTER_VERSION,
        schema_version=API_SCHEMA_VERSION,
        request_target="listing:x:start",
    )
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.normalize(listing)
    assert exc_info.value.outcome == AdapterOutcome.MALFORMED_RESPONSE

    # A garbage rate-limit reset header degrades to an untyped retry_at.
    envelope = ResponseEnvelope(
        provider="sankaku",
        instance="sankaku",
        operation=AdapterOperation.FETCH_POST,
        request_identity="sankaku:api_v2:post:x",
        status_code=429,
        headers={"x-ratelimit-reset": "99999999999999999999"},
        payload=b"{}",
        observed_at=NOW,
        adapter_version=ADAPTER_VERSION,
        schema_version=API_SCHEMA_VERSION,
    )
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.normalize(envelope)
    assert exc_info.value.outcome == AdapterOutcome.RATE_LIMITED
    assert exc_info.value.retry_at is None


def test_captured_keyset_page_normalizes_with_cursor() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    envelope = ResponseEnvelope(
        provider="sankaku",
        instance="sankaku",
        operation=AdapterOperation.LIST_ACCOUNT_POSTS,
        request_identity=LISTING_CASE.request_identity,
        status_code=200,
        headers={"content-type": "application/json"},
        payload=LISTING_CASE.response.payload,
        observed_at=NOW,
        adapter_version=ADAPTER_VERSION,
        schema_version=API_SCHEMA_VERSION,
        request_target="listing:rating:g:start",
    )
    page = adapter.normalize(envelope)
    ids = [item.native_id for item in page.items if item.object_kind == "post"]
    assert ids == LISTING_CASE.expected["post_ids"]
    assert (page.continuation is not None) == LISTING_CASE.expected["has_next"]


def test_shape_violations_classify_malformed() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))

    def _envelope(payload: bytes, operation: AdapterOperation) -> ResponseEnvelope:
        return ResponseEnvelope(
            provider="sankaku",
            instance="sankaku",
            operation=operation,
            request_identity="sankaku:api_v2:post:x",
            status_code=200,
            headers={"content-type": "application/json"},
            payload=payload,
            observed_at=NOW,
            adapter_version=ADAPTER_VERSION,
            schema_version=API_SCHEMA_VERSION,
        )

    for payload, operation in (
        (b'{"data": []}', AdapterOperation.FETCH_POST),
        (json.dumps([{}, {}]).encode(), AdapterOperation.FETCH_POST),
        (b"[]", AdapterOperation.LIST_ACCOUNT_POSTS),
        (json.dumps({"data": []}).encode(), AdapterOperation.LIST_ACCOUNT_POSTS),
        (
            json.dumps({"data": [], "meta": {"next": 7}}).encode(),
            AdapterOperation.LIST_ACCOUNT_POSTS,
        ),
        (json.dumps([{"id": "ok", "tags": ["nope"]}]).encode(), AdapterOperation.FETCH_POST),
        (
            json.dumps([{"id": "ok", "created_at": {"s": "x"}}]).encode(),
            AdapterOperation.FETCH_POST,
        ),
    ):
        with pytest.raises(AdapterFailure) as exc_info:
            adapter.normalize(_envelope(payload, operation))
        assert exc_info.value.outcome == AdapterOutcome.MALFORMED_RESPONSE, payload


def test_rate_limit_maps_reset_time() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    envelope = ResponseEnvelope(
        provider="sankaku",
        instance="sankaku",
        operation=AdapterOperation.FETCH_POST,
        request_identity="sankaku:api_v2:post:x",
        status_code=429,
        headers={"x-ratelimit-reset": "1793300000"},
        payload=b"{}",
        observed_at=NOW,
        adapter_version=ADAPTER_VERSION,
        schema_version=API_SCHEMA_VERSION,
    )
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.normalize(envelope)
    assert exc_info.value.outcome == AdapterOutcome.RATE_LIMITED
    assert exc_info.value.retry_at is not None
    assert exc_info.value.retry_at.endswith("Z")


def test_sankaku_cli_routes_and_persists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import media_catalog.cli_commands.metadata as metadata_module
    from media_catalog.cli import main
    from media_catalog.database import CatalogDatabase
    from media_catalog.remote_sync import MetadataSyncService, SyncLimits

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/token":
            return _token_response()
        return httpx.Response(
            200,
            stream=httpx.ByteStream(POST_CASE.response.payload),
            headers={"content-type": "application/json"},
        )

    monkeypatch.setenv("SANKAKU_LOGIN", SENTINEL_LOGIN)
    monkeypatch.setenv("SANKAKU_PASSWORD", SENTINEL_PASSWORD)

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        CatalogDatabase(catalog) as database,
    ):
        adapter = SankakuAdapter(SANKAKU, client=client, credentials=CREDENTIALS)
        result = MetadataSyncService(database, adapter, minimum_interval_seconds=0.0).synchronize(
            AdapterOperation.FETCH_POST,
            "wvaemE6YDaz",
            limits=SyncLimits(1, 1, 100, 60),
        )
        assert (result.status, result.outcome) == ("complete", "success")
        row = database.connection.execute(
            "SELECT p.native_post_id, pl.platform_key FROM posts p"
            " JOIN platforms pl USING(platform_id)"
        ).fetchone()
        assert tuple(row) == ("wvaemE6YDaz", "sankaku")

    # The command surface resolves credentials externally and routes the operation.
    constructed: list[tuple[object, object]] = []
    routed: list[tuple[object, object]] = []

    class FakeAdapter:
        instance_key = "sankaku"
        adapter_version = ADAPTER_VERSION
        schema_version = API_SCHEMA_VERSION

        def __init__(self, instance: object, *, client: object, credentials: object) -> None:
            constructed.append((instance, credentials))

    class FakeService:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def synchronize(self, *args: object, **_kwargs: object) -> object:
            from media_catalog.remote_sync import SyncResult

            routed.append((args[0], args[1]))
            return SyncResult(
                remote_run_id=1,
                platform="sankaku",
                operation="fetch_post",
                target="wvaemE6YDaz",
                status="complete",
                outcome="success",
                request_count=1,
                page_count=1,
                record_count=1,
                resumed_from_run_id=None,
            )

    from media_catalog.adapters.sankaku import SANKAKU_INSTANCES

    def fake_factory(platform: str):
        assert platform == "sankaku"
        instance = SANKAKU_INSTANCES[platform]

        def build(client: object) -> FakeAdapter:
            return FakeAdapter(
                instance, client=client, credentials=SankakuCredentials.from_environment(instance)
            )

        return build, instance.minimum_interval_seconds

    monkeypatch.setattr(metadata_module, "adapter_construction", fake_factory)
    monkeypatch.setattr(metadata_module, "MetadataSyncService", FakeService)
    main(["metadata", "sankaku-post", str(catalog), "wvaemE6YDaz", "--json"])
    main(["metadata", "sankaku-artist", str(catalog), "butterchalk", "--json"])
    assert routed == [
        (AdapterOperation.FETCH_POST, "wvaemE6YDaz"),
        (AdapterOperation.FETCH_ATTRIBUTION, "butterchalk"),
    ]
    assert len(constructed) == 2
    assert isinstance(constructed[0][1], SankakuCredentials)


# ── Artist record fetch (sankaku FETCH_ATTRIBUTION) ────────────────────


ARTIST_NAME = "butterchalk"
ARTIST_TAG_ID = "vkr3jeQJaZ4"


def _artist_envelope(
    payload: bytes, request_target: str | None = f"artist:{ARTIST_NAME}"
) -> ResponseEnvelope:
    return ResponseEnvelope(
        provider="sankaku",
        instance="sankaku",
        operation=AdapterOperation.FETCH_ATTRIBUTION,
        request_identity=f"sankaku:api_v2:artist_tag:{ARTIST_NAME}",
        status_code=200,
        headers={"content-type": "application/json"},
        payload=payload,
        observed_at=NOW,
        adapter_version=ADAPTER_VERSION,
        schema_version=API_SCHEMA_VERSION,
        request_target=request_target,
    )


def test_artist_record_wire_request_rides_tag_resolution() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/auth/token":
            return _token_response()
        return httpx.Response(
            200,
            stream=httpx.ByteStream(ARTIST_CASE.response.payload),
            headers={"content-type": "application/json"},
        )

    adapter = _adapter(handler)
    envelope = adapter.fetch(
        AdapterRequest(operation=AdapterOperation.FETCH_ATTRIBUTION, target=ARTIST_NAME)
    )
    token_call, data_call = requests[0], requests[1]
    assert token_call.url.host == "sankakuapi.com"
    # The artist tag is resolved through the provider's own case-insensitive
    # tag search: one bounded posts-keyset listing under the exact tagName.
    assert data_call.url.path == "/v2/posts/keyset"
    assert dict(data_call.url.params) == {"tags": ARTIST_NAME, "limit": "20", "lang": "en"}
    assert data_call.headers.get("Authorization") == f"Bearer {SENTINEL_TOKEN}"
    # The bearer token never enters identities, targets, URLs, or the envelope.
    assert SENTINEL_TOKEN not in envelope.request_identity
    assert envelope.request_target == f"artist:{ARTIST_NAME}"
    assert envelope.request_identity == f"sankaku:api_v2:artist_tag:{ARTIST_NAME}"
    page = adapter.normalize(envelope)
    assert len(page.items) == 1
    item = page.items[0]
    assert (item.object_kind, item.native_id) == ("attribution", ARTIST_TAG_ID)
    assert item.data["account"] is False


def test_captured_artist_record_contract_normalizes() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    page = adapter.normalize(ARTIST_CASE.response)
    expected = ARTIST_CASE.expected
    assert len(page.items) == 1
    item = page.items[0]
    assert item.object_kind == "attribution"
    assert item.native_id == expected["attribution_id"]
    assert item.data["name"] == expected["name"]
    assert item.data["other_names"] == expected["other_names"]
    assert item.data["urls"] == []
    assert item.data["platform"] == "sankaku"
    assert item.data["deleted"] is False
    assert item.data["account"] is False


def test_artist_scan_crosses_posts_and_ignores_other_tags() -> None:
    # The first listed post embeds only other tags (a substring-neighbour
    # artist and a same-name general tag are both ignored); the record
    # arrives on a later post, with the Japanese rendering and a
    # translation as aliases and the en translation restating the primary.
    body = json.dumps(
        {
            "data": [
                {"id": "postOne", "tags": [{"id": "n1", "tagName": "butterchalkfan", "type": 1}]},
                {
                    "id": "postTwo",
                    "tags": [
                        {"id": "n2", "tagName": ARTIST_NAME, "type": 0},
                        {
                            "id": ARTIST_TAG_ID,
                            "tagName": ARTIST_NAME,
                            "name_en": "Butterchalk",
                            "name_ja": "バターチョーク",
                            "type": 1,
                            "translations": [
                                {"lang": "en", "translation": ARTIST_NAME, "status": 2},
                                {"lang": "ja", "translation": "Butterchalk", "status": 2},
                            ],
                            "post_count": 822,
                            "is_following": False,
                            "notification_enabled": False,
                        },
                    ],
                },
                {"id": "postThree"},
            ]
        }
    ).encode()
    item = (
        _adapter(lambda request: pytest.fail("network contacted"))
        .normalize(_artist_envelope(body))
        .items[0]
    )
    assert item.native_id == ARTIST_TAG_ID
    assert item.data["name"] == ARTIST_NAME
    assert item.data["other_names"] == ["バターチョーク"]


def test_artist_name_miss_classifies_unavailable() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    for payload in (
        b'{"data": []}',
        json.dumps(
            {"data": [{"id": "p", "tags": [{"id": "n", "tagName": "other", "type": 1}]}]}
        ).encode(),
    ):
        with pytest.raises(AdapterFailure, match=ARTIST_NAME) as failure:
            adapter.normalize(_artist_envelope(payload))
        assert failure.value.outcome is AdapterOutcome.UNAVAILABLE


def _artist_body_with_translations(value: object) -> bytes:
    return json.dumps(
        {
            "data": [
                {"tags": [{"id": "t", "tagName": "butterchalk", "type": 1, "translations": value}]}
            ]
        }
    ).encode()


@pytest.mark.parametrize(
    "payload",
    [
        b"[]",
        b'{"data": "x"}',
        b'{"data": [1]}',
        _artist_body_with_translations("x"),
        _artist_body_with_translations([1]),
        b'{"data": [{"tags": [{"tagName": "butterchalk", "type": 1}]}]}',
        b'{"data": [{"tags": [{"tagName": "butterchalk"}]}]}',
        b'{"data": [{"tags": [{"id": "t", "tagName": "butterchalk", "type": "1"}]}]}',
    ],
)
def test_artist_shape_violations_classify_malformed(payload: bytes) -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    with pytest.raises(AdapterFailure) as failure:
        adapter.normalize(_artist_envelope(payload))
    assert failure.value.outcome is AdapterOutcome.MALFORMED_RESPONSE


def test_artist_unbound_response_refused() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    with pytest.raises(AdapterFailure, match="bound to a requested name"):
        adapter.normalize(_artist_envelope(ARTIST_CASE.response.payload, request_target=None))
    # The captured body still normalizes with the fixture envelope's bare
    # target (no "artist:" prefix): the name is recovered either way.
    assert adapter.normalize(ARTIST_CASE.response).items[0].native_id == ARTIST_TAG_ID


def test_artist_target_validation_refused_before_network() -> None:
    adapter = _adapter(lambda request: pytest.fail("network contacted"))
    for bad in ("", "   ", "x" * 201, "bad\x1fname"):
        with pytest.raises(ValueError):
            adapter.fetch(AdapterRequest(operation=AdapterOperation.FETCH_ATTRIBUTION, target=bad))


def test_sync_fetch_attribution_persists_artist_and_links_catalog_tag(
    tmp_path: Path,
) -> None:
    from media_catalog.database import CatalogDatabase
    from media_catalog.remote_sync import MetadataSyncService, SyncLimits

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/token":
            return _token_response()
        return httpx.Response(
            200,
            stream=httpx.ByteStream(ARTIST_CASE.response.payload),
            headers={"content-type": "application/json"},
        )

    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
    ):
        connection = database.connection
        cursor = connection.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'sankaku'),
                       'artist', ?, 'provider-tag-v1')""",
            (ARTIST_NAME,),
        )
        assert cursor.lastrowid is not None
        tag_id = int(cursor.lastrowid)
        # The seed closes its implicit transaction: the sync service opens
        # its own catalog transaction and refuses nesting.
        connection.commit()

        adapter = SankakuAdapter(client=client, credentials=CREDENTIALS)
        result = MetadataSyncService(database, adapter, minimum_interval_seconds=0.0).synchronize(
            AdapterOperation.FETCH_ATTRIBUTION,
            ARTIST_NAME,
            limits=SyncLimits(1, 1, 100, 60),
        )
        assert (result.status, result.outcome) == ("complete", "success")
        # An artist record is attribution evidence, never an account.
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
        entity = connection.execute(
            """SELECT e.provider_attribution_id, e.availability, p.platform_key
               FROM attribution_entities e JOIN platforms p USING(platform_id)"""
        ).fetchone()
        assert tuple(entity) == (ARTIST_TAG_ID, "available", "sankaku")
        name = connection.execute("SELECT name FROM attribution_names").fetchone()
        assert name is not None and str(name[0]) == ARTIST_NAME
        link = connection.execute("SELECT link_basis, tag_id FROM attribution_tag_links").fetchone()
        assert tuple(link) == ("name_inferred", tag_id)
        assert connection.execute("SELECT COUNT(*) FROM attribution_urls").fetchone()[0] == 0


# ── Bounded md5 lookup (bead data-processing-hvs phase 1) ─────────────


def test_lookup_capabilities_declare_only_md5_strategies() -> None:
    context = SANKAKU.lookup_plan_context
    assert (context.provider, context.instance_key) == ("sankaku", "sankaku")
    assert context.adapter_version == ADAPTER_VERSION
    assert context.schema_version == API_SCHEMA_VERSION
    declared = context.lookup_capabilities.declarations
    assert [item.strategy for item in declared] == [
        LookupStrategy.DECLARED_MD5,
        LookupStrategy.VERIFIED_MD5,
    ]
    for capability in declared:
        assert capability.result_kind == "post"
        assert capability.pagination == "keyset"
    assert not context.lookup_capabilities.supports(LookupStrategy.SOURCE_POST_URL)
    assert not context.lookup_capabilities.supports(LookupStrategy.ARTIST_EXACT_NAME)


def _lookup_handler(case, requests: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/auth/token":
            return _token_response()
        return httpx.Response(
            200,
            stream=httpx.ByteStream(case.response.payload),
            headers={"content-type": "application/json"},
        )

    return handler


def _md5_request(strategy: LookupStrategy = LookupStrategy.DECLARED_MD5) -> LookupRequest:
    return LookupRequest(strategy, LookupQueryMaterial(strategy, HIT_MD5))


def test_fetch_lookup_renders_md5_keyset_query() -> None:
    requests: list[httpx.Request] = []
    adapter = _adapter(_lookup_handler(MD5_HIT_CASE, requests))
    request = _md5_request()
    envelope = adapter.fetch_lookup(request)
    query = requests[-1]
    assert query.url.path == "/v2/posts/keyset"
    assert query.url.params["tags"] == f"md5:{HIT_MD5}"
    assert query.url.params["lang"] == "en"
    assert query.headers["authorization"] == f"Bearer {SENTINEL_TOKEN}"
    assert envelope.operation is AdapterOperation.FETCH_POST
    assert envelope.lookup_strategy is LookupStrategy.DECLARED_MD5
    assert envelope.lookup_query_digest == request.material.digest
    assert envelope.request_target == f"listing:md5:{HIT_MD5}:start"
    assert SENTINEL_TOKEN not in envelope.request_identity


def test_normalize_lookup_hit_returns_evidenced_post_result() -> None:
    requests: list[httpx.Request] = []
    adapter = _adapter(_lookup_handler(MD5_HIT_CASE, requests))
    request = _md5_request()
    page = adapter.normalize_lookup(adapter.fetch_lookup(request), request)
    assert page.record_count == 1
    assert page.continuation is None
    result = page.results[0]
    assert result.result_kind == "post"
    assert result.native_id == "wvaemE6YDaz"
    assert result.data["platform"] == "sankaku"
    assert result.data["declared_md5"] == HIT_MD5
    assert result.data["query_kind"] == "declared_md5"
    assert result.data["query"] == HIT_MD5
    assert result.data["canonical_url"] == "https://sankaku.app/posts/wvaemE6YDaz"
    kinds = {item.object_kind for item in result.items}
    assert {"post", "media_occurrence"} <= kinds


def test_normalize_lookup_miss_completes_with_zero_results() -> None:
    requests: list[httpx.Request] = []
    adapter = _adapter(_lookup_handler(MD5_MISS_CASE, requests))
    request = _md5_request(LookupStrategy.VERIFIED_MD5)
    page = adapter.normalize_lookup(adapter.fetch_lookup(request), request)
    assert page.results == ()
    assert page.record_count == 0
    assert page.continuation is None


def test_normalize_lookup_wraps_provider_next_cursor() -> None:
    body = json.loads(MD5_HIT_CASE.response.payload)
    body["meta"]["next"] = "cursor-token-1"
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/auth/token":
            return _token_response()
        return httpx.Response(
            200,
            stream=httpx.ByteStream(json.dumps(body).encode()),
            headers={"content-type": "application/json"},
        )

    adapter = _adapter(handler)
    request = _md5_request()
    page = adapter.normalize_lookup(adapter.fetch_lookup(request), request)
    assert page.continuation is not None
    assert page.continuation.adapter == "sankaku"
    assert page.continuation.strategy is LookupStrategy.DECLARED_MD5
    assert page.continuation.query_digest == request.material.digest
    assert page.continuation.page == "cursor-token-1"
    resumed = adapter.fetch_lookup(
        LookupRequest(
            LookupStrategy.DECLARED_MD5,
            request.material,
            continuation=page.continuation,
        )
    )
    assert requests[-1].url.params["next"] == "cursor-token-1"
    assert resumed.request_target == f"listing:md5:{HIT_MD5}:cursor-token-1"


def test_fetch_lookup_refuses_unsupported_strategy_before_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("unsupported strategy must not reach the provider")

    adapter = _adapter(handler)
    with pytest.raises(ValueError, match="does not support lookup strategy"):
        adapter.fetch_lookup(
            LookupRequest(
                LookupStrategy.ARTIST_EXACT_NAME,
                LookupQueryMaterial(LookupStrategy.ARTIST_EXACT_NAME, "artist-name"),
            )
        )


def test_fetch_lookup_without_credentials_fails_typed_before_network() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("absent credentials must not reach the provider")

    adapter = SankakuAdapter(
        client=httpx.Client(transport=httpx.MockTransport(handler)), credentials=None
    )
    with pytest.raises(AdapterFailure) as exc_info:
        adapter.fetch_lookup(_md5_request())
    assert exc_info.value.outcome == AdapterOutcome.AUTHENTICATION_REQUIRED
    assert "configure both" in str(exc_info.value)


def test_optional_credentials_resolution_semantics() -> None:
    assert SankakuCredentials.optional_from_environment(SANKAKU, {}) is None
    with pytest.raises(ValueError, match="configure both"):
        SankakuCredentials.optional_from_environment(SANKAKU, {SANKAKU.login_env: "user"})
    resolved = SankakuCredentials.optional_from_environment(
        SANKAKU, {SANKAKU.login_env: "user", SANKAKU.password_env: "secret"}
    )
    assert resolved is not None


def test_normalize_lookup_rejects_non_keyset_shapes() -> None:
    for payload in (b"[]", b'{"no_data": true}', b'{"data": [], "meta": []}'):
        envelope = ResponseEnvelope(
            provider="sankaku",
            instance="sankaku",
            operation=AdapterOperation.FETCH_POST,
            request_identity="sankaku:api_v2:listing:md5:x:start",
            status_code=200,
            headers={"content-type": "application/json"},
            payload=payload,
            observed_at=NOW,
            adapter_version=ADAPTER_VERSION,
            schema_version=API_SCHEMA_VERSION,
        )
        adapter = _adapter(lambda _request: httpx.Response(200))
        with pytest.raises(AdapterFailure) as exc_info:
            adapter.normalize_lookup(envelope)
        assert exc_info.value.outcome == AdapterOutcome.MALFORMED_RESPONSE


def test_crosscheck_lane_construction_supports_sankaku(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SANKAKU.login_env, raising=False)
    monkeypatch.delenv(SANKAKU.password_env, raising=False)
    from media_catalog.adapters.factory import adapter_construction
    from media_catalog.candidate_lookup.crosscheck import PROVIDERS

    assert "sankaku" in PROVIDERS
    build, interval = adapter_construction("sankaku")
    assert interval == SANKAKU.minimum_interval_seconds
    adapter = build(httpx.Client())
    try:
        assert adapter.instance.lookup_plan_context.lookup_capabilities.supports(
            LookupStrategy.VERIFIED_MD5
        )
    finally:
        adapter._client.close()


def test_captured_md5_lookup_fixture_provenance() -> None:
    for case in (MD5_HIT_CASE, MD5_MISS_CASE):
        assert case.response.status_code == 200
        body = json.loads(case.response.payload)
        assert isinstance(body.get("data"), list) and isinstance(body.get("meta"), dict)
    text = (
        Path(__file__).parent / "fixtures" / "metadata_adapters" / "sankaku_lookup.json"
    ).read_text()
    assert "2026-11-21" in text
    assert SENTINEL_TOKEN not in text and SENTINEL_LOGIN not in text
