"""Similarity-corpus report (openspec change add-similarity-corpus-report).

Pins the offline derivation: byte-identical copies keyed by hash value,
cross-platform same-work components vs the byte-identical distinction,
version groups, multi-page works, per-identity hard-negative pair arithmetic,
listing caps with exact totals, and determinism.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from media_catalog.database import CatalogDatabase
from media_catalog.projections.corpus import similarity_corpus_report

NOW = "2026-12-20T00:00:00Z"


def _platform_id(connection: sqlite3.Connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _seed_post(
    connection: sqlite3.Connection,
    post_id: int,
    platform: str,
    *,
    pages: int = 1,
    declared_md5: str | None = None,
) -> None:
    connection.execute(
        """INSERT INTO posts (post_id, platform_id, native_post_id, first_seen_at,
                              last_seen_at)
           VALUES (?, ?, ?, ?, ?)""",
        (post_id, _platform_id(connection, platform), str(post_id), NOW, NOW),
    )
    for index in range(pages):
        connection.execute(
            """INSERT INTO media_occurrences (
                   post_id, source_key, media_index, media_type, remote_url, mime_type,
                   width, height, declared_md5, declared_file_size, availability,
                   observed_at)
               VALUES (?, ?, ?, 'image/png', ?, 'image/png', 4, 3, ?, 100,
                       'available', ?)""",
            (
                post_id,
                f"{post_id}:p{index}",
                index,
                f"https://cdn.example/{post_id}-{index}.png",
                declared_md5,
                NOW,
            ),
        )


def _verify_page(
    connection: sqlite3.Connection, post_id: int, media_index: int, verified_md5: str
) -> int:
    cursor = connection.execute(
        """INSERT INTO assets (verified_sha256, verified_md5, storage_kind,
                               verification_method)
           VALUES (?, ?, 'cas_managed', 'acquisition')""",
        (
            hashlib.md5(
                f"{verified_md5}:{post_id}:{media_index}".encode(), usedforsecurity=False
            ).hexdigest()
            * 2,
            verified_md5,
        ),
    )
    asset_id = int(cursor.lastrowid or 0)
    occurrence_id = int(
        connection.execute(
            """SELECT media_occurrence_id FROM media_occurrences
                WHERE post_id = ? AND media_index = ?""",
            (post_id, media_index),
        ).fetchone()[0]
    )
    connection.execute(
        """INSERT INTO occurrence_assets (media_occurrence_id, asset_id, relationship,
                                          verification_source)
           VALUES (?, ?, 'downloaded', 'acquisition')""",
        (occurrence_id, asset_id),
    )
    return asset_id


def _join_same_work(connection: sqlite3.Connection, post_a: int, post_b: int) -> None:
    connection.execute(
        """INSERT INTO pair_labels (post_a_id, post_b_id, queue_signal, verdict,
                                    relation_note, labeled_at)
           VALUES (?, ?, 'test', 'same', 'seeded', ?)""",
        (post_a, post_b, NOW),
    )


def _seed_identity_authorship(
    connection: sqlite3.Connection, identity_id: int, post_ids: list[int]
) -> None:
    connection.execute(
        "INSERT INTO identities (identity_id, created_at) VALUES (?, ?)",
        (identity_id, NOW),
    )
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                 last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, "danbooru"), f"acct-{identity_id}", NOW, NOW),
    )
    account_id = int(cursor.lastrowid or 0)
    connection.execute(
        """INSERT INTO identity_accounts (identity_id, account_id, added_at)
           VALUES (?, ?, ?)""",
        (identity_id, account_id, NOW),
    )
    for post_id in post_ids:
        connection.execute(
            """INSERT INTO post_participants (post_id, account_id, role)
               VALUES (?, ?, 'author')""",
            (post_id, account_id),
        )


def _report(database: CatalogDatabase, **kwargs):
    return similarity_corpus_report(database.connection, **kwargs)


def test_empty_catalog_reports_zero_totals(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        report = _report(database)
        for category in (
            "byte_identical_cross_platform_copies",
            "cross_platform_components",
            "version_components",
            "multi_page_works",
        ):
            assert report[category]["total"] == 0
            assert report[category]["listed"] == []
        assert report["identity_negative_candidate_pools"]["total"] == 0
        assert report["identity_negative_candidate_pools"]["pairs_total"] == 0


def test_byte_identical_copy_spans_platforms_by_hash_value(tmp_path: Path) -> None:
    """The same hash VALUE verified on two platforms — whether one asset
    row or two — is one byte-identical cross-platform copy entry keyed by
    the hash, never a cross-platform version component."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "danbooru", declared_md5="a" * 32)
            _seed_post(connection, 2, "sankaku", declared_md5="a" * 32)
            _verify_page(connection, 1, 0, "a" * 32)
            _verify_page(connection, 2, 0, "a" * 32)

        report = _report(database)
        copies = report["byte_identical_cross_platform_copies"]
        assert copies["total"] == 1
        entry = copies["listed"][0]
        assert entry["verified_md5"] == "a" * 32
        assert entry["platforms"] == ["danbooru", "sankaku"]
        assert len(entry["asset_ids"]) == 2
        # The bytes themselves bind this pair.
        assert entry["binding_evidence"] == "byte_identity"
        # One hash, two platforms: a copy, not a version component.
        assert report["cross_platform_components"]["total"] == 0
        assert report["version_components"]["total"] == 0


def test_cross_platform_reencode_is_a_copy_candidate_and_version_group(
    tmp_path: Path,
) -> None:
    """One work on two platforms with DIFFERING hashes (a re-encode or
    sample-versus-original): the component is a cross-platform copy
    candidate with per-platform asset ids, and a version group keyed by
    hash — never a byte-identical copy."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 3, "danbooru")
            _seed_post(connection, 4, "sankaku")
            _verify_page(connection, 3, 0, "b" * 32)
            _verify_page(connection, 4, 0, "c" * 32)
            _join_same_work(connection, 3, 4)

        report = _report(database)
        assert report["byte_identical_cross_platform_copies"]["total"] == 0
        cross = report["cross_platform_components"]
        assert cross["total"] == 1
        entry = cross["listed"][0]
        assert entry["platforms"] == ["danbooru", "sankaku"]
        assert set(entry["assets_by_platform"]) == {"danbooru", "sankaku"}
        # The operator's same label binds this candidate — named, never
        # asserted as an equivalence verdict.
        assert entry["binding_evidence"] == ["label"]
        versions = report["version_components"]
        assert versions["total"] == 1
        assert versions["listed"][0]["distinct_hashes"] == 2
        assert versions["listed"][0]["binding_evidence"] == ["label"]
        assert set(versions["listed"][0]["assets_by_hash"]) == {"b" * 32, "c" * 32}
        # The whole report must render as JSON (sets leak non-serializable
        # values into hash-keyed groups otherwise).
        assert json.loads(json.dumps(report)) == report


def test_multi_page_post_counts_once_with_both_assets(tmp_path: Path) -> None:
    """Two verified pages of ONE post: one multi-page work naming both
    asset ids — and NOT a cross-platform copy (one platform) or a version
    group when the pages share a hash."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 5, "danbooru", pages=2)
            _verify_page(connection, 5, 0, "d" * 32)
            _verify_page(connection, 5, 1, "d" * 32)

        report = _report(database)
        works = report["multi_page_works"]
        assert works["total"] == 1
        assert works["listed"][0]["post_id"] == 5
        assert len(works["listed"][0]["verified_asset_ids"]) == 2
        assert report["cross_platform_components"]["total"] == 0
        assert report["version_components"]["total"] == 0


def test_identity_pools_count_components_never_pages(tmp_path: Path) -> None:
    """Hard negatives are pairs of DISTINCT work components of one
    identity: two pages of one multi-page work are one work, and an
    identity with a single component contributes nothing."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 6, "danbooru")
            _seed_post(connection, 7, "danbooru")
            _seed_post(connection, 8, "sankaku")
            _seed_post(connection, 9, "sankaku")
            _verify_page(connection, 6, 0, "e" * 32)
            _verify_page(connection, 7, 0, "e" * 32)
            _verify_page(connection, 8, 0, "f" * 32)
            _verify_page(connection, 9, 0, "f" * 32)
            # Two pages of ONE work (component 6+7), one more work (8+9).
            _join_same_work(connection, 8, 9)
            _seed_identity_authorship(connection, 7, [6, 7, 8, 9])
            # Single-component identity: no pairs.
            _seed_post(connection, 10, "danbooru")
            _verify_page(connection, 10, 0, "0" * 32)
            _seed_identity_authorship(connection, 8, [10])

        report = _report(database)
        pools = report["identity_negative_candidate_pools"]
        # Only identity 7 qualifies (2 verified components); the
        # single-component identity is not a pool at all.
        assert pools["total"] == 1
        by_identity = {entry["identity_id"]: entry for entry in pools["listed"]}
        # 6+7 are one component (same hash), 8+9 one more: TWO components.
        assert by_identity[7]["verified_components"] == 2
        assert by_identity[7]["pairs"] == 1
        assert pools["pairs_total"] == 1


def test_listings_cap_with_exact_totals_and_remainder(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            for identity_id in range(1, 7):
                posts = [identity_id * 100, identity_id * 100 + 1]
                for post_id in posts:
                    _seed_post(connection, post_id, "danbooru")
                    _verify_page(connection, post_id, 0, f"{identity_id:02d}{post_id:030d}")
                # Two UNRELATED works (distinct hashes, no join): two
                # components -> one hard-negative pair per identity.
                _seed_identity_authorship(connection, identity_id, posts)

        report = _report(database, list_limit=4)
        pools = report["identity_negative_candidate_pools"]
        assert pools["total"] == 6
        assert pools["list_limit"] == 4
        assert len(pools["listed"]) == 4
        assert pools["pairs_total"] == 6
        remainder = pools["total"] - len(pools["listed"])
        assert remainder == 2


def test_reports_are_deterministic(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "danbooru", declared_md5="a" * 32)
            _seed_post(connection, 2, "sankaku", declared_md5="a" * 32)
            _verify_page(connection, 1, 0, "a" * 32)
            _verify_page(connection, 2, 0, "a" * 32)
            _seed_identity_authorship(connection, 7, [1, 2])

        assert _report(database) == _report(database)


def test_corpus_report_cli_returns_the_module_result(tmp_path: Path, capsys) -> None:
    """The ``catalog corpus report`` surface is the module's derivation
    verbatim: same categories, same totals, catalog path rendered the
    standard way."""
    import json

    from media_catalog.cli import main
    from media_catalog.output import public_path

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database, database.transaction():
        connection = database.connection
        _seed_post(connection, 1, "danbooru", declared_md5="a" * 32)
        _seed_post(connection, 2, "sankaku", declared_md5="a" * 32)
        _verify_page(connection, 1, 0, "a" * 32)
        _verify_page(connection, 2, 0, "a" * 32)

    main(["corpus", "report", str(catalog), "--json", "--list-limit", "1"])
    rendered = json.loads(capsys.readouterr().out)
    assert rendered["catalog"] == public_path(catalog)
    copies = rendered["byte_identical_cross_platform_copies"]
    assert copies["total"] == 1
    assert copies["list_limit"] == 1
    assert len(copies["listed"]) == 1
    assert copies["listed"][0]["platforms"] == ["danbooru", "sankaku"]
    assert rendered["identity_negative_candidate_pools"]["pairs_total"] == 0


def test_nonpositive_list_limit_fails_closed(tmp_path: Path) -> None:
    """A non-positive cap is a usage error, never a zero-listing report
    that would silently hide every category."""
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        pytest.raises(ValueError, match="list limit"),
    ):
        _report(database, list_limit=0)
