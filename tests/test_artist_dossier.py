"""Artist dossier tests (bead data-processing-k9i): the composed read surface
and the demonstrated booru-to-booru identity workflow.

The workflow test pins the operator-authorized demonstration: a reviewed
same-identity confirmation joins two provider representations, and the
dossier renders the merged artist from every entry point. The X
bind→confirm→release path stays q71-gated and untouched.
"""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

import pytest

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.review import MatchReviewService
from media_catalog.discovery.support import digest
from media_catalog.projections.dossier import build_artist_dossier

NOW = "2026-01-01T00:00:00Z"


def _platform(connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _entity(connection, provider_id: str, names: tuple[str, ...]) -> int:
    cursor = connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                availability, first_seen_at, last_seen_at)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                   ?, 'adapter-v1', 'available', ?, ?)""",
        (provider_id, NOW, NOW),
    )
    entity_id = int(cursor.lastrowid)
    for name in names:
        connection.execute(
            """INSERT INTO attribution_names
                   (attribution_entity_id, name, name_kind, observed_at)
               VALUES (?, ?, 'primary', ?)""",
            (entity_id, name, NOW),
        )
    return entity_id


def _tag(connection, platform_key: str, name: str) -> int:
    cursor = connection.execute(
        """INSERT INTO tags (platform_id, category, name, normalization_version)
           VALUES (?, 'artist', ?, 'tag-norm-v1')""",
        (_platform(connection, platform_key), name),
    )
    return int(cursor.lastrowid)


def _link(connection, entity_id: int, tag_id: int) -> None:
    connection.execute(
        """INSERT INTO attribution_tag_links
               (attribution_entity_id, tag_id, observed_at, link_basis)
           VALUES (?, ?, ?, 'name_inferred')""",
        (entity_id, tag_id, NOW),
    )


def _post(
    connection, platform_key: str, native: str, *, work: bool = False, md5: str | None = None
) -> int:
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform(connection, platform_key), native, NOW, NOW),
    )
    post_id = int(cursor.lastrowid)
    if md5 is not None:
        connection.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                                  media_type, declared_md5, observed_at)
               VALUES (?, ?, 0, 'image/png', ?, ?)""",
            (post_id, f"{platform_key}:{native}:0", md5, NOW),
        )
    if work:
        connection.execute(
            "INSERT INTO works (origin_post_id, work_kind, created_at) VALUES (?, 'single', ?)",
            (post_id, NOW),
        )
    return post_id


def _tag_post(connection, post_id: int, tag_id: int) -> None:
    connection.execute(
        "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?)",
        (post_id, tag_id, NOW, NOW),
    )


def _pair_candidate(connection, subject_id: int, target_id: int) -> int:
    """A pending entity-pair candidate (the producer shape)."""
    cursor = connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_attribution_id,
                relation_kind, current_state, score_version, created_at, updated_at)
           VALUES (?, ?, ?, 'same_identity', 'pending', 'test-v1', ?, ?)""",
        (digest("test", subject_id, "attribution", target_id), subject_id, target_id, NOW, NOW),
    )
    return int(cursor.lastrowid)


def _all_counts(connection) -> dict[str, int]:
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    return {
        table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in sorted(tables)
    }


def _seed_drex_pair(connection) -> tuple[int, int, int, int]:
    """The demonstration shape: two e621 representations of one artist, an
    artist tag linking both, a shared attributed work, and a pending
    entity-pair candidate."""
    e621_tag = _tag(connection, "e621", "d-rex")
    entity_a = _entity(connection, "24584", ("d-rex",))
    entity_b = _entity(connection, "tag:326944", ("d-rex",))
    _link(connection, entity_a, e621_tag)
    _link(connection, entity_b, e621_tag)
    post = _post(connection, "e621", "e0", work=True)
    _tag_post(connection, post, e621_tag)
    candidate_id = _pair_candidate(connection, entity_a, entity_b)
    connection.commit()
    return entity_a, entity_b, candidate_id, e621_tag


def test_confirmation_merges_every_entry_point(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a, entity_b, candidate_id, e621_tag = _seed_drex_pair(connection)
        work_id = int(connection.execute("SELECT work_id FROM works").fetchone()[0])

        # Pre-confirmation: the shared name is ambiguous — the two
        # representations are separate artists and the name reaches both.
        choices = build_artist_dossier(database, "name:d-rex")
        assert choices["status"] == "ambiguous"
        assert choices["choice_count"] == 2

        # The reviewed confirmation (the demonstrated decision, recorded
        # with its basis through the normal review surface).
        service = MatchReviewService(database)
        confirmed = service.review(
            f"attribution:{candidate_id}",
            "confirmed",
            note="operator: lexical agreement plus portfolio overlap",
        )
        identity_id = int(confirmed["identity_id"])
        connection.commit()

        # Every entry point renders the SAME merged artist.
        for entry in (
            f"attribution:{entity_a}",
            f"attribution:{entity_b}",
            "name:d-rex",
            f"identity:{identity_id}",
            f"tag:{e621_tag}",
            f"work:{work_id}",
        ):
            dossier = build_artist_dossier(database, entry)
            assert dossier["status"] == "resolved", entry
            assert dossier["identity"]["identity_id"] == identity_id, entry
            members = sorted(
                member["attribution_entity_id"]
                for member in dossier["identity"]["attribution_entities"]
            )
            assert members == sorted([entity_a, entity_b]), entry

        # The candidates section shows the confirmed pair with state.
        dossier = build_artist_dossier(database, f"attribution:{entity_a}")
        pair = next(
            c
            for c in dossier["candidates"]["attribution_candidates"]["shown"]
            if c["match_ref"] == f"attribution:{candidate_id}"
        )
        assert pair["state"] == "confirmed"
        # Membership carries the confirming candidate and decision ids.
        member = dossier["identity"]["attribution_entities"][0]
        assert member["joined_by_candidate"] == candidate_id
        assert member["joined_by_decision"] is not None


def test_ambiguous_name_returns_choices_not_selection(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        first = _entity(connection, "e:1", ("shared_name",))
        second = _entity(connection, "e:2", ("shared_name",))
        connection.commit()

        result = build_artist_dossier(database, "name:shared_name")
        assert result["status"] == "ambiguous"
        assert result["choice_count"] == 2
        selecting = {ref for choice in result["choices"] for ref in choice["select_with"]}
        assert {f"attribution:{first}", f"attribution:{second}"} <= selecting
        # No dossier was composed for a silently picked one.
        assert "identity" not in result

        # A unique name resolves directly.
        _entity(connection, "e:3", ("solo_artist",))
        connection.commit()
        resolved = build_artist_dossier(database, "name:solo_artist")
        assert resolved["status"] == "resolved"


def test_multi_artist_work_returns_choices(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        tag_a = _tag(connection, "e621", "artist_a")
        tag_b = _tag(connection, "e621", "artist_b")
        _link(connection, _entity(connection, "e:1", ("artist_a",)), tag_a)
        _link(connection, _entity(connection, "e:2", ("artist_b",)), tag_b)
        post = _post(connection, "e621", "e0", work=True)
        _tag_post(connection, post, tag_a)
        _tag_post(connection, post, tag_b)  # collaboration on one work
        connection.commit()
        work_id = int(connection.execute("SELECT work_id FROM works").fetchone()[0])

        result = build_artist_dossier(database, f"work:{work_id}")

        assert result["status"] == "ambiguous"
        assert result["choice_count"] == 2
        # The work's attribution never decides which artist renders.
        for choice in result["choices"]:
            assert "attribution:" in choice["select_with"][0]


def test_tag_only_artist_renders_with_gaps(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        tag = _tag(connection, "danbooru", "unretained")
        post = _post(connection, "danbooru", "d0")
        _tag_post(connection, post, tag)
        # An index lead spelling the tag name: the unretained artist's
        # known-but-unprobed presence (its coverage gap).
        session = connection.execute(
            """INSERT INTO discovery_sessions
                   (input_kind, live_authorized, status, step_count, started_at)
               VALUES ('local_file', 0, 'complete', 0, ?)""",
            (NOW,),
        )
        connection.execute(
            """INSERT INTO discovery_artist_leads
                   (discovery_session_id, provider, artist_native_id, artist_name,
                    matched_url, is_active, snapshot_revision, recorded_at)
               VALUES (?, 'e621', '46060', 'unretained', 'https://e621.net/artists/46060',
                       1, 'rev-v1', ?)""",
            (int(session.lastrowid), NOW),
        )
        connection.commit()

        dossier = build_artist_dossier(database, f"tag:{tag}")

        assert dossier["status"] == "resolved"
        assert dossier["identity"]["identity_id"] is None
        # The tag-anchored attribution shows; empty sections stay cited.
        assert dossier["names"]["tag_names"]["total"] == 1
        assert dossier["works"]["attributed_posts"]["total"] == 1
        assert dossier["entities"]["total"] == 0
        assert dossier["entities"]["sources"] == ["attribution_entities", "platforms"]
        assert dossier["identity"]["sources"] == [
            "identities",
            "identity_accounts",
            "identity_attribution_entities",
        ]
        # Coverage matches lead names against raw tag spellings: the lead
        # surfaces as the artist's unpromoted presence.
        leads = dossier["coverage"]["artist_leads"]
        assert leads["total"] == 1
        assert leads["shown"][0]["provider"] == "e621"
        assert leads["shown"][0]["promotion_status"] is None


def test_dossier_is_read_only(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_drex_pair(connection)
        before = _all_counts(connection)
        for entry in ("name:d-rex", "tag:1", "attribution:1", "work:1", "identity:1"):
            with contextlib.suppress(ValueError, sqlite3.Error):
                build_artist_dossier(database, entry)
        connection.commit()
        after = _all_counts(connection)

    assert before == after


def test_not_found_entries_report_cleanly(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        for entry in (
            "account:999",
            "attribution:999",
            "identity:999",
            "tag:999",
            "work:999",
            "name:nobody",
        ):
            result = build_artist_dossier(database, entry)
            assert result["status"] == "not_found", entry

        with pytest.raises(ValueError, match="entry must"):
            build_artist_dossier(database, "bogus:1")
