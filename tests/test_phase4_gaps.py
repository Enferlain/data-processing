from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_catalog.adapters.contracts import AdapterOperation
from media_catalog.cli import main as cli_main
from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService
from media_catalog.discovery.planning import LOOKUP_PROVIDERS
from media_catalog.library.contracts import ExpansionTarget, ExpansionTargetKind
from media_catalog.library.planning import _estimate
from media_catalog.link_resolution import (
    FETCHABLE_PLATFORMS,
    RESOLVED_PLATFORMS,
    LinkResolutionError,
    resolve_link,
)
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import AccountRecord, PostRecord, RawRecord


def test_p41_sankaku_admitted_to_lookup_cli_and_planning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from media_catalog.records import MediaOccurrenceRecord

    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db, db.transaction():
        writer = CatalogWriter(db)
        post_id = writer.upsert_post(
            PostRecord(
                platform="danbooru",
                native_id="1",
                canonical_url="https://danbooru.donmai.us/posts/1",
                availability="available",
                observed_at="2026-12-01T00:00:00Z",
            )
        ).id
        writer.upsert_media(
            post_id,
            MediaOccurrenceRecord(
                source_key="original",
                index=0,
                media_type="image",
                role="original",
                declared_md5="a" * 32,
                observed_at="2026-12-01T00:00:00Z",
            ),
        )
    cli_main(
        [
            "lookup",
            "plan",
            str(db_path),
            f"post:{post_id}",
            "--provider",
            "sankaku",
            "--strategy",
            "declared_md5",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["provider"] == "sankaku"
    assert payload["items"][0]["instance"] == "sankaku"
    assert any(p.platform_key == "sankaku" for p in LOOKUP_PROVIDERS)


def test_p42_x_url_resolution_and_fetch_guard(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "x" in RESOLVED_PLATFORMS
    assert "x" not in FETCHABLE_PLATFORMS
    for url in (
        "https://x.com/artist/status/1607584223069863939?s=20&t=abc",
        "https://x.com./artist/status/1607584223069863939",
        "https://twitter.com/artist/status/1607584223069863939",
        "https://mobile.twitter.com/i/web/status/1607584223069863939",
    ):
        resolved = resolve_link(url)
        assert resolved.platform == "x"
        assert resolved.operation is AdapterOperation.FETCH_POST
        assert resolved.target == "1607584223069863939"
        assert resolved.canonical_url == "https://x.com/i/status/1607584223069863939"
    with pytest.raises(LinkResolutionError):
        resolve_link("https://x.com/artist")

    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path):
        pass
    cli_main(
        [
            "fetch",
            str(db_path),
            "https://x.com/artist/status/1607584223069863939",
            "--resolve-only",
            "--json",
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "resolved"
    assert out["platform"] == "x"
    assert out["target"] == "1607584223069863939"

    with pytest.raises(SystemExit) as excinfo:
        cli_main(["fetch", str(db_path), "https://x.com/artist/status/1607584223069863939"])
    assert "FETCH_POST adapter for x" in str(excinfo.value)


def test_p43_pixiv_retained_app_v1_estimate_ignores_empty_web_ajax(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as db:
        writer = CatalogWriter(db)
        with db.transaction():
            acct_id = writer.upsert_account(
                AccountRecord(
                    platform="pixiv",
                    native_id="5778742",
                    observed_at="2026-12-09T00:00:00Z",
                )
            ).id
            writer.store_raw(
                RawRecord(
                    payload=json.dumps({"profile": {"total_illusts": 338}}).encode(),
                    media_type="application/json",
                    object_kind="account",
                    native_id="5778742",
                    observed_at="2026-12-09T00:00:00Z",
                    platform="pixiv",
                    schema_version="pixiv-app-v1",
                )
            )
            # Newer empty pixiv-web-ajax-v1 capture must NOT shadow pixiv-app-v1!
            writer.store_raw(
                RawRecord(
                    payload=json.dumps({"error": False, "body": {}}).encode(),
                    media_type="application/json",
                    object_kind="account",
                    native_id="5778742",
                    observed_at="2026-12-10T00:00:00Z",
                    platform="pixiv",
                    schema_version="pixiv-web-ajax-v1",
                )
            )
        from media_catalog.library.contracts import ExpansionCapability

        target = ExpansionTarget(
            kind=ExpansionTargetKind.ACCOUNT,
            catalog_id=acct_id,
            provider="pixiv",
            instance="pixiv",
            native_id="5778742",
            availability="available",
            revision="r1",
            capability=ExpansionCapability(
                key="pixiv-account-artworks",
                version="v1",
                provider="pixiv",
                target_kind=ExpansionTargetKind.ACCOUNT,
                operation="list_account_posts",
                adapter_version="v1",
                schema_version="pixiv-app-v1",
            ),
        )
        estimate = _estimate(db.connection, target)
        assert estimate.state == "count"
        assert estimate.count == 338
        assert estimate.source == "provider_estimate"

        # A newer non-200 pixiv-app-v1 capture must NOT shadow the earlier 200 count.
        with db.transaction():
            writer.store_raw(
                RawRecord(
                    payload=json.dumps({"error": {"user_message": "not found"}}).encode(),
                    media_type="application/json",
                    object_kind="account",
                    native_id="5778742",
                    observed_at="2026-12-11T00:00:00Z",
                    platform="pixiv",
                    schema_version="pixiv-app-v1",
                    status="404",
                )
            )
        est2 = _estimate(db.connection, target)
        assert est2.state == "count"
        assert est2.count == 338


def test_p44_discover_links_chunks_and_resumes_cleanly(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        with db.transaction():
            for idx in range(5):
                writer.upsert_post(
                    PostRecord(
                        platform="danbooru",
                        native_id=str(idx + 1),
                        canonical_url=f"https://danbooru.donmai.us/posts/{idx + 1}",
                        text=f"see https://www.pixiv.net/users/{100 + idx}",
                        availability="available",
                        observed_at="2026-12-01T00:00:00Z",
                    )
                )
        service = DiscoveryService(db)
        paused = service.discover(batch_size=2, max_batches=1)
        assert paused.status == "running"
        assert paused.counts["scanned"] > 0

        resumed = service.discover(batch_size=2, resume_from_run_id=paused.run_id)
        assert resumed.status == "complete"
        assert resumed.run_id == paused.run_id

        # Second complete run matches totals with zero duplicates.
        full = service.discover(batch_size=10)
        assert full.status == "complete"
        assert full.counts["scanned"] == resumed.counts["scanned"]
        assert full.counts["existing"] == resumed.counts["observed"]

        with pytest.raises(ValueError, match="not resumable"):
            service.discover(resume_from_run_id=resumed.run_id)


def test_p44_max_batches_does_not_fetch_extra_malformed_batch(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        with db.transaction():
            writer.upsert_post(
                PostRecord(
                    platform="danbooru",
                    native_id="1",
                    canonical_url="https://danbooru.donmai.us/posts/1",
                    text="https://www.pixiv.net/users/101",
                    availability="available",
                    observed_at="2026-12-01T00:00:00Z",
                )
            )
            bad_raw = writer.store_raw(
                RawRecord(
                    payload=b"{not valid json",
                    media_type="application/json",
                    object_kind="post",
                    native_id="2",
                    observed_at="2026-12-01T00:00:00Z",
                    platform="danbooru",
                )
            )
            writer.upsert_post(
                PostRecord(
                    platform="danbooru",
                    native_id="2",
                    canonical_url="https://danbooru.donmai.us/posts/2",
                    text="https://www.pixiv.net/users/102",
                    availability="available",
                    observed_at="2026-12-01T00:00:00Z",
                ),
                raw_observation_id=bad_raw,
            )
        service = DiscoveryService(db)
        paused = service.discover(batch_size=1, max_batches=1)
        assert paused.status == "running"
        db_failed = db.connection.execute(
            "SELECT failed_count FROM discovery_runs WHERE discovery_run_id = ?",
            (paused.run_id,),
        ).fetchone()[0]
        assert paused.counts["failed"] == db_failed == 0


def test_p45_raw_record_platform_set_on_seeding(tmp_path: Path) -> None:
    from media_catalog.seeding.service import SeedMaterializationService

    with CatalogDatabase(tmp_path / "catalog.sqlite3") as db:
        result = SeedMaterializationService(db).materialize(
            urls=["https://e926.net/posts/6823045"],
            observed_at="2026-12-01T00:00:00Z",
        )
        assert result["post_id"] >= 1
        null_count = db.connection.execute(
            "SELECT COUNT(*) FROM raw_observations WHERE platform_id IS NULL"
        ).fetchone()[0]
        assert null_count == 0
