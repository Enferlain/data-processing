import pytest

from x_likes.provider import ProviderError, ProviderUnavailable, normalize_fxtwitter


def test_normalizes_fxtwitter_v2_payload():
    payload = {
        "code": 200,
        "message": "OK",
        "tweet": {
            "id": "123",
            "url": "https://x.com/person/status/123",
            "text": "post text",
            "created_at": "Fri Aug 01 12:00:00 +0000 2025",
            "author": {
                "id": "7",
                "name": "Person",
                "screen_name": "person",
                "description": "A useful bio",
                "url": "https://x.com/person",
                "avatar_url": "https://pbs.twimg.com/profile_images/person.jpg",
                "banner_url": "https://pbs.twimg.com/profile_banners/7/banner.jpg",
                "location": "Somewhere",
                "website": {"url": "https://example.com", "display_url": "example.com"},
                "followers": 120,
                "following": 30,
                "verification": {"verified": True, "type": "individual"},
            },
            "media": {
                "photos": [
                    {
                        "url": "https://pbs.twimg.com/media/example.jpg",
                        "width": 1200,
                        "height": 800,
                        "altText": "Example image",
                    }
                ]
            },
        },
    }

    result = normalize_fxtwitter(payload, expected_post_id="123")

    assert result.author_handle == "person"
    assert result.author_name == "Person"
    assert result.account is not None
    assert result.account.bio == "A useful bio"
    assert result.account.website_url == "https://example.com"
    assert result.account.followers == 120
    assert result.account.verified is True
    assert result.account.verification_type == "individual"
    assert result.images[0].alt_text == "Example image"
    assert result.images[0].width == 1200


def test_normalizes_current_status_payload():
    payload = {
        "code": 200,
        "status": {
            "type": "status",
            "id": "20",
            "url": "https://x.com/jack/status/20",
            "text": "just setting up my twttr",
            "author": {
                "id": "12",
                "name": "jack",
                "screen_name": "jack",
                "description": "",
            },
            "media": {},
        },
    }

    result = normalize_fxtwitter(payload, expected_post_id="20")

    assert result.post_id == "20"
    assert result.author_handle == "jack"
    assert result.account is not None
    assert result.account.bio == ""


def test_normalizes_scalar_website_and_flat_verification():
    payload = {
        "code": 200,
        "status": {
            "type": "status",
            "id": "123",
            "author": {
                "id": "7",
                "website": "https://example.com",
                "verified": "false",
            },
        },
    }

    result = normalize_fxtwitter(payload, expected_post_id="123")

    assert result.account is not None
    assert result.account.website_url == "https://example.com"
    assert result.account.verified is False


def test_post_404_without_status_is_a_terminal_tombstone():
    """(bead data-processing-4wg) FxTwitter answers an unresolvable post
    with HTTP 404 and a null-status payload — the exact live shape the
    posts channel misclassified as a retryable error until every stuck
    account's budget burned.  It is provider-scoped unavailability
    (post lookup failed today), never proof of deletion or a dead author."""
    payload = {"status": None, "thread": None, "author": None, "code": 404}

    with pytest.raises(ProviderUnavailable) as raised:
        normalize_fxtwitter(payload, expected_post_id="123")

    assert raised.value.reason == "post_not_found"
    assert raised.value.raw == payload


def test_protected_post_401_is_a_terminal_tombstone():
    """FxTwitter answers a protected post with HTTP 401 and the same
    null-status shape — terminal (we never authenticate), never a
    retryable error.  Live shape from the residual pass's last three
    accounts (bead data-processing-4wg)."""
    payload = {"status": None, "thread": None, "author": None, "code": 401}

    with pytest.raises(ProviderUnavailable) as raised:
        normalize_fxtwitter(payload, expected_post_id="123")

    assert raised.value.reason == "post_protected"
    assert raised.value.raw == payload


def test_other_missing_status_payloads_stay_retryable_errors():
    """Only the terminal answers (404 not-found, 401 protected) are
    tombstones: any other statusless payload is an unknown condition the
    caller may honestly retry."""
    with pytest.raises(ProviderError) as raised:
        normalize_fxtwitter({"code": 500, "message": "internal"}, expected_post_id="123")

    assert type(raised.value) is ProviderError
    assert "internal" in str(raised.value)


def test_preserves_tombstone_reason():
    payload = {
        "code": 404,
        "status": {
            "type": "tombstone",
            "reason": "deleted",
            "message": "This post was deleted",
            "id": "123",
        },
    }

    with pytest.raises(ProviderUnavailable, match="deleted") as raised:
        normalize_fxtwitter(payload, expected_post_id="123")

    assert raised.value.reason == "deleted"
    assert raised.value.raw == payload


def _profile_client(handler):
    import httpx

    from x_likes.provider import FxTwitterClient

    return FxTwitterClient(
        client=httpx.Client(
            transport=httpx.MockTransport(handler), base_url="https://api.fxtwitter.com"
        ),
        attempts=1,
    )


def test_fetch_profile_normalizes_user_object():
    payload = {
        "code": 200,
        "message": "OK",
        "user": {
            "id": "1385825855339962369",
            "screen_name": "d_rex_too",
            "name": "d-rex",
            "description": "art things",
            "url": "https://x.com/d_rex_too",
            "website": {
                "url": "https://bsky.app/profile/d-rex.bsky.social",
                "display_url": "bsky.app/profile/d-rex…",
            },
            "followers": 1200,
            "following": 90,
            "verification": {"verified": False},
        },
    }

    def handler(request: object) -> object:
        import httpx as _httpx

        assert str(request.url.path) == "/2/profile/d_rex_too"
        return _httpx.Response(200, json=payload)

    account = _profile_client(handler).fetch_profile("d_rex_too")

    assert account.account_id == "1385825855339962369"
    assert account.handle == "d_rex_too"
    assert account.display_name == "d-rex"
    assert account.website_url == "https://bsky.app/profile/d-rex.bsky.social"
    assert account.followers == 1200
    # The complete original response stays retained for reprocessing.
    assert account.raw == payload["user"]


def test_fetch_profile_404_is_a_tombstone_with_raw_retained():
    import httpx

    def handler(request: object) -> object:
        return httpx.Response(404, json={"code": 404, "message": "User not found"})

    with pytest.raises(ProviderUnavailable) as error:
        _profile_client(handler).fetch_profile("D_rex_art")
    assert error.value.reason == "user_not_found"
    assert error.value.raw == {"code": 404, "message": "User not found"}


def test_fetch_profile_rejects_payloads_without_a_stable_id():
    import httpx

    def handler(request: object) -> object:
        return httpx.Response(200, json={"code": 200, "user": {"screen_name": "noid"}})

    with pytest.raises(ProviderError, match="no stable account id"):
        _profile_client(handler).fetch_profile("noid")


def test_fetch_profile_rejects_empty_handles():
    with pytest.raises(ValueError, match="non-empty"):
        _profile_client(lambda request: None).fetch_profile("  ")
