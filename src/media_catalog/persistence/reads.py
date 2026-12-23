"""Shared read-only database access for offline planning and inspection.

Every read-side consumer should use :func:`read_connection` so that:

- a live :class:`CatalogDatabase` is queried directly on its connection with
  ``PRAGMA query_only = ON`` restored on exit (zero full-database copy, and
  reads observe the caller's own transaction state consistently);
- a path or string is opened directly on disk via
  :meth:`CatalogDatabase.open_read_only_query` (no full-database copy, no
  512 MiB cap, strict schema check, ``PRAGMA query_only = ON``, transactional
  ``mode=ro`` by default for mutable live catalogs; ``immutable=True`` strictly
  opt-in for genuinely immutable sources) inside a deferred read transaction
  for multi-statement snapshot consistency.

``open_read_connection`` remains for callers that manage closing themselves
(it uses ``open_read_only_query`` for paths and ``snapshot_connection`` for a
live :class:`CatalogDatabase` so calling ``.close()`` cannot close a borrowed
connection).  Prefer :func:`read_connection` everywhere inside the package.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase, read_only_connection, snapshot_connection

DatabaseSource = CatalogDatabase | Path | str


def open_read_connection(database: DatabaseSource, *, allow_wal: bool = True) -> sqlite3.Connection:
    """Open a query-only connection owned by the caller.

    A path or string opens directly on disk without copying the database into
    memory.  A live :class:`CatalogDatabase` falls back to an in-memory
    snapshot solely because callers of this helper call ``.close()``; prefer
    :func:`read_connection` to avoid copying a live catalog.
    """
    if isinstance(database, CatalogDatabase):
        return snapshot_connection(database)
    return CatalogDatabase.open_read_only_query(Path(database), allow_wal=allow_wal).connection


@contextmanager
def read_connection(
    database: DatabaseSource,
    *,
    allow_wal: bool = True,
    immutable: bool = False,
) -> Iterator[sqlite3.Connection]:
    """Yield a query-only connection without copying the database.

    Delegates transaction lifecycle to :func:`database.read_only_connection`
    so ``persistence/`` never opens connections or manages transactions.
    """
    with read_only_connection(database, allow_wal=allow_wal, immutable=immutable) as connection:
        yield connection


def rows(
    connection: sqlite3.Connection,
    sql: str,
    parameters: tuple[object, ...] = (),
) -> list[dict[str, Any]]:
    """Every result row as a dict (the shared read-side row shape)."""
    return [dict(row) for row in connection.execute(sql, parameters)]


def one(
    connection: sqlite3.Connection,
    sql: str,
    parameters: tuple[object, ...],
) -> dict[str, Any] | None:
    """The first result row as a dict, or None when there is no row."""
    row = connection.execute(sql, parameters).fetchone()
    return None if row is None else dict(row)
