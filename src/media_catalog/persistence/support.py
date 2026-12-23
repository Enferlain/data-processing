from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from media_catalog.database import CatalogDatabase

#: The shared image predicate: provider image/* mime spellings plus the X
#: vocabulary (photo, animated_gif) — both are downloadable images under
#: the media policies.
IMAGE_MEDIA_SQL = "(mo.media_type LIKE 'image%' OR mo.media_type IN ('photo', 'animated_gif'))"


def caller_connection(database: CatalogDatabase) -> sqlite3.Connection:
    return database.connection


def platform_id(connection: sqlite3.Connection, platform: str) -> int:
    row = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = ?", (platform,)
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown catalog platform: {platform}")
    return int(row[0])


def stable_digest(*parts: object) -> str:
    """A stable content digest over the given parts (JSON-encoded, sorted keys)."""
    encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def inserted_id(cursor: sqlite3.Cursor) -> int:
    if cursor.lastrowid is None:
        raise sqlite3.DatabaseError("insert did not produce a row identifier")
    return cursor.lastrowid


@dataclass(frozen=True, slots=True)
class WriteResult:
    id: int
    outcome: str
