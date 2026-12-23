"""Tests for Phase 2 search, collection browsing, resolve report, and raw inspection."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from media_catalog.cli import main
from media_catalog.database import CatalogDatabase, current_schema_version
from media_catalog.projections.observations import list_observations
from media_catalog.projections.search import search_catalog
from media_catalog.remote_sync.queries import get_raw_observation, list_raw_observations
from media_catalog.resolution.report import resolution_state_report


def _seed_rich_catalog(path: Path) -> dict[str, int]:
    with CatalogDatabase(path) as db, db.transaction():
        conn = db.connection
        x_pid = int(
            conn.execute("SELECT platform_id FROM platforms WHERE platform_key = 'x'").fetchone()[0]
        )
        sankaku_pid = int(
            conn.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'sankaku'"
            ).fetchone()[0]
        )
        raw_payload = json.dumps(
            {
                "id": "123",
                "api_key": "super-secret-value",
                "image_url": "https://example.com/pic.png?api_key=leak&token=tok&ok=1",
                "local_path": "/home/user/private/secret.png",
                "nested": {"authorization": "Bearer xyz", "title": "safe"},
            }
        ).encode("utf-8")
        payload_id = int(
            conn.execute(
                """INSERT INTO raw_payloads (sha256, media_type, payload, byte_size)
                   VALUES (?, 'application/json', ?, ?)""",
                ("a" * 64, raw_payload, len(raw_payload)),
            ).lastrowid
        )
        raw_obs_id = int(
            conn.execute(
                """INSERT INTO raw_observations (
                       raw_payload_id, platform_id, object_kind, native_id,
                       media_type, status, observed_at
                   ) VALUES (?, ?, 'post', '123', 'application/json', '200',
                             '2026-12-01T00:00:00Z')""",
                (payload_id, x_pid),
            ).lastrowid
        )
        acc_id = int(
            conn.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (
                       ?, 'u1', 'available',
                       '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z'
                   )""",
                (x_pid,),
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO account_snapshots (
                   account_id, observed_at, handle, display_name, bio,
                   snapshot_digest, raw_observation_id
               ) VALUES (?, '2026-12-01T00:00:00Z', 'ocean_artist', 'Ocean Painter',
                         'watercolor seascapes', ?, ?)""",
            (acc_id, "b" * 64, raw_obs_id),
        )
        x_post_id = int(
            conn.execute(
                """INSERT INTO posts (
                       platform_id, native_post_id, text_content, canonical_url,
                       first_seen_at, last_seen_at, raw_observation_id
                   ) VALUES (?, 'x1', 'sunlight over waves', 'https://x.com/u1/status/1?s=20',
                             '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', ?)""",
                (x_pid, raw_obs_id),
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO post_participants (post_id, account_id, role, raw_observation_id)
               VALUES (?, ?, 'author', ?)""",
            (x_post_id, acc_id, raw_obs_id),
        )
        conn.execute(
            """INSERT INTO observations (
                   subject_kind, subject_id, event_type, source_kind,
                   source_event_key, observed_at, raw_observation_id
               ) VALUES ('post', ?, 'bookmarked', 'xarchive', 'ev-1',
                         '2026-12-01T00:00:00Z', ?)""",
            (x_post_id, raw_obs_id),
        )
        # Sankaku attribution artist + tag (no author participants)
        sankaku_post_id = int(
            conn.execute(
                """INSERT INTO posts (
                       platform_id, native_post_id, first_seen_at, last_seen_at
                   ) VALUES (?, 's1', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
                (sankaku_pid,),
            ).lastrowid
        )
        tag_id = int(
            conn.execute(
                """INSERT INTO tags (
                       platform_id, category, name, normalization_version, post_count
                   ) VALUES (?, 'artist', 'butterchalk', 'sankaku-v1', 42)""",
                (sankaku_pid,),
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
               VALUES (?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
            (sankaku_post_id, tag_id),
        )
        entity_id = int(
            conn.execute(
                """INSERT INTO attribution_entities (
                       platform_id, provider_attribution_id, adapter_version,
                       first_seen_at, last_seen_at
                   ) VALUES (?, 'attr-1', 'sankaku-v1',
                             '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
                (sankaku_pid,),
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO attribution_names (
                   attribution_entity_id, name, name_kind, observed_at, raw_observation_id
               ) VALUES (?, 'ButterChalk', 'primary', '2026-12-01T00:00:00Z', ?)""",
            (entity_id, raw_obs_id),
        )
        conn.execute(
            """INSERT INTO attribution_names (
                   attribution_entity_id, name, name_kind, observed_at, raw_observation_id
               ) VALUES (?, 'chalk_alias', 'alias', '2026-12-01T00:00:00Z', ?)""",
            (entity_id, raw_obs_id),
        )
        conn.execute(
            """INSERT INTO attribution_tag_links (
                   attribution_entity_id, tag_id, observed_at, raw_observation_id
               ) VALUES (?, ?, '2026-12-01T00:00:00Z', ?)""",
            (entity_id, tag_id, raw_obs_id),
        )
        identity_id = int(
            conn.execute(
                "INSERT INTO identities (created_at, label) VALUES ('2026-12-01T00:00:00Z', 'bc')"
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO identity_attribution_entities (
                   identity_id, attribution_entity_id, added_at
               ) VALUES (?, ?, '2026-12-01T00:00:00Z')""",
            (identity_id, entity_id),
        )
    return {
        "raw_obs_id": raw_obs_id,
        "x_post_id": x_post_id,
        "sankaku_post_id": sankaku_post_id,
        "entity_id": entity_id,
        "identity_id": identity_id,
    }


def test_incremental_fts_triggers_and_read_only_search(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite3"
    ids = _seed_rich_catalog(path)

    with sqlite3.connect(path) as checkpoint:
        checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before_bytes = path.read_bytes()
    before_files = tuple(sorted(p.name for p in tmp_path.iterdir()))

    # Search finds attribution artist alias and linked sankaku post with ZERO writes.
    alias_res = search_catalog(path, "chalk_alias")
    assert alias_res["search_backend"] == "fts5"
    assert alias_res["attributions"][0]["attribution_entity_id"] == ids["entity_id"]
    assert alias_res["attributions"][0]["identity_id"] == ids["identity_id"]
    assert [r["post"] for r in alias_res["results"]] == ["sankaku:s1"]

    # Search finds tag spelling and linked sankaku post.
    tag_res = search_catalog(path, "butterchalk")
    assert tag_res["tags"][0]["name"] == "butterchalk"
    assert [r["post"] for r in tag_res["results"]] == ["sankaku:s1"]

    # Search finds author bio updated by account_snapshots trigger without rebuild.
    bio_res = search_catalog(path, "seascapes")
    assert [r["post"] for r in bio_res["results"]] == ["x:x1"]

    # Confirm zero writes or sidecars.
    assert path.read_bytes() == before_bytes
    assert tuple(sorted(p.name for p in tmp_path.iterdir())) == before_files

    # Updating post text refreshes post_search incrementally without rebuild.
    with CatalogDatabase(path) as db, db.transaction():
        db.connection.execute(
            "UPDATE posts SET text_content = 'golden lanterns' WHERE post_id = ?",
            (ids["x_post_id"],),
        )
    assert [r["post"] for r in search_catalog(path, "lanterns")["results"]] == ["x:x1"]
    assert search_catalog(path, "sunlight")["results"] == []


def test_observations_browse_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "catalog.sqlite3"
    _seed_rich_catalog(path)

    page = list_observations(path, event_type="bookmarked")
    assert page["count"] == 1
    row = page["results"][0]
    assert row["post"] == "x:x1"
    assert row["source_kind"] == "xarchive"
    assert row["canonical_url"] == "https://x.com/u1/status/1"  # query stripped

    main(["observations", str(path), "--event", "bookmarked", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1


def test_resolve_report_cli_and_schema(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "catalog.sqlite3"
    _seed_rich_catalog(path)

    with CatalogDatabase(path) as db:
        assert db.schema_version == current_schema_version()
        rep = resolution_state_report(db.connection)
        assert rep["identities"]["total"] == 1
        assert rep["identities"]["membership_mix"]["entity_only"] == 1

    main(["resolve", "report", str(path), "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["identities"]["total"] == 1
    assert out["candidates"]["confirmed_attribution_unmembered"] == 0


def test_raw_inspection_redacts_secrets_and_truncates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "catalog.sqlite3"
    ids = _seed_rich_catalog(path)

    listed = list_raw_observations(path, platform="x")
    assert listed["count"] == 1
    assert "payload" not in listed["results"][0]

    shown = get_raw_observation(path, ids["raw_obs_id"])
    assert shown is not None
    assert shown["truncated"] is False
    preview = shown["payload_preview"]
    assert preview["api_key"] == "[redacted]"
    assert preview["nested"]["authorization"] == "[redacted]"
    assert preview["local_path"] == "<redacted-path>"
    assert "leak" not in preview["image_url"]
    assert "token=tok" not in preview["image_url"]
    assert "ok=1" in preview["image_url"]

    truncated = get_raw_observation(path, ids["raw_obs_id"], max_bytes=40)
    assert truncated is not None
    assert truncated["truncated"] is True
    assert truncated["payload_format"] == "json_truncated"

    main(["raw", "show", str(path), str(ids["raw_obs_id"]), "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["payload_preview"]["api_key"] == "[redacted]"


def test_search_cli_read_only_and_rebuild_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "catalog.sqlite3"
    _seed_rich_catalog(path)

    main(["search", str(path), "butterchalk", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["search_backend"] == "fts5"
    assert len(out["attributions"]) == 1
    assert len(out["tags"]) == 1

    # Explicit rebuild flag returns counts.
    main(["search", str(path), "butterchalk", "--rebuild", "--json"])
    rebuilt = json.loads(capsys.readouterr().out)
    assert rebuilt["rebuilt"]["posts"] == 2
    assert rebuilt["rebuilt"]["attribution_names"] == 2
    assert rebuilt["rebuilt"]["tags"] == 1


def test_partial_fts_table_falls_back_to_like_until_rebuilt(tmp_path: Path) -> None:
    path = tmp_path / "partial.sqlite3"
    _seed_rich_catalog(path)
    # Simulate an upgraded catalog whose FTS sentinel was cleared while a new
    # row fires triggers into post_search (partial population).
    with CatalogDatabase(path) as db, db.transaction():
        db.connection.execute("DELETE FROM search_index_state")
        x_pid = int(
            db.connection.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
            ).fetchone()[0]
        )
        db.connection.execute(
            """INSERT INTO posts (
                   platform_id, native_post_id, text_content, first_seen_at, last_seen_at
               ) VALUES (
                   ?, 'new1', 'brand new row',
                   '2026-12-02T00:00:00Z', '2026-12-02T00:00:00Z'
               )""",
            (x_pid,),
        )
        # database.search() must fall back to LIKE and still find pre-upgrade rows.
        res = db.search("sunlight")
        assert res["search_backend"] == "like"
        assert [r["post"] for r in res["results"]] == ["x:x1"]
    # search_catalog() must also fall back to LIKE and find pre-upgrade rows.
    cat_res = search_catalog(path, "sunlight")
    assert cat_res["backends"]["posts"] == "like"
    assert [r["post"] for r in cat_res["results"]] == ["x:x1"]

    # After explicit rebuild, all lanes mark ready and use FTS5.
    with CatalogDatabase(path) as db:
        db.rebuild_search_index()
    rebuilt_res = search_catalog(path, "sunlight")
    assert rebuilt_res["search_backend"] == "fts5"
    assert [r["post"] for r in rebuilt_res["results"]] == ["x:x1"]


def test_fts_triggers_cover_participant_delete_and_snapshot_update(tmp_path: Path) -> None:
    path = tmp_path / "triggers.sqlite3"
    ids = _seed_rich_catalog(path)
    # Repair snapshot bio in place (like imports/backfill.py does).
    with CatalogDatabase(path) as db, db.transaction():
        db.connection.execute(
            "UPDATE account_snapshots SET bio = 'celestial inkwork' WHERE handle = 'ocean_artist'"
        )
    assert [r["post"] for r in search_catalog(path, "celestial")["results"]] == ["x:x1"]
    assert search_catalog(path, "seascapes")["results"] == []

    # Delete author participant link — stale author text must disappear from FTS.
    with CatalogDatabase(path) as db, db.transaction():
        db.connection.execute(
            "DELETE FROM post_participants WHERE post_id = ? AND role = 'author'",
            (ids["x_post_id"],),
        )
    assert search_catalog(path, "celestial")["results"] == []


def test_search_rejects_nul_byte_and_empty_query(tmp_path: Path) -> None:
    path = tmp_path / "nul.sqlite3"
    _seed_rich_catalog(path)
    with pytest.raises(ValueError, match="NUL"):
        search_catalog(path, "a\x00b")
    with CatalogDatabase(path) as db:
        with pytest.raises(ValueError, match="NUL"):
            db.search("a\x00b")
        assert db.search("   ")["results"] == []


def test_raw_redacts_text_xml_userinfo_windows_and_preserves_user_id(tmp_path: Path) -> None:
    path = tmp_path / "raw_sec.sqlite3"
    with CatalogDatabase(path) as db, db.transaction():
        conn = db.connection
        pid = int(
            conn.execute("SELECT platform_id FROM platforms WHERE platform_key = 'x'").fetchone()[0]
        )
        text_body = (
            b"GET https://admin:secret@example.com/p?API_KEY=k1&token=t1#access_token=f1 "
            b"Authorization: Bearer abc123 path=C:\\Users\\bob\\key.pem"
        )
        tp_id = int(
            conn.execute(
                """INSERT INTO raw_payloads (sha256, media_type, payload, byte_size)
                   VALUES (?, 'text/html', ?, ?)""",
                ("c" * 64, text_body, len(text_body)),
            ).lastrowid
        )
        text_obs_id = int(
            conn.execute(
                """INSERT INTO raw_observations (
                       raw_payload_id, platform_id, object_kind, native_id,
                       media_type, status, observed_at
                   ) VALUES (?, ?, 'post', 't1', 'text/html', '200', '2026-12-01T00:00:00Z')""",
                (tp_id, pid),
            ).lastrowid
        )
        json_body = json.dumps(
            {
                "user_id": 12345,
                "bad_url": "https://[::1/bad?token=secret",
                "win_path": "C:\\Users\\bob\\file.png",
                "x-api-key": "leak-me",
            }
        ).encode()
        jp_id = int(
            conn.execute(
                """INSERT INTO raw_payloads (sha256, media_type, payload, byte_size)
                   VALUES (?, 'application/json', ?, ?)""",
                ("d" * 64, json_body, len(json_body)),
            ).lastrowid
        )
        json_obs_id = int(
            conn.execute(
                """INSERT INTO raw_observations (
                       raw_payload_id, platform_id, object_kind, native_id,
                       media_type, status, observed_at
                   ) VALUES (?, ?, 'post', 'j1', 'application/json', '200',
                             '2026-12-01T00:00:00Z')""",
                (jp_id, pid),
            ).lastrowid
        )

    shown_text = get_raw_observation(path, text_obs_id)
    assert shown_text is not None
    t_prev = shown_text["payload_preview"]
    assert "admin:secret" not in t_prev
    assert "k1" not in t_prev
    assert "t1" not in t_prev
    assert "f1" not in t_prev
    assert "abc123" not in t_prev
    assert "key.pem" not in t_prev

    shown_json = get_raw_observation(path, json_obs_id)
    assert shown_json is not None
    assert shown_json["payload_format"] == "json"
    j_prev = shown_json["payload_preview"]
    assert j_prev["user_id"] == 12345
    assert j_prev["x-api-key"] == "[redacted]"
    assert "secret" not in j_prev["bad_url"]
    assert j_prev["win_path"] == "<redacted-path>"


def test_resolve_report_detects_split_identity(tmp_path: Path) -> None:
    path = tmp_path / "split.sqlite3"
    ids = _seed_rich_catalog(path)
    with CatalogDatabase(path) as db, db.transaction():
        conn = db.connection
        pid = int(
            conn.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'sankaku'"
            ).fetchone()[0]
        )
        ent2 = int(
            conn.execute(
                """INSERT INTO attribution_entities (
                       platform_id, provider_attribution_id, adapter_version,
                       first_seen_at, last_seen_at
                   ) VALUES (?, 'attr-2', 'sankaku-v1',
                             '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
                (pid,),
            ).lastrowid
        )
        id2 = int(
            conn.execute(
                "INSERT INTO identities (created_at, label) VALUES ('2026-12-01T00:00:00Z', 'i2')"
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO identity_attribution_entities (
                   identity_id, attribution_entity_id, added_at
               ) VALUES (?, ?, '2026-12-01T00:00:00Z')""",
            (id2, ent2),
        )
        conn.execute(
            """INSERT INTO attribution_match_candidates (
                   candidate_key, subject_attribution_id, target_attribution_id,
                   relation_kind, current_state, score, score_version,
                   score_components_json, created_at, updated_at
               ) VALUES (?, ?, ?, 'same_identity', 'confirmed', 1.0, 'v1', '{}',
                         '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
            ("e" * 64, ids["entity_id"], ent2),
        )
        rep = resolution_state_report(conn)
        assert rep["candidates"]["confirmed_attribution_unmembered"] == 0
        assert rep["candidates"]["confirmed_attribution_split_identity"] == 1
