"""Local search indexes (bead data-processing-an1, change
add-local-search-indexes).

Pins the slice contract: verified rebuildable projections, path-independent
target identity, snapshot-scoped freshness, offline index steps before
providers, hits as leads bridged to fetches, and the shared post-commit teach
boundary with failure containment.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.orchestration import DiscoveryOrchestrator
from media_catalog.search_index.importers.e621_export import (
    BUILDER_VERSION,
    import_e621_export,
    sha256_file,
)
from media_catalog.search_index.projection import (
    LOOKUP_FORMAT,
    ProjectionBuilder,
    lookup,
    read_snapshot,
    registered_targets,
)

MD5_A = "0123456789abcdef0123456789abcdef"
MD5_B = "fedcba9876543210fedcba9876543210"


def _write_export(path: Path, rows: list[dict[str, str]]) -> str:
    """A small gzipped e621 posts-export fixture; returns its sha256.

    The fieldnames pin the REAL posts.csv.gz column order (verified against
    the 2026-11-09 export): 32 columns, no per-category tag columns — artist
    tags are NOT separable in this artifact.  ``tag_string_artist`` is
    appended by ``_write_artist_export`` variants only, to exercise the
    layout-tolerance path.
    """
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=[*list(REAL_EXPORT_COLUMNS), "tag_string_artist"])
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    path.write_bytes(gzip.compress(buffer.getvalue().encode("utf-8")))
    return sha256_file(path)


# The real e621 posts.csv.gz header, in order (2026-11-09 export).
REAL_EXPORT_COLUMNS = (
    "id",
    "uploader_id",
    "created_at",
    "md5",
    "source",
    "rating",
    "image_width",
    "image_height",
    "tag_string",
    "locked_tags",
    "fav_count",
    "file_ext",
    "parent_id",
    "change_seq",
    "approver_id",
    "file_size",
    "comment_count",
    "description",
    "duration",
    "updated_at",
    "is_deleted",
    "is_pending",
    "is_flagged",
    "score",
    "up_score",
    "down_score",
    "is_rating_locked",
    "is_status_locked",
    "is_note_locked",
    "bg_color",
    "last_noted_at",
    "last_commented_at",
)


@pytest.fixture()
def catalog(tmp_path: Path) -> Path:
    path = tmp_path / "private" / "catalog.sqlite3"
    with CatalogDatabase(path) as database, database.transaction():
        platform_id = int(
            database.connection.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'e621'"
            ).fetchone()[0]
        )
        post_cursor = database.connection.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at,
                                      last_seen_at)
               VALUES (?, '909', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            (platform_id,),
        )
        post_id = int(post_cursor.lastrowid)
        database.connection.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, declared_md5, observed_at)
               VALUES (?, 'idx:p0', 0, 'image/png', ?, '2026-01-01T00:00:00Z')""",
            (post_id, MD5_A),
        )
    return path


@pytest.fixture()
def artifact(tmp_path: Path) -> Path:
    path = tmp_path / "posts.csv.gz"
    _write_export(
        path,
        [
            {
                "id": "4242",
                "md5": MD5_A,
                "source": '{"https://www.pixiv.net/artworks/123","https://x.com/a/1"}',
                "parent_id": "",
                "file_ext": "png",
                "image_width": "800",
                "image_height": "600",
                "created_at": "2026-02-01T00:00:00Z",
                "updated_at": "2026-02-02T00:00:00Z",
                "is_deleted": "f",
                "tag_string_artist": "some_artist",
            },
            {
                "id": "4243",
                "md5": MD5_B,
                "source": "",
                "parent_id": "4242",
                "file_ext": "jpg",
                "image_width": "400",
                "image_height": "300",
                "created_at": "2026-02-03T00:00:00Z",
                "updated_at": "2026-02-03T00:00:00Z",
                "is_deleted": "f",
                "tag_string_artist": "",
            },
        ],
    )
    return path


def _register(
    catalog: Path,
    provider: str,
    path: Path,
    name: str | None = None,
    *,
    missing: bool = False,
) -> None:
    """Register a projection; ``missing`` inserts the row without validation
    (the planner must handle a registration whose file vanished)."""
    with CatalogDatabase(catalog) as database:
        if missing:
            database.connection.execute(
                """INSERT INTO search_index_registrations
                       (target_name, provider, index_format, private_path,
                        snapshot_revision, registered_at)
                   VALUES (?, ?, 'lookup-v1', ?, 'deadbeef', '2026-11-08T00:00:00Z')""",
                (name or provider, provider, str(path)),
            )
            database.connection.commit()
            return
    from media_catalog.cli_commands.maintenance import _upsert_registration

    snapshot = read_snapshot(path)
    with CatalogDatabase(catalog) as database:
        _upsert_registration(
            database,
            name=name or provider,
            provider=snapshot.provider,
            path=path,
            revision=snapshot.revision,
        )


# ── Projection and importer ──────────────────────────────────────────────


def test_import_builds_verified_projection_and_keeps_artifact(
    catalog: Path, artifact: Path, tmp_path: Path
) -> None:
    destination = tmp_path / "indexes" / "e621" / "lookup.sqlite"
    result = import_e621_export(artifact, destination=destination, checksum=sha256_file(artifact))
    snapshot = read_snapshot(destination)
    assert snapshot.provider == "e621"
    assert snapshot.format == LOOKUP_FORMAT
    assert snapshot.record_count == 2
    assert snapshot.artifact_path == str(artifact)
    assert snapshot.source_digest == result.artifact_digest == sha256_file(artifact)
    assert artifact.is_file()  # retained untouched: the rebuild source
    # Rebuild from the artifact produces an equivalent projection.
    again = tmp_path / "lookup-2.sqlite"
    import_e621_export(artifact, destination=again)
    assert read_snapshot(again).record_count == 2


def test_import_reports_absent_optional_columns(artifact: Path, tmp_path: Path) -> None:
    """The real posts export has no tag_string_artist; the import must say so."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(REAL_EXPORT_COLUMNS))
    writer.writeheader()
    writer.writerow(
        {
            "id": "9001",
            "md5": "0" * 32,
            "source": "",
            "is_deleted": "f",
            "tag_string": "general_tag some_artist",
        }
    )
    artifact.write_bytes(gzip.compress(buffer.getvalue().encode("utf-8")))

    destination = tmp_path / "lookup.sqlite"
    result = import_e621_export(artifact, destination=destination)

    assert result.columns_absent == ("tag_string_artist",)
    assert result.as_dict()["columns_absent"] == ["tag_string_artist"]
    # Artist lookups simply find nothing from this artifact; the projection
    # still serves id/md5/source lookups.
    with sqlite3.connect(destination) as connection:
        artists = connection.execute("SELECT count(*) FROM post_artists").fetchone()[0]
        posts = connection.execute("SELECT count(*) FROM posts").fetchone()[0]
    assert artists == 0
    assert posts == 1


def test_import_splits_legacy_multi_url_source_elements(artifact: Path, tmp_path: Path) -> None:
    """Legacy e621 source elements pack several URLs into one element."""
    _write_export(
        artifact,
        [
            {
                "id": "777",
                "md5": "1" * 32,
                "source": '{"https://www.furaffinity.net/view/267581/\n'
                "https://d.furaffinity.net/art/x/1.png"
                'https://www.softwaregap.com/jammed"}',
                "is_deleted": "f",
                "tag_string_artist": "",
            }
        ],
    )
    destination = tmp_path / "lookup.sqlite"
    import_e621_export(artifact, destination=destination)
    with sqlite3.connect(destination) as connection:
        urls = {
            row[0]
            for row in connection.execute(
                "SELECT normalized_url FROM post_sources WHERE post_id = 777"
            )
        }
    # newline-separated AND jammed-without-separator both become
    # their own lookup keys
    assert "https://www.furaffinity.net/view/267581/" in urls
    assert "https://d.furaffinity.net/art/x/1.png" in urls
    assert "https://www.softwaregap.com/jammed" in urls


def test_download_rejects_operator_checksum_listing_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from media_catalog.search_index import download as download_module
    from media_catalog.search_index.download import ExportDownloadError

    server = _FakeExportServer(_export_bytes(1))
    monkeypatch.setattr(
        download_module,
        "_client",
        lambda: httpx.Client(transport=httpx.MockTransport(server.handler)),
    )
    with pytest.raises(ExportDownloadError, match="operator checksum does not match"):
        download_module.download_e621_export(tmp_path / "d", expected_checksum="a" * 64)
    # refused before any transfer
    assert server.file_requests == 0

    # a matching operator checksum proceeds
    artifact, listing = download_module.download_e621_export(
        tmp_path / "d", expected_checksum=server.checksum
    )
    assert artifact.name == "posts.csv.gz"
    assert listing.checksum == server.checksum


def test_index_prune_reports_and_deletes_only_unreferenced(
    catalog: Path, artifact: Path, tmp_path: Path
) -> None:
    from argparse import Namespace

    from media_catalog.cli_commands.maintenance import _execute_index

    downloads = catalog.parent / f"{catalog.stem}-indexes" / "e621" / "downloads"
    downloads.mkdir(parents=True)
    referenced_artifact = downloads / "posts.csv.gz"
    referenced_artifact.write_bytes(artifact.read_bytes())
    stale_temp = downloads / "posts.csv.gz.part"
    stale_temp.write_bytes(b"interrupted")  # fresh: inside the in-flight grace window
    old_export = downloads / "posts-old.csv.gz"
    old_export.write_bytes(b"superseded")
    two_hours_ago = time.time() - 7200
    os.utime(old_export, (two_hours_ago, two_hours_ago))

    projection = tmp_path / "lookup.sqlite"
    import_e621_export(referenced_artifact, destination=projection)
    _register(catalog, "e621", projection)

    def prune(apply: bool) -> dict[str, object]:
        return _execute_index(
            Namespace(
                catalog=catalog,
                index_command="prune",
                provider="e621",
                apply=apply,
            )
        )

    report = prune(apply=False)
    assert report["referenced"] == ["posts.csv.gz"]
    assert {entry["file"] for entry in report["prunable"]} == {
        "posts.csv.gz.part",
        "posts-old.csv.gz",
    }
    assert report["deleted"] == [] and report["applied"] is False
    assert all(path.is_file() for path in (referenced_artifact, stale_temp, old_export))

    applied = prune(apply=True)
    # The fresh .part may belong to an in-flight import: grace-skipped.
    assert applied["deleted"] == ["posts-old.csv.gz"]
    assert applied["skipped_recent"] == ["posts.csv.gz.part"]
    assert referenced_artifact.is_file()
    assert stale_temp.is_file() and not old_export.exists()

    # Once the grace window passes, the leftover temp is deletable.
    also_old = time.time() - 7200
    os.utime(stale_temp, (also_old, also_old))
    late = prune(apply=True)
    assert late["deleted"] == ["posts.csv.gz.part"]
    assert not stale_temp.exists()


def test_import_refuses_checksum_mismatch(artifact: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="checksum mismatch"):
        import_e621_export(
            artifact,
            destination=tmp_path / "x.sqlite",
            checksum="0" * 64,
        )
    assert not (tmp_path / "x.sqlite").exists()


def test_lookup_serves_md5_url_and_artist(catalog: Path, artifact: Path, tmp_path: Path) -> None:
    destination = tmp_path / "lookup.sqlite"
    import_e621_export(artifact, destination=destination)
    target = registered_targets_stub(destination)
    md5_hits = lookup(target, method="verified_md5", values=[MD5_A])
    assert [hit["post_native_id"] for hit in md5_hits] == ["4242"]
    url_hits = lookup(
        target, method="source_post_url", values=["https://www.pixiv.net/artworks/123"]
    )
    assert [hit["post_native_id"] for hit in url_hits] == ["4242"]
    artist_hits = lookup(target, method="artist_exact_name", values=["some_artist"])
    assert [hit["post_native_id"] for hit in artist_hits] == ["4242"]
    with pytest.raises(ValueError, match="does not support"):
        lookup(target, method="fetch_post", values=["1"])


def registered_targets_stub(destination: Path):
    """Wrap one projection as an IndexTarget without a catalog registration."""
    from media_catalog.search_index.projection import IndexTarget

    return IndexTarget(
        name="e621",
        provider="e621",
        path=destination,
        snapshot=read_snapshot(destination),
        problem=None,
    )


# ── Planner and executor integration ─────────────────────────────────────


def test_discovery_runs_index_steps_offline_and_records_leads(
    catalog: Path, artifact: Path, tmp_path: Path
) -> None:
    projection = tmp_path / "lookup.sqlite"
    import_e621_export(artifact, destination=projection)
    _register(catalog, "e621", projection)
    with CatalogDatabase(catalog) as database:
        result = DiscoveryOrchestrator(database).start(post_id=_seed_post(catalog))
    steps = {(step["source_kind"], step["method"]): step for step in result["steps"]}
    index_md5 = steps[("index", "declared_md5")]
    assert index_md5["source"] == "e621"
    assert index_md5["status"] == "complete"
    assert index_md5["result_count"] == 1
    # Index steps run without --live; provider steps stay planned.
    provider_md5 = steps[("provider", "declared_md5")]
    assert provider_md5["status"] == "planned"
    # external_post_id is platform-namespaced: an e621 seed CAN serve it here.
    assert steps[("index", "external_post_id")]["status"] == "complete"
    with CatalogDatabase(catalog) as database:
        hits = database.connection.execute(
            "SELECT provider, post_native_id FROM discovery_index_hits"
        ).fetchall()
    assert [(row["provider"], row["post_native_id"]) for row in hits] == [("e621", "4242")]


def test_rerun_skips_fresh_index_steps_until_snapshot_changes(
    catalog: Path, artifact: Path, tmp_path: Path
) -> None:
    projection = tmp_path / "lookup.sqlite"
    import_e621_export(artifact, destination=projection)
    _register(catalog, "e621", projection)
    with CatalogDatabase(catalog) as database:
        first = DiscoveryOrchestrator(database).start(post_id=_seed_post(catalog))
    with CatalogDatabase(catalog) as database:
        second = DiscoveryOrchestrator(database).start(post_id=_seed_post(catalog))
    steps = {(step["source_kind"], step["method"]): step for step in second["steps"]}
    assert steps[("index", "declared_md5")]["status"] == "skipped"
    assert "fresh successful attempt" in steps[("index", "declared_md5")]["detail"]
    # A refreshed snapshot is a new strategy version: everything replans.
    refreshed = tmp_path / "refreshed.csv.gz"
    _write_export(
        refreshed,
        [
            {
                "id": "4242",
                "md5": MD5_A,
                "source": "",
                "parent_id": "",
                "file_ext": "png",
                "image_width": "",
                "image_height": "",
                "created_at": "",
                "updated_at": "2026-03-01T00:00:00Z",
                "is_deleted": "f",
                "tag_string_artist": "",
            }
        ],
    )
    import_e621_export(refreshed, destination=projection)
    _register(catalog, "e621", projection)
    with CatalogDatabase(catalog) as database:
        third = DiscoveryOrchestrator(database).start(post_id=_seed_post(catalog))
    steps = {(step["source_kind"], step["method"]): step for step in third["steps"]}
    assert steps[("index", "declared_md5")]["status"] == "complete"
    assert first["status"] in {"planned", "complete"}


def test_moving_the_projection_preserves_target_identity(
    catalog: Path, artifact: Path, tmp_path: Path
) -> None:
    projection = tmp_path / "lookup.sqlite"
    import_e621_export(artifact, destination=projection)
    _register(catalog, "e621", projection)
    with CatalogDatabase(catalog) as database:
        DiscoveryOrchestrator(database).start(post_id=_seed_post(catalog))
    moved = tmp_path / "moved" / "lookup.sqlite"
    moved.parent.mkdir(exist_ok=True)
    projection.rename(moved)
    _register(catalog, "e621", moved)
    with CatalogDatabase(catalog) as database:
        result = DiscoveryOrchestrator(database).start(post_id=_seed_post(catalog))
    steps = {(step["source_kind"], step["method"]): step for step in result["steps"]}
    # Same target name, same evidence: the prior successful attempt still
    # satisfies the key even though the file moved.
    assert steps[("index", "declared_md5")]["status"] == "skipped"


def test_missing_projection_excludes_target_with_reason(catalog: Path, tmp_path: Path) -> None:
    _register(catalog, "e621", tmp_path / "absent.sqlite", missing=True)
    with CatalogDatabase(catalog) as database:
        targets = registered_targets(database.connection)
    assert targets[0].problem is not None and "missing" in targets[0].problem
    with CatalogDatabase(catalog) as database:
        result = DiscoveryOrchestrator(database).start(post_id=_seed_post(catalog))
    steps = {(step["source_kind"], step["method"]): step for step in result["steps"]}
    assert steps[("index", "declared_md5")]["status"] == "excluded"
    assert "missing" in steps[("index", "declared_md5")]["detail"]


def test_index_hit_bridges_to_wave_a_fetch(
    catalog: Path, artifact: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projection = tmp_path / "lookup.sqlite"
    import_e621_export(artifact, destination=projection)
    _register(catalog, "e621", projection)
    fetches = _fake_fetch(monkeypatch)
    with CatalogDatabase(catalog) as database:
        result = DiscoveryOrchestrator(database).start(
            post_id=_seed_post(catalog), live=True, request_budget=20
        )
    assert fetches == ["4242"]  # the index lead became a normal fetch step
    fetch_step = next(
        step
        for step in result["steps"]
        if step["method"] == "fetch_post" and step["generation"] == 1
    )
    assert fetch_step["status"] == "complete"


def _fake_fetch(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    import media_catalog.remote_sync as remote_sync_module

    fetches: list[str] = []

    class FakeSync:
        def __init__(self, database, adapter, *, minimum_interval_seconds):
            pass

        def synchronize(self, operation, target, *, limits, resume_from_run_id=None):
            fetches.append(str(target))

            class Result:
                status = "complete"
                outcome = "success"
                remote_run_id = 1
                record_count = 0
                request_count = 1

            return Result()

    monkeypatch.setattr(remote_sync_module, "MetadataSyncService", FakeSync)
    return fetches


def _seed_post(catalog: Path) -> int:
    with CatalogDatabase(catalog) as database:
        row = database.connection.execute(
            "SELECT post_id FROM posts WHERE native_post_id = '909'"
        ).fetchone()
    assert row is not None
    return int(row["post_id"])


# ── Teach-on-result at the shared boundary ───────────────────────────────


def _gelbooru_projection(tmp_path: Path) -> Path:
    destination = tmp_path / "gelbooru.sqlite"
    builder = ProjectionBuilder(
        provider="gelbooru",
        destination=destination,
        artifact_path=tmp_path / "taught",
        artifact_digest="0" * 64,
        snapshot_revision="seedrev",
        builder_version=BUILDER_VERSION,
    )
    builder.commit()
    return destination


def _normalized_post_page(platform: str, native_id: str, md5: str, url: str):
    from media_catalog.adapters import NormalizedItem, NormalizedPage

    return NormalizedPage(
        (
            NormalizedItem(
                object_kind="post",
                native_id=native_id,
                data={
                    "platform": platform,
                    "canonical_url": url,
                    "observation_time": "2026-11-08T00:00:00Z",
                },
            ),
            NormalizedItem(
                object_kind="media_occurrence",
                native_id=native_id,
                data={
                    "platform": platform,
                    "post_id": native_id,
                    "source_key": f"{platform}:{native_id}:0",
                    "media_type": "image/png",
                    "declared_md5": md5,
                },
            ),
        )
    )


def test_committed_provider_posts_teach_registered_indexes(catalog: Path, tmp_path: Path) -> None:
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    projection = _gelbooru_projection(tmp_path)
    _register(catalog, "gelbooru", projection)
    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        page_writer = NormalizedPageWriter(writer)
        with database.transaction():
            page_writer.write(
                _normalized_post_page(
                    "gelbooru",
                    "777",
                    MD5_A,
                    "https://gelbooru.com/index.php?page=post&s=view&id=777",
                ),
                observed_at="2026-11-08T00:00:00Z",
                raw_observation_id=_raw_observation(catalog),
                adapter_version="test-v1",
            )
        # The teach happened post-commit: the projection now answers offline.
        target = registered_targets_stub(projection)
        hits = lookup(target, method="verified_md5", values=[MD5_A])
    assert [hit["post_native_id"] for hit in hits] == ["777"]


def test_rolled_back_transactions_do_not_teach(catalog: Path, tmp_path: Path) -> None:
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    projection = _gelbooru_projection(tmp_path)
    _register(catalog, "gelbooru", projection)
    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        page_writer = NormalizedPageWriter(writer)
        with pytest.raises(RuntimeError, match="boom"), database.transaction():
            page_writer.write(
                _normalized_post_page("gelbooru", "778", MD5_B, "https://gelbooru.com/x"),
                observed_at="2026-11-08T00:00:00Z",
                raw_observation_id=_raw_observation(catalog),
                adapter_version="test-v1",
            )
            raise RuntimeError("boom")
        target = registered_targets_stub(projection)
        hits = lookup(target, method="verified_md5", values=[MD5_B])
    assert hits == []


def test_unwritable_index_never_fails_the_catalog_write(catalog: Path, tmp_path: Path) -> None:
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    # Registered path that does not exist: teach silently no-ops.
    _register(catalog, "gelbooru", tmp_path / "absent.sqlite", missing=True)
    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        page_writer = NormalizedPageWriter(writer)
        with database.transaction():
            result = page_writer.write(
                _normalized_post_page("gelbooru", "779", MD5_A, "https://gelbooru.com/y"),
                observed_at="2026-11-08T00:00:00Z",
                raw_observation_id=_raw_observation(catalog),
                adapter_version="test-v1",
            )
    assert result >= 1  # the catalog write succeeded


def _raw_observation(catalog: Path) -> int:
    """A real retained raw observation, as the page writer's provenance needs."""
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        row = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'gelbooru'"
        ).fetchone()
        assert row is not None
        payload = connection.execute(
            """INSERT INTO raw_payloads (sha256, media_type, payload, byte_size)
               VALUES (?, 'application/json', '{}', 2)""",
            (f"{_raw_observation_counter[0]:064x}",),
        )
        _raw_observation_counter[0] += 1
        observation = connection.execute(
            """INSERT INTO raw_observations
                   (raw_payload_id, platform_id, object_kind, native_id,
                    media_type, source_schema, status, observed_at,
                    remote_run_id, adapter_version, schema_version,
                    transport_key, transport_version)
               VALUES (?, ?, 'post', '1', 'application/json', 'v1', 'observed',
                       '2026-11-08T00:00:00Z', NULL, 'test-v1', 'test-v1',
                       'test', 'test-v1')""",
            (int(payload.lastrowid), int(row["platform_id"])),
        )
        connection.commit()
        return int(observation.lastrowid)


_raw_observation_counter = [1]


# ── Explicit artifact download (--download) ─────────────────────────────


class _FakeExportServer:
    """Serves the e621 db_exports listing and a small gzipped posts export."""

    def __init__(self, artifact_bytes: bytes) -> None:
        self.artifact_bytes = artifact_bytes
        self.checksum = sha256_of(artifact_bytes)
        self.file_requests = 0

    def handler(self, request: object) -> object:
        import httpx

        url = str(request.url)
        if url.endswith("/db_exports.json"):
            return httpx.Response(
                200,
                json=[
                    {
                        "name": "posts",
                        "file_name": "posts.csv.gz",
                        "file_size": len(self.artifact_bytes),
                        "checksum": self.checksum,
                        "updated_at": "2026-11-09T00:04:56.927-05:00",
                        "url": "https://static1.e621.net/data/db_export/posts.csv.gz",
                    }
                ],
            )
        if url.endswith("posts.csv.gz"):
            self.file_requests += 1
            return httpx.Response(200, content=self.artifact_bytes)
        raise AssertionError(f"unrecorded url: {url}")


def sha256_of(payload: bytes) -> str:
    import hashlib

    return hashlib.sha256(payload).hexdigest()


def _export_bytes(rows: int) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["id", "md5", "source", "tag_string_artist"])
    writer.writeheader()
    for index in range(rows):
        writer.writerow(
            {
                "id": str(1000 + index),
                "md5": f"{index:032x}",
                "source": "",
                "tag_string_artist": "",
            }
        )
    return gzip.compress(buffer.getvalue().encode("utf-8"))


def test_download_import_verifies_checksum_and_reuses_existing(
    catalog: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from media_catalog.search_index import download as download_module

    server = _FakeExportServer(_export_bytes(3))
    monkeypatch.setattr(
        download_module,
        "_client",
        lambda: httpx.Client(transport=httpx.MockTransport(server.handler)),
    )
    downloads = tmp_path / "downloads"
    artifact, listing = download_module.download_e621_export(downloads)
    assert artifact == downloads / "posts.csv.gz"
    assert listing.checksum == server.checksum
    assert server.file_requests == 1

    # A matching existing artifact is reused: no second file download.
    _, _ = download_module.download_e621_export(downloads)
    assert server.file_requests == 1

    projection = tmp_path / "lookup.sqlite"
    result = import_e621_export(artifact, destination=projection, checksum=listing.checksum)
    assert result.record_count == 3 and result.scope == "full"


def test_download_refuses_checksum_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from media_catalog.search_index import download as download_module
    from media_catalog.search_index.download import ExportDownloadError

    server = _FakeExportServer(_export_bytes(2))
    server.checksum = "0" * 64  # lie about the checksum
    monkeypatch.setattr(
        download_module,
        "_client",
        lambda: httpx.Client(transport=httpx.MockTransport(server.handler)),
    )
    with pytest.raises(ExportDownloadError, match="checksum mismatch"):
        download_module.download_e621_export(tmp_path / "d")
    assert not list((tmp_path / "d").glob("*.part"))


# ── Corrective freshness semantics ───────────────────────────────────────


def test_expanding_a_bounded_import_invalidates_zero_result_searches(
    catalog: Path, artifact: Path, tmp_path: Path
) -> None:
    """A bounded shakeout and a full import of one artifact are different
    snapshots: the coverage change must replan prior index searches."""
    projection = tmp_path / "lookup.sqlite"
    # head1 keeps only row 1 (post 4242 / MD5_A); the subject carries the
    # row-2 md5, so the bounded projection misses it; the full import covers
    # it and must invalidate the bounded zero-result attempt.
    head = import_e621_export(artifact, destination=projection, max_records=1)
    assert head.scope == "head1" and head.record_count == 1
    _register(catalog, "e621", projection)
    with CatalogDatabase(catalog) as database:
        seed_cursor = database.connection.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               SELECT platform_id, '910', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                 FROM platforms WHERE platform_key = 'e621'"""
        )
        database.connection.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, declared_md5, observed_at)
               VALUES (?, 'idx:p1', 0, 'image/png', ?, '2026-01-01T00:00:00Z')""",
            (int(seed_cursor.lastrowid), MD5_B),
        )
        database.connection.commit()
        seed_id = int(seed_cursor.lastrowid)
        first = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["method"]): s for s in first["steps"]}
    assert steps[("index", "declared_md5")]["status"] == "complete"
    assert steps[("index", "declared_md5")]["result_count"] == 0  # bounded miss

    full = import_e621_export(artifact, destination=projection)
    assert full.scope == "full"
    assert full.snapshot_revision != head.snapshot_revision
    _register(catalog, "e621", projection)
    with CatalogDatabase(catalog) as database:
        second = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["method"]): s for s in second["steps"]}
    # Not fresh under the expanded scope: re-executed and now hits.
    assert steps[("index", "declared_md5")]["status"] == "complete"
    assert steps[("index", "declared_md5")]["result_count"] == 1


def test_teaching_new_content_invalidates_zero_result_searches(
    catalog: Path, tmp_path: Path
) -> None:
    """A remote result that teaches the exact md5 of a prior miss must make
    that miss non-fresh: the overlay generation rides the version."""
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    projection = _gelbooru_projection(tmp_path)
    _register(catalog, "gelbooru", projection)
    with CatalogDatabase(catalog) as database:
        seed_cursor = database.connection.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               SELECT platform_id, 'seed-gb', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                 FROM platforms WHERE platform_key = 'gelbooru'"""
        )
        database.connection.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, declared_md5, observed_at)
               VALUES (?, 'gb:p0', 0, 'image/png', ?, '2026-01-01T00:00:00Z')""",
            (int(seed_cursor.lastrowid), MD5_A),
        )
        database.connection.commit()
        seed_id = int(seed_cursor.lastrowid)

        first = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["method"]): s for s in first["steps"]}
    assert steps[("index", "declared_md5")]["result_count"] == 0

    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        page_writer = NormalizedPageWriter(writer)
        with database.transaction():
            page_writer.write(
                _normalized_post_page("gelbooru", "555", MD5_A, "https://gelbooru.com/i/555"),
                observed_at="2026-11-08T00:00:00Z",
                raw_observation_id=_raw_observation(catalog),
                adapter_version="test-v1",
            )
        snapshot_after_teach = read_snapshot(projection)
    assert snapshot_after_teach.overlay_generation == 1

    with CatalogDatabase(catalog) as database:
        second = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["method"]): s for s in second["steps"]}
    assert steps[("index", "declared_md5")]["status"] == "complete"  # replanned
    assert steps[("index", "declared_md5")]["result_count"] == 1  # taught hit


def test_reconfirmation_teach_does_not_bump_generation(catalog: Path, tmp_path: Path) -> None:
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    projection = _gelbooru_projection(tmp_path)
    _register(catalog, "gelbooru", projection)

    def teach_once() -> None:
        with CatalogDatabase(catalog) as database:
            writer = CatalogWriter(database)
            page_writer = NormalizedPageWriter(writer)
            with database.transaction():
                page_writer.write(
                    _normalized_post_page("gelbooru", "556", MD5_B, "https://gelbooru.com/i/556"),
                    observed_at="2026-11-08T00:00:00Z",
                    raw_observation_id=_raw_observation(catalog),
                    adapter_version="test-v1",
                )

    teach_once()
    first = read_snapshot(projection)
    assert first.overlay_generation == 1
    teach_once()  # pure reconfirmation: nothing new
    second = read_snapshot(projection)
    assert second.overlay_generation == 1  # unchanged content, unchanged version


def test_failed_teach_batch_rolls_back_completely(catalog: Path, tmp_path: Path) -> None:
    from media_catalog.search_index.projection import _TeachWriter

    projection = _gelbooru_projection(tmp_path)
    before = read_snapshot(projection)
    batch = [
        {"provider": "gelbooru", "native_id": "700", "md5": MD5_A, "sources": [], "artists": []},
        # A non-numeric id fails mid-batch after BEGIN: the whole batch must
        # roll back, not commit the rows written before the failure.
        {
            "provider": "gelbooru",
            "native_id": "not-a-number",
            "md5": None,
            "sources": [],
            "artists": [],
        },
    ]
    with pytest.raises(ValueError):
        _TeachWriter(projection).teach_batch(batch, seen_at="2026-11-08T00:00:00Z")
    after = read_snapshot(projection)
    assert after.overlay_generation == before.overlay_generation
    target = registered_targets_stub(projection)
    assert lookup(target, method="verified_md5", values=[MD5_A]) == []


def test_teach_log_records_landed_batches(catalog: Path, tmp_path: Path) -> None:
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    projection = _gelbooru_projection(tmp_path)
    _register(catalog, "gelbooru", projection)
    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        page_writer = NormalizedPageWriter(writer)
        with database.transaction():
            page_writer.write(
                _normalized_post_page("gelbooru", "710", MD5_A, "https://gelbooru.com/i/710"),
                observed_at="2026-11-08T00:00:00Z",
                raw_observation_id=_raw_observation(catalog),
                adapter_version="test-v1",
            )
    connection = sqlite3.connect(projection)
    try:
        rows = connection.execute(
            "SELECT posts, changed, overlay_generation FROM teach_log"
        ).fetchall()
    finally:
        connection.close()
    assert rows == [(1, 1, 1)]


def test_teach_populates_source_urls_and_artist_tags(catalog: Path, tmp_path: Path) -> None:
    from media_catalog.adapters import NormalizedItem, NormalizedPage
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    projection = _gelbooru_projection(tmp_path)
    _register(catalog, "gelbooru", projection)
    page = NormalizedPage(
        (
            NormalizedItem(
                object_kind="post",
                native_id="720",
                data={
                    "platform": "gelbooru",
                    "canonical_url": "https://gelbooru.com/index.php?page=post&s=view&id=720",
                    "observation_time": "2026-11-08T00:00:00Z",
                },
            ),
            NormalizedItem(
                object_kind="external_reference",
                native_id="720:ref0",
                data={
                    "platform": "gelbooru",
                    "post_id": "720",
                    "reference_kind": "source_url",
                    "value": "https://www.pixiv.net/artworks/999",
                },
            ),
            NormalizedItem(
                object_kind="post_tag",
                native_id="720:tag0",
                data={
                    "platform": "gelbooru",
                    "post_id": "720",
                    "category": "artist",
                    "normalized_name": "some_artist",
                    "spelling": "some_artist",
                },
            ),
        )
    )
    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        with database.transaction():
            NormalizedPageWriter(writer).write(
                page,
                observed_at="2026-11-08T00:00:00Z",
                raw_observation_id=_raw_observation(catalog),
                adapter_version="test-v1",
            )
    target = registered_targets_stub(projection)
    url_hits = lookup(
        target, method="source_post_url", values=["https://www.pixiv.net/artworks/999"]
    )
    assert [hit["post_native_id"] for hit in url_hits] == ["720"]
    artist_hits = lookup(target, method="artist_exact_name", values=["some_artist"])
    assert [hit["post_native_id"] for hit in artist_hits] == ["720"]


# ── CLI ──────────────────────────────────────────────────────────────────


def test_cli_register_list_import_and_dry_run(
    catalog: Path, artifact: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from media_catalog.cli import main

    main(
        [
            "index",
            "import",
            str(catalog),
            "--provider",
            "e621",
            "--artifact",
            str(artifact),
            "--checksum",
            sha256_file(artifact),
            "--json",
        ]
    )
    imported = json.loads(capsys.readouterr().out)
    assert imported["target"] == "e621"
    assert imported["record_count"] == 2
    default_dest = catalog.parent / "catalog-indexes" / "e621" / "lookup.sqlite"
    assert default_dest.is_file()

    main(["index", "list", str(catalog), "--json"])
    listed = json.loads(capsys.readouterr().out)
    assert listed["count"] == 1
    assert listed["indexes"][0]["target"] == "e621"
    assert listed["indexes"][0]["problem"] is None

    # Register validates: wrong provider name is refused loudly.
    with pytest.raises(SystemExit):
        main(
            [
                "index",
                "register",
                str(catalog),
                "--provider",
                "danbooru",
                "--path",
                str(default_dest),
                "--json",
            ]
        )

    # discover --dry-run shows the index as an ordinary target.
    main(["discover", str(catalog), "--post", str(_seed_post(catalog)), "--dry-run", "--json"])
    dry = json.loads(capsys.readouterr().out)
    index_rows = [step for step in dry["steps"] if step["source_kind"] == "index"]
    assert any(row["status"] == "planned" for row in index_rows)


def test_register_validates_missing_file(
    catalog: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from media_catalog.cli import main

    with pytest.raises(SystemExit) as raised:
        main(
            [
                "index",
                "register",
                str(catalog),
                "--provider",
                "e621",
                "--path",
                str(tmp_path / "nope.sqlite"),
                "--json",
            ]
        )
    assert "not a lookup-v1 projection" in str(raised.value) or raised.value.code


# ── artist_identifier (artists-export index) ──────────────────────────


# The real e621 artists.csv.gz header, in order (2026-11-09 export); the URL
# columns are plain whitespace-separated strings, not postgres arrays.
REAL_ARTIST_EXPORT_COLUMNS = (
    "id",
    "name",
    "other_names",
    "group_name",
    "linked_user_id",
    "is_active",
    "is_locked",
    "creator_id",
    "created_at",
    "updated_at",
    "active_urls",
    "inactive_urls",
)

ARTIST_URL = "https://www.furaffinity.net/user/shiuk/"


def _write_artists_export(path: Path, rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(REAL_ARTIST_EXPORT_COLUMNS))
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    path.write_bytes(gzip.compress(buffer.getvalue().encode("utf-8")))
    return sha256_file(path)


def _artist_rows() -> list[dict[str, str]]:
    return [
        {
            "id": "1",
            "name": "shiuk",
            "other_names": "{shiuk_art,shuik_salamander}",
            "group_name": "",
            "linked_user_id": "",
            "is_active": "t",
            "is_locked": "f",
            "creator_id": "1",
            "created_at": "2020-03-05 10:20:10.734773",
            "updated_at": "2026-08-05 18:49:54.39134",
            "active_urls": f"{ARTIST_URL} https://www.weasyl.com/profile/shiuk"
            " furaffinity.net/user/shiuk/",
            "inactive_urls": "https://old.example.com/shiuk",
        },
        {
            "id": "2",
            "name": "second_artist",
            "other_names": "{}",
            "group_name": "",
            "linked_user_id": "",
            "is_active": "f",
            "is_locked": "f",
            "creator_id": "1",
            "created_at": "2020-03-05 10:20:10.734773",
            "updated_at": "2026-08-05 18:49:54.39134",
            "active_urls": "https://www.example.com/second",
            "inactive_urls": "",
        },
    ]


def _seed_post_with_source_link(catalog: Path, url: str) -> int:
    raw_observation_id = _raw_observation(catalog)
    with CatalogDatabase(catalog) as database, database.transaction():
        platform_id = int(
            database.connection.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'gelbooru'"
            ).fetchone()[0]
        )
        post_cursor = database.connection.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               VALUES (?, 'artist-seed', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            (platform_id,),
        )
        post_id = int(post_cursor.lastrowid)
        link_cursor = database.connection.execute(
            """INSERT INTO external_links (canonical_url, canonicalization_version,
                                            resolution_state)
               VALUES (?, 'url-canonicalizer-v1', 'recognized')""",
            (url,),
        )
        database.connection.execute(
            """INSERT INTO post_external_references
                   (post_id, external_link_id, reference_kind, raw_observation_id, observed_at)
               VALUES (?, ?, 'source_url', ?, '2026-01-01T00:00:00Z')""",
            (post_id, int(link_cursor.lastrowid), raw_observation_id),
        )
    return post_id


def test_artists_import_serves_artist_identifier(tmp_path: Path) -> None:
    from media_catalog.search_index.importers.e621_artists_export import (
        import_e621_artists_export,
    )

    export = tmp_path / "artists.csv.gz"
    _write_artists_export(export, _artist_rows())
    projection = tmp_path / "artists-lookup.sqlite"
    result = import_e621_artists_export(export, destination=projection)

    assert result.scope == "full"
    assert result.record_count == 2
    assert result.url_count == 5
    assert result.columns_absent == ()
    snapshot = read_snapshot(projection)
    assert snapshot.capabilities == ("artist_identifier",)

    from media_catalog.search_index.projection import IndexTarget

    target = IndexTarget(
        name="e621-artists", provider="e621", path=projection, snapshot=snapshot, problem=None
    )
    hits = lookup(target, method="artist_identifier", values=[ARTIST_URL])
    assert len(hits) == 1
    assert hits[0]["name"] == "shiuk"
    assert hits[0]["other_names"] == ["shiuk_art", "shuik_salamander"]
    assert hits[0]["matched_url"] == ARTIST_URL
    assert hits[0]["is_active"] is True
    inactive = lookup(target, method="artist_identifier", values=["https://old.example.com/shiuk"])
    assert len(inactive) == 1 and inactive[0]["name"] == "shiuk"

    # scheme-less export tokens are repaired to https:// and matchable
    repaired = lookup(
        target, method="artist_identifier", values=["https://furaffinity.net/user/shiuk/"]
    )
    assert len(repaired) == 1 and repaired[0]["name"] == "shiuk"


def test_artist_identifier_records_leads_and_replans_on_reimport(
    catalog: Path, artifact: Path, tmp_path: Path
) -> None:
    from media_catalog.search_index.importers.e621_artists_export import (
        import_e621_artists_export,
    )

    # The posts index stays registered too: its artist_identifier row must be
    # excluded by capability, not executed.
    posts_projection = tmp_path / "posts-lookup.sqlite"
    import_e621_export(artifact, destination=posts_projection)
    _register(catalog, "e621", posts_projection)

    export = tmp_path / "artists.csv.gz"
    _write_artists_export(export, _artist_rows())
    artists_projection = tmp_path / "artists-lookup.sqlite"
    import_e621_artists_export(export, destination=artists_projection, max_records=1)
    _register(catalog, "e621-artists", artists_projection)

    seed_id = _seed_post_with_source_link(catalog, ARTIST_URL)
    with CatalogDatabase(catalog) as database:
        first = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["source"], s["method"]): s for s in first["steps"]}
    lead_step = steps[("index", "e621-artists", "artist_identifier")]
    assert lead_step["status"] == "complete"
    assert lead_step["result_count"] == 1
    posts_step = steps[("index", "e621", "artist_identifier")]
    assert posts_step["status"] == "excluded"
    assert posts_step["detail"] == "index does not serve this method"
    with CatalogDatabase(catalog) as database:
        lead = database.connection.execute(
            """SELECT provider, artist_native_id, artist_name, other_names,
                      matched_url, is_active
                 FROM discovery_artist_leads"""
        ).fetchone()
    assert lead is not None
    assert lead["provider"] == "e621"
    assert lead["artist_native_id"] == "1"
    assert lead["artist_name"] == "shiuk"
    assert lead["matched_url"] == ARTIST_URL
    assert lead["is_active"] == 1

    # Fresh under the same revision: skipped.
    with CatalogDatabase(catalog) as database:
        again = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["source"], s["method"]): s for s in again["steps"]}
    assert steps[("index", "e621-artists", "artist_identifier")]["status"] == "skipped"

    # A re-import (expanded scope) is a new revision: replanned.
    import_e621_artists_export(export, destination=artists_projection)
    _register(catalog, "e621-artists", artists_projection)
    with CatalogDatabase(catalog) as database:
        replanned = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["source"], s["method"]): s for s in replanned["steps"]}
    assert steps[("index", "e621-artists", "artist_identifier")]["status"] == "complete"


def test_account_seed_probes_identifier_index_from_recovered_handles(
    catalog: Path, tmp_path: Path
) -> None:
    """Bead data-processing-onu, change backfill-x-handle-history: an
    account seed probes the artist-identifier index with its recovered
    profile material — current handle first, then historical (renamed)
    handles — with no operator search term; artist NAME strategies stay
    term-gated."""
    from media_catalog.search_index.importers.e621_artists_export import (
        import_e621_artists_export,
    )

    export = tmp_path / "artists.csv.gz"
    _write_artists_export(
        export,
        [
            {
                "id": "7",
                "name": "d_rex",
                "other_names": "{}",
                "group_name": "",
                "linked_user_id": "",
                "is_active": "t",
                "is_locked": "f",
                "creator_id": "1",
                "created_at": "2020-03-05 10:20:10.734773",
                "updated_at": "2026-08-05 18:49:54.39134",
                # The artist directory still lists the account's OLD handle.
                "active_urls": "https://x.com/d_rex_art",
                "inactive_urls": "",
            }
        ],
    )
    artists_projection = tmp_path / "artists-lookup.sqlite"
    import_e621_artists_export(export, destination=artists_projection)
    _register(catalog, "e621-artists", artists_projection)

    # The X account the operator's likes actually contain: observed under
    # the old handle, renamed since. No canonical URL, no search term.
    with CatalogDatabase(catalog) as database, database.transaction():
        connection = database.connection
        platform_id = int(
            connection.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
            ).fetchone()[0]
        )
        cursor = connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES (?, '9001', '2026-01-10T00:00:00Z', '2026-03-15T00:00:00Z')""",
            (platform_id,),
        )
        account_id = int(cursor.lastrowid)
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, handle,
                                              snapshot_digest)
               VALUES (?, '2026-01-10T00:00:00Z', 'd_rex_art', ?)""",
            (account_id, "c" * 64),
        )
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, handle,
                                              snapshot_digest)
               VALUES (?, '2026-03-15T00:00:00Z', 'd_rex_too', ?)""",
            (account_id, "d" * 64),
        )

    with CatalogDatabase(catalog) as database:
        result = DiscoveryOrchestrator(database).start(account_id=account_id)

    steps = {(s["source_kind"], s["source"], s["method"]): s for s in result["steps"]}
    identifier = steps[("index", "e621-artists", "artist_identifier")]
    assert identifier["status"] == "complete"
    assert identifier["result_count"] == 1
    # Artist NAME strategies stay term-gated: none plans without a term.
    assert not [
        key
        for key, step in steps.items()
        if key[0] == "provider" and key[2].startswith("artist_") and step["status"] == "planned"
    ]
    with CatalogDatabase(catalog) as database:
        lead = database.connection.execute(
            """SELECT provider, artist_name, matched_url FROM discovery_artist_leads"""
        ).fetchone()
    assert lead is not None
    assert lead["provider"] == "e621"
    assert lead["artist_name"] == "d_rex"
    # The historical handle bridged the account to the artist record.
    assert lead["matched_url"] == "https://x.com/d_rex_art"


def test_implausible_matched_urls_are_reported_not_recorded(catalog: Path, tmp_path: Path) -> None:
    """x.com/i is an intent page, not an artist profile: the hit is
    reported as skipped and no lead is recorded (bead data-processing-r8b)."""
    from media_catalog.search_index.importers.e621_artists_export import (
        import_e621_artists_export,
    )

    export = tmp_path / "artists.csv.gz"
    _write_artists_export(
        export,
        [
            {
                "id": "3",
                "name": "intent_artist",
                "other_names": "{}",
                "group_name": "",
                "linked_user_id": "",
                "is_active": "t",
                "is_locked": "f",
                "creator_id": "1",
                "created_at": "2020-03-05 10:20:10.734773",
                "updated_at": "2026-08-05 18:49:54.39134",
                "active_urls": "https://x.com/i",
                "inactive_urls": "",
            }
        ],
    )
    artists_projection = tmp_path / "artists-lookup.sqlite"
    import_e621_artists_export(export, destination=artists_projection)
    _register(catalog, "e621-artists", artists_projection)

    seed_id = _seed_post_with_source_link(catalog, "https://x.com/i")
    with CatalogDatabase(catalog) as database:
        session = DiscoveryOrchestrator(database).start(post_id=seed_id)
    steps = {(s["source_kind"], s["source"], s["method"]): s for s in session["steps"]}
    lead_step = steps[("index", "e621-artists", "artist_identifier")]
    assert lead_step["status"] == "complete"
    assert lead_step["result_count"] == 0
    assert "implausible matched url(s) skipped" in lead_step["detail"]
    with CatalogDatabase(catalog) as database:
        leads = database.connection.execute(
            "SELECT COUNT(*) FROM discovery_artist_leads"
        ).fetchone()[0]
    assert leads == 0


def test_www_variant_probes_match_both_spellings(catalog: Path, tmp_path: Path) -> None:
    """Bead data-processing-dp8: e621 exports list both www and non-www
    spellings of the same page; either probe spelling must hit."""
    from media_catalog.search_index.importers.e621_artists_export import (
        import_e621_artists_export,
    )
    from media_catalog.search_index.projection import IndexTarget

    # Stored WITHOUT www; probed WITH www.
    export = tmp_path / "posts-www.csv.gz"
    _write_export(
        export,
        [
            {
                "id": "5501",
                "md5": MD5_A,
                "source": '{"https://furaffinity.net/view/9001/"}',
                "is_deleted": "f",
            }
        ],
    )
    posts_projection = tmp_path / "posts-www.sqlite"
    import_e621_export(export, destination=posts_projection)
    posts_target = IndexTarget(
        name="e621",
        provider="e621",
        path=posts_projection,
        snapshot=read_snapshot(posts_projection),
        problem=None,
    )
    hits = lookup(
        posts_target,
        method="source_post_url",
        values=["https://www.furaffinity.net/view/9001/"],
    )
    assert len(hits) == 1 and hits[0]["post_native_id"] == "5501"

    # Stored WITH www; probed WITHOUT.
    artists_export = tmp_path / "artists-www.csv.gz"
    rows = _artist_rows()
    rows[0]["active_urls"] = "https://www.furaffinity.net/user/shiuk/"
    rows[0]["inactive_urls"] = ""
    _write_artists_export(artists_export, rows)
    artists_projection = tmp_path / "artists-www.sqlite"
    import_e621_artists_export(artists_export, destination=artists_projection)
    artists_target = IndexTarget(
        name="e621-artists",
        provider="e621",
        path=artists_projection,
        snapshot=read_snapshot(artists_projection),
        problem=None,
    )
    leads = lookup(
        artists_target,
        method="artist_identifier",
        values=["https://furaffinity.net/user/shiuk/"],
    )
    assert len(leads) == 1
    assert leads[0]["name"] == "shiuk"
    assert leads[0]["matched_url"] == "https://www.furaffinity.net/user/shiuk/"


def test_search_state_covers_index_only_methods(catalog: Path, tmp_path: Path) -> None:
    """Regression (real-data pass): --search-state crashed with
    "'artist_identifier' is not a valid LookupStrategy" once an artists
    projection was registered — index-only methods carry the target version."""
    from media_catalog.discovery.policy import build_policy
    from media_catalog.discovery.run import DiscoveryRunService, SubjectInput
    from media_catalog.search_index.importers.e621_artists_export import (
        import_e621_artists_export,
    )

    export = tmp_path / "artists-state.csv.gz"
    _write_artists_export(export, _artist_rows())
    artists_projection = tmp_path / "artists-state.sqlite"
    import_e621_artists_export(export, destination=artists_projection)
    _register(catalog, "e621-artists", artists_projection)
    seed_id = _seed_post_with_source_link(catalog, ARTIST_URL)

    with CatalogDatabase(catalog) as database:
        DiscoveryOrchestrator(database).start(post_id=seed_id)  # record attempts
    with CatalogDatabase(catalog) as database:
        policy = build_policy(
            known_sources=frozenset(),
            known_methods=frozenset({"artist_identifier", "source_post_url"}),
        )
        state = DiscoveryRunService(database).search_state(
            [SubjectInput(post_id=seed_id)], policy=policy
        )
    entries = {
        (e["source"], e["method"]): e
        for block in state["state"]
        for e in block["entries"]
        if e["source_kind"] == "index"
    }
    entry = entries[("e621-artists", "artist_identifier")]
    assert entry["strategy_version"].startswith("lookup-v1.")
    assert entry["fresh"] is True


def test_x_profile_derivation_ignores_canonical_i_path(catalog: Path) -> None:
    """Regression (real-data pass): the literal /i/ in X's canonical status
    URLs (x.com/i/status/N) is not a handle — deriving x.com/i from it
    produced false artist matches against junk export entries."""
    from media_catalog.discovery.planning import _x_profile_url

    assert _x_profile_url("https://x.com/i/status/1607582737986310144") is None
    assert _x_profile_url("https://twitter.com/i/status/12345") is None
    assert _x_profile_url("https://x.com/greengird11e/status/211667") == (
        "https://x.com/greengird11e"
    )
    assert _x_profile_url("https://twitter.com/star4rats/status/1") == ("https://x.com/star4rats")


def test_danbooru_parquet_import(tmp_path: Path) -> None:
    """The community snapshot parquet bootstraps a danbooru posts projection
    incl. artist tags (which the e621 export lacks)."""
    import datetime as datetime_module

    import pyarrow as pa
    import pyarrow.parquet as pq

    from media_catalog.search_index.importers.danbooru_parquet import (
        import_danbooru_parquet,
    )

    artifact = tmp_path / "posts-snapshot.parquet"
    table = pa.table(
        {
            "id": pa.array([7001, 7002], pa.int64()),
            "md5": pa.array([MD5_A, MD5_B], pa.string()),
            "source": pa.array(
                ["https://www.pixiv.net/artworks/9\nhttps://x.com/handle/status/77", ""],
                pa.string(),
            ),
            "parent_id": pa.array([None, 7001], pa.int64()),
            "file_ext": pa.array(["png", "jpg"], pa.string()),
            "image_width": pa.array([900, 800], pa.int64()),
            "image_height": pa.array([1200, 600], pa.int64()),
            "created_at": pa.array(
                [datetime_module.datetime(2024, 1, 1, tzinfo=datetime_module.UTC)] * 2,
                pa.timestamp("ms", tz="UTC"),
            ),
            "updated_at": pa.array(
                [datetime_module.datetime(2024, 6, 1, tzinfo=datetime_module.UTC)] * 2,
                pa.timestamp("ms", tz="UTC"),
            ),
            "is_deleted": pa.array([False, True], pa.bool_()),
            "is_banned": pa.array([False, False], pa.bool_()),
            "tag_string_artist": pa.array(["some_artist", ""], pa.string()),
        }
    )
    pq.write_table(table, artifact)

    destination = tmp_path / "danbooru-lookup.sqlite"
    result = import_danbooru_parquet(artifact, destination=destination)
    assert result.scope == "full"
    assert result.record_count == 2
    assert result.columns_absent == ()
    snapshot = read_snapshot(destination)
    assert "artist_exact_name" in snapshot.capabilities
    assert "verified_md5" in snapshot.capabilities

    with sqlite3.connect(destination) as connection:
        artists = connection.execute("SELECT count(*) FROM post_artists").fetchone()[0]
        urls = {row[0] for row in connection.execute("SELECT normalized_url FROM post_sources")}
        deleted = connection.execute("SELECT count(*) FROM posts WHERE is_deleted = 1").fetchone()[
            0
        ]
    assert artists == 1  # danbooru carries artist tags, unlike the e621 export
    assert "https://www.pixiv.net/artworks/9" in urls
    assert "https://x.com/i/status/77" in urls  # x-status canonicalization applies
    assert deleted == 1


def test_review_fixes(catalog: Path, tmp_path: Path) -> None:
    """Regression tests from the slice review."""
    import sqlite3 as sqlite3_module

    from media_catalog.search_index.importers.e621_artists_export import (
        import_e621_artists_export,
    )

    export = tmp_path / "artists-dup.csv.gz"
    rows = _artist_rows()
    duplicate = dict(rows[0])
    duplicate["active_urls"] = ""
    duplicate["inactive_urls"] = "https://www.new-home.example/shiuk"
    duplicate["is_active"] = "f"
    _write_artists_export(export, [rows[0], duplicate])
    projection = tmp_path / "dup-lookup.sqlite"
    import_e621_artists_export(export, destination=projection)
    connection = sqlite3_module.connect(f"file:{projection}?mode=ro", uri=True)
    urls = {
        r[0]: r[1] for r in connection.execute("SELECT normalized_url, active FROM artist_urls")
    }
    assert list(urls) == ["https://www.new-home.example/shiuk"]
    assert urls["https://www.new-home.example/shiuk"] == 0
    assert connection.execute("SELECT is_active FROM artist_entries").fetchone()[0] == 0
    connection.close()

    # (2) numeric native ids synthesize nothing
    from media_catalog.discovery.planning import seed_account_profile_urls

    with CatalogDatabase(catalog) as database, database.transaction():
        platform = database.connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
        ).fetchone()
        assert platform is not None
        account = database.connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                     last_seen_at)
               VALUES (?, '2456065', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            (int(platform[0]),),
        )
        seed = database.connection.execute("SELECT post_id FROM posts LIMIT 1").fetchone()[0]
        database.connection.execute(
            "INSERT INTO post_participants (post_id, account_id, role) VALUES (?, ?, 'author')",
            (int(seed), int(account.lastrowid)),
        )
        assert seed_account_profile_urls(database.connection, int(seed)) == []

    # (1) teach skips the artists projection entirely (provider is shared)
    artists_projection = tmp_path / "teach-lookup.sqlite"
    _write_artists_export(export, _artist_rows())
    import_e621_artists_export(export, destination=artists_projection)
    _register(catalog, "e621-artists", artists_projection)
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.remote_sync.persistence import NormalizedPageWriter

    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        page_writer = NormalizedPageWriter(writer)
        with database.transaction():
            page_writer.write(
                _normalized_post_page("e621", "771", MD5_B, "https://e621.net/posts/771"),
                observed_at="2026-11-10T00:00:00Z",
                raw_observation_id=_raw_observation(catalog),
                adapter_version="test-v1",
            )
    snapshot = read_snapshot(artists_projection)
    assert snapshot.overlay_generation == 0
    probe = sqlite3_module.connect(f"file:{artists_projection}?mode=ro", uri=True)
    assert probe.execute("SELECT count(*) FROM posts").fetchone()[0] == 0
    probe.close()

    # (3) register refuses the default name for a non-post projection
    from argparse import Namespace

    from media_catalog.cli_commands import maintenance as maintenance_cli

    with pytest.raises(ValueError, match="register it with an explicit --name"):
        maintenance_cli._execute_index(
            Namespace(
                catalog=catalog,
                index_command="register",
                provider="e621",
                path=artists_projection,
                name=None,
            )
        )
