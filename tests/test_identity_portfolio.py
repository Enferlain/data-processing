"""Identity portfolio holdings report (openspec change
add-identity-portfolio-harvesting).

Pins the offline report: members' works resolved into work components,
mirrors collapsing into one component row, the three coverage classes,
acquisition-candidate references for uncovered components, per-identity
totals, and the offline/no-write contract.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image

from media_catalog.database import CatalogDatabase
from media_catalog.library.portfolio import (
    COVERAGE_LISTED,
    COVERAGE_METADATA,
    COVERAGE_VERIFIED,
    identity_portfolio,
)

NOW = "2026-12-18T00:00:00Z"


def _png(color: tuple[int, int, int]) -> bytes:
    output = BytesIO()
    Image.new("RGB", (4, 3), color=color).save(output, format="PNG")
    return output.getvalue()


def _md5(payload: bytes) -> str:
    return hashlib.md5(payload, usedforsecurity=False).hexdigest()


def _platform_id(connection: sqlite3.Connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _seed_post(
    connection: sqlite3.Connection,
    post_id: int,
    native_id: str,
    platform: str,
    payload: bytes,
    with_occurrence: bool = True,
    declared_md5: str | None = None,
    url: str | None = None,
) -> None:
    connection.execute(
        """INSERT INTO posts (post_id, platform_id, native_post_id, first_seen_at,
                              last_seen_at)
           VALUES (?, ?, ?, ?, ?)""",
        (post_id, _platform_id(connection, platform), native_id, NOW, NOW),
    )
    if not with_occurrence:
        return
    connection.execute(
        """INSERT INTO media_occurrences (
               post_id, source_key, media_index, media_type, remote_url, mime_type,
               width, height, declared_md5, declared_file_size, variants_json,
               availability, observed_at
           ) VALUES (?, ?, 0, 'image/png', ?, 'image/png', 4, 3, ?, ?, ?,
                     'available', ?)""",
        (
            post_id,
            f"{native_id}:p0",
            url or f"https://cdn.example/{native_id}.png",
            declared_md5 if declared_md5 is not None else _md5(payload),
            len(payload),
            json.dumps({"variants": [{"role": "original", "url": url or "example"}]}),
            NOW,
        ),
    )


def _seed_identity_with_entities(
    connection: sqlite3.Connection, identity_id: int, entity_specs: list[dict]
) -> dict[str, int]:
    """One confirmed identity whose members are attribution entities; each
    spec binds the entity to its posts through a retained artist tag link."""

    connection.execute(
        "INSERT INTO identities (identity_id, created_at) VALUES (?, ?)",
        (identity_id, NOW),
    )
    entity_ids: dict[str, int] = {}
    for spec in entity_specs:
        platform = spec["platform"]
        cursor = connection.execute(
            """INSERT INTO attribution_entities (platform_id, provider_attribution_id,
                                                 adapter_version, first_seen_at, last_seen_at)
               VALUES (?, ?, 'test-v1', ?, ?)""",
            (_platform_id(connection, platform), spec["native"], NOW, NOW),
        )
        entity_id = int(cursor.lastrowid or 0)
        entity_ids[spec["native"]] = entity_id
        cursor = connection.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES (?, 'artist', ?, 'provider-tag-v1')""",
            (_platform_id(connection, platform), spec["tag"]),
        )
        tag_id = int(cursor.lastrowid or 0)
        connection.execute(
            """INSERT INTO attribution_tag_links (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity_id, tag_id, NOW),
        )
        for post_id in spec["posts"]:
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (post_id, tag_id, NOW, NOW),
            )
        connection.execute(
            """INSERT INTO identity_attribution_entities (identity_id, attribution_entity_id,
                                                          added_at)
               VALUES (?, ?, ?)""",
            (identity_id, entity_id, NOW),
        )
    return entity_ids


def _seed_verified_occurrence(
    connection: sqlite3.Connection, post_id: int, verified_md5: str
) -> None:
    cursor = connection.execute(
        """INSERT INTO assets (verified_sha256, verified_md5, storage_kind,
                               verification_method)
           VALUES (?, ?, 'cas_managed', 'acquisition')""",
        ("a" * 64, verified_md5),
    )
    occurrence_id = int(
        connection.execute(
            "SELECT media_occurrence_id FROM media_occurrences WHERE post_id = ?",
            (post_id,),
        ).fetchone()[0]
    )
    connection.execute(
        """INSERT INTO occurrence_assets (media_occurrence_id, asset_id, relationship,
                                          verification_source)
           VALUES (?, ?, 'downloaded', 'acquisition')""",
        (occurrence_id, int(cursor.lastrowid or 0)),
    )


def _seed_identity_with_account(
    connection: sqlite3.Connection, identity_id: int, platform: str, post_id: int
) -> int:
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, platform), f"acct-{identity_id}", NOW, NOW),
    )
    account_id = int(cursor.lastrowid or 0)
    connection.execute(
        """INSERT INTO identity_accounts (identity_id, account_id, added_at)
           VALUES (?, ?, ?)""",
        (identity_id, account_id, NOW),
    )
    connection.execute(
        """INSERT INTO post_participants (post_id, account_id, role)
           VALUES (?, ?, 'author')""",
        (post_id, account_id),
    )
    return account_id


def test_butterchalk_shaped_portfolio_reads_members_and_coverage(tmp_path: Path) -> None:
    """A multi-member identity reports its works as components: the mirror
    collapses into one row naming both sides, the three coverage classes
    classify correctly, uncovered components carry acquisition references,
    and the totals add up."""
    connection: sqlite3.Connection
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        with database.transaction():
            verified_bytes = _png((10, 20, 30))
            mirror_bytes = _png((40, 50, 60))
            fresh_bytes = _png((70, 80, 90))
            # Entity A (danbooru): posts 1 (verified work) and 2 (mirror of
            # entity B's post 4 — one component, two member sides).
            _seed_post(connection, 1, "d1", "danbooru", verified_bytes)
            _seed_post(connection, 2, "d2", "danbooru", mirror_bytes)
            _seed_verified_occurrence(connection, 1, _md5(verified_bytes))
            # Entity B (e621): post 4 (the mirror's other side) and post 5
            # (listed without any occurrence).
            _seed_post(connection, 4, "e4", "e621", mirror_bytes)
            _seed_post(connection, 5, "e5", "e621", fresh_bytes, with_occurrence=False)
            # Post 3 (account-side participant, metadata-only work).
            _seed_post(connection, 3, "d3", "danbooru", fresh_bytes)
            _seed_identity_with_entities(
                connection,
                7,
                [
                    {"platform": "danbooru", "native": "100", "tag": "artist_a", "posts": [1, 2]},
                    {"platform": "e621", "native": "200", "tag": "artist_b", "posts": [4, 5]},
                ],
            )
            _seed_identity_with_account(connection, 7, "danbooru", 3)

        report = identity_portfolio(connection, [7])
    identity = report["identities"][0]
    assert identity["identity_id"] == 7
    assert identity["members"]["entities"] == ["danbooru:100", "e621:200"]
    assert identity["members"]["accounts"] == ["danbooru:acct-7"]

    by_coverage: dict[str, list[dict]] = {}
    for row in identity["components"]:
        by_coverage.setdefault(row["coverage"], []).append(row)

    # The verified component: post 1 holds a verified occurrence.
    (verified,) = by_coverage[COVERAGE_VERIFIED]
    assert verified["member_sides"] == ["entity:danbooru:100"]
    assert verified["acquisition_candidates"] == []

    # The mirror: posts 2 and 4 share declared bytes — ONE component row
    # naming both member sides, classified metadata-only (nothing verified).
    (mirror, account_side) = sorted(
        by_coverage[COVERAGE_METADATA],
        key=lambda row: len(row["member_sides"]),
        reverse=True,
    )
    assert mirror["member_sides"] == ["entity:danbooru:100", "entity:e621:200"]
    assert mirror["member_post_count"] == 2
    # Both sides' occurrences surface as acquisition candidates.
    assert mirror["acquisition_candidates"] != []
    assert account_side["member_sides"] == ["account:danbooru:acct-7"]

    # The account-side metadata-only work and the listed-without-occurrence
    # work.
    metadata_keys = {row["key"] for row in by_coverage[COVERAGE_METADATA]}
    assert len(by_coverage[COVERAGE_METADATA]) == 2
    (listed,) = by_coverage[COVERAGE_LISTED]
    assert listed["member_sides"] == ["entity:e621:200"]
    assert listed["acquisition_candidates"] == []

    # Totals: four components, one per coverage class plus the second
    # metadata-only work.
    totals = identity["totals"]
    assert totals["components"] == 4
    assert totals[COVERAGE_VERIFIED] == 1
    assert totals[COVERAGE_METADATA] == 2
    assert totals[COVERAGE_LISTED] == 1
    assert len(metadata_keys) == 2


def test_portfolio_of_unknown_identity_fails_closed(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with pytest.raises(ValueError, match="unknown identity ids"):
            identity_portfolio(database.connection, [999])
        with pytest.raises(ValueError, match="at least one identity"):
            identity_portfolio(database.connection, [])


def test_portfolio_cli_dispatch(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from media_catalog.cli import main

    catalog = tmp_path / "catalog.sqlite3"
    with (
        CatalogDatabase(catalog) as database,
        database.transaction(),
    ):
        payload = _png((1, 2, 3))
        _seed_post(database.connection, 1, "d1", "danbooru", payload)
        _seed_identity_with_entities(
            database.connection,
            7,
            [{"platform": "danbooru", "native": "100", "tag": "artist_a", "posts": [1]}],
        )

    calls: list[list[int]] = []

    def fake_portfolio(connection, identity_ids):
        calls.append(list(identity_ids))
        return {
            "identities": [
                {
                    "identity_id": identity_ids[0],
                    "members": {"entities": [], "accounts": []},
                    "totals": {
                        "components": 1,
                        COVERAGE_VERIFIED: 0,
                        COVERAGE_METADATA: 1,
                        COVERAGE_LISTED: 0,
                    },
                    "components": [
                        {
                            "key": 1,
                            "coverage": COVERAGE_METADATA,
                            "member_sides": ["entity:danbooru:100"],
                            "member_post_count": 1,
                            "acquisition_candidates": ["12"],
                        }
                    ],
                }
            ]
        }

    import media_catalog.library.portfolio as portfolio_module

    monkeypatch.setattr(portfolio_module, "identity_portfolio", fake_portfolio)
    main(
        [
            "library",
            "portfolio",
            str(catalog),
            "--identity",
            "7",
            "--identity",
            "8",
            "--json",
        ]
    )
    rendered = json.loads(capsys.readouterr().out)
    assert calls == [[7, 8]]
    assert rendered["identities"][0]["totals"]["components"] == 1
    assert rendered["identities"][0]["components"][0]["acquisition_candidates"] == ["12"]
    assert str(tmp_path) not in json.dumps(rendered)


def test_portfolio_report_is_offline_and_side_effect_free(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No provider request and no catalog write: the report reads retained
    facts only."""

    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            payload = _png((1, 2, 3))
            _seed_post(database.connection, 1, "d1", "danbooru", payload)
            _seed_identity_with_entities(
                database.connection,
                7,
                [{"platform": "danbooru", "native": "100", "tag": "artist_a", "posts": [1]}],
            )
        connection = database.connection
        before = connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]

        def fail_network(*args: object, **kwargs: object) -> None:
            raise AssertionError("network contacted")

        monkeypatch.setattr(httpx.Client, "get", fail_network)
        report = identity_portfolio(connection, [7])
        assert report["identities"][0]["totals"]["components"] == 1
        after = connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
        assert before == after
