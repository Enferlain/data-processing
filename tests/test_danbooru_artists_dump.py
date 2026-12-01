"""The danbooru artists dump importer (bead data-processing-bsf).

The identifier-resolution index existed only for e621; danbooru is the
corpus's dominant matcher.  The dump importer builds the SAME lookup-v1
artist projection the e621 exporter builds, from the danbooru public dump
(artists.json + artist_urls.json JSONL), registered as `danbooru-artists`.
"""

from __future__ import annotations

import argparse
import json
import tarfile
from pathlib import Path

import pytest

from media_catalog.cli_commands.maintenance import _execute_index
from media_catalog.database import CatalogDatabase
from media_catalog.search_index.importers.danbooru_artists_dump import (
    import_danbooru_artists_dump,
)
from media_catalog.search_index.projection import (
    IndexTarget,
    lookup,
    read_snapshot,
    registered_targets,
)

NOW = "2026-11-05T12:00:00Z"

ARTISTS = [
    {
        "id": 4291,
        "created_at": "2007-04-18T17:32:59.344-04:00",
        "name": "izuna_yoshitsune",
        "updated_at": "2023-02-24T00:21:14.042-05:00",
        "is_deleted": False,
        "group_name": "",
        "is_banned": False,
        "other_names": ["izuna", "hdvuawjudyho2yp"],
    },
    {
        "id": 42,
        "created_at": NOW,
        "name": "deleted_artist",
        "updated_at": NOW,
        "is_deleted": True,
        "group_name": "group_x",
        "is_banned": False,
        "other_names": [],
    },
    # A row without urls; a url row for an artist absent from artists.json
    # (an entry with no row must not crash; an orphan URL row is dropped).
    {
        "id": 7,
        "created_at": NOW,
        "name": "no_urls",
        "updated_at": NOW,
        "is_deleted": False,
        "group_name": "",
        "is_banned": False,
        "other_names": [],
    },
]

URLS = [
    {
        "id": 145,
        "artist_id": 4291,
        "url": "https://twitter.com/d_rex_art",
        "created_at": NOW,
        "updated_at": NOW,
        "is_active": True,
    },
    {
        "id": 146,
        "artist_id": 4291,
        "url": "www.pixiv.net/users/1001",
        "created_at": NOW,
        "updated_at": NOW,
        "is_active": True,
    },
    {
        "id": 147,
        "artist_id": 4291,
        "url": "https://old.example.com/izuna",
        "created_at": NOW,
        "updated_at": NOW,
        "is_active": False,
    },
    {
        "id": 148,
        "artist_id": 42,
        "url": "https://example.com/deleted_artist",
        "created_at": NOW,
        "updated_at": NOW,
        "is_active": True,
    },
    # Orphan: no artists.json row carries id 9999 — dropped.
    {
        "id": 149,
        "artist_id": 9999,
        "url": "https://example.com/orphan",
        "created_at": NOW,
        "updated_at": NOW,
        "is_active": True,
    },
]


def _write_dump(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "artists.json").open("w", encoding="utf-8") as handle:
        for artist in ARTISTS:
            handle.write(json.dumps(artist) + "\n")
    with (directory / "artist_urls.json").open("w", encoding="utf-8") as handle:
        for url in URLS:
            handle.write(json.dumps(url) + "\n")
    return directory


def _write_archive(tmp_path: Path, dump: Path) -> Path:
    archive = tmp_path / "artists.tar.xz"
    with tarfile.open(archive, "w:xz") as handle:
        for name in ("artists.json", "artist_urls.json"):
            handle.add(dump / name, arcname=name)
    return archive


def _assert_serving(destination: Path) -> None:
    snapshot = read_snapshot(destination)
    assert snapshot.provider == "danbooru"
    assert snapshot.capabilities == ("artist_identifier",)
    assert snapshot.record_count == 3
    target = IndexTarget(
        name="danbooru-artists",
        provider="danbooru",
        path=destination,
        snapshot=snapshot,
        problem=None,
    )
    # Scheme-less tokens repair to https:// like the e621 exporter's.
    hits = lookup(target, method="artist_identifier", values=["https://www.pixiv.net/users/1001"])
    assert len(hits) == 1
    assert hits[0]["name"] == "izuna_yoshitsune"
    assert hits[0]["other_names"] == ["hdvuawjudyho2yp", "izuna"]  # sorted
    assert hits[0]["matched_url"] == "https://www.pixiv.net/users/1001"
    assert hits[0]["is_active"] is True
    # The twitter URL canonicalizes to x.com.
    hits = lookup(target, method="artist_identifier", values=["https://x.com/d_rex_art"])
    assert len(hits) == 1
    # Inactive URLs still resolve their entry.
    hits = lookup(target, method="artist_identifier", values=["https://old.example.com/izuna"])
    assert len(hits) == 1 and hits[0]["name"] == "izuna_yoshitsune"
    # Deleted artist: visible, active flag false.
    hits = lookup(target, method="artist_identifier", values=["https://example.com/deleted_artist"])
    assert len(hits) == 1
    assert hits[0]["name"] == "deleted_artist"
    assert hits[0]["is_active"] is False
    # Orphan URL rows never surface.
    assert lookup(target, method="artist_identifier", values=["https://example.com/orphan"]) == []


def test_directory_dump_builds_a_serving_projection(tmp_path: Path) -> None:
    dump = _write_dump(tmp_path / "dump")
    destination = tmp_path / "lookup.sqlite"
    result = import_danbooru_artists_dump(dump, destination=destination)
    assert result.record_count == 3
    assert result.url_count == 4  # orphan dropped
    assert result.scope == "full"
    assert result.snapshot_revision.endswith("-full")
    _assert_serving(destination)


def test_archive_and_directory_forms_agree(tmp_path: Path) -> None:
    dump = _write_dump(tmp_path / "dump")
    archive = _write_archive(tmp_path, dump)
    first = import_danbooru_artists_dump(archive, destination=tmp_path / "a.sqlite")
    second = import_danbooru_artists_dump(dump, destination=tmp_path / "b.sqlite")
    # Content digest: identical content, identical revision.
    assert first.snapshot_revision == second.snapshot_revision
    assert first.url_count == second.url_count


def test_max_records_bounds_and_scopes_the_revision(tmp_path: Path) -> None:
    dump = _write_dump(tmp_path / "dump")
    destination = tmp_path / "bounded.sqlite"
    result = import_danbooru_artists_dump(dump, destination=destination, max_records=2)
    assert result.scope == "head2"
    assert result.record_count == 2
    assert result.snapshot_revision.endswith("-head2")
    full = import_danbooru_artists_dump(dump, destination=tmp_path / "full.sqlite")
    assert full.snapshot_revision.endswith("-full")
    assert "head2" not in full.snapshot_revision


def test_checksum_mismatch_fails_closed(tmp_path: Path) -> None:
    dump = _write_dump(tmp_path / "dump")
    with pytest.raises(ValueError, match="checksum mismatch"):
        import_danbooru_artists_dump(
            dump,
            destination=tmp_path / "x.sqlite",
            checksum="0" * 64,
        )


def test_missing_members_fail_with_actionable_errors(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match=r"missing artists\.json"):
        import_danbooru_artists_dump(empty, destination=tmp_path / "x.sqlite")
    not_dump = tmp_path / "not-a-dump.bin"
    not_dump.write_bytes(b"junk")
    with pytest.raises(ValueError, match=r"must be a \.tar\.xz"):
        import_danbooru_artists_dump(not_dump, destination=tmp_path / "x.sqlite")


def test_cli_import_registers_danbooru_artists(tmp_path: Path) -> None:
    dump = _write_dump(tmp_path / "dump")
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    arguments = argparse.Namespace(
        index_command="import",
        provider="danbooru",
        export="artists",
        artifact=dump,
        download=False,
        max_records=None,
        checksum=None,
        path=None,
        catalog=catalog,
    )
    payload = _execute_index(arguments)
    assert payload["target"] == "danbooru-artists"
    assert payload["record_count"] == 3
    assert payload["url_count"] == 4

    with CatalogDatabase(catalog) as database:
        targets = registered_targets(database.connection)
    by_name = {target.name: target for target in targets}
    assert "danbooru-artists" in by_name
    target = by_name["danbooru-artists"]
    assert target.provider == "danbooru"
    assert target.snapshot is not None
    assert target.snapshot.capabilities == ("artist_identifier",)
    # The registered projection serves lookups at the default destination.
    destination = tmp_path / "catalog-indexes" / "danbooru-artists" / "lookup.sqlite"
    _assert_serving(destination)

    # Download-listing imports stay e621-only: danbooru requires --artifact.
    arguments.download = True
    with pytest.raises(ValueError, match="require --artifact"):
        _execute_index(arguments)
