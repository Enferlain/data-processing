"""Tag-link basis retention (bead data-processing-f7c, operator review
finding 5).

The provider-declared upgrade used to relabel existing name-inferred rows
while keeping their raw-observation provenance — an evidence mislabel.
Observations now keep their own bases; the same raw may upgrade its row
only; consumers project the strongest currently supported basis per pair.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.projections.attribution import _tag_implied
from media_catalog.records import AttributionRecord

NOW = "2026-11-05T12:00:00Z"


def _seed_tag(connection: sqlite3.Connection, name: str, provider_tag_id: str) -> int:
    cursor = connection.execute(
        """INSERT INTO tags (platform_id, category, name, normalization_version,
                              provider_tag_id)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'),
                   'artist', ?, 'provider-tag-v1', ?)""",
        (name, provider_tag_id),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def _raw_observation(connection: sqlite3.Connection, token: str) -> int:
    """A retained raw observation, as the fetch pipelines persist them."""
    connection.execute(
        """INSERT INTO raw_payloads (sha256, media_type, payload, byte_size)
           VALUES (?, 'application/json', ?, ?)""",
        (hashlib.sha256(token.encode()).hexdigest(), token.encode(), len(token)),
    )
    cursor = connection.execute(
        """INSERT INTO raw_observations (raw_payload_id, object_kind, native_id,
                                          media_type, source_schema, observed_at)
           VALUES ((SELECT raw_payload_id FROM raw_payloads
                     WHERE sha256 = ?), 'attribution', ?,
                   'application/json', 'test', ?)""",
        (hashlib.sha256(token.encode()).hexdigest(), f"raw-{token}", NOW),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def test_same_raw_reextraction_upgrades_that_row_only(tmp_path: Path) -> None:
    """Re-extracting the SAME retained bytes with a provider tag id upgrades
    that row (provenance stays true for the same bytes); nothing else
    changes."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database, database.transaction():
        writer = CatalogWriter(database)
        connection = database.connection
        _seed_tag(connection, "same_raw_artist", "555002")
        raw_id = _raw_observation(connection, "same-bytes")

        # First extraction: no provider tag id -> name-inferred.
        entity_id = writer.upsert_attribution(
            AttributionRecord(
                "danbooru", "9001", "adapter-v1", NOW, primary_name="same_raw_artist"
            ),
            raw_observation_id=raw_id,
        ).id
        row = connection.execute(
            "SELECT link_basis FROM attribution_tag_links WHERE raw_observation_id = ?",
            (raw_id,),
        ).fetchone()
        assert str(row["link_basis"]) == "name_inferred"

        # Re-extraction of the same raw WITH the provider tag id: the row
        # upgrades, and it stays the only row for the pair.
        writer.upsert_attribution(
            AttributionRecord(
                "danbooru",
                "9001",
                "adapter-v1",
                NOW,
                primary_name="same_raw_artist",
                provider_tag_id="555002",
            ),
            raw_observation_id=raw_id,
        )
        rows = connection.execute(
            """SELECT link_basis FROM attribution_tag_links
                WHERE attribution_entity_id = ?""",
            (entity_id,),
        ).fetchall()
        assert [str(item["link_basis"]) for item in rows] == ["provider_declared"]


def test_cross_raw_bases_retained_and_projected_strongest(tmp_path: Path) -> None:
    """Observations of DIFFERENT bytes keep their own bases — the name-only
    row is never relabeled — and the tag-implied channel projects the pair
    once with the strongest currently supported basis."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database, database.transaction():
        writer = CatalogWriter(database)
        connection = database.connection
        tag_id = _seed_tag(connection, "retention_artist", "555003")
        raw_a = _raw_observation(connection, "bytes-a")
        raw_b = _raw_observation(connection, "bytes-b")

        entity_id = writer.upsert_attribution(
            AttributionRecord(
                "danbooru", "9002", "adapter-v1", NOW, primary_name="retention_artist"
            ),
            raw_observation_id=raw_a,
        ).id
        writer.upsert_attribution(
            AttributionRecord(
                "danbooru",
                "9002",
                "adapter-v1",
                NOW,
                primary_name="retention_artist",
                provider_tag_id="555003",
            ),
            raw_observation_id=raw_b,
        )

        # Both observations retained with their OWN bases: no relabel.
        rows = connection.execute(
            """SELECT link_basis FROM attribution_tag_links
                WHERE attribution_entity_id = ? ORDER BY raw_observation_id""",
            (entity_id,),
        ).fetchall()
        assert [str(item["link_basis"]) for item in rows] == [
            "name_inferred",
            "provider_declared",
        ]

        # The tag-implied channel projects the pair once, strongest basis.
        connection.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'),
                       '5001', ?, ?)""",
            (NOW, NOW),
        )
        post_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
               VALUES (?, ?, ?, ?)""",
            (post_id, tag_id, NOW, NOW),
        )
        entries = _tag_implied(connection, post_id)
        assert len(entries) == 1
        assert entries[0]["identity_kind"] == "attribution_entity"
        assert entries[0]["link_basis"] == "provider_declared"
        # Storage untouched by the projection: still both observations.
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM attribution_tag_links WHERE attribution_entity_id = ?",
                (entity_id,),
            ).fetchone()[0]
            == 2
        )
