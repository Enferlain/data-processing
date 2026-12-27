"""Interleaved refresh-and-download for signed-URL channels.

Pins the operation's contract: per-item refresh-then-download order,
deliberate harvest selection (uncovered work components first, identity
scope, known-identical skip), prior-completion skipping without refresh
spend, per-item failure containment, between-item budget stops, and the
dual yield report — distinct newly verified MD5 values AND distinct work
components that gained their first file-verified occurrence, so mirrors and
new representations of covered works never inflate the work count.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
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


def _md5(payload: bytes) -> str:
    return hashlib.md5(payload, usedforsecurity=False).hexdigest()


def _seed_post(
    connection,
    post_id: int,
    native_id: str,
    url: str,
    payload: bytes,
    declared_md5: str | None = None,
) -> int:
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
            declared_md5 if declared_md5 is not None else _md5(payload),
            len(payload),
            json.dumps({"variants": [{"role": "original", "url": url}]}),
            NOW,
        ),
    )
    return post_id


def _seed_verified_occurrence(connection, media_occurrence_id: int, verified_md5: str) -> int:
    """An occurrence already linked to a file-verified asset (the catalog
    holds the verified bytes for that occurrence)."""

    cursor = connection.execute(
        """INSERT INTO assets (verified_sha256, verified_md5, storage_kind,
                               verification_method)
           VALUES (?, ?, 'cas_managed', 'acquisition')""",
        ("a" * 64, verified_md5),
    )
    asset_id = int(cursor.lastrowid)
    connection.execute(
        """INSERT INTO occurrence_assets (media_occurrence_id, asset_id, relationship,
                                          verification_source)
           VALUES (?, ?, 'downloaded', 'acquisition')""",
        (media_occurrence_id, asset_id),
    )
    return asset_id


def _seed_verified_asset_only(connection, verified_md5: str) -> int:
    """A file-verified asset not linked to any occurrence: the bytes exist
    (so an occurrence declaring this MD5 is known-identical), but no post
    of the asset is covered."""

    cursor = connection.execute(
        """INSERT INTO assets (verified_sha256, verified_md5, storage_kind,
                               verification_method)
           VALUES (?, ?, 'cas_managed', 'acquisition')""",
        ("b" * 64, verified_md5),
    )
    return int(cursor.lastrowid)


def _seed_same_work_relationship(connection, post_a: int, post_b: int) -> None:
    """A reviewed same-work equivalence: the two posts are one work
    component even when their bytes differ."""

    key = hashlib.sha256(f"same-work:{post_a}:{post_b}".encode()).hexdigest()
    connection.execute(
        """INSERT INTO relationships (relationship_key, subject_kind, subject_id,
                                      relation_kind, target_kind, target_id,
                                      epistemic_status, review_state,
                                      created_at, updated_at)
           VALUES (?, 'post', ?, 'same_work', 'post', ?, 'reviewed', 'confirmed',
                   ?, ?)""",
        (key, post_a, post_b, NOW, NOW),
    )


def _seed_identity_with_account_post(connection, identity_id: int, post_id: int) -> None:
    """A confirmed identity whose account member participated in a post."""

    platform_id = int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
        ).fetchone()[0]
    )
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                 last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (platform_id, f"acct-{identity_id}", NOW, NOW),
    )
    account_id = int(cursor.lastrowid)
    connection.execute(
        "INSERT INTO identities (identity_id, created_at) VALUES (?, ?)",
        (identity_id, NOW),
    )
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
    # Two distinct fresh works: both metrics count them.
    assert result["new_verified_md5s"] == 2
    assert result["new_work_components"] == 2
    assert result["selection"]["uncovered_tier"] == 2
    assert result["selection"]["covered_tier"] == 0


def test_uncovered_works_are_attempted_before_covered_representations(
    tmp_path: Path,
) -> None:
    """Post 1 is a new representation (different declared bytes) of a work
    already file-verified on its reviewed-same mirror post 3; post 2 is a
    fresh work.  The fresh work is attempted FIRST regardless of post-id
    order."""
    events: list[str] = []
    fresh = _png((10, 20, 30))
    rep_a, verified_bytes = _png((40, 50, 60)), _png((70, 80, 90))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            # Post 1: new representation of the work post 3 already holds
            # verified (reviewed same_work binds them into one component).
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100.png", rep_a)
            _seed_post(connection, 3, "300", "https://cdn.donmai.us/300.png", verified_bytes)
            _seed_same_work_relationship(connection, 1, 3)
            _seed_verified_occurrence(connection, 3, _md5(verified_bytes))
            # Post 2: a fresh uncovered work.
            _seed_post(connection, 2, "200", "https://cdn.donmai.us/200.png", fresh)
        with httpx.Client(
            transport=httpx.MockTransport(
                _handler(
                    {
                        "/100.png": rep_a,
                        "/200.png": fresh,
                        "/300.png": verified_bytes,
                    },
                    events,
                )
            )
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
    # The uncovered fresh work (post 2) ran before the covered
    # representation (post 1).
    assert events[:2] == ["refresh:200", "download:/200.png"]
    assert result["selection"]["uncovered_tier"] == 1
    assert result["selection"]["covered_tier"] == 1
    assert result["known_identical_skipped"] == 0


def test_identity_scope_restricts_the_harvest(tmp_path: Path) -> None:
    """Only the scoped identity's member posts are selected; everything
    else is excluded with a reported count."""
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            _seed_post(connection, 2, "200", "https://cdn.donmai.us/200.png", second)
            _seed_identity_with_account_post(connection, 5, 2)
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
                identity_ids=[5],
            )
    assert events == ["refresh:200", "download:/200.png"]
    assert result["selection"]["out_of_scope"] == 1
    assert (result["attempted"], result["downloaded"]) == (1, 1)


def test_known_identical_occurrences_are_skipped_by_default(tmp_path: Path) -> None:
    """An occurrence declaring an already-verified MD5 is skipped by
    default (downloading known-identical bytes adds no work) and included
    explicitly with include_known_md5."""
    events: list[str] = []
    first, second = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100.png", first)
            # Post 2's occurrence truthfully declares the MD5 of bytes the
            # catalog has already verified (an unlinked asset: the bytes
            # exist, this occurrence is just not the one holding them).
            _seed_post(
                connection,
                2,
                "200",
                "https://cdn.donmai.us/200.png",
                second,
                declared_md5=_md5(second),
            )
            _seed_verified_asset_only(connection, _md5(second))
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": first, "/200.png": second}, events))
        ) as client:
            service = AcquisitionService(database, HTTPTransferEngine(client), managed)
            result = acquire_fresh(
                database,
                FakeSync(events),
                service,
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
            assert "refresh:200" not in events
            assert result["known_identical_skipped"] == 1
            assert (result["attempted"], result["downloaded"]) == (1, 1)

            events.clear()
            included = acquire_fresh(
                database,
                FakeSync(events),
                service,
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
                include_known_md5=True,
            )
    assert events == ["refresh:200", "download:/200.png"]
    assert (included["attempted"], included["downloaded"]) == (1, 1)
    assert included["known_identical_skipped"] == 0


def test_dual_yield_report_separates_hashes_from_works(tmp_path: Path) -> None:
    """One fresh work and one new representation of a covered work: two
    downloads, two new verified MD5s, exactly ONE new work component —
    mirrors of covered works never inflate the work count."""
    events: list[str] = []
    fresh = _png((10, 20, 30))
    reencode_a, reencode_b = _png((40, 50, 60)), _png((70, 80, 90))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            # Fresh uncovered work: post 1.
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100.png", fresh)
            # Covered work: posts 2 and 3 are one component (reviewed
            # same-work), post 3 already holds a verified occurrence.
            _seed_post(connection, 2, "200", "https://cdn.donmai.us/200.png", reencode_a)
            _seed_post(connection, 3, "300", "https://cdn.donmai.us/300.png", reencode_b)
            _seed_same_work_relationship(connection, 2, 3)
            _seed_verified_occurrence(connection, 3, _md5(reencode_b))
        with httpx.Client(
            transport=httpx.MockTransport(
                _handler(
                    {
                        "/100.png": fresh,
                        "/200.png": reencode_a,
                        "/300.png": reencode_b,
                    },
                    events,
                )
            )
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=1_000_000,
                max_seconds=300,
            )
    assert result["downloaded"] == 2
    # The fresh work's md5 AND the re-encode's md5 are both newly verified…
    assert result["new_verified_md5s"] == 2
    # …but only the fresh work added a new COMPONENT.
    assert result["new_work_components"] == 1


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
            assert (again["attempted"], again["downloaded"]) == (0, 0)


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


@pytest.mark.parametrize(
    ("limit_name", "stopped_reason"),
    [
        ("items", "items"),
        ("bytes", "bytes"),
    ],
)
def test_budget_boundaries_stop_between_items(
    tmp_path: Path, limit_name: str, stopped_reason: str
) -> None:
    """Item and byte budgets stop the batch between items: the first item
    completes, the second never starts."""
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
            # The byte cap admits exactly the first file, so the second
            # item never starts.
            limits = (
                {"max_items": 1, "max_total_bytes": 100_000}
                if limit_name == "items"
                else {"max_items": 10, "max_total_bytes": len(first)}
            )
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_seconds=300,
                **limits,
            )
    assert events == ["refresh:100", "download:/100.png"]
    assert result["stopped_reason"] == stopped_reason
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


def test_download_fresh_cli_dispatch(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The command routes to the operation with the platform's own adapter
    factory, the operator's budgets, the identity scope, and the
    known-identical override."""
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
        database,
        sync,
        downloader,
        platform,
        *,
        max_items,
        max_total_bytes,
        max_seconds,
        identity_ids=None,
        include_known_md5=False,
        selection="missing_work",
    ) -> dict[str, object]:
        captured.update(
            platform=platform,
            max_items=max_items,
            max_total_bytes=max_total_bytes,
            max_seconds=max_seconds,
            identity_ids=identity_ids,
            include_known_md5=include_known_md5,
            selection=selection,
        )
        return {
            "attempted": 0,
            "downloaded": 0,
            "failed": 0,
            "skipped": 0,
            "known_identical_skipped": 0,
            "received_bytes": 0,
            "stopped_reason": "items",
            "selection": {"uncovered_tier": 0, "covered_tier": 0, "out_of_scope": 0},
            "new_verified_md5s": 0,
            "new_work_components": 0,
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
            "--identity",
            "2",
            "--include-known-md5",
            "--json",
        ]
    )
    rendered = json.loads(capsys.readouterr().out)
    assert captured == {
        "platform": "danbooru",
        "max_items": 5,
        "max_total_bytes": 1000,
        "max_seconds": 60,
        "identity_ids": [2],
        "include_known_md5": True,
        "selection": "missing_work",
    }
    capsys.readouterr()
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
            "--selection",
            "experiment",
            "--json",
        ]
    )
    capsys.readouterr()
    assert captured["selection"] == "experiment"
    assert rendered["new_verified_md5s"] == 0
    assert rendered["new_work_components"] == 0
    assert "managed" in rendered["managed_root"]
    assert str(tmp_path) not in json.dumps(rendered)


def _seed_terminal_failure(connection, media_occurrence_id: int, *, updated_at: str) -> None:
    """A completed acquisition run whose single item failed NON-retryably
    (the terminal vocabulary carries ``retryable = 0``), in the ledger's
    own join shape."""

    root = connection.execute(
        """INSERT INTO managed_roots (root_kind, root_identity, display_label,
                                      private_path, created_at)
           VALUES ('managed', 'test-root', 'test', '/private/media', ?)""",
        (NOW,),
    )
    plan = connection.execute(
        """INSERT INTO media_acquisition_plans (
               plan_version, selection_digest, requested_count, eligible_count,
               satisfied_count, excluded_count, created_at)
           VALUES ('plan-v1', ?, 1, 1, 0, 0, ?)""",
        ("d" * 64, NOW),
    )
    run = connection.execute(
        """INSERT INTO media_acquisition_runs (
               acquisition_plan_id, managed_root_id, status, termination_outcome,
               max_items, max_item_bytes, max_total_bytes, max_attempts_per_item,
               max_seconds, max_redirects, max_quarantine_bytes, concurrency,
               planned_count, failed_count, started_at, finished_at)
           VALUES (?, ?, 'failed', 'failed', 1, 1000, 1000, 1, 30, 1, 0, 1,
                   1, 1, ?, ?)""",
        (int(plan.lastrowid), int(root.lastrowid), NOW, NOW),
    )
    item = connection.execute(
        """INSERT INTO media_acquisition_plan_items (
               acquisition_plan_id, item_key, media_occurrence_id, variant_key,
               material_digest, request_policy_key, request_policy_version,
               eligibility, created_at)
           VALUES (?, 'item-1', ?, 'primary', ?, 'policy', 'policy-v1',
                   'eligible', ?)""",
        (int(plan.lastrowid), media_occurrence_id, "c" * 64, NOW),
    )
    connection.execute(
        """INSERT INTO media_acquisition_run_items (
               acquisition_run_id, acquisition_plan_item_id, state, outcome,
               retryable, attempt_count, received_bytes, created_at, updated_at)
           VALUES (?, ?, 'failed', 'policy_failure', 0, 1, 0, ?, ?)""",
        (int(run.lastrowid), int(item.lastrowid), NOW, updated_at),
    )


def test_recent_terminal_failures_are_skipped_and_runs_advance(
    tmp_path: Path,
) -> None:
    """A post whose occurrence failed acquisition NON-retryably inside the
    cooldown window is excluded from harvest selection with a reported
    count — repeated runs advance past permanently dead occurrences
    instead of re-spending budgets.  Photo media types participate in
    selection (the X vocabulary under the shared image predicate)."""
    events: list[str] = []
    dead_payload, fresh_payload = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100.png", dead_payload)
            _seed_post(connection, 2, "200", "https://cdn.donmai.us/200.png", fresh_payload)
            # The X vocabulary: both occurrences carry provider-declared
            # kinds, not image/* mime spellings.
            connection.execute("UPDATE media_occurrences SET media_type = 'photo'")
            _seed_terminal_failure(
                connection,
                1,
                updated_at=(datetime.now(UTC) - timedelta(hours=1))
                .isoformat()
                .replace("+00:00", "Z"),
            )
        with httpx.Client(
            transport=httpx.MockTransport(
                _handler({"/100.png": dead_payload, "/200.png": fresh_payload}, events)
            )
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
            # The dead post is skipped BEFORE any refresh or download
            # spend; the fresh post proceeds; both were photo-kind.
            assert "refresh:100" not in events
            assert events == ["refresh:200", "download:/200.png"]
            assert result["selection"]["permanently_dead_skipped"] == 1
            assert (result["attempted"], result["downloaded"]) == (1, 1)

            events.clear()
            again = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
            # The second run also advances past the dead post — the
            # exclusion is stable, not one-shot.
            assert events == []
            assert again["selection"]["permanently_dead_skipped"] == 1
            assert again["attempted"] == 0


def test_expired_terminal_failures_return_to_selection(tmp_path: Path) -> None:
    """Past the cooldown window the dead post returns to selection: a
    later run re-tests provider-side recovery."""
    events: list[str] = []
    payload = _png((10, 20, 30))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100.png", payload)
            _seed_terminal_failure(connection, 1, updated_at="2026-11-01T00:00:00Z")
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/100.png": payload}, events))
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
            assert result["selection"]["permanently_dead_skipped"] == 0
            assert events == ["refresh:100", "download:/100.png"]
            assert result["attempted"] == 1


def test_terminal_failure_cooldown_is_occurrence_level(tmp_path: Path) -> None:
    """One occurrence's terminal failure must not condemn the post's
    OTHER occurrences: the cooldown skips the dead occurrence only — the
    post's live mirror stays harvestable, and the batch downloads the
    live representation instead of skipping the post or re-spending the
    dead one.  The metric counts skipped occurrences, not posts."""
    events: list[str] = []
    dead_payload, live_payload = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100-dead.png", dead_payload)
            live_url = "https://cdn.donmai.us/100-live.png"
            connection.execute(
                """INSERT INTO media_occurrences (
                       media_occurrence_id, post_id, source_key, media_index, media_type,
                       remote_url, mime_type, width, height, declared_md5,
                       declared_file_size, variants_json, availability, observed_at)
                   VALUES (11, 1, '100:p1', 1, 'image/png', ?, 'image/png', 4, 3, ?, ?,
                           ?, 'available', ?)""",
                (
                    live_url,
                    _md5(live_payload),
                    len(live_payload),
                    json.dumps({"variants": [{"role": "original", "url": live_url}]}),
                    NOW,
                ),
            )
            _seed_terminal_failure(
                connection,
                1,
                updated_at=(datetime.now(UTC) - timedelta(hours=1))
                .isoformat()
                .replace("+00:00", "Z"),
            )
        with httpx.Client(
            transport=httpx.MockTransport(
                _handler(
                    {"/100-dead.png": dead_payload, "/100-live.png": live_payload},
                    events,
                )
            )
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
            # The post was NOT excluded: its live occurrence downloaded,
            # the dead occurrence spent nothing.
            assert result["selection"]["permanently_dead_skipped"] == 1
            assert events == ["refresh:100", "download:/100-live.png"]
            assert (result["attempted"], result["downloaded"]) == (1, 1)

            events.clear()
            again = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
            )
            # The live occurrence is now file-verified; the dead one stays
            # under cooldown — the post advances without re-spending it.
            assert again["selection"]["permanently_dead_skipped"] == 1
            assert again["attempted"] == 0
            assert events == []


def _seed_e621_post(connection, post_id: int, payload: bytes) -> None:
    """An e621-platform post whose occurrence exposes role-named variants
    (the e621 shape: the policy refuses the generic ``primary`` selection
    and admits only the explicit original/sample/preview roles)."""
    platform_id = int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'e621'"
        ).fetchone()[0]
    )
    url = f"https://static1.e621.net/data/{post_id}.png"
    connection.execute(
        """INSERT INTO posts (post_id, platform_id, native_post_id, first_seen_at,
                              last_seen_at)
           VALUES (?, ?, ?, ?, ?)""",
        (post_id, platform_id, str(post_id), NOW, NOW),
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
            f"{post_id}:p0",
            url,
            _md5(payload),
            len(payload),
            json.dumps({"variants": [{"role": "original", "url": url}]}),
            NOW,
        ),
    )


def test_role_named_variants_download_under_their_explicit_role(tmp_path: Path) -> None:
    """e621-style occurrences (role-named variants, policy refusing the
    generic default) download through their explicit ``original`` role —
    previously every such selection was an unsupported-variant exclusion
    and the item failed before any transfer."""
    events: list[str] = []
    payload = _png((10, 20, 30))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            _seed_e621_post(database.connection, 1, payload)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/data/1.png": payload}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "e621",
                max_items=5,
                max_total_bytes=100_000,
                max_seconds=300,
            )
            assert events == ["refresh:1", "download:/data/1.png"]
            assert result["downloaded"] == 1
            assert result["failed"] == 0


def test_variant_key_shapes() -> None:
    """The variant-key preference: explicit roles (original > sample >
    preview), the generic default otherwise, malformed JSON safely."""
    from media_catalog.acquisition.interleaved import _variant_key

    def _row(variants_json):
        class _Row:
            def __getitem__(self, key):
                assert key == "variants_json"
                return variants_json

        return _Row()

    assert _variant_key(_row(None)) == "primary"
    assert _variant_key(_row("")) == "primary"
    assert _variant_key(_row("not-json")) == "primary"
    assert _variant_key(_row('{"variants": []}')) == "primary"
    assert (
        _variant_key(_row('{"variants": [{"role": "sample"}, {"role": "original"}]}')) == "original"
    )
    assert _variant_key(_row('{"variants": [{"role": "preview"}]}')) == "preview"
    assert _variant_key(_row('{"other": true}')) == "primary"


def _seed_sankaku_verified_post(connection, post_id: int, payload: bytes) -> None:
    """A SANKAKU-platform post whose occurrence is file-verified — the
    cross-platform side of a component (seeds the other platform without
    the danbooru-hardcoded helper)."""
    platform_id = int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'sankaku'"
        ).fetchone()[0]
    )
    url = f"https://s.sankakucomplex.com/data/{post_id}.png"
    connection.execute(
        """INSERT INTO posts (post_id, platform_id, native_post_id, first_seen_at,
                              last_seen_at)
           VALUES (?, ?, ?, ?, ?)""",
        (post_id, platform_id, str(post_id), NOW, NOW),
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
            f"{post_id}:p0",
            url,
            _md5(payload),
            len(payload),
            json.dumps({"variants": [{"role": "original", "url": url}]}),
            NOW,
        ),
    )
    _seed_verified_occurrence(connection, post_id, _md5(payload))


def _label_same(connection, post_a: int, post_b: int) -> None:
    """A reviewed operator same label joining two posts into one work
    component (the reviewed-equivalence evidence)."""
    connection.execute(
        """INSERT INTO pair_labels (post_a_id, post_b_id, queue_signal, verdict,
                                    relation_note, labeled_at)
           VALUES (?, ?, 'test', 'same', 'seeded', ?)""",
        (post_a, post_b, NOW),
    )


def test_experiment_selection_completes_cross_platform_pairs(tmp_path: Path) -> None:
    """Tier 1: an unverified post whose work component holds a
    file-verified member on ANOTHER platform is selected first —
    acquiring it completes a real-world cross-platform pair for the
    experiment corpus (a re-encode mirror, bound by a reviewed label,
    NOT byte-identical)."""
    events: list[str] = []
    original, mirror = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            # The danbooru mirror: unverified, different bytes (a re-encode).
            _seed_post(connection, 3, "300", "https://cdn.donmai.us/300.png", mirror)
            # The verified sankaku side of the same work.
            _seed_sankaku_verified_post(connection, 4, original)
            _label_same(connection, 3, 4)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/300.png": mirror}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
                selection="experiment",
            )
        assert result["selection"]["experiment_cross_platform"] == 1
        assert result["selection"]["experiment_corroborated_version"] == 0
        assert result["selection"]["experiment_sample_variant"] == 0
        assert result["experiment_tiers_attempted"] == {
            "cross_platform": 1,
            "corroborated_version": 0,
            "sample_variant": 0,
        }
        assert events == ["refresh:300", "download:/300.png"]
        assert result["downloaded"] == 1
        # The completed pair: both sides of the component now file-verified,
        # on two platforms, with differing bytes.
        verified_platforms = {
            str(row[0])
            for row in database.connection.execute(
                """SELECT DISTINCT pl.platform_key
                     FROM posts p
                     JOIN platforms pl ON pl.platform_id = p.platform_id
                     JOIN media_occurrences mo ON mo.post_id = p.post_id
                     JOIN occurrence_assets oa
                       ON oa.media_occurrence_id = mo.media_occurrence_id
                     JOIN assets a ON a.asset_id = oa.asset_id
                    WHERE p.post_id IN (3, 4) AND a.verified_md5 IS NOT NULL"""
            )
        }
        assert verified_platforms == {"danbooru", "sankaku"}


def test_experiment_selection_completes_corroborated_versions(tmp_path: Path) -> None:
    """Tier 2: an unverified post whose component is bound by a reviewed
    equivalence label and holds a file-verified member on the SAME
    platform (a same-platform version pair, not a cross-platform one)."""
    events: list[str] = []
    page_one, page_two = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 1, "100", "https://cdn.donmai.us/100.png", page_one)
            _seed_verified_occurrence(connection, 1, _md5(page_one))
            _seed_post(connection, 2, "200", "https://cdn.donmai.us/200.png", page_two)
            _label_same(connection, 1, 2)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/200.png": page_two}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
                selection="experiment",
            )
        assert result["selection"]["experiment_cross_platform"] == 0
        assert result["selection"]["experiment_corroborated_version"] == 1
        assert result["experiment_tiers_attempted"]["corroborated_version"] == 1
        assert events == ["refresh:200", "download:/200.png"]
        assert result["downloaded"] == 1


def test_experiment_selection_targets_sample_variants(tmp_path: Path) -> None:
    """Tier 3: a post whose original bytes are file-verified and whose
    occurrence exposes a provider sample is acquired AT THE SAMPLE
    variant — the original is never re-downloaded — completing a
    provider-scale pair.  Once satisfied, the post leaves the tier."""
    events: list[str] = []
    original, sample = _png((10, 20, 30)), _png((15, 25, 35))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 5, "500", "https://cdn.donmai.us/500.png", original)
            _seed_verified_occurrence(connection, 5, _md5(original))
            connection.execute(
                """UPDATE media_occurrences
                      SET variants_json = ?
                    WHERE media_occurrence_id = 5""",
                (
                    json.dumps(
                        {
                            "variants": [
                                {"role": "original", "url": "https://cdn.donmai.us/500.png"},
                                {"role": "sample", "url": "https://cdn.donmai.us/500s.png"},
                            ]
                        }
                    ),
                ),
            )
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/500s.png": sample}, events))
        ) as client:
            result = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
                selection="experiment",
            )
        assert result["selection"]["experiment_sample_variant"] == 1
        assert result["experiment_tiers_attempted"]["sample_variant"] == 1
        # The SAMPLE was downloaded; the original never re-fetched.
        assert events == ["refresh:500", "download:/500s.png"]
        assert "download:/500.png" not in events
        assert result["downloaded"] == 1

        # A satisfied sample acquisition completes the pair: the next
        # experiment run advances without re-spending it.
        events.clear()
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/500s.png": sample}, events))
        ) as client:
            again = acquire_fresh(
                database,
                FakeSync(events),
                AcquisitionService(database, HTTPTransferEngine(client), managed),
                "danbooru",
                max_items=10,
                max_total_bytes=100_000,
                max_seconds=300,
                selection="experiment",
            )
        assert again["selection"]["experiment_sample_variant"] == 0
        assert again["attempted"] == 0
        assert events == []


def test_experiment_mode_leaves_the_normal_harvest_untouched(tmp_path: Path) -> None:
    """The default mode is exactly the normal missing-work harvest: the
    selection block carries the normal tier keys and no experiment keys,
    and a cross-platform mirror post is not counted in any experiment tier."""
    events: list[str] = []
    original, mirror = _png((10, 20, 30)), _png((40, 50, 60))
    managed = tmp_path / "managed"
    managed.mkdir()
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        with database.transaction():
            connection = database.connection
            _seed_post(connection, 3, "300", "https://cdn.donmai.us/300.png", mirror)
            _seed_sankaku_verified_post(connection, 4, original)
            _label_same(connection, 3, 4)
        with httpx.Client(
            transport=httpx.MockTransport(_handler({"/300.png": mirror}, events))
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
        assert "uncovered_tier" in result["selection"]
        assert "covered_tier" in result["selection"]
        assert "experiment_cross_platform" not in result["selection"]
        assert result["experiment_tiers_attempted"] == {
            "cross_platform": 0,
            "corroborated_version": 0,
            "sample_variant": 0,
        }
        # The normal harvest still covers the post (a covered-tier
        # representation of the label-bound component).
        assert result["downloaded"] == 1


def test_unknown_selection_mode_fails_closed(tmp_path: Path) -> None:
    events: list[str] = []
    managed = tmp_path / "managed"
    managed.mkdir()
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as database,
        pytest.raises(ValueError, match="unknown selection mode"),
    ):
        acquire_fresh(
            database,
            FakeSync(events),
            AcquisitionService(database, HTTPTransferEngine(httpx.Client()), managed),
            "danbooru",
            max_items=1,
            max_total_bytes=100_000,
            max_seconds=300,
            selection="everything",
        )
