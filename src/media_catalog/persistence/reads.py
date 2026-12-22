"""Shared read-only database access for offline planning and inspection.

Every read-side consumer opens either an in-memory snapshot of a live
catalog or a deserialized read-only copy of a catalog file, always through
the same two-line rule.  Owning that rule here keeps the snapshot-vs-file
decision (and its sidecar-safety reasoning) in one place instead of one
private helper per module.

Callers keep their own resource-management style: ``open_read_connection``
returns an unclosed connection for try/finally use, and ``read_connection``
is the context-manager form.  Per-call opening and closing is the current
contract everywhere — do not hold these connections across calls.  Every
open materializes a full in-memory copy (snapshot or deserialized file):
O(database size) per open; per-call opening preserves that isolation
deliberately.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase, snapshot_connection

DatabaseSource = CatalogDatabase | Path | str


def open_read_connection(database: DatabaseSource) -> sqlite3.Connection:
    """Open a query-only connection for offline planning or inspection.

    A live catalog is snapshotted into memory (the snapshot helper commits
    any pending writes first so the backup cannot deadlock); a path or
    string is deserialized into a query-only in-memory catalog.
    """
    if isinstance(database, CatalogDatabase):
        return snapshot_connection(database)
    return CatalogDatabase.open_read_only(Path(database)).connection


@contextmanager
def read_connection(database: DatabaseSource) -> Iterator[sqlite3.Connection]:
    """``open_read_connection`` with deterministic closing."""
    connection = open_read_connection(database)
    try:
        yield connection
    finally:
        connection.close()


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
