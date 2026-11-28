"""Artist lead promotion into retained entities (bead data-processing-yaa).

``discovery_artist_leads`` recorded identifier-index hits as session-scoped
leads for a "later artist search" that never existed.  Promotion is that
step: an operator-gated, request-budgeted FETCH_ATTRIBUTION run per lead
persisting the artist as an ordinary attribution entity, with the provenance
chain explicit end to end — promotion row to lead (session, snapshot
revision) and remote run (requests, origin) to entity.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import httpx
import pytest

from media_catalog.adapters.e621 import E621, E621Adapter
from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService
from media_catalog.persistence.support import inserted_id
from media_catalog.remote_sync import SyncLimits
from media_catalog.remote_sync.lead_promotion import promote_artist_leads

NOW = "2026-11-05T12:00:00Z"

ARTIST_BODY = {
    "id": 115103,
    "name": "greengirdle",
    "other_names": ["greengird11e"],
    "group_name": "",
    "is_deleted": False,
    "is_banned": False,
    "created_at": "2026-01-01T00:00:00.000Z",
    "updated_at": "2026-02-01T00:00:00.000Z",
    "urls": [
        {"url": "https://www.pixiv.net/users/1001", "is_active": True},
        {"url": "https://x.com/greengird11e", "is_active": True},
    ],
}


def _adapter(handler) -> E621Adapter:
    return E621Adapter(
        E621,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=lambda: NOW,
    )


def _seed_lead(
    connection: sqlite3.Connection,
    *,
    artist_native_id: str,
    artist_name: str,
    matched_url: str,
    other_names: str = "",
    revision: str = "62b4b8e4d0f1-e621-artists-export-v1-full",
) -> int:
    connection.execute(
        """INSERT INTO discovery_sessions (input_kind, status, started_at)
           VALUES ('url', 'complete', ?)""",
        (NOW,),
    )
    session_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
    cursor = connection.execute(
        """INSERT INTO discovery_artist_leads
               (discovery_session_id, provider, artist_native_id, artist_name,
                other_names, matched_url, is_active, snapshot_revision, recorded_at)
           VALUES (?, 'e621', ?, ?, ?, ?, 1, ?, ?)""",
        (session_id, artist_native_id, artist_name, other_names, matched_url, revision, NOW),
    )
    return inserted_id(cursor)


def _seed_artist_tag(connection: sqlite3.Connection, name: str) -> int:
    platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'e621'"
    ).fetchone()["platform_id"]
    cursor = connection.execute(
        """INSERT INTO tags (platform_id, category, name, normalization_version)
           VALUES (?, 'artist', ?, 'tag-norm-v1')""",
        (platform, name),
    )
    return inserted_id(cursor)


def _artist_response(artist_id: int) -> httpx.Response:
    body = dict(ARTIST_BODY, id=artist_id)
    return httpx.Response(200, json=body)


def test_promotion_persists_entity_with_provenance_chain(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        lead_id = _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        _seed_artist_tag(connection, "greengirdle")
        connection.commit()

        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return _artist_response(115103)

        result = promote_artist_leads(
            database,
            _adapter(handler),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
            max_requests=10,
        )

        assert requests == [requests[0]]
        assert requests[0].url == "https://e621.net/artists/115103.json"

        assert result["counts"] == {
            "promoted": 1,
            "skipped": 0,
            "failed": 0,
            "pending_remaining": 0,
        }
        assert result["stopped_reason"] is None
        outcome = result["results"][0]
        assert outcome["status"] == "promoted"
        assert outcome["lead_id"] == lead_id

        # The entity: ordinary attribution persistence.
        entity = connection.execute(
            """SELECT attribution_entity_id, provider_attribution_id
                 FROM attribution_entities"""
        ).fetchone()
        assert entity["provider_attribution_id"] == "115103"
        urls = [
            row["url"]
            for row in connection.execute(
                """SELECT url FROM attribution_urls
                    WHERE attribution_entity_id = ? ORDER BY url""",
                (entity["attribution_entity_id"],),
            )
        ]
        assert urls == [
            "https://www.pixiv.net/users/1001",
            "https://x.com/greengird11e",
        ]
        names = {
            (row["name"], row["name_kind"])
            for row in connection.execute("SELECT name, name_kind FROM attribution_names")
        }
        assert ("greengirdle", "primary") in names
        assert ("greengird11e", "alias") in names
        # The provider tag links (name-inferred, vnq's writer).
        tag_links = connection.execute(
            """SELECT tl.link_basis FROM attribution_tag_links tl
                JOIN tags t USING(tag_id) WHERE t.name = 'greengirdle'"""
        ).fetchall()
        assert [row["link_basis"] for row in tag_links] == ["name_inferred"]

        # The provenance chain: promotion row -> lead + run -> entity.
        promotion = connection.execute("""SELECT * FROM discovery_lead_promotions""").fetchone()
        assert promotion["discovery_artist_lead_id"] == lead_id
        assert promotion["remote_run_id"] == outcome["remote_run_id"]
        assert promotion["attribution_entity_id"] == entity["attribution_entity_id"]
        assert promotion["status"] == "promoted"
        run = connection.execute(
            """SELECT origin_kind, origin_reference, operation, platform_id
                 FROM remote_runs WHERE remote_run_id = ?""",
            (promotion["remote_run_id"],),
        ).fetchone()
        assert run["origin_kind"] == "artist_lead_promotion"
        assert len(str(run["origin_reference"])) == 64
        assert run["operation"] == "fetch_attribution"
        # The lead keeps its own snapshot revision (index provenance).
        lead = connection.execute(
            "SELECT snapshot_revision FROM discovery_artist_leads"
            " WHERE discovery_artist_lead_id = ?",
            (lead_id,),
        ).fetchone()
        assert lead["snapshot_revision"] == "62b4b8e4d0f1-e621-artists-export-v1-full"


def test_duplicate_pair_skips_without_second_fetch(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        connection.commit()

        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return _artist_response(115103)

        result = promote_artist_leads(
            database,
            _adapter(handler),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
            max_requests=10,
        )

        assert len(requests) == 1
        assert result["counts"]["promoted"] == 1
        assert result["counts"]["skipped"] == 1
        skip = result["results"][1]
        assert skip["status"] == "skipped"
        assert skip["reason"] == "artist-already-promoted"
        assert skip["prior_promotion"] == result["results"][0]["promotion_id"]
        assert skip["requests"] == 0


def test_failed_promotion_retries_on_next_invocation(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        connection.commit()

        calls: list[int] = []

        def failing(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(404, json={"message": "artist not found"})

        first = promote_artist_leads(
            database,
            _adapter(failing),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
        )
        assert first["counts"]["failed"] == 1
        failure = first["results"][0]
        assert failure["status"] == "failed"
        assert failure["reason"]
        # The association row is honest: failed, retryable.
        row = connection.execute("SELECT status, reason FROM discovery_lead_promotions").fetchone()
        assert row["status"] == "failed"

        def succeeding(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return _artist_response(115103)

        second = promote_artist_leads(
            database,
            _adapter(succeeding),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
        )
        assert second["counts"]["promoted"] == 1
        assert len(calls) == 2  # one request per invocation


def test_request_budget_stops_at_lead_boundary(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        _seed_lead(
            connection,
            artist_native_id="79736",
            artist_name="kyaputenu",
            matched_url="https://x.com/KyaputenU",
        )
        connection.commit()

        def handler(request: httpx.Request) -> httpx.Response:
            artist_id = int(request.url.path.rsplit("/", 1)[1].split(".")[0])
            return _artist_response(artist_id)

        result = promote_artist_leads(
            database,
            _adapter(handler),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
            max_requests=1,
        )

        assert result["counts"]["promoted"] == 1
        assert result["counts"]["pending_remaining"] == 1
        assert result["stopped_reason"] == "request budget reached"
        assert result["requests_used"] == 1

        # Re-running with budget continues with the pending lead; the
        # promoted first pair never re-enters the pending set.
        result2 = promote_artist_leads(
            database,
            _adapter(handler),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
            max_requests=1,
        )
        assert result2["counts"]["promoted"] == 1
        assert result2["counts"]["skipped"] == 0
        assert result2["stopped_reason"] is None

        # A third run has nothing left: the pending query excludes promoted
        # pairs entirely — zero work, zero skips.
        result3 = promote_artist_leads(
            database,
            _adapter(handler),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
        )
        assert result3["counts"] == {
            "promoted": 0,
            "skipped": 0,
            "failed": 0,
            "pending_remaining": 0,
        }
        assert result3["results"] == []


def test_other_provider_leads_are_reported_not_ignored(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        # A danbooru lead: a different provider's lane.
        connection.execute(
            """INSERT INTO discovery_sessions (input_kind, status, started_at)
               VALUES ('url', 'complete', ?)""",
            (NOW,),
        )
        connection.execute(
            """INSERT INTO discovery_artist_leads
                   (discovery_session_id, provider, artist_native_id, artist_name,
                    other_names, matched_url, is_active, snapshot_revision, recorded_at)
               VALUES ((SELECT MAX(discovery_session_id) FROM discovery_sessions),
                       'danbooru', '42', 'someone', '', 'https://example.com/x', 1,
                       'rev-danbooru', ?)""",
            (NOW,),
        )
        connection.commit()

        def handler(request: httpx.Request) -> httpx.Response:
            return _artist_response(115103)

        result = promote_artist_leads(
            database,
            _adapter(handler),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
        )
        assert result["counts"]["promoted"] == 1
        assert result["other_provider_pending"] == 1


def test_promoted_entity_urls_feed_the_link_pass(tmp_path: Path) -> None:
    """Promotion is not a terminal write: the entity's URLs surface as
    attribution-subject link observations and the pixiv URL becomes a
    reviewable attribution candidate (the vnq bridge shape)."""
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        connection.commit()

        def handler(request: httpx.Request) -> httpx.Response:
            return _artist_response(115103)

        promote_artist_leads(
            database,
            _adapter(handler),
            provider="e621",
            limits=SyncLimits(1, 1, 250, 60),
        )

        report = DiscoveryService(database).discover()
        assert report.status == "complete"
        observations = connection.execute(
            """SELECT lo.subject_attribution_id, el.canonical_url
                 FROM link_observations lo
                 JOIN external_links el USING (external_link_id)
                WHERE lo.subject_attribution_id IS NOT NULL"""
        ).fetchall()
        assert len(observations) == 2
        urls = {row["canonical_url"] for row in observations}
        assert urls == {
            "https://www.pixiv.net/users/1001",
            "https://x.com/greengird11e",
        }
        candidate = connection.execute(
            """SELECT c.current_state, c.relation_kind, pr.identifier_kind,
                      pr.native_identifier
                 FROM attribution_match_candidates c
                 JOIN platform_references pr
                   ON pr.platform_reference_id = c.target_reference_id"""
        ).fetchone()
        assert candidate is not None
        assert candidate["current_state"] == "pending"
        assert candidate["relation_kind"] == "same_identity"
        assert candidate["identifier_kind"] == "stable_id"
        assert candidate["native_identifier"] == "1001"


def test_one_promotion_per_lead_is_a_schema_fact(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        lead_id = _seed_lead(
            connection,
            artist_native_id="115103",
            artist_name="greengirdle",
            matched_url="https://x.com/greengird11e",
        )
        connection.execute(
            """INSERT INTO remote_runs
                   (platform_id, operation, target, adapter_version, schema_version,
                    request_budget, page_budget, record_budget, time_budget_seconds,
                    started_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       'fetch_attribution', '115103', 'test-v1', 'test-v1',
                       1, 1, 250, 60, ?)""",
            (NOW,),
        )
        run_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO discovery_lead_promotions
                   (discovery_artist_lead_id, remote_run_id, status, promoted_at)
               VALUES (?, ?, 'promoted', ?)""",
            (lead_id, run_id, NOW),
        )
        connection.commit()
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO discovery_lead_promotions
                       (discovery_artist_lead_id, remote_run_id, status, promoted_at)
                   VALUES (?, ?, 'failed', ?)""",
                (lead_id, run_id, NOW),
            )
