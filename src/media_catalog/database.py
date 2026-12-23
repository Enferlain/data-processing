from __future__ import annotations

import os
import sqlite3
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from importlib import resources
from pathlib import Path
from typing import Any

MIGRATION_PACKAGE = "media_catalog.migrations"
READ_ONLY_SNAPSHOT_LIMIT = 512 * 1024 * 1024


class SchemaVersionError(RuntimeError):
    """Raised when a catalog schema cannot be used by this software."""


def available_migrations() -> tuple[tuple[int, str, str], ...]:
    migrations: list[tuple[int, str, str]] = []
    root = resources.files(MIGRATION_PACKAGE)
    for item in root.iterdir():
        if not item.name.endswith(".sql"):
            continue
        prefix, separator, _ = item.name.partition("_")
        if not separator or not prefix.isdigit():
            raise SchemaVersionError(f"invalid packaged migration name: {item.name}")
        migrations.append((int(prefix), item.name, item.read_text(encoding="utf-8")))
    migrations.sort()
    versions = [version for version, _, _ in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise SchemaVersionError(f"migration versions must be contiguous from 1: {versions}")
    return tuple(migrations)


def snapshot_connection(database: CatalogDatabase) -> sqlite3.Connection:
    """A read-only in-memory snapshot of the catalog for offline planning.

    sqlite3 backup blocks indefinitely when the source connection holds an
    open write transaction (found live twice: discovery provider steps
    2026-11-04, acquisition planning fixtures 2026-11-05).  Any pending
    writes are committed first so the snapshot is consistent and the backup
    cannot deadlock; readers on clean connections are unaffected.
    """
    if database.connection.in_transaction:
        database.connection.commit()
    snapshot = sqlite3.connect(":memory:")
    snapshot.row_factory = sqlite3.Row
    try:
        database.connection.backup(snapshot)
        snapshot.execute("PRAGMA query_only = ON")
    except BaseException:
        snapshot.close()
        raise
    return snapshot


@contextmanager
def read_only_connection(
    database: CatalogDatabase | Path | str,
    *,
    allow_wal: bool = True,
    immutable: bool = False,
) -> Iterator[sqlite3.Connection]:
    """Yield a query-only connection inside a deferred read transaction.

    Owning the ``BEGIN``/``ROLLBACK`` boundary here keeps transaction
    lifecycle strictly inside ``database.py`` while giving every read-side
    consumer zero-copy access and multi-statement snapshot consistency:

    - a live :class:`CatalogDatabase` is queried directly on its connection
      with ``PRAGMA query_only = ON`` restored on exit (and its existing
      transaction state left untouched when one is already active);
    - a path or string is opened via :meth:`CatalogDatabase.open_read_only_query`
      with ``BEGIN`` executed before the schema-version check so the check and
      caller queries share one consistent snapshot, and closed on exit.
    """
    if isinstance(database, CatalogDatabase):
        connection = database.connection
        prior_query_only = int(connection.execute("PRAGMA query_only").fetchone()[0])
        started_tx = not connection.in_transaction
        try:
            if not prior_query_only:
                connection.execute("PRAGMA query_only = ON")
            if started_tx:
                connection.execute("BEGIN")
            yield connection
        finally:
            if started_tx and connection.in_transaction:
                with suppress(sqlite3.Error):
                    connection.execute("ROLLBACK")
            if not prior_query_only:
                with suppress(sqlite3.Error):
                    connection.execute("PRAGMA query_only = OFF")
        return

    catalog = CatalogDatabase.open_read_only_query(
        Path(database),
        allow_wal=allow_wal,
        immutable=immutable,
        _begin_transaction=True,
    )
    connection = catalog.connection
    try:
        yield connection
    finally:
        if connection.in_transaction:
            with suppress(sqlite3.Error):
                connection.execute("ROLLBACK")
        catalog.close()


def current_schema_version() -> int:
    migrations = available_migrations()
    return migrations[-1][0] if migrations else 0


class CatalogDatabase:
    def __init__(self, path: Path, *, migrate: bool = True) -> None:
        path = path.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.connection = sqlite3.connect(path, timeout=5.0)
        self._post_commit_callbacks: list[Callable[[], None]] = []
        try:
            self.connection.row_factory = sqlite3.Row
            self._check_version()
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.connection.execute("PRAGMA busy_timeout = 5000")
            self.connection.execute("PRAGMA journal_mode = WAL")
            # REPLACE-style writes must fire delete triggers; without this, SQLite's
            # default lets INSERT OR REPLACE delete conflicting rows silently, bypassing
            # the storage-enforced audit immutability guards.
            self.connection.execute("PRAGMA recursive_triggers = ON")
            if migrate:
                self.migrate()
            self.search_backend = self._initialize_search()
        except BaseException:
            self.connection.close()
            raise

    @classmethod
    def open_read_only(cls, path: Path) -> CatalogDatabase:
        """Open an existing current-schema catalog without any filesystem writes.

        The database is read through one no-follow descriptor, checked for
        stability and transaction-sidecar safety on both sides of the read,
        then deserialized into a query-only in-memory connection.  This avoids
        SQLite journal/SHM creation and closes races where WAL frames or a
        rollback journal can appear during a pathname-based snapshot.
        """

        path = Path(os.path.abspath(os.fspath(path)))
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
        except OSError as error:
            raise sqlite3.OperationalError("unable to open database file read-only") from error
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise sqlite3.OperationalError("catalog is not a regular file")
            if before.st_size > READ_ONLY_SNAPSHOT_LIMIT:
                raise SchemaVersionError(
                    "catalog exceeds the bounded read-only snapshot size; use a normal backup or "
                    "query workflow with sufficient resources"
                )
            cls._require_absent_wal(path)
            cls._require_absent_rollback_journal(path)
            payload = bytearray(before.st_size)
            view = memoryview(payload)
            offset = 0
            while offset < before.st_size:
                chunk = os.read(fd, min(1024 * 1024, before.st_size - offset))
                if not chunk:
                    raise SchemaVersionError("catalog was truncated during read-only snapshot")
                view[offset : offset + len(chunk)] = chunk
                offset += len(chunk)
            view.release()
            after = os.fstat(fd)
            cls._require_absent_wal(path)
            cls._require_absent_rollback_journal(path)
            stable = (
                (before.st_dev, before.st_ino, before.st_size)
                == (after.st_dev, after.st_ino, after.st_size)
                and before.st_mtime_ns == after.st_mtime_ns
                and before.st_ctime_ns == after.st_ctime_ns
            )
            if not stable:
                raise SchemaVersionError(
                    "catalog changed during read-only snapshot; stop writers and retry"
                )
            if len(payload) < 100 or payload[:16] != b"SQLite format 3\x00":
                raise sqlite3.DatabaseError("file is not a database")
            # Bytes 18/19 are the file read/write versions.  A main database
            # checkpointed from WAL mode still carries value 2 and would make
            # an in-memory deserialization look for a filesystem WAL.  The
            # snapshot has already proven no frames exist, so convert only the
            # private copy to rollback format before deserializing it.
            payload[18:20] = b"\x01\x01"
        finally:
            os.close(fd)
        connection = sqlite3.connect(":memory:", timeout=5.0)
        database = cls.__new__(cls)
        database.path = path
        database.connection = connection
        try:
            connection.deserialize(payload)
            # The serialized header may retain WAL mode.  The snapshot is an
            # isolated in-memory database, so disable journaling before reads
            # instead of letting SQLite look for filesystem sidecars.
            connection.execute("PRAGMA journal_mode = OFF")
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            database._check_current_version()
            # FTS index rebuilding is a write operation.  The LIKE query path is
            # safe for read-only connections and leaves any existing FTS table untouched.
            database.search_backend = "like"
        except BaseException:
            connection.close()
            raise
        return database

    @classmethod
    def open_read_only_query(
        cls,
        path: Path,
        *,
        allow_wal: bool = True,
        immutable: bool = False,
        _begin_transaction: bool = False,
    ) -> CatalogDatabase:
        """Open an existing current-schema catalog read-only without copying it.

        This is the standard read-only access path for queries, inspection,
        planning, and exports at any catalog size.  Unlike
        :meth:`open_read_only`, it does not deserialize the entire database file
        into memory or enforce ``READ_ONLY_SNAPSHOT_LIMIT``.

        Safety guarantees:
        - regular file, opened via ``O_NOFOLLOW`` probe; never creates files or
          parent directories;
        - verifies SQLite 3 magic header and exact current schema version
          (never migrates, never creates ``post_search`` FTS tables, sets
          ``search_backend = "like"``);
        - sets ``PRAGMA query_only = ON``, ``PRAGMA foreign_keys = ON``, and
          ``PRAGMA busy_timeout = 5000``;
        - transactional locking by default: connects with ordinary ``mode=ro``
          for mutable live catalogs (including cleanly checkpointed WAL-mode
          catalogs) so concurrent writers, checkpoints, and ``DELETE <-> WAL``
          transitions remain lock-safe and MVCC-consistent;
        - ``immutable=True`` is strictly opt-in for callers whose source is
          genuinely immutable (for example, a SHA-256-verified offline backup).
          It fails closed if any non-empty ``-journal``, any non-empty ``-wal``
          (including header-only ``1..32`` byte files), or unsafe sidecar
          exists, and re-verifies file stability after connecting;
        - sidecar safety: unsafe (non-regular/symlink) ``-wal``, ``-journal``,
          or ``-shm`` sidecars and any non-empty ``-journal`` always fail closed.
        """

        path = Path(os.path.abspath(os.fspath(path)))
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
        except OSError as error:
            raise sqlite3.OperationalError("unable to open database file read-only") from error
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise sqlite3.OperationalError("catalog is not a regular file")
            header = os.read(fd, 100)
            if len(header) < 100 or header[:16] != b"SQLite format 3\x00":
                raise sqlite3.DatabaseError("file is not a database")
            cls._require_absent_rollback_journal(path)
            cls._require_safe_shm(path)
            has_wal_bytes = cls._has_nonempty_wal(path)
            has_active_wal = cls._has_active_wal(path)
            if has_active_wal and not allow_wal:
                raise SchemaVersionError(
                    "catalog has WAL frames or an unsafe WAL sidecar; stop writers, create a "
                    "backup, and complete the normal checkpoint workflow before read-only access"
                )
            if immutable and has_wal_bytes:
                raise SchemaVersionError(
                    "cannot open catalog with immutable=True while a non-empty WAL sidecar exists"
                )
        finally:
            os.close(fd)

        mode = "mode=ro&immutable=1" if immutable else "mode=ro"
        uri = f"{path.as_uri()}?{mode}"
        connection = sqlite3.connect(uri, uri=True, timeout=5.0)
        database = cls.__new__(cls)
        database.path = path
        database.connection = connection
        database._post_commit_callbacks = []
        try:
            # Verify the path was not replaced or mutated between probe and connect.
            try:
                probe_fd = os.open(path, flags)
            except OSError as error:
                raise sqlite3.OperationalError(
                    "unable to re-open database file read-only during safety check"
                ) from error
            try:
                after = os.fstat(probe_fd)
            finally:
                os.close(probe_fd)
            if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                raise SchemaVersionError(
                    "catalog was replaced during read-only open; stop writers and retry"
                )
            cls._require_absent_rollback_journal(path)
            cls._require_safe_shm(path)
            if immutable:
                if cls._has_nonempty_wal(path):
                    raise SchemaVersionError(
                        "catalog WAL sidecar appeared during immutable read-only open; "
                        "stop writers and retry"
                    )
                unchanged = (
                    before.st_size == after.st_size
                    and before.st_mtime_ns == after.st_mtime_ns
                    and before.st_ctime_ns == after.st_ctime_ns
                )
                if not unchanged:
                    raise SchemaVersionError(
                        "catalog changed during read-only open; stop writers and retry"
                    )
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            try:
                if _begin_transaction:
                    connection.execute("BEGIN")
                database._check_current_version()
            except sqlite3.OperationalError as error:
                if has_active_wal or cls._has_nonempty_wal(path):
                    raise SchemaVersionError(
                        f"unable to open active-WAL catalog read-only ({error}); if -shm is "
                        "missing or the directory is read-only, stop writers and checkpoint "
                        "before retrying"
                    ) from error
                raise sqlite3.OperationalError(
                    f"unable to open database file read-only ({mode}): {error}"
                ) from error
            database.search_backend = "like"
        except BaseException:
            connection.close()
            raise
        return database

    @staticmethod
    def _require_safe_shm(path: Path) -> None:
        try:
            shm_stat = Path(f"{path}-shm").lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise sqlite3.OperationalError(
                "cannot safely inspect the catalog SHM sidecar for read-only access"
            ) from error
        if stat.S_ISREG(shm_stat.st_mode) and not stat.S_ISLNK(shm_stat.st_mode):
            return
        raise SchemaVersionError(
            "catalog has an unsafe SHM sidecar; stop writers, create a backup, and "
            "complete the normal checkpoint workflow before read-only access"
        )

    @staticmethod
    def _has_nonempty_wal(path: Path) -> bool:
        try:
            wal_stat = Path(f"{path}-wal").lstat()
        except FileNotFoundError:
            return False
        except OSError as error:
            raise sqlite3.OperationalError(
                "cannot safely inspect the catalog WAL sidecar for read-only access"
            ) from error
        if stat.S_ISREG(wal_stat.st_mode) and not stat.S_ISLNK(wal_stat.st_mode):
            return wal_stat.st_size > 0
        raise SchemaVersionError(
            "catalog has WAL frames or an unsafe WAL sidecar; stop writers, create a backup, and "
            "complete the normal checkpoint workflow before read-only access"
        )

    @staticmethod
    def _has_active_wal(path: Path) -> bool:
        try:
            wal_stat = Path(f"{path}-wal").lstat()
        except FileNotFoundError:
            return False
        except OSError as error:
            raise sqlite3.OperationalError(
                "cannot safely inspect the catalog WAL sidecar for read-only access"
            ) from error
        if stat.S_ISREG(wal_stat.st_mode) and not stat.S_ISLNK(wal_stat.st_mode):
            return wal_stat.st_size > 32
        raise SchemaVersionError(
            "catalog has WAL frames or an unsafe WAL sidecar; stop writers, create a backup, and "
            "complete the normal checkpoint workflow before read-only access"
        )

    @staticmethod
    def _require_absent_wal(path: Path) -> None:
        if CatalogDatabase._has_active_wal(path):
            raise SchemaVersionError(
                "catalog has WAL frames or an unsafe WAL sidecar; stop writers, create a backup, "
                "and complete the normal checkpoint workflow before read-only access"
            )

    @staticmethod
    def _require_absent_rollback_journal(path: Path) -> None:
        try:
            journal_stat = Path(f"{path}-journal").lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise sqlite3.OperationalError(
                "cannot safely inspect the catalog rollback journal for read-only access"
            ) from error
        if stat.S_ISREG(journal_stat.st_mode) and journal_stat.st_size == 0:
            return
        raise SchemaVersionError(
            "catalog has a pending rollback journal or an unsafe rollback-journal sidecar; stop "
            "writers, create a backup, and complete normal recovery before read-only access"
        )

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> CatalogDatabase:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def schema_version(self) -> int:
        return int(self.connection.execute("PRAGMA user_version").fetchone()[0])

    def enqueue_post_commit(self, callback: Callable[[], None]) -> None:
        """Run callback after the next transaction commit (never on rollback).

        Deferred side-channel writes (e.g. teaching search indexes) attach
        here instead of writing inside the catalog transaction.
        """
        self._post_commit_callbacks.append(callback)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self.connection.in_transaction:
            raise RuntimeError("nested catalog transactions are not supported")
        self.connection.execute("BEGIN")
        try:
            yield
        except BaseException:
            self.connection.rollback()
            # The writes these callbacks describe rolled back with the
            # transaction; discard rather than teach facts that never landed.
            self._post_commit_callbacks.clear()
            raise
        else:
            self.connection.commit()
            callbacks = self._post_commit_callbacks
            self._post_commit_callbacks = []
            for callback in callbacks:
                # Post-commit side-channel failures (search-index teaching)
                # are contained by their own hooks; never surface into the
                # already-committed catalog write.
                with suppress(Exception):
                    callback()

    def _check_version(self) -> None:
        found = self.schema_version
        supported = current_schema_version()
        if found > supported:
            raise SchemaVersionError(
                f"catalog schema version {found} is newer than supported version {supported}"
            )

    def _check_current_version(self) -> None:
        found = self.schema_version
        supported = current_schema_version()
        if found == supported:
            return
        direction = "older" if found < supported else "newer"
        raise SchemaVersionError(
            f"catalog schema version {found} is {direction} than supported version {supported}; "
            "create a backup of the catalog and use the normal migration workflow or a compatible "
            "software release before retrying read-only access"
        )

    def migrate(self) -> None:
        self._check_version()
        foreign_keys_enabled = bool(self.connection.execute("PRAGMA foreign_keys").fetchone()[0])
        if foreign_keys_enabled:
            self.connection.execute("PRAGMA foreign_keys = OFF")
        try:
            for version, name, sql in available_migrations():
                if version <= self.schema_version:
                    continue
                try:
                    self.connection.executescript(
                        f"BEGIN EXCLUSIVE;\n{sql}\nPRAGMA user_version = {version};"
                    )
                    violations = list(self.connection.execute("PRAGMA foreign_key_check"))
                    if violations:
                        raise sqlite3.IntegrityError(
                            f"migration left {len(violations)} foreign-key violation(s)"
                        )
                    self.connection.commit()
                except sqlite3.Error as error:
                    with suppress(sqlite3.Error):
                        self.connection.execute("ROLLBACK")
                    raise SchemaVersionError(
                        f"failed to apply migration {name}: {error}"
                    ) from error
        finally:
            if foreign_keys_enabled:
                self.connection.execute("PRAGMA foreign_keys = ON")

    def schema_info(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "supported_schema_version": current_schema_version(),
            "search_backend": self.search_backend,
        }

    def doctor(self) -> dict[str, Any]:
        integrity_rows = [row[0] for row in self.connection.execute("PRAGMA integrity_check")]
        foreign_key_rows = [
            dict(row) for row in self.connection.execute("PRAGMA foreign_key_check")
        ]
        ok = integrity_rows == ["ok"] and not foreign_key_rows
        return {
            "ok": ok,
            "integrity": integrity_rows,
            "foreign_key_violations": foreign_key_rows,
            **self.schema_info(),
        }

    def summary(self) -> dict[str, int]:
        tables = (
            "platforms",
            "accounts",
            "account_snapshots",
            "posts",
            "observations",
            "media_occurrences",
            "assets",
            "import_runs",
        )
        return {
            table: int(self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in tables
        }

    def stats(self, *, event_type: str | None = None) -> dict[str, Any]:
        result: dict[str, Any] = {"counts": self.summary()}
        if event_type is not None:
            result["event_type"] = event_type
            result["matching_posts"] = int(
                self.connection.execute(
                    """SELECT COUNT(DISTINCT subject_id) FROM observations
                       WHERE subject_kind = 'post' AND event_type = ?""",
                    (event_type,),
                ).fetchone()[0]
            )
        return result

    def _initialize_search(self) -> str:
        try:
            self.connection.execute("CREATE VIRTUAL TABLE temp.fts5_probe USING fts5(value)")
            self.connection.execute("DROP TABLE temp.fts5_probe")
        except sqlite3.OperationalError:
            return "like"
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS search_index_state (
                   index_name TEXT PRIMARY KEY,
                   rebuilt_at TEXT NOT NULL
               )"""
        )
        self.connection.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS post_search USING fts5(
                   post_id UNINDEXED, text_content, author_handle, author_name, author_bio
               )"""
        )
        self.connection.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS attribution_search USING fts5(
                   attribution_entity_id UNINDEXED, name, name_kind UNINDEXED
               )"""
        )
        self.connection.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS tag_search USING fts5(
                   tag_id UNINDEXED, name, category UNINDEXED
               )"""
        )
        required = {"posts", "post_participants", "account_snapshots", "attribution_names", "tags"}
        existing = {
            str(row[0])
            for row in self.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if required.issubset(existing):
            self._install_search_triggers()
            # Brand-new empty catalogs are complete from row 0 (triggers maintain
            # every future write).  Non-empty upgraded catalogs stay unready and
            # fall back to LIKE until rebuild_search_index() completes.
            from datetime import UTC, datetime

            stamp = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            for idx_name, src_table in (
                ("post_search", "posts"),
                ("attribution_search", "attribution_names"),
                ("tag_search", "tags"),
            ):
                already = self.connection.execute(
                    "SELECT 1 FROM search_index_state WHERE index_name = ?",
                    (idx_name,),
                ).fetchone()
                if already is None:
                    has_rows = (
                        self.connection.execute(f"SELECT 1 FROM {src_table} LIMIT 1").fetchone()
                        is not None
                    )
                    if not has_rows:
                        self.connection.execute(
                            "INSERT OR IGNORE INTO search_index_state (index_name, rebuilt_at) "
                            "VALUES (?, ?)",
                            (idx_name, stamp),
                        )
            if self.connection.in_transaction:
                self.connection.commit()
        return "fts5"

    def _install_search_triggers(self) -> None:
        # Maintain FTS5 tables incrementally on rowid so updates are O(log N)
        # and ordinary searches never rebuild indexes.
        def author_field(col: str) -> str:
            return (
                f"COALESCE((SELECT s.{col} FROM post_participants pp "
                "JOIN account_snapshots s ON s.account_id = pp.account_id "
                "WHERE pp.post_id = {pid} AND pp.role = 'author' "
                "ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1), '')"
            )

        refresh_post_sql = (
            "DELETE FROM post_search WHERE rowid = {pid}; "
            "INSERT INTO post_search (rowid, post_id, text_content, "
            "author_handle, author_name, author_bio) "
            "SELECT p.post_id, p.post_id, COALESCE(p.text_content, ''), "
            + author_field("handle")
            + ", "
            + author_field("display_name")
            + ", "
            + author_field("bio")
            + " FROM posts p WHERE p.post_id = {pid};"
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_ai AFTER INSERT ON posts
                BEGIN
                    {refresh_post_sql.format(pid="NEW.post_id")}
                END"""
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_au
                AFTER UPDATE OF text_content ON posts
                BEGIN
                    {refresh_post_sql.format(pid="NEW.post_id")}
                END"""
        )
        self.connection.execute(
            """CREATE TRIGGER IF NOT EXISTS post_search_ad AFTER DELETE ON posts
               BEGIN
                   DELETE FROM post_search WHERE rowid = OLD.post_id;
               END"""
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_pp_ai
                AFTER INSERT ON post_participants
                WHEN NEW.role = 'author'
                BEGIN
                    {refresh_post_sql.format(pid="NEW.post_id")}
                END"""
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_pp_au
                AFTER UPDATE OF role, account_id, post_id ON post_participants
                WHEN NEW.role = 'author' OR OLD.role = 'author'
                BEGIN
                    {refresh_post_sql.format(pid="OLD.post_id")}
                    {refresh_post_sql.format(pid="NEW.post_id")}
                END"""
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_pp_ad
                AFTER DELETE ON post_participants
                WHEN OLD.role = 'author'
                BEGIN
                    {refresh_post_sql.format(pid="OLD.post_id")}
                END"""
        )
        account_refresh_sql = (
            "DELETE FROM post_search WHERE rowid IN ("
            "SELECT post_id FROM post_participants "
            "WHERE account_id = {aid} AND role = 'author'); "
            "INSERT INTO post_search ("
            "rowid, post_id, text_content, author_handle, author_name, author_bio) "
            "SELECT p.post_id, p.post_id, COALESCE(p.text_content, ''), "
            + author_field("handle").format(pid="p.post_id")
            + ", "
            + author_field("display_name").format(pid="p.post_id")
            + ", "
            + author_field("bio").format(pid="p.post_id")
            + " FROM posts p WHERE p.post_id IN ("
            "SELECT post_id FROM post_participants "
            "WHERE account_id = {aid} AND role = 'author');"
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_as_ai
                AFTER INSERT ON account_snapshots
                BEGIN
                    {account_refresh_sql.format(aid="NEW.account_id")}
                END"""
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_as_au
                AFTER UPDATE OF handle, display_name, bio, observed_at ON account_snapshots
                BEGIN
                    {account_refresh_sql.format(aid="NEW.account_id")}
                END"""
        )
        self.connection.execute(
            f"""CREATE TRIGGER IF NOT EXISTS post_search_as_ad
                AFTER DELETE ON account_snapshots
                BEGIN
                    {account_refresh_sql.format(aid="OLD.account_id")}
                END"""
        )
        self.connection.execute(
            """CREATE TRIGGER IF NOT EXISTS attribution_search_ai
               AFTER INSERT ON attribution_names
               BEGIN
                   DELETE FROM attribution_search WHERE rowid = NEW.attribution_name_id;
                   INSERT INTO attribution_search (rowid, attribution_entity_id, name, name_kind)
                   VALUES (
                       NEW.attribution_name_id, NEW.attribution_entity_id,
                       NEW.name, NEW.name_kind
                   );
               END"""
        )
        self.connection.execute(
            """CREATE TRIGGER IF NOT EXISTS attribution_search_au
               AFTER UPDATE OF name, name_kind ON attribution_names
               BEGIN
                   DELETE FROM attribution_search WHERE rowid = NEW.attribution_name_id;
                   INSERT INTO attribution_search (rowid, attribution_entity_id, name, name_kind)
                   VALUES (
                       NEW.attribution_name_id, NEW.attribution_entity_id,
                       NEW.name, NEW.name_kind
                   );
               END"""
        )
        self.connection.execute(
            """CREATE TRIGGER IF NOT EXISTS attribution_search_ad
               AFTER DELETE ON attribution_names
               BEGIN
                   DELETE FROM attribution_search WHERE rowid = OLD.attribution_name_id;
               END"""
        )
        self.connection.execute(
            """CREATE TRIGGER IF NOT EXISTS tag_search_ai
               AFTER INSERT ON tags
               BEGIN
                   DELETE FROM tag_search WHERE rowid = NEW.tag_id;
                   INSERT INTO tag_search (rowid, tag_id, name, category)
                   VALUES (NEW.tag_id, NEW.tag_id, NEW.name, NEW.category);
               END"""
        )
        self.connection.execute(
            """CREATE TRIGGER IF NOT EXISTS tag_search_au
               AFTER UPDATE OF name, category ON tags
               BEGIN
                   DELETE FROM tag_search WHERE rowid = NEW.tag_id;
                   INSERT INTO tag_search (rowid, tag_id, name, category)
                   VALUES (NEW.tag_id, NEW.tag_id, NEW.name, NEW.category);
               END"""
        )
        self.connection.execute(
            """CREATE TRIGGER IF NOT EXISTS tag_search_ad
               AFTER DELETE ON tags
               BEGIN
                   DELETE FROM tag_search WHERE rowid = OLD.tag_id;
               END"""
        )

    def rebuild_search_index(self) -> dict[str, int]:
        if self.search_backend != "fts5":
            return {"posts": 0, "attribution_names": 0, "tags": 0}
        with self.transaction():
            self.connection.execute("DELETE FROM post_search")
            self.connection.execute(
                """INSERT INTO post_search (
                       rowid, post_id, text_content, author_handle, author_name, author_bio
                   )
                   SELECT p.post_id, p.post_id, COALESCE(p.text_content, ''),
                          COALESCE((
                              SELECT s.handle
                              FROM post_participants pp
                              JOIN account_snapshots s ON s.account_id = pp.account_id
                              WHERE pp.post_id = p.post_id AND pp.role = 'author'
                              ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1
                          ), ''),
                          COALESCE((
                              SELECT s.display_name
                              FROM post_participants pp
                              JOIN account_snapshots s ON s.account_id = pp.account_id
                              WHERE pp.post_id = p.post_id AND pp.role = 'author'
                              ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1
                          ), ''),
                          COALESCE((
                              SELECT s.bio
                              FROM post_participants pp
                              JOIN account_snapshots s ON s.account_id = pp.account_id
                              WHERE pp.post_id = p.post_id AND pp.role = 'author'
                              ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1
                          ), '')
                   FROM posts p"""
            )
            self.connection.execute("DELETE FROM attribution_search")
            self.connection.execute(
                """INSERT INTO attribution_search (rowid, attribution_entity_id, name, name_kind)
                   SELECT attribution_name_id, attribution_entity_id, name, name_kind
                     FROM attribution_names"""
            )
            self.connection.execute("DELETE FROM tag_search")
            self.connection.execute(
                """INSERT INTO tag_search (rowid, tag_id, name, category)
                   SELECT tag_id, tag_id, name, category FROM tags"""
            )
            from datetime import UTC, datetime

            stamp = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            self.connection.execute(
                """CREATE TABLE IF NOT EXISTS search_index_state (
                       index_name TEXT PRIMARY KEY,
                       rebuilt_at TEXT NOT NULL
                   )"""
            )
            for idx_name in ("post_search", "attribution_search", "tag_search"):
                self.connection.execute(
                    """INSERT OR REPLACE INTO search_index_state (index_name, rebuilt_at)
                       VALUES (?, ?)""",
                    (idx_name, stamp),
                )
            counts = {
                "posts": int(
                    self.connection.execute("SELECT COUNT(*) FROM post_search").fetchone()[0]
                ),
                "attribution_names": int(
                    self.connection.execute("SELECT COUNT(*) FROM attribution_search").fetchone()[0]
                ),
                "tags": int(
                    self.connection.execute("SELECT COUNT(*) FROM tag_search").fetchone()[0]
                ),
            }
        return counts

    def _fts_index_ready(self, index_name: str) -> bool:
        has_state = self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'search_index_state'"
        ).fetchone()
        if has_state is None:
            return False
        return (
            self.connection.execute(
                "SELECT 1 FROM search_index_state WHERE index_name = ?", (index_name,)
            ).fetchone()
            is not None
        )

    def search(
        self, query: str, *, event_type: str | None = None, backend: str | None = None
    ) -> dict[str, Any]:
        selected_backend = backend or self.search_backend
        if selected_backend not in {"fts5", "like"}:
            raise ValueError(f"unsupported search backend: {selected_backend}")
        if "\x00" in query:
            raise ValueError("search query must not contain NUL bytes")
        if not query or not query.strip():
            return {"search_backend": selected_backend, "results": []}
        if selected_backend == "fts5" and (
            self.search_backend != "fts5" or not self._fts_index_ready("post_search")
        ):
            selected_backend = "like"
        # Never rebuild FTS indexes inside a query; triggers maintain them
        # incrementally and explicit backfill runs via rebuild_search_index().
        parameters: list[object]
        event_clause = ""
        if event_type is not None:
            event_clause = (
                " AND EXISTS (SELECT 1 FROM observations o "
                "WHERE o.subject_kind = 'post' AND o.subject_id = p.post_id "
                "AND o.event_type = ?)"
            )
        if selected_backend == "fts5":
            phrase = f'"{query.replace(chr(34), chr(34) * 2)}"'
            sql = (
                "SELECT pl.platform_key, p.native_post_id, p.text_content "
                "FROM post_search s "
                "JOIN posts p ON p.post_id = s.post_id "
                "JOIN platforms pl ON pl.platform_id = p.platform_id "
                "WHERE post_search MATCH ?" + event_clause + " ORDER BY p.post_id"
            )
            parameters = [phrase]
        else:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            sql = (
                "SELECT pl.platform_key, p.native_post_id, p.text_content "
                "FROM posts p "
                "JOIN platforms pl ON pl.platform_id = p.platform_id "
                "WHERE (COALESCE(p.text_content, '') LIKE ? ESCAPE '\\' "
                "OR EXISTS (SELECT 1 FROM post_participants pp "
                "JOIN account_snapshots s ON s.account_id = pp.account_id "
                "WHERE pp.post_id = p.post_id AND pp.role = 'author' "
                "AND (COALESCE(s.handle, '') LIKE ? ESCAPE '\\' "
                "OR COALESCE(s.display_name, '') LIKE ? ESCAPE '\\' "
                "OR COALESCE(s.bio, '') LIKE ? ESCAPE '\\')))"
                + event_clause
                + " ORDER BY p.post_id"
            )
            parameters = [pattern, pattern, pattern, pattern]
        if event_type is not None:
            parameters.append(event_type)
        rows = [
            {
                "post": f"{row['platform_key']}:{row['native_post_id']}",
                "text": row["text_content"],
            }
            for row in self.connection.execute(sql, parameters)
        ]
        return {"search_backend": selected_backend, "results": rows}
