"""Interleaved refresh-and-download for signed-URL channels.

Pins the operation's contract (openspec change
add-interleaved-media-acquisition): per-item refresh-then-download order,
prior-completion skipping without refresh spend, per-item failure
containment, between-item budget stops, and the works report (distinct
newly file-verified MD5 values, so mirrors never inflate the yield).
"""

from __future__ import annotations

import hashlib
import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from media_catalog.acquisition import AcquisitionSelection, plan_acquisition
from media_catalog.acquisition.interleaved import acquire_fresh
from media_catalog.acquisition.service import AcquisitionService
from media_catalog.acquisition.transfer import HTTPTransferEngine
from media_catalog.adapters import AdapterOperation
from media_catalog.database import CatalogDatabase
from media_catalog.records import AcquisitionLimits

NOW = "2026-12-18T00:00:00Z"


def _png(color: tuple[int, int, int]) -> bytes:
    output = BytesIO()
    Image.new("RGB", (4, 3), color=color).save(output, format="PNG")
    return output.getvalue()


def _seed_post(connection, post_id: int, native_id: str, url: str, payload: bytes) -> int:
    platform_id = int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
        ).fetchone()[0]
    )
    connection.execute(
        """INSERT INTO posts (post_id, platform_id, native_post_id, first_seen_at,
                              last_seen_at)
           VALUES (?, ?, ?, ?, ?)""",
        (post_id, platform_id, native_id, NOW, NOW),
    )
    connection.execute(
        """INSERT INTO media_occurrences (
               media_occurrence_id, post_id, source_key, media_index, media_type,
               remote_url, mime_type, width, height, declared_md5, declared_file_size,
               variants_json, availability, observed_at
           ) VALUES (?, ?, ?, 0, 'image/png', ?, 'image/png', 4, 3, ?, ?, ?,
                     'available', ?)""",
        (
            post_id,
            post_id,
            f"{native_id}:p0",
            url,
            hashlib.md5(payload, usedforsecurity=False).hexdigest(),
            len(payload),
            json.dumps({"variants": [{"role": "original", "url": url}]}),
            NOW,
        ),
    )
    return post_id


class FakeSync:
    """Records refresh order; fails or raises for selected targets."""

    def __init__(
        self,
        events: list[str],
        *,
        failures: frozenset[str] = frozenset(),
        raisers: dict[str, Exception] | None = None,
        on_refresh=None,
    ) -> None:
        self.events = events
        self.failures = failures
        self.raisers = raisers or {}
        self.on_refresh = on_refresh

    def synchronize(self, operation, target, *, limits=None):
        assert operation is AdapterOperation.FETCH_POST
        self.events.append(f"refresh:{target}")
        if target in self.raisers:
            raise self.raisers[target]
        if self.on_refresh is not None:
            self.on_refresh(target)
        status = "failed" if target in self.failures else "complete"
        return SimpleNamespace(status=status)


def _handler(payloads: dict[str, bytes], events: list[str]):
    def handle(request: httpx.Request) -> httpx.Response:
        events.append(f"download:{request.url.path}")
        payload = payloads[request.url.path]
        return httpx.Response(
            200,
            headers={
                "Content-Type": "image/png",
                "Content-Length": str(len(payload)),
                "ETag": '"fixture"',
            },
            content=payload,
        )

    return handle


def _limits() -> AcquisitionLimits:
    return AcquisitionLimits(1, 5000, 100_000, 2, 30, 3, 5000, 1)


def test_each_download_rides_its_own_refresh(tmp_path: Path) -> None:
    """The interleave order: refresh N, download N, only then refresh N+1."""
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
    assert events == ["refresh:100", "download:/100.png", "refresh:200", "download:/200.png"]
    assert (result["attempted"], result["downloaded"], result["failed"]) == (2, 2, 0)
    assert result["skipped"] == 0
    assert result["stopped_reason"] == "items"
    assert result["received_bytes"] == len(first) + len(second)
    assert result["distinct_new_works"] == 2


def test_verified_post_is_skipped_without_refresh_spend(tmp_path: Path) -> None:
    """A post completed before the batch never spends a refresh; re-running
    against a fully verified population issues nothing at all."""
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            service = AcquisitionService(database, HTTPTransferEngine(client), managed)
            # Post 2 is completed before the batch starts.
            pre = service.execute(
                plan_acquisition(database, [AcquisitionSelection(2, "original")], max_items=1),
                _limits(),
            )
            assert pre.as_dict()["counts"]["downloaded"] == 1
            # The pre-completion's own transfer event is not the batch's.
            events.clear()
            result = acquire_fresh(
                database,
                FakeSync(events),
                service,
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
            # Only post 1 was selected; post 2 cost no refresh request.
            assert events == ["refresh:100", "download:/100.png"]
            assert (result["attempted"], result["downloaded"]) == (1, 1)
            # The second invocation finds nothing left and spends nothing.
            events.clear()
            again = acquire_fresh(
                database,
                FakeSync(events),
                service,
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
            assert events == []
            assert (again["attempted"], again["downloaded"], again["distinct_new_works"]) == (
                0,
                0,
                0,
            )


def test_mid_batch_completion_is_skipped_before_refresh(tmp_path: Path) -> None:
    """A post completed between selection and its turn is skipped by the
    per-item pre-refresh check — no refresh request is spent on it."""
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            service = AcquisitionService(database, HTTPTransferEngine(client), managed)

            def concurrent_completion(target: str) -> None:
                # While post 1 refreshes, another worker completes post 2.
                if target == "100":
                    service.execute(
                        plan_acquisition(
                            database, [AcquisitionSelection(2, "original")], max_items=1
                        ),
                        _limits(),
                    )

            result = acquire_fresh(
                database,
                FakeSync(events, on_refresh=concurrent_completion),
                service,
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
    # Post 2's turn found it already verified: skipped, never refreshed.
    assert "refresh:200" not in events
    assert (result["attempted"], result["downloaded"], result["skipped"]) == (1, 1, 1)


def test_refresh_failure_never_stops_the_batch(tmp_path: Path) -> None:
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events, failures=frozenset({"100"})),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
    assert events == ["refresh:100", "refresh:200", "download:/200.png"]
    assert (result["attempted"], result["failed"], result["downloaded"]) == (2, 1, 1)


def test_local_refresh_error_is_contained_per_item(tmp_path: Path) -> None:
    """A raised local failure (e.g. metadata request validation) is one
    item's failure, recorded with its target, never the batch's."""
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(
                    events,
                    raisers={"100": RuntimeError("metadata request validation failed: x")},
                ),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
    assert (result["attempted"], result["failed"], result["downloaded"]) == (2, 1, 1)
    assert result["failure_examples"] == [
        {"native_post_id": "100", "error": "metadata request validation failed: x"}
    ]


def test_item_budget_stops_between_items(tmp_path: Path) -> None:
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=1,
                max_total_bytes=100_000,
                max_seconds=300,
            )
    assert events == ["refresh:100", "download:/100.png"]
    assert result["attempted"] == 1
    assert result["stopped_reason"] == "items"


def test_byte_budget_stops_between_items(tmp_path: Path) -> None:
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=len(first),
                max_seconds=300,
            )
    assert events == ["refresh:100", "download:/100.png"]
    assert result["stopped_reason"] == "bytes"
    assert result["attempted"] == 1


def test_time_budget_stops_between_items(tmp_path: Path) -> None:
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", second)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            clock = iter([0.0, 1.0, 100.0])
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=10,
                monotonic=lambda: next(clock),
            )
    assert events == ["refresh:100", "download:/100.png"]
    assert result["stopped_reason"] == "time"
    assert result["attempted"] == 1


def test_works_report_counts_distinct_new_works_not_files(tmp_path: Path) -> None:
    """Two mirrors of one new work plus a mirror of an already-verified work
    are three downloaded files but exactly one new work."""
    events: list[str] = []
    fresh_work = _png((10, 20, 30))
    known_work = _png((90, 30, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_post(database.connection, 1, "100", "https://cdn.donmai.us/100.png", fresh_work)
            _seed_post(database.connection, 2, "200", "https://cdn.donmai.us/200.png", fresh_work)
            _seed_post(database.connection, 3, "300", "https://cdn.donmai.us/300.png", known_work)
            _seed_post(database.connection, 4, "400", "https://cdn.donmai.us/400.png", known_work)
        with httpx.Client(
            transport=httpx.MockTransport(
                _handler(
                    {
                        "/100.png": fresh_work,
                        "/200.png": fresh_work,
                        "/300.png": known_work,
                        "/400.png": known_work,
                    },
                    events,
                )
            )
        ) as client:
            service = AcquisitionService(database, HTTPTransferEngine(client), managed)
            # Work Z is verified before the batch (post 3), so post 4's
            # mirror must not count as a new work.
            pre = service.execute(
                plan_acquisition(database, [AcquisitionSelection(3, "original")], max_items=1),
                _limits(),
            )
            assert pre.as_dict()["counts"]["downloaded"] == 1
            result = acquire_fresh(
                database,
                FakeSync(events),
                service,
                "danbooru",
                max_items=10,
                max_total_bytes=1_000_000,
                max_seconds=300,
            )
    assert result["downloaded"] == 3
    assert result["distinct_new_works"] == 1


def test_download_fresh_cli_dispatch(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The command routes to the operation with the platform's own adapter
    factory and the operator's budgets."""
    import media_catalog.cli_commands.media as media_module
    from media_catalog.cli import main

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    managed = tmp_path / "managed"
    managed.mkdir()

    captured: dict[str, object] = {}

    def fake_factory(platform: str):
        assert platform == "danbooru"

        def build(client: httpx.Client) -> object:
            return SimpleNamespace(instance_key="danbooru")

        return build, 1.0

    def fake_acquire_fresh(
        database, sync, downloader, platform, *, max_items, max_total_bytes, max_seconds
    ) -> dict[str, object]:
        captured.update(
            platform=platform,
            max_items=max_items,
            max_total_bytes=max_total_bytes,
            max_seconds=max_seconds,
        )
        return {
            "attempted": 0,
            "downloaded": 0,
            "failed": 0,
            "skipped": 0,
            "received_bytes": 0,
            "stopped_reason": "items",
            "distinct_new_works": 0,
            "failure_examples": [],
        }

    monkeypatch.setattr(media_module, "adapter_construction", fake_factory)
    monkeypatch.setattr(media_module, "MetadataSyncService", lambda *args, **kwargs: object())
    monkeypatch.setattr(media_module, "AcquisitionService", lambda *args, **kwargs: object())
    monkeypatch.setattr(media_module, "acquire_fresh", fake_acquire_fresh)
    main(
        [
            "assets",
            "download-fresh",
            str(catalog),
            "--media-root",
            str(managed),
            "--platform",
            "danbooru",
            "--max-items",
            "5",
            "--max-total-bytes",
            "1000",
            "--max-seconds",
            "60",
            "--json",
        ]
    )
    rendered = json.loads(capsys.readouterr().out)
    assert captured == {
        "platform": "danbooru",
        "max_items": 5,
        "max_total_bytes": 1000,
        "max_seconds": 60,
    }
    assert rendered["attempted"] == 0
    assert rendered["distinct_new_works"] == 0
    assert "managed" in rendered["managed_root"]
    assert str(tmp_path) not in json.dumps(rendered)
