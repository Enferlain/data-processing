"""Offline pool backfill from retained e621-family post raws.

Pool ids a retained post payload declares are mined into
``post_pool_observations`` with the raw observation's own time and linkage,
malformed or unretained cases are skipped and counted, a rerun inserts
nothing, a dry run writes nothing while reporting the write's counts, and
nothing contacts the provider.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import httpx
import pytest

from media_catalog.adapters import AdapterOperation, load_fixture_suite
from media_catalog.adapters.e621 import E621, E621Adapter
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import RawRecord
from media_catalog.remote_sync import MetadataSyncService, SyncLimits, backfill_post_pools

FIXTURES = Path(__file__).parent / "fixtures" / "metadata_adapters"
NOW = "2026-08-13T00:00:00Z"
SUITE = load_fixture_suite(FIXTURES / "e621.json")


def _post(**overrides) -> dict:
    body = json.loads(next(c for c in SUITE.cases if c.name == "normal_post").response.payload)
    body.update(overrides)
    return body


def _json(body: object) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "application/json"},
        content=json.dumps(body).encode(),
    )


def _sync(database: CatalogDatabase, body: object, target: str, *, at: str = NOW) -> None:
    E621Adapter  # noqa: B018  (import guard: the suite exercises the real adapter)

    def handler(_request: httpx.Request) -> httpx.Response:
        return _json(body)

    adapter = E621Adapter(
        E621,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=lambda: at,
    )
    MetadataSyncService(
        database,
        adapter,
        minimum_interval_seconds=0,
        maximum_retries=0,
        monotonic=lambda: 0.0,
        sleep=lambda _seconds: None,
        clock=lambda: at,
    ).synchronize(AdapterOperation.FETCH_POST, target, limits=SyncLimits(1, 1, 50, 10))


def _store_raw(database: CatalogDatabase, body: object, native_id: str, *, at: str = NOW) -> int:
    with database.transaction():
        writer = CatalogWriter(database)
        return writer.store_raw(
            RawRecord(
                payload=json.dumps(body).encode(),
                media_type="application/json",
                object_kind="post",
                native_id=native_id,
                observed_at=at,
                platform="e621",
            )
        )


def _pools(database: CatalogDatabase) -> list[tuple]:
    return database.connection.execute(
        """SELECT p.native_post_id, o.pool_native_id, o.observed_at, o.raw_observation_id
             FROM post_pool_observations o JOIN posts p USING (post_id)
            ORDER BY o.post_pool_observation_id"""
    ).fetchall()


def _retain_without_pools(database: CatalogDatabase, native_id: str, *, at: str = NOW) -> None:
    """Land the post through the live writer as if pools were never mined."""
    _sync(database, _post(id=int(native_id), pools=[]), native_id, at=at)


def _no_network(monkeypatch) -> None:
    def fail_connect(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", fail_connect)


def test_backfill_lands_one_row_per_pool_at_raw_time(tmp_path: Path, monkeypatch) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        _retain_without_pools(database, "5001")
        source_time = "2026-01-05T06:07:08Z"
        raw_id = _store_raw(database, _post(pools=[11, 12]), "5001", at=source_time)
        assert _pools(database) == []
        _no_network(monkeypatch)

        result = backfill_post_pools(database)

        assert result["observations_inserted"] == 2
        assert result["raws_mined"] == 1
        assert [tuple(row) for row in _pools(database)] == [
            ("5001", "11", source_time, raw_id),
            ("5001", "12", source_time, raw_id),
        ]
        assert database.connection.execute("SELECT COUNT(*) FROM remote_runs").fetchone()[0] == 1


def test_backfill_rerun_inserts_nothing(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        _retain_without_pools(database, "5001")
        _store_raw(database, _post(pools=[11]), "5001")
        first = backfill_post_pools(database)
        assert first["observations_inserted"] == 1
        again = backfill_post_pools(database)
        assert again["observations_inserted"] == 0
        assert again["observations_existing"] == 1
        assert len(_pools(database)) == 1


def test_backfill_dry_run_writes_nothing_and_reports_write_counts(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        _retain_without_pools(database, "5001")
        _store_raw(database, _post(pools=[11, 12]), "5001")

        dry = backfill_post_pools(database, dry_run=True)
        assert _pools(database) == []

        written = backfill_post_pools(database)
    assert {k: v for k, v in dry.items() if k != "dry_run"} == {
        k: v for k, v in written.items() if k != "dry_run"
    }
    assert dry["dry_run"] is True
    assert written["observations_inserted"] == 2


def test_backfill_skips_and_counts_empty_malformed_and_unretained(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        _retain_without_pools(database, "5001")
        _store_raw(database, _post(id=5001, pools=[]), "5001")
        _store_raw(database, _post(id=5001, pools=[1, "two"]), "5001")
        _store_raw(database, _post(id=5001, pools=[True]), "5001")
        _store_raw(database, _post(id=5001, pools=[0]), "5001")
        _store_raw(database, _post(id=9999, pools=[7]), "9999")
        _store_raw(database, {"unexpected": {"pools": [1]}}, "1")
        with database.transaction():
            writer = CatalogWriter(database)
            writer.store_raw(
                RawRecord(b'{"pools": [', "application/json", "post", "1", NOW, platform="e621")
            )
            # Another platform's raw is never mined.
            writer.store_raw(
                RawRecord(
                    json.dumps(_post(pools=[3])).encode(),
                    "application/json",
                    "post",
                    "1",
                    NOW,
                    platform="e926",
                )
            )

        result = backfill_post_pools(database)

        assert result["pools_empty"] == 2
        assert result["pools_malformed"] == 3
        assert result["posts_unretained"] == 1
        assert result["payloads_malformed"] == 2
        assert result["observations_inserted"] == 0
        assert _pools(database) == []


def test_backfill_mines_listing_raws_and_bounds_the_batch(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        for native_id in ("5001", "5002", "5003"):
            _retain_without_pools(database, native_id)
        listing_raw = _store_raw(
            database, [_post(id=5001, pools=[21]), _post(id=5002, pools=[22])], "a"
        )
        _store_raw(database, _post(id=5003, pools=[23]), "5003")

        bounded = backfill_post_pools(database, limit=1)

        assert bounded["raws_mined"] == 1
        assert bounded["limit_reached"] is True
        assert bounded["observations_inserted"] == 2
        assert [(row[0], row[1], row[3]) for row in _pools(database)] == [
            ("5001", "21", listing_raw),
            ("5002", "22", listing_raw),
        ]

        rest = backfill_post_pools(database, limit=10)
        assert rest["observations_inserted"] == 1
        assert rest["limit_reached"] is False
        assert sorted(row[1] for row in _pools(database)) == ["21", "22", "23"]

        with pytest.raises(ValueError, match="limit"):
            backfill_post_pools(database, limit=0)
        with pytest.raises(ValueError, match="limit"):
            backfill_post_pools(database, limit=10_001)


def test_backfill_cli_is_offline(tmp_path: Path, capsys, monkeypatch) -> None:
    from media_catalog.cli import main

    monkeypatch.chdir(tmp_path)
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        _retain_without_pools(database, "5001")
        _store_raw(database, _post(pools=[11]), "5001")
    _no_network(monkeypatch)

    main(["reprocess", "pools", str(catalog), "--dry-run", "--json"])
    dry = json.loads(capsys.readouterr().out)
    assert dry["catalog"] == "catalog.sqlite3"
    assert dry["dry_run"] is True
    assert dry["observations_inserted"] == 1
    with CatalogDatabase(catalog) as database:
        assert _pools(database) == []

    main(["reprocess", "pools", str(catalog), "--provider", "e926", "--json"])
    other = json.loads(capsys.readouterr().out)
    assert other["observations_inserted"] == 0
    with CatalogDatabase(catalog) as database:
        assert _pools(database) == []

    main(["reprocess", "pools", str(catalog), "--provider", "e621", "--limit", "5", "--json"])
    written = json.loads(capsys.readouterr().out)
    assert written["dry_run"] is False
    assert written["observations_inserted"] == 1
    with CatalogDatabase(catalog) as database:
        assert len(_pools(database)) == 1
