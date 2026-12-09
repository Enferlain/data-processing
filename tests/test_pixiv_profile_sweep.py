"""Pixiv profile acquisition for claimed stable-id accounts (bead
``data-processing-ryw``): bounded batch planning, prior-probe skipping,
failure containment, and the reciprocal evidence chain — a fetched
profile's provider-declared links (webpage, twitter) become account link
evidence through discovery, so a pixiv profile linking its x handle
corroborates the artist's x claim without manual discovery."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from media_catalog.adapters.pixiv import PixivAdapter
from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService
from media_catalog.remote_sync.pixiv_enrichment import (
    claimed_profile_targets,
    sweep_pixiv_profiles,
)

NOW = "2026-01-01T00:00:00Z"


def _platform_id(connection: Any, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _seed_reference(connection: Any, platform: str, native_id: str, *, identifier_kind: str) -> int:
    url = (
        f"https://www.pixiv.net/users/{native_id}"
        if platform == "pixiv"
        else f"https://x.com/{native_id}"
    )
    cursor = connection.execute(
        """INSERT INTO platform_references
               (platform_id, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version)
           VALUES (?, 'account', ?, ?, ?, 'platform-recognizers-v1', 'x-ref-v1')""",
        (_platform_id(connection, platform), identifier_kind, native_id, url),
    )
    return int(cursor.lastrowid or 0)


def _seed_pixiv_claim(connection: Any, native_id: str) -> int:
    """A pixiv stable-id reference the way danbooru artist records claim
    pixiv accounts."""
    return _seed_reference(connection, "pixiv", native_id, identifier_kind="stable_id")


def _seed_reference(connection: Any, platform: str, native_id: str, *, identifier_kind: str) -> int:
    url = (
        f"https://www.pixiv.net/users/{native_id}"
        if platform == "pixiv"
        else f"https://x.com/{native_id}"
    )
    # The x reference seeds itself exactly as the platform recognizer
    # records x handles (recognizer x-account, the shared recognizer
    # version) so discovery's recognize_url dedupes onto the SAME row
    # instead of creating a parallel one.
    recognizer = "x-account" if platform == "x" else "test-recognizer"
    cursor = connection.execute(
        """INSERT INTO platform_references
               (platform_id, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version)
           VALUES (?, 'account', ?, ?, ?, ?, 'platform-recognizers-v1')""",
        (_platform_id(connection, platform), identifier_kind, native_id, url, recognizer),
    )
    return int(cursor.lastrowid or 0)


def _profile_payload(native_id: str, *, twitter_url: str | None = None) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "comment": "profile bio",
        "total_illusts": 10,
        "total_follow_users": 5,
        "total_following": 3,
    }
    if twitter_url:
        profile["twitter_url"] = twitter_url
    return {
        "user": {
            "id": int(native_id),
            "account": f"pixiv_user_{native_id}",
            "name": f"User {native_id}",
            "profile_image_urls": {"medium": "https://i.pximg.net/user/profile.png"},
        },
        "profile": profile,
        "profile_publicity": {"create": "public"},
    }


def _adapter(payloads: dict[str, int | dict[str, Any]]) -> tuple[PixivAdapter, list[str]]:
    """A pixiv adapter over a mock transport: per native id, either a
    profile payload or an HTTP status for failure injection."""
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        native_id = dict(request.url.params)["user_id"]
        requested.append(str(native_id))
        served = payloads[str(native_id)]
        if isinstance(served, int):
            return httpx.Response(served, request=request)
        return httpx.Response(
            200, headers={"content-type": "application/json"}, json=served, request=request
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return (
        PixivAdapter(client=client, base_url="https://app-api.pixiv.net", refresh_token_env=None),
        requested,
    )


@pytest.fixture()
def catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def test_claimed_profile_targets_order_and_held_exclusion(catalog: Path) -> None:
    """The population is the catalog's pixiv stable-id claims whose profile
    it does not hold: first-reference order, and an account that already
    carries a snapshot never re-enters."""
    with CatalogDatabase(catalog) as database, database.transaction():
        connection = database.connection
        held = _seed_pixiv_claim(connection, "7000")
        first = _seed_pixiv_claim(connection, "54642")
        later = _seed_pixiv_claim(connection, "9001")
        assert held < first  # would win ordering if wrongly included
        cursor = connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, canonical_url,
                                     availability, first_seen_at, last_seen_at)
               VALUES (?, '7000', 'https://www.pixiv.net/users/7000', 'available', ?, ?)""",
            (_platform_id(connection, "pixiv"), NOW, NOW),
        )
        account_id = int(cursor.lastrowid or 0)
        connection.execute(
            """INSERT INTO account_snapshots
                   (account_id, observed_at, handle, display_name, snapshot_digest)
               VALUES (?, ?, 'pixiv_user_7000', 'User 7000', ?)""",
            (account_id, NOW, "7" * 64),
        )
    with CatalogDatabase(catalog) as database:
        targets = claimed_profile_targets(database.connection)
        assert [(t["native_id"], t["first_reference"]) for t in targets] == [
            ("54642", first),
            ("9001", later),
        ]


def test_sweep_bounded_in_first_claim_order(catalog: Path) -> None:
    """A bounded batch takes the earliest-claimed targets first and
    reports the remainder with its stop reason."""
    with CatalogDatabase(catalog) as database, database.transaction():
        connection = database.connection
        _seed_pixiv_claim(connection, "54642")
        _seed_pixiv_claim(connection, "9001")
        _seed_pixiv_claim(connection, "9002")
    adapter, requested = _adapter(
        {native: _profile_payload(native) for native in ("54642", "9001", "9002")}
    )
    with CatalogDatabase(catalog) as database:
        report = sweep_pixiv_profiles(database, adapter, max_accounts=2)
        assert report["claimed_native_ids"] == 3
        assert report["planned_targets"] == 2
        assert report["remaining_targets"] == 1
        assert report["stopped_reason"] == "account limit reached"
        assert requested == ["54642", "9001"]  # first-reference order
        assert [r["outcome"] for r in report["results"]] == ["complete", "complete"]
        assert report["outcomes"] == {"complete": 2, "failed": 0}


def test_sweep_skips_completed_probes_on_the_next_batch(catalog: Path) -> None:
    """Resumability: a completed fetch_account run answers the probe, so a
    later bounded batch ADVANCES past it instead of re-fetching."""
    with CatalogDatabase(catalog) as database, database.transaction():
        _seed_pixiv_claim(database.connection, "54642")
        _seed_pixiv_claim(database.connection, "9001")
    adapter, requested = _adapter(
        {native: _profile_payload(native) for native in ("54642", "9001")}
    )
    with CatalogDatabase(catalog) as database:
        first = sweep_pixiv_profiles(database, adapter, max_accounts=1)
        assert first["planned_targets"] == 1
        assert first["remaining_targets"] == 1
        second = sweep_pixiv_profiles(database, adapter, max_accounts=10)
        # The completed profile now holds a snapshot: it LEFT the
        # population entirely (the advancing behavior), and the batch
        # takes the next claim instead of re-fetching it.
        assert second["claimed_native_ids"] == 1
        assert second["eligible_targets"] == 1
        assert second["recently_probed_skipped"] == 0
        assert second["planned_targets"] == 1
        assert second["remaining_targets"] == 0
        # Refresh is the explicit re-observation path: held profiles
        # re-enter deliberately.
        third = sweep_pixiv_profiles(database, adapter, max_accounts=10, refresh=True)
        assert third["eligible_targets"] == 2
    assert requested == ["54642", "9001", "54642", "9001"]


def test_sweep_contains_failures_and_continues(catalog: Path) -> None:
    """One dead target records its failure and the batch continues —
    bounded acquisition never stops on a single bad profile."""
    with CatalogDatabase(catalog) as database, database.transaction():
        _seed_pixiv_claim(database.connection, "54642")
        _seed_pixiv_claim(database.connection, "9001")
    adapter, requested = _adapter({"54642": 500, "9001": _profile_payload("9001")})
    with CatalogDatabase(catalog) as database:
        report = sweep_pixiv_profiles(database, adapter, max_accounts=10)
        assert report["outcomes"] == {"complete": 1, "failed": 1}
        outcomes = {r["native_id"]: r["outcome"] for r in report["results"]}
        assert outcomes == {"54642": "failed", "9001": "complete"}
        assert requested == ["54642", "9001"]
        # The failed target stays eligible for the next batch (honest
        # retry), while the completed one is skipped.
        assert report["remaining_targets"] == 0
        second = sweep_pixiv_profiles(database, adapter, max_accounts=10)
        assert second["eligible_targets"] == 1
        assert second["results"][0]["native_id"] == "54642"


def test_reciprocal_profile_links_surface_on_the_handle_claim(catalog: Path) -> None:
    """The operator's M_tomoyohi case, end to end: the artist claims the
    x handle (unresolved) AND pixiv 54642; the pixiv profile's own
    twitter_url becomes retained account links, discovery observes them
    as account-source links and ties them to the x handle reference —
    and the review queue SURFACES the declaration on the handle claim,
    so the operator sees the reciprocal evidence without manual
    discovery.  (No candidate is generated for a handle target — binding
    stays the reviewed path — the declaration is evidence for the
    operator's judgment.)"""
    from test_review_queue import _seed_candidate, _seed_entity

    from media_catalog.projections.review_queue import build_review_queue

    with CatalogDatabase(catalog) as database, database.transaction():
        connection = database.connection
        artist = _seed_entity(connection, "danbooru", "d:1", "tomoyohi_artist", [])
        x_reference = _seed_reference(connection, "x", "m_tomoyohi", identifier_kind="handle")
        _seed_candidate(connection, artist, target_reference_id=x_reference)
        _seed_pixiv_claim(connection, "54642")
    adapter, _requested = _adapter(
        {"54642": _profile_payload("54642", twitter_url="https://x.com/m_tomoyohi")}
    )
    with CatalogDatabase(catalog) as database:
        report = sweep_pixiv_profiles(database, adapter, max_accounts=10)
        assert report["outcomes"] == {"complete": 1, "failed": 0}
        connection = database.connection
        pixiv_account = int(
            connection.execute(
                "SELECT account_id FROM accounts WHERE native_account_id = '54642'"
            ).fetchone()[0]
        )
        held = connection.execute(
            """SELECT el.canonical_url FROM account_external_links ael
                 JOIN external_links el USING(external_link_id)
                WHERE ael.account_id = ?""",
            (pixiv_account,),
        ).fetchall()
        assert [row["canonical_url"] for row in held] == ["https://x.com/m_tomoyohi"]

        DiscoveryService(database).discover()

        observation = connection.execute(
            """SELECT lo.source_context, lo.original_url
                 FROM link_observations lo
                WHERE lo.subject_account_id = ?""",
            (pixiv_account,),
        ).fetchone()
        assert observation is not None
        assert observation["source_context"] == "account.social"
        assert observation["original_url"] == "https://x.com/m_tomoyohi"
        # The observation ties the pixiv account to the existing x handle
        # reference — the reciprocal evidence the claim was missing.
        attached = connection.execute(
            """SELECT pr.native_identifier, pr.identifier_kind
                 FROM external_link_references elr
                 JOIN platform_references pr
                   ON pr.platform_reference_id = elr.platform_reference_id
                 JOIN external_links el USING(external_link_id)
                WHERE el.canonical_url = 'https://x.com/m_tomoyohi'"""
        ).fetchone()
        assert attached["native_identifier"] == "m_tomoyohi"
        assert attached["identifier_kind"] == "handle"

        # The review queue surfaces the declaration on the handle claim.
        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["kind"] == "handle"
        declarations = proposition["target"]["declarations"]
        assert len(declarations) == 1
        assert declarations[0]["account_id"] == pixiv_account
        assert declarations[0]["platform"] == "pixiv"
        assert declarations[0]["native_account_id"] == "54642"
        assert declarations[0]["source_context"] == "account.social"
        assert declarations[0]["observed_at"]
        # And the review page renders it for the operator.
        from test_identity_review import _media_root

        from media_catalog.labeling.identity_review import IdentityReviewState

        state = IdentityReviewState(database, _media_root(catalog.parent))
        page = state.page()
        assert page is not None
        assert "declared by: pixiv account 54642" in page
        assert "account.social" in page


def test_sweep_cli_dispatch(catalog: Path, capsys, monkeypatch) -> None:
    """`catalog metadata pixiv-profile-sweep` wires the bounded budget,
    pacing, and refresh flag into the sweep."""
    import media_catalog.remote_sync.pixiv_enrichment as sweep_module
    from media_catalog.cli import main

    calls: list[dict[str, Any]] = []

    class _FakeAdapter:
        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def fake_sweep(_database, _adapter, *, max_accounts, minimum_interval_seconds, refresh):
        calls.append(
            {
                "max_accounts": max_accounts,
                "interval": minimum_interval_seconds,
                "refresh": refresh,
            }
        )
        return {"channel": "pixiv-profiles", "planned_targets": 0}

    monkeypatch.setattr(sweep_module, "sweep_pixiv_profiles", fake_sweep)
    monkeypatch.setattr(
        "media_catalog.cli_commands.metadata.PixivAdapter", lambda **_kwargs: _FakeAdapter()
    )
    main(
        [
            "metadata",
            "pixiv-profile-sweep",
            str(catalog),
            "--max-accounts",
            "25",
            "--no-interval",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["channel"] == "pixiv-profiles"
    assert calls == [{"max_accounts": 25, "interval": 0.0, "refresh": False}]
