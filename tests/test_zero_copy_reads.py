"""Regression tests for zero-copy read-only catalog access (audit Phase 1).

Ensures ordinary inspection, planning, and export paths never fall back to
full-database in-memory deserialization or ``snapshot_connection`` copies,
while preserving sidecar safety, schema validation, query_only enforcement,
and transaction snapshot consistency.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import media_catalog.database as database_module
import media_catalog.persistence.reads as reads_module
from media_catalog.acquisition.planning import (
    AcquisitionSelection,
    check_planned_item_current,
    plan_acquisition,
)
from media_catalog.acquisition.queries import AcquisitionQueryService
from media_catalog.backup import backup_catalog, backup_doctor_section
from media_catalog.candidate_lookup.queries import list_lookup_runs
from media_catalog.database import CatalogDatabase, SchemaVersionError, current_schema_version
from media_catalog.library.planning import target_capabilities
from media_catalog.library.queries import list_library_expansions
from media_catalog.media_queries import MediaQueryService
from media_catalog.projections.service import plan_export
from media_catalog.remote_sync.queries import list_remote_runs
from media_catalog.storage.queries import list_assets


def _seed_catalog(path: Path) -> int:
    with CatalogDatabase(path) as database, database.transaction():
        platform_id = int(
            database.connection.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
            ).fetchone()[0]
        )
        account_id = int(
            database.connection.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (
                       ?, 'acc-1', 'available',
                       '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                   )""",
                (platform_id,),
            ).lastrowid
        )
        post_id = int(
            database.connection.execute(
                """INSERT INTO posts (
                       platform_id, native_post_id, first_seen_at, last_seen_at
                   ) VALUES (?, 'post-1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
                (platform_id,),
            ).lastrowid
        )
        occurrence_id = int(
            database.connection.execute(
                """INSERT INTO media_occurrences (
                       post_id, source_key, media_index, media_type, remote_url,
                       availability, observed_at
                   ) VALUES (?, 'occ:0', 0, 'image/png',
                             'https://i.pximg.net/test.png', 'available',
                             '2026-01-01T00:00:00Z')""",
                (post_id,),
            ).lastrowid
        )
    assert account_id > 0
    return occurrence_id


def test_open_read_only_query_ignores_snapshot_limit_and_opt_in_immutable_writes_no_sidecars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "catalog #1.sqlite3"
    _seed_catalog(path)
    with sqlite3.connect(path) as checkpoint:
        checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before_files = tuple(sorted(item.name for item in tmp_path.iterdir()))
    before_bytes = path.read_bytes()

    monkeypatch.setattr(database_module, "READ_ONLY_SNAPSHOT_LIMIT", 1)

    # Explicit immutable=True (for verified offline snapshots) writes zero sidecars.
    with CatalogDatabase.open_read_only_query(path, immutable=True) as database:
        assert database.schema_version == current_schema_version()
        assert database.search_backend == "like"
        assert database.connection.execute("PRAGMA query_only").fetchone()[0] == 1
        assert database.connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert database.summary()["posts"] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            database.connection.execute("CREATE TABLE forbidden(x INT)")

    assert tuple(sorted(item.name for item in tmp_path.iterdir())) == before_files
    assert path.read_bytes() == before_bytes

    # DELETE-mode files also write zero sidecars under default transactional mode=ro.
    delete_path = tmp_path / "delete_mode.sqlite3"
    _seed_catalog(delete_path)
    with sqlite3.connect(delete_path) as conn:
        conn.execute("PRAGMA journal_mode = DELETE")
    delete_before = {item.name for item in tmp_path.iterdir()}
    with CatalogDatabase.open_read_only_query(delete_path) as database:
        assert database.summary()["posts"] == 1
        assert database.connection.execute("PRAGMA query_only").fetchone()[0] == 1
    assert {item.name for item in tmp_path.iterdir()} == delete_before


def test_open_read_only_query_default_is_safe_across_concurrent_writes_and_wal_transitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cleanly checkpointed WAL catalogs must NOT use immutable=1 by default."""
    path = tmp_path / "live_wal.sqlite3"
    _seed_catalog(path)
    with sqlite3.connect(path) as checkpoint:
        checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    monkeypatch.setattr(database_module, "READ_ONLY_SNAPSHOT_LIMIT", 1)

    # Header-only (32-byte) WAL file must fail closed under immutable=True.
    wal_path = Path(f"{path}-wal")
    wal_path.write_bytes(b"\x00" * 32)
    with pytest.raises(SchemaVersionError, match="non-empty WAL"):
        CatalogDatabase.open_read_only_query(path, immutable=True)
    wal_path.unlink()

    # Open reader on a cleanly checkpointed WAL catalog while a writer commits and checkpoints.
    with reads_module.read_connection(path) as reader:
        assert reader.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 1
        writer = sqlite3.connect(path, timeout=5.0)
        try:
            writer.execute("PRAGMA journal_mode = WAL")
            writer.execute(
                """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
                   VALUES (
                       (SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                       'concurrent-post-2', '2026-01-02T00:00:00Z', '2026-01-02T00:00:00Z'
                   )"""
            )
            writer.commit()
            # Reader still sees its pinned MVCC snapshot of 1 row even across concurrent commit.
            assert reader.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 1
        finally:
            writer.close()

    # Next read transaction sees the committed row cleanly.
    with reads_module.read_connection(path) as reader:
        assert reader.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2
        assert reader.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    # Concurrent DELETE -> WAL transition under default transactional read-only access.
    trans = tmp_path / "transition.sqlite3"
    _seed_catalog(trans)
    with sqlite3.connect(trans) as conn:
        conn.execute("PRAGMA journal_mode = DELETE")
    with reads_module.read_connection(trans) as reader:
        assert reader.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 1
        with (
            sqlite3.connect(trans, timeout=5.0) as writer,
            pytest.raises(sqlite3.OperationalError, match="locked"),
        ):
            writer.execute("PRAGMA journal_mode = WAL")
    # Once reader releases its SHARED lock, DELETE -> WAL succeeds and stays readable.
    with sqlite3.connect(trans, timeout=5.0) as writer:
        assert writer.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
        writer.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               VALUES (
                   (SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                   'post-after-wal', '2026-01-03T00:00:00Z', '2026-01-03T00:00:00Z'
               )"""
        )
        writer.commit()
    with reads_module.read_connection(trans) as reader:
        assert reader.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2


def test_open_read_only_query_rejects_symlinks_and_unsafe_sidecars(tmp_path: Path) -> None:
    path = tmp_path / "real.sqlite3"
    _seed_catalog(path)
    link = tmp_path / "link.sqlite3"
    link.symlink_to(path)
    with pytest.raises(sqlite3.OperationalError, match="unable to open"):
        CatalogDatabase.open_read_only_query(link)

    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    wal_link = Path(f"{path}-wal")
    target = tmp_path / "dummy.wal"
    target.write_bytes(b"")
    wal_link.unlink(missing_ok=True)
    wal_link.symlink_to(target)
    with pytest.raises(SchemaVersionError, match="unsafe WAL"):
        CatalogDatabase.open_read_only_query(path)
    wal_link.unlink()

    shm_link = Path(f"{path}-shm")
    shm_link.unlink(missing_ok=True)
    shm_link.symlink_to(target)
    with pytest.raises(SchemaVersionError, match="unsafe SHM"):
        CatalogDatabase.open_read_only_query(path)


def test_open_read_only_query_reads_active_wal_with_snapshot_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "wal.sqlite3"
    _seed_catalog(path)
    monkeypatch.setattr(database_module, "READ_ONLY_SNAPSHOT_LIMIT", 1)

    writer = sqlite3.connect(path)
    try:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               VALUES (
                   (SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                   'wal-post-2', '2026-01-02T00:00:00Z', '2026-01-02T00:00:00Z'
               )"""
        )
        writer.commit()
        assert Path(f"{path}-wal").stat().st_size > 32

        with pytest.raises(SchemaVersionError, match="WAL frames"):
            CatalogDatabase.open_read_only_query(path, allow_wal=False)

        with reads_module.read_connection(path) as connection:
            count_before = connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
            assert count_before == 2
            writer.execute(
                """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
                   VALUES (
                       (SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                       'wal-post-3', '2026-01-03T00:00:00Z', '2026-01-03T00:00:00Z'
                   )"""
            )
            writer.commit()
            # Inside the same read transaction, snapshot stays at 2.
            count_same_tx = connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
            assert count_same_tx == 2

        with reads_module.read_connection(path) as connection:
            assert connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 3
    finally:
        writer.close()


def test_open_read_only_query_rejects_bad_paths_journals_and_schemas(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "nope" / "catalog.sqlite3"
    with pytest.raises(sqlite3.OperationalError, match="unable to open"):
        CatalogDatabase.open_read_only_query(missing)
    assert not missing.parent.exists()

    journal_db = tmp_path / "journal.sqlite3"
    _seed_catalog(journal_db)
    with sqlite3.connect(journal_db) as conn:
        conn.execute("PRAGMA journal_mode = DELETE")
    Path(f"{journal_db}-journal").write_bytes(b"pending rollback")
    with pytest.raises(SchemaVersionError, match="pending rollback journal"):
        CatalogDatabase.open_read_only_query(journal_db)

    old_db = tmp_path / "old.sqlite3"
    _seed_catalog(old_db)
    with sqlite3.connect(old_db) as conn:
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute(f"PRAGMA user_version = {current_schema_version() - 1}")
    with pytest.raises(SchemaVersionError, match=r"backup.*migration"):
        CatalogDatabase.open_read_only_query(old_db)


def test_ordinary_surfaces_work_above_snapshot_limit_without_copying(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "catalog.sqlite3"
    occurrence_id = _seed_catalog(path)

    def forbid_snapshot(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("snapshot_connection must not be called on ordinary read paths")

    monkeypatch.setattr(database_module, "READ_ONLY_SNAPSHOT_LIMIT", 1)
    monkeypatch.setattr(database_module, "snapshot_connection", forbid_snapshot)
    monkeypatch.setattr(reads_module, "snapshot_connection", forbid_snapshot)

    # Path-based inspection and export surfaces succeed regardless of size cap.
    assert MediaQueryService(path).list()["count"] == 1
    assert MediaQueryService(path).show(occurrence_id) is not None
    assert list_assets(path) == []
    assert AcquisitionQueryService(path).runs() == []
    assert list_lookup_runs(path)["count"] == 0
    assert list_remote_runs(path) == []
    assert list_library_expansions(path)["count"] == 0
    assert plan_export(path, kind="posts", limit=10)["preview"] is True
    assert target_capabilities(path, "account:1")["target"]["catalog_id"] == 1

    # Live-connection planning/revalidation never invokes snapshot_connection.
    with CatalogDatabase(path) as database:
        assert database.connection.execute("PRAGMA query_only").fetchone()[0] == 0
        preview = plan_acquisition(
            database,
            [AcquisitionSelection(occurrence_id, "primary")],
            max_items=1,
        )
        assert len(preview.items) == 1
        current, reason = check_planned_item_current(database, preview.items[0])
        assert (current, reason) == (True, None)
        assert database.connection.execute("PRAGMA query_only").fetchone()[0] == 0
        assert not database.connection.in_transaction


def test_backup_doctor_reports_lag_without_failing(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite3"
    _seed_catalog(path)
    result = backup_catalog(path)
    manifest_text = result.manifest_path.read_text(encoding="utf-8")
    result.manifest_path.write_text(
        manifest_text.replace(
            '"created_at": "' + __import__("json").loads(manifest_text)["created_at"] + '"',
            '"created_at": "2026-01-01T00:00:00Z"',
        ),
        encoding="utf-8",
    )
    section = backup_doctor_section(path)["backup"]
    assert section["ok"] is True
    assert section["digest"] == "verified"
    assert section["age_hours"] > 24 * 7
    assert "days old" in section["warning"]

    # Naive created_at (no timezone suffix) must not crash with TypeError.
    result.manifest_path.write_text(
        manifest_text.replace(
            '"created_at": "' + __import__("json").loads(manifest_text)["created_at"] + '"',
            '"created_at": "2026-01-01T00:00:00"',
        ),
        encoding="utf-8",
    )
    naive_section = backup_doctor_section(path)["backup"]
    assert naive_section["ok"] is True
    assert naive_section["age_hours"] > 24 * 7


def test_read_connection_preserves_existing_live_transaction(tmp_path: Path) -> None:
    path = tmp_path / "tx.sqlite3"
    _seed_catalog(path)
    with CatalogDatabase(path) as db:
        db.connection.execute("BEGIN")
        db.connection.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               VALUES (
                   (SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                   'uncommitted-1', '2026-01-02T00:00:00Z', '2026-01-02T00:00:00Z'
               )"""
        )
        with reads_module.read_connection(db) as conn:
            assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2
        assert db.connection.in_transaction
        assert db.connection.execute("PRAGMA query_only").fetchone()[0] == 0
        db.connection.rollback()
        assert db.connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 1
