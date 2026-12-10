"""The pixiv web AJAX dialect (operator review of ``1a03654``): the
anonymous ``/ajax/user/{id}?full=1`` endpoint exposes the external links
the authenticated app API does not serve — live-measured 28/30 sampled
profiles carry explicit links vs 0/724 from the app dialect.  These tests
pin the extraction contract (social destinations, webpage, profile
comment URLs, service-authentication filtering, dedup), the
failure/unavailable classification, the separate raw/run provenance, and
the sweep's per-dialect probe ledger over already-held profiles."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from media_catalog.adapters import AdapterFailure, AdapterOperation, AdapterRequest
from media_catalog.adapters.pixiv.web import (
    PIXIV_WEB_ADAPTER_VERSION,
    PixivWebAdapter,
    extract_web_links,
)
from media_catalog.database import CatalogDatabase

NOW = "2026-01-01T00:00:00Z"


def _web_body(
    native_id: str,
    *,
    social: dict[str, Any] | None = None,
    webpage: str | None = None,
    comment_html: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "userId": native_id,
        "name": f"User {native_id}",
        "pixivId": f"pixiv_user_{native_id}",
        "image": f"https://i.pximg.net/user-profile/img/{native_id}_50.png",
    }
    if social is not None:
        body["social"] = social
    if webpage is not None:
        body["webpage"] = webpage
    if comment_html is not None:
        body["commentHtml"] = comment_html
        body["comment"] = "plain comment"
    return body


def _web_adapter(
    payloads: dict[str, int | dict[str, Any]],
) -> tuple[PixivWebAdapter, list[str]]:
    """A web adapter over a mock transport keyed by native id: either a
    full ``{error: false, body: ...}`` payload, a bare error body, or an
    HTTP status for failure injection."""
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        # /ajax/user/<id>?full=1&lang=en
        native_id = request.url.path.rsplit("/", 1)[-1]
        requested.append(str(native_id))
        served = payloads[str(native_id)]
        if isinstance(served, int):
            return httpx.Response(served, request=request)
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=json.dumps(served),
            request=request,
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return PixivWebAdapter(client=client), requested


def test_extracts_social_webpage_and_comment_links_in_order() -> None:
    """The extraction contract: social destinations (account.social),
    the webpage field (account.website), then URLs inside the profile
    comment (account.bio) — provider order, deduplicated."""
    body = _web_body(
        "54642",
        social={
            "twitter": {"url": "https://twitter.com/M_tomoyohi"},
            "bluesky": {"url": "https://bsky.app/profile/mtomoyohi.bsky.social"},
        },
        webpage="https://skeb.jp/@M_tomoyohi",
        comment_html='お仕事募集中<br /><a href="https://fanbox.cc/mtomoyohi">fanbox</a>',
    )
    assert extract_web_links(body) == [
        {"url": "https://twitter.com/M_tomoyohi", "source_context": "account.social"},
        {
            "url": "https://bsky.app/profile/mtomoyohi.bsky.social",
            "source_context": "account.social",
        },
        {"url": "https://skeb.jp/@M_tomoyohi", "source_context": "account.website"},
        {"url": "https://fanbox.cc/mtomoyohi", "source_context": "account.bio"},
    ]


def test_service_authentication_urls_are_not_artist_destinations() -> None:
    """A Pawoo OAuth handoff link is service authentication, not a declared
    profile destination: filtered out, never retained as evidence.  The
    same destination named twice (social and webpage) appears once."""
    body = _web_body(
        "72357",
        social={
            "twitter": {"url": "https://twitter.com/blade4649"},
            "pawoo": {"url": "https://pawoo.net/oauth_authentications/72357?provider=pixiv"},
        },
        webpage="https://twitter.com/blade4649",
        comment_html="blog: http://lovewn.blog101.fc2.com/. contact via https://pawoo.net/oauth_authentications/72357?provider=pixiv",
    )
    assert extract_web_links(body) == [
        {"url": "https://twitter.com/blade4649", "source_context": "account.social"},
        {"url": "http://lovewn.blog101.fc2.com/", "source_context": "account.bio"},
    ]


def test_normalize_maps_the_profile_and_carries_the_links() -> None:
    adapter, requested = _web_adapter(
        {
            "54642": {
                "error": False,
                "message": "",
                "body": _web_body(
                    "54642",
                    social={"twitter": {"url": "https://twitter.com/M_tomoyohi"}},
                ),
            }
        }
    )
    page = adapter.fetch_account("54642")
    assert requested == ["54642"]
    (item,) = page.items
    assert item.object_kind == "account"
    assert item.native_id == "54642"
    assert item.data["handle"] == "pixiv_user_54642"
    assert item.data["display_name"] == "User 54642"
    assert item.data["external_links"] == [
        {"url": "https://twitter.com/M_tomoyohi", "source_context": "account.social"}
    ]
    assert item.data["adapter_version"] == PIXIV_WEB_ADAPTER_VERSION


def test_error_payload_and_statuses_fail_with_typed_outcomes() -> None:
    """A 5xx fails typed via the shared status classification, and a
    body-less error payload on HTTP 200 is malformed for this endpoint's
    success shape — fail closed, never a fabricated profile."""
    adapter, _requested = _web_adapter({"1": 500})
    with pytest.raises(AdapterFailure, match="Pixiv"):
        adapter.fetch_account("1")

    gone, _requested = _web_adapter(
        {
            "2": {
                "error": True,
                "message": "The user has deleted their account.",
                "body": None,
            }
        }
    )
    with pytest.raises(AdapterFailure, match="no user object"):
        gone.fetch_account("2")


def test_only_fetch_account_is_supported() -> None:
    adapter, _requested = _web_adapter({})
    with pytest.raises(AdapterFailure, match="account-only"):
        adapter.fetch(AdapterRequest(AdapterOperation.LIST_ACCOUNT_POSTS, "54642"))


def _seed_app_materialized_profile(connection: Any, native_id: str) -> int:
    """An account the app dialect already materialized: row + snapshot,
    no external links (the honest app-API measurement)."""
    platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
    ).fetchone()[0]
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, canonical_url,
                                 availability, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, 'available', ?, ?)""",
        (platform, native_id, f"https://www.pixiv.net/users/{native_id}", NOW, NOW),
    )
    account_id = int(cursor.lastrowid or 0)
    connection.execute(
        """INSERT INTO account_snapshots
               (account_id, observed_at, handle, display_name, snapshot_digest)
           VALUES (?, ?, ?, ?, ?)""",
        (account_id, NOW, f"pixiv_user_{native_id}", f"User {native_id}", "a" * 64),
    )
    connection.execute(
        """INSERT INTO platform_references
               (platform_id, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version)
           VALUES (?, 'account', 'stable_id', ?, ?, 'test-recognizer', 'x-ref-v1')""",
        (platform, native_id, f"https://www.pixiv.net/users/{native_id}"),
    )
    return account_id


@pytest.fixture()
def catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def test_web_sweep_enriches_held_profiles_with_separate_provenance(
    catalog: Path,
) -> None:
    """The web channel observes profiles the app dialect already
    materialized (its yield is the external links) and keeps its own
    provenance: run rows carry the web adapter version, the app
    dialect's completed probes never satisfy it, and repeated web
    batches skip what a completed web probe already answered."""
    from media_catalog.remote_sync.pixiv_enrichment import sweep_pixiv_profiles

    with CatalogDatabase(catalog) as database, database.transaction():
        _seed_app_materialized_profile(database.connection, "54642")

    adapter, requested = _web_adapter(
        {
            "54642": {
                "error": False,
                "message": "",
                "body": _web_body(
                    "54642",
                    social={"twitter": {"url": "https://twitter.com/M_tomoyohi"}},
                ),
            }
        }
    )
    with CatalogDatabase(catalog) as database:
        first = sweep_pixiv_profiles(database, adapter, max_accounts=10, observe_held=True)
        assert first["dialect"] == PIXIV_WEB_ADAPTER_VERSION
        assert first["planned_targets"] == 1
        assert first["outcomes"] == {"complete": 1, "failed": 0}
        connection = database.connection
        account_id = connection.execute(
            "SELECT account_id FROM accounts WHERE native_account_id = '54642'"
        ).fetchone()[0]
        links = connection.execute(
            """SELECT el.canonical_url, ael.source_context, ro.adapter_version
                 FROM account_external_links ael
                 JOIN external_links el USING(external_link_id)
                 JOIN raw_observations ro ON ro.raw_observation_id = ael.raw_observation_id
                WHERE ael.account_id = ?""",
            (account_id,),
        ).fetchall()
        assert [(row["canonical_url"], row["source_context"]) for row in links] == [
            ("https://twitter.com/M_tomoyohi", "account.social")
        ]
        assert {row["adapter_version"] for row in links} == {PIXIV_WEB_ADAPTER_VERSION}
        # No duplicate identity: exactly one account row, and the app
        # snapshot is untouched (web adds a state row, never replaces).
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM accounts WHERE native_account_id = '54642'"
            ).fetchone()[0]
            == 1
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM account_snapshots WHERE account_id = ?",
                (account_id,),
            ).fetchone()[0]
            >= 1
        )

        # A completed WEB probe answers the next web batch; the app
        # dialect's probes never do (per-dialect ledger).
        second = sweep_pixiv_profiles(database, adapter, max_accounts=10, observe_held=True)
        assert second["eligible_targets"] == 0
        assert second["recently_probed_skipped"] == 1
        refreshed = sweep_pixiv_profiles(
            database, adapter, max_accounts=10, observe_held=True, refresh=True
        )
        assert refreshed["eligible_targets"] == 1
    assert requested == ["54642", "54642"]


def test_web_sweep_cli_dispatch(catalog: Path, capsys, monkeypatch) -> None:
    """`catalog metadata pixiv-web-sweep` wires the bounded budget, pacing,
    refresh, and observe-held semantics into the web sweep."""
    import media_catalog.remote_sync.pixiv_enrichment as sweep_module
    from media_catalog.cli import main

    calls: list[dict[str, Any]] = []

    class _FakeWebAdapter:
        adapter_version = PIXIV_WEB_ADAPTER_VERSION

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def fake_sweep(_database, _adapter, **kwargs):
        calls.append(kwargs)
        return {"channel": "pixiv-profiles", "dialect": PIXIV_WEB_ADAPTER_VERSION}

    monkeypatch.setattr(sweep_module, "sweep_pixiv_profiles", fake_sweep)
    monkeypatch.setattr(
        "media_catalog.adapters.pixiv.web.PixivWebAdapter",
        lambda **_kwargs: _FakeWebAdapter(),
    )
    main(
        [
            "metadata",
            "pixiv-web-sweep",
            str(catalog),
            "--max-accounts",
            "25",
            "--no-interval",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["dialect"] == PIXIV_WEB_ADAPTER_VERSION
    assert calls == [
        {
            "max_accounts": 25,
            "minimum_interval_seconds": 0.0,
            "refresh": False,
            "observe_held": True,
        }
    ]
