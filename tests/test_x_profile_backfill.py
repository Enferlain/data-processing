"""X profile recovery: importer fallback and the retained-raw backfill.

Bead data-processing-onu, change backfill-x-handle-history: X account
snapshots lost handle/display-name at the x-likes import layer while the
author objects survived verbatim in retained raws.  These tests pin the
recovery: the importer falls back to the raw author object when the legacy
columns are empty, the backfill walks retained raws into temporal
observations (original observation times, state sampling, in-place repair
of the importer's own empty extractions, divergent rows untouched,
idempotence), and the canonical-URL fill stays NULL-only.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.imports.backfill import backfill_x_account_profiles
from media_catalog.imports.x_likes_db import import_x_likes_database
from media_catalog.persistence.catalog import account_snapshot_digest
from media_catalog.persistence.support import inserted_id
from media_catalog.records import AccountRecord
from x_likes.database import SCHEMA

NOW = "2026-08-05T00:00:00Z"
EARLY = "2026-01-10T00:00:00Z"
LATE = "2026-03-15T00:00:00Z"


def _open(catalog: Path) -> CatalogDatabase:
    return CatalogDatabase(catalog)


def _store_raw(
    connection: sqlite3.Connection,
    payload: bytes,
    *,
    object_kind: str,
    native_id: str,
    observed_at: str,
    source_schema: str,
) -> int:
    """A retained raw observation, as the importers persist them."""
    digest = hashlib.sha256(payload).hexdigest()
    row = connection.execute(
        "SELECT raw_payload_id FROM raw_payloads WHERE sha256 = ?", (digest,)
    ).fetchone()
    if row is None:
        connection.execute(
            """INSERT INTO raw_payloads (sha256, media_type, payload, byte_size)
               VALUES (?, 'application/json', ?, ?)""",
            (digest, payload, len(payload)),
        )
        payload_id = _last_insert_row_id(connection)
    else:
        payload_id = int(row[0])
    cursor = connection.execute(
        """INSERT INTO raw_observations
               (raw_payload_id, object_kind, native_id, media_type,
                source_schema, observed_at)
           VALUES (?, ?, ?, 'application/json', ?, ?)""",
        (payload_id, object_kind, native_id, source_schema, observed_at),
    )
    return inserted_id(cursor)


def _last_insert_row_id(connection: sqlite3.Connection) -> int:
    value = connection.execute("SELECT last_insert_rowid()").fetchone()[0]
    assert isinstance(value, int)
    return value


def _x_account(connection: sqlite3.Connection, native_id: str) -> int:
    platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
    ).fetchone()
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (platform["platform_id"], native_id, EARLY, LATE),
    )
    return inserted_id(cursor)


def _post_raw(author: dict[str, object]) -> bytes:
    return json.dumps({"status": {"id": "p1", "author": author}}).encode()


def _account_raw(author: dict[str, object]) -> bytes:
    return json.dumps(author).encode()


def _snapshots(connection: sqlite3.Connection, account_id: int) -> list[sqlite3.Row]:
    return connection.execute(
        """SELECT observed_at, handle, display_name, profile_url, snapshot_digest,
                  raw_observation_id
             FROM account_snapshots WHERE account_id = ?
            ORDER BY observed_at, account_snapshot_id""",
        (account_id,),
    ).fetchall()


def test_importer_recovers_author_from_legacy_raw_json(tmp_path: Path) -> None:
    source = tmp_path / "likes.sqlite3"
    with sqlite3.connect(source) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            """INSERT INTO accounts (author_id, fetched_at, raw_json)
               VALUES ('7', ?, ?)""",
            (
                NOW,
                json.dumps(
                    {
                        "id": "7",
                        "screen_name": "artist",
                        "name": "Artist",
                        "url": "https://x.com/artist",
                        "website": {"url": "https://artist.example"},
                        "followers": 10,
                        "verification": {"verified": True, "type": "blue"},
                    }
                ),
            ),
        )
        connection.commit()

    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        import_x_likes_database(database, source)
        snapshot = database.connection.execute(
            "SELECT handle, display_name, profile_url, followers, verified,"
            " verification_type FROM account_snapshots"
        ).fetchone()
        account = database.connection.execute("SELECT canonical_url FROM accounts").fetchone()
    assert tuple(snapshot) == ("artist", "Artist", "https://x.com/artist", 10, 1, "blue")
    assert account["canonical_url"] == "https://x.com/artist"


def test_importer_fallback_keeps_zero_counts_and_falsy_values(tmp_path: Path) -> None:
    """Structured zeros win over the raw: `or`-chaining must not demote them."""
    source = tmp_path / "likes.sqlite3"
    with sqlite3.connect(source) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            """INSERT INTO accounts (author_id, fetched_at, followers, verified, raw_json)
               VALUES ('7', ?, 0, 0, ?)""",
            (
                NOW,
                json.dumps(
                    {"id": "7", "screen_name": "artist", "followers": 999, "verified": True}
                ),
            ),
        )
        connection.commit()

    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        import_x_likes_database(database, source)
        snapshot = database.connection.execute(
            "SELECT followers, verified FROM account_snapshots"
        ).fetchone()
    assert tuple(snapshot) == (0, 0)


def test_backfill_recovers_rename_history_with_original_times(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        account_id = _x_account(connection, "7")
        early_raw = _store_raw(
            connection,
            _post_raw({"id": "7", "screen_name": "d_rex_art", "name": "D-REX"}),
            object_kind="post",
            native_id="p1",
            observed_at=EARLY,
            source_schema="x-likes-db",
        )
        late_raw = _store_raw(
            connection,
            _account_raw({"id": "7", "screen_name": "d_rex_too"}),
            object_kind="account",
            native_id="7",
            observed_at=LATE,
            source_schema="x-likes-db",
        )
        connection.commit()

        counts = backfill_x_account_profiles(database)

    assert counts["raws_scanned"] == 2
    assert counts["snapshots_inserted"] == 2
    assert counts["snapshots_repaired"] == 0
    with _open(catalog) as database:
        connection = database.connection
        snapshots = _snapshots(connection, account_id)
        assert [row["observed_at"] for row in snapshots] == [EARLY, LATE]
        assert [row["handle"] for row in snapshots] == ["d_rex_art", "d_rex_too"]
        assert [row["display_name"] for row in snapshots] == ["D-REX", None]
        assert [row["raw_observation_id"] for row in snapshots] == [early_raw, late_raw]
        canonical = connection.execute(
            "SELECT canonical_url, last_seen_at FROM accounts WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        assert canonical["canonical_url"] == "https://x.com/d_rex_too"
        # The fill repairs the account surface only; observed times stand.
        assert canonical["last_seen_at"] == LATE


def test_backfill_samples_repeated_states_and_reruns_change_nothing(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        account_id = _x_account(connection, "7")
        _store_raw(
            connection,
            _post_raw({"id": "7", "screen_name": "a_handle"}),
            object_kind="post",
            native_id="p1",
            observed_at=EARLY,
            source_schema="x-likes-db",
        )
        _store_raw(
            connection,
            _account_raw({"id": "7", "screen_name": "a_handle"}),
            object_kind="account",
            native_id="7",
            observed_at="2026-02-01T00:00:00Z",
            source_schema="x-likes-db",
        )
        _store_raw(
            connection,
            _account_raw({"id": "7", "screen_name": "b_handle"}),
            object_kind="account",
            native_id="7",
            observed_at=LATE,
            source_schema="x-likes-db",
        )
        connection.commit()
        first = backfill_x_account_profiles(database)
        second = backfill_x_account_profiles(database)

    assert first["snapshots_inserted"] == 2
    assert first["snapshots_sampled"] == 1
    assert second["snapshots_inserted"] == 0
    assert second["snapshots_repaired"] == 0
    assert second["snapshots_sampled"] == 1  # the same repeat, skipped again
    assert second["snapshots_recorded"] == 2
    with _open(catalog) as database:
        snapshots = _snapshots(database.connection, account_id)
        assert [row["handle"] for row in snapshots] == ["a_handle", "b_handle"]


def test_backfill_repairs_importer_empty_extraction_in_place(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        account_id = _x_account(connection, "7")
        raw_id = _store_raw(
            connection,
            _account_raw({"id": "7", "screen_name": "recovered"}),
            object_kind="account",
            native_id="7",
            observed_at=EARLY,
            source_schema="x-likes-db",
        )
        # The importer's pre-fix shape: a snapshot bound to the raw with
        # every profile field dropped (all-NULL), digest of the empty record.
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, snapshot_digest,
                                              raw_observation_id)
               VALUES (?, ?, ?, ?)""",
            (
                account_id,
                EARLY,
                account_snapshot_digest(AccountRecord("x", "7", EARLY)),
                raw_id,
            ),
        )
        connection.commit()
        rows_before = connection.execute(
            "SELECT COUNT(*) FROM account_snapshots WHERE account_id = ?",
            (account_id,),
        ).fetchone()[0]

        first = backfill_x_account_profiles(database)
        second = backfill_x_account_profiles(database)

    assert first["snapshots_repaired"] == 1
    assert first["snapshots_inserted"] == 0
    assert second["snapshots_repaired"] == 0
    assert second["snapshots_recorded"] == 1
    with _open(catalog) as database:
        connection = database.connection
        rows = connection.execute(
            "SELECT COUNT(*) FROM account_snapshots WHERE account_id = ?",
            (account_id,),
        ).fetchone()[0]
        assert rows == rows_before  # repaired, not duplicated
        snapshot = _snapshots(connection, account_id)[0]
        assert snapshot["handle"] == "recovered"
        assert snapshot["raw_observation_id"] == raw_id
        expected = account_snapshot_digest(AccountRecord("x", "7", EARLY, handle="recovered"))
        assert snapshot["snapshot_digest"] == expected


def test_backfill_leaves_populated_divergent_rows_untouched(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        account_id = _x_account(connection, "7")
        raw_id = _store_raw(
            connection,
            _account_raw({"id": "7", "screen_name": "recovered"}),
            object_kind="account",
            native_id="7",
            observed_at=EARLY,
            source_schema="x-likes-db",
        )
        # Another writer's populated observation of the same raw: the
        # backfill repairs only its own empty-extraction shape.
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, handle,
                                              snapshot_digest, raw_observation_id)
               VALUES (?, ?, 'someone_elses', ?, ?)""",
            (
                account_id,
                EARLY,
                account_snapshot_digest(AccountRecord("x", "7", EARLY, handle="someone_elses")),
                raw_id,
            ),
        )
        connection.commit()

        counts = backfill_x_account_profiles(database)

    assert counts["snapshots_divergent"] == 1
    assert counts["snapshots_repaired"] == 0
    with _open(catalog) as database:
        snapshot = _snapshots(database.connection, account_id)[0]
        assert snapshot["handle"] == "someone_elses"


def test_backfill_skips_unextractable_payloads_and_fills_canonical_null_only(
    tmp_path: Path,
) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        populated = _x_account(connection, "8")
        connection.execute(
            "UPDATE accounts SET canonical_url = 'https://x.com/keep_me' WHERE account_id = ?",
            (populated,),
        )
        fresh = _x_account(connection, "9")
        _store_raw(
            connection,
            b"{}",
            object_kind="post",
            native_id="p-blank",
            observed_at=EARLY,
            source_schema="x-likes-db",
        )
        _store_raw(
            connection,
            _post_raw({"id": "9", "screen_name": "fresh_handle"}),
            object_kind="post",
            native_id="p2",
            observed_at=EARLY,
            source_schema="x-likes-db",
        )
        connection.commit()

        counts = backfill_x_account_profiles(database)

    assert counts["raws_unextracted"] == 1
    assert counts["canonical_urls_filled"] == 1
    with _open(catalog) as database:
        connection = database.connection
        kept = connection.execute(
            "SELECT canonical_url FROM accounts WHERE account_id = ?", (populated,)
        ).fetchone()
        filled = connection.execute(
            "SELECT canonical_url FROM accounts WHERE account_id = ?", (fresh,)
        ).fetchone()
        assert kept["canonical_url"] == "https://x.com/keep_me"
        assert filled["canonical_url"] == "https://x.com/fresh_handle"


def test_backfill_dry_run_writes_nothing(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        account_id = _x_account(connection, "7")
        _store_raw(
            connection,
            _account_raw({"id": "7", "screen_name": "dry_run"}),
            object_kind="account",
            native_id="7",
            observed_at=EARLY,
            source_schema="x-likes-db",
        )
        connection.commit()

        counts = backfill_x_account_profiles(database, dry_run=True)

    assert counts["dry_run"] is True
    assert counts["snapshots_inserted"] == 1  # would-have counts
    # The canonical fill runs after the walk in a real run; with nothing
    # handle-bearing on disk yet, the would-be count is honestly zero.
    assert counts["canonical_urls_filled"] == 0
    with _open(catalog) as database:
        rows = database.connection.execute(
            "SELECT COUNT(*) FROM account_snapshots WHERE account_id = ?",
            (account_id,),
        ).fetchone()[0]
        canonical = database.connection.execute(
            "SELECT canonical_url FROM accounts WHERE account_id = ?", (account_id,)
        ).fetchone()
        assert rows == 0
        assert canonical["canonical_url"] is None


def test_backfill_xarchive_bookmark_raws(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        account_id = _x_account(connection, "42")
        raw_id = _store_raw(
            connection,
            json.dumps(
                {
                    "tweet_id": "99",
                    "author": {
                        "user_id": "42",
                        "screen_name": "xarchive_handle",
                        "name": "XArchive Person",
                        "profile_url": "https://x.com/xarchive_handle",
                        "followers_count": 5,
                    },
                }
            ).encode(),
            object_kind="post",
            native_id="99",
            observed_at=EARLY,
            source_schema="xarchive",
        )
        connection.commit()

        counts = backfill_x_account_profiles(database)

    assert counts["snapshots_inserted"] == 1
    with _open(catalog) as database:
        snapshot = _snapshots(database.connection, account_id)[0]
        assert snapshot["handle"] == "xarchive_handle"
        assert snapshot["display_name"] == "XArchive Person"
        assert snapshot["profile_url"] == "https://x.com/xarchive_handle"
        assert snapshot["raw_observation_id"] == raw_id
