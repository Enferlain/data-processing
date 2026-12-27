from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import media_catalog.database as database_module
from media_catalog.database import (
    CatalogDatabase,
    SchemaVersionError,
    available_migrations,
    current_schema_version,
)


def _catalog_at_version(path: Path, version: int) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        for number, _name, sql in available_migrations()[:version]:
            connection.executescript(sql)
            connection.execute(f"PRAGMA user_version = {number}")
            connection.commit()


def test_v6_upgrade_preserves_ids_and_adds_lookup_tables(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite3"
    _catalog_at_version(path, 6)
    with sqlite3.connect(path) as connection:
        platform_id = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO posts (
                   post_id, platform_id, native_post_id, first_seen_at, last_seen_at
               ) VALUES (42, ?, 'seed', '2026-08-11T00:00:00Z', '2026-08-11T00:00:00Z')""",
            (platform_id,),
        )
        connection.commit()
    with CatalogDatabase(path) as database:
        assert database.schema_version == current_schema_version()
        assert database.connection.execute("SELECT post_id FROM posts").fetchone()[0] == 42
        assert (
            database.connection.execute("SELECT COUNT(*) FROM candidate_lookup_runs").fetchone()[0]
            == 0
        )
        assert database.doctor()["ok"] is True


def test_failed_lookup_migration_rolls_back_to_v6(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "broken.sqlite3"
    migrations = available_migrations()
    broken = (
        *migrations[:6],
        (
            7,
            "0007_broken_candidate_lookup.sql",
            "CREATE TABLE partial_lookup(value TEXT); INVALID SQL",
        ),
    )
    monkeypatch.setattr(database_module, "available_migrations", lambda: broken)
    with pytest.raises(SchemaVersionError, match="0007_broken_candidate_lookup"):
        CatalogDatabase(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 6
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name = 'partial_lookup'"
            ).fetchone()[0]
            == 0
        )
        assert list(connection.execute("PRAGMA foreign_key_check")) == []


def test_lookup_schema_enforces_seed_and_immutable_limits(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        platform_id = database.connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
        ).fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):
            database.connection.execute(
                """INSERT INTO candidate_lookup_runs (
                       platform_id, strategy, strategy_version, adapter_version, schema_version,
                       seed_revision, plan_digest, query_kind, material_digest,
                       private_query_json, request_limit, page_limit, result_limit,
                       time_limit_seconds, started_at
                   ) VALUES (?, 'source_post_url', 'lookup-v1', 'adapter-v1', 'schema-v1',
                             'revision', ?, 'source_post_url', ?, '{}', 1, 1, 1, 1,
                             '2026-08-11T00:00:00Z')""",
                (platform_id, "a" * 64, "b" * 64),
            )


_SEEDED_RUN_SQL = """INSERT INTO candidate_lookup_runs (
               platform_id, strategy, strategy_version, adapter_version, schema_version,
               seed_account_id, seed_post_id, seed_file_id, seed_revision,
               plan_digest, query_kind, material_digest, private_query_json, request_limit,
               page_limit, result_limit, time_limit_seconds, started_at, status, finished_at
           ) VALUES (?, 'declared_md5', 'lookup-v1', 'adapter-v1', 'schema-v1', ?, ?, ?,
                     'revision', ?, 'declared_md5', ?, '{}', 1, 1, 1, 1,
                     '2026-08-11T00:00:00Z', 'complete', '2026-08-11T00:00:01Z')"""
_HASH_RUN_SQL = """INSERT INTO candidate_lookup_runs (
               platform_id, strategy, strategy_version, adapter_version, schema_version,
               seed_account_id, seed_post_id, seed_file_id, seed_hash_id, seed_revision,
               plan_digest, query_kind, material_digest, private_query_json, request_limit,
               page_limit, result_limit, time_limit_seconds, started_at, status, finished_at
           ) VALUES (?, 'declared_md5', 'lookup-v1', 'adapter-v1', 'schema-v1', ?, ?, ?, ?,
                     'revision', ?, 'declared_md5', ?, '{}', 1, 1, 1, 1,
                     '2026-08-11T00:00:00Z', 'complete', '2026-08-11T00:00:01Z')"""


def _insert_run(
    connection: sqlite3.Connection,
    platform_id: int,
    *,
    seed_account_id: int | None = None,
    seed_post_id: int | None = None,
    seed_file_id: int | None = None,
    seed_hash_id: int | None = None,
) -> int:
    """Insert one finished declared-md5 run plus a child request row.

    Without a hash seed the statement names no hash column, so it also inserts
    into the pre-upgrade table.
    """
    if seed_hash_id is None:
        sql, seeds = _SEEDED_RUN_SQL, (seed_account_id, seed_post_id, seed_file_id)
    else:
        sql, seeds = _HASH_RUN_SQL, (seed_account_id, seed_post_id, seed_file_id, seed_hash_id)
    cursor = connection.execute(sql, (platform_id, *seeds, "a" * 64, "b" * 64))
    run_id = int(cursor.lastrowid)
    connection.execute(
        """INSERT INTO candidate_lookup_requests (
               candidate_lookup_run_id, attempt_number, request_identity, state, started_at
           ) VALUES (?, 1, 'danbooru:posts.json', 'running', '2026-08-11T00:00:00Z')""",
        (run_id,),
    )
    return run_id


def test_hash_seed_upgrade_and_replay_preserve_runs_and_children(tmp_path: Path) -> None:
    """A catalog at the pre-hash-seed schema upgrades with every account, post,
    and file seeded run, its id, and its request child intact; a rewound
    user_version (the repair path) replays the rebuild with the same result."""
    path = tmp_path / "catalog.sqlite3"
    previous = current_schema_version() - 1
    _catalog_at_version(path, previous)
    with sqlite3.connect(path) as connection:
        danbooru = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
        ).fetchone()[0]
        x = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO posts (
                   post_id, platform_id, native_post_id, first_seen_at, last_seen_at
               ) VALUES (42, ?, 'seed', '2026-08-11T00:00:00Z', '2026-08-11T00:00:00Z')""",
            (danbooru,),
        )
        account_id = connection.execute(
            """INSERT INTO accounts (
                   platform_id, native_account_id, first_seen_at, last_seen_at
               ) VALUES (?, '900', '2026-08-11T00:00:00Z', '2026-08-11T00:00:00Z')""",
            (x,),
        ).lastrowid
        session_id = connection.execute(
            """INSERT INTO discovery_sessions (input_kind, status, started_at)
               VALUES ('local_file', 'complete', '2026-08-11T00:00:00Z')"""
        ).lastrowid
        file_seed_id = connection.execute(
            """INSERT INTO discovery_file_seeds (
                   discovery_session_id, verified_md5, verified_sha256, byte_size,
                   source_path, observed_at
               ) VALUES (?, ?, ?, 1, '/tmp/seed.png', '2026-08-11T00:00:00Z')""",
            (session_id, "c" * 32, "d" * 64),
        ).lastrowid
        expected = {
            _insert_run(connection, x, seed_account_id=account_id): ("seed_account_id", account_id),
            _insert_run(connection, danbooru, seed_post_id=42): ("seed_post_id", 42),
            _insert_run(connection, danbooru, seed_file_id=file_seed_id): (
                "seed_file_id",
                file_seed_id,
            ),
        }
        connection.commit()

    def assert_preserved() -> None:
        with CatalogDatabase(path) as database:
            connection = database.connection
            assert (
                connection.execute("PRAGMA user_version").fetchone()[0] == current_schema_version()
            )
            for run_id, (column, value) in expected.items():
                row = connection.execute(
                    "SELECT * FROM candidate_lookup_runs WHERE candidate_lookup_run_id = ?",
                    (run_id,),
                ).fetchone()
                assert row[column] == value
                assert row["seed_hash_id"] is None
                assert (
                    connection.execute(
                        "SELECT COUNT(*) FROM candidate_lookup_requests "
                        "WHERE candidate_lookup_run_id = ?",
                        (run_id,),
                    ).fetchone()[0]
                    == 1
                )
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type = 'index' "
                    "AND tbl_name = 'candidate_lookup_runs' "
                    "AND name LIKE 'candidate_lookup_runs_%'"
                ).fetchone()[0]
                == 7
            )
            with pytest.raises(sqlite3.IntegrityError, match="inputs are immutable"):
                connection.execute("UPDATE candidate_lookup_runs SET seed_hash_id = 1")

    assert_preserved()

    raw = sqlite3.connect(path)
    raw.execute(f"PRAGMA user_version = {previous}")
    raw.commit()
    raw.close()

    assert_preserved()


def test_lookup_run_accepts_exactly_one_hash_seed(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        x = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
        ).fetchone()[0]
        account_id = connection.execute(
            """INSERT INTO accounts (
                   platform_id, native_account_id, first_seen_at, last_seen_at
               ) VALUES (?, '900', '2026-08-11T00:00:00Z', '2026-08-11T00:00:00Z')""",
            (x,),
        ).lastrowid
        hash_seed_id = connection.execute(
            "INSERT INTO discovery_hash_seeds (md5, created_at) VALUES (?, ?)",
            ("A" * 32, "2026-12-25T00:00:00Z"),
        ).lastrowid
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO discovery_hash_seeds (md5, created_at) VALUES (?, ?)",
                ("a" * 32, "2026-12-25T00:00:01Z"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            _insert_run(connection, x, seed_account_id=account_id, seed_hash_id=hash_seed_id)
        run_id = _insert_run(connection, x, seed_hash_id=hash_seed_id)
        stored = connection.execute(
            "SELECT seed_hash_id FROM candidate_lookup_runs WHERE candidate_lookup_run_id = ?",
            (run_id,),
        ).fetchone()[0]
        assert stored == hash_seed_id
