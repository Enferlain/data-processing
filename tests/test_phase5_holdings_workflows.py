from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from media_catalog.cli import main as cli_main
from media_catalog.database import CatalogDatabase
from media_catalog.locations import record_location_check
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.projections.holdings import catalog_holdings_report
from media_catalog.records import AccountRecord, AssetRecord, MediaOccurrenceRecord, PostRecord
from media_catalog.workflows import (
    WorkflowBudget,
    run_expansion_workflow,
    run_file_intake,
    run_hash_intake,
    run_review_summary,
    run_subject_workflow,
    run_url_intake,
)


def _seed_holdings_fixture(db_path: Path) -> dict[str, str]:
    bytes_v = b"verified"
    md5_v = hashlib.md5(bytes_v).hexdigest()
    sha_v = hashlib.sha256(bytes_v).hexdigest()
    md5_pickup = "b" * 32
    md5_meta = "c" * 32
    with CatalogDatabase(db_path) as db, db.transaction():
        writer = CatalogWriter(db)
        # 1) file_verified post
        p1 = writer.upsert_post(
            PostRecord(
                platform="danbooru",
                native_id="1",
                canonical_url="https://danbooru.donmai.us/posts/1",
                availability="available",
                observed_at="2026-12-01T00:00:00Z",
            )
        ).id
        o1 = writer.upsert_media(
            p1,
            MediaOccurrenceRecord(
                source_key="original",
                index=0,
                media_type="image",
                role="original",
                declared_md5=md5_v,
                observed_at="2026-12-01T00:00:00Z",
            ),
        ).id
        writer.link_asset(
            o1,
            AssetRecord(
                sha256=sha_v,
                md5=md5_v,
                phash=None,
                byte_size=len(bytes_v),
                storage_kind="managed",
                storage_path=None,
                verification_method="test",
                verified_at="2026-12-05T00:00:00Z",
            ),
        )
        # 2) declared_md5_verified_elsewhere post (shares md5_v, no direct occurrence_assets)
        p2 = writer.upsert_post(
            PostRecord(
                platform="e621",
                native_id="2",
                canonical_url="https://e621.net/posts/2",
                availability="available",
                observed_at="2026-12-06T00:00:00Z",
            )
        ).id
        writer.upsert_media(
            p2,
            MediaOccurrenceRecord(
                source_key="original",
                index=0,
                media_type="image",
                role="original",
                declared_md5=md5_v,
                observed_at="2026-12-06T00:00:00Z",
            ),
        )
        # 3) local_pickup_present post
        p3 = writer.upsert_post(
            PostRecord(
                platform="sankaku",
                native_id="3",
                canonical_url="https://sankaku.app/posts/3",
                availability="available",
                observed_at="2026-12-07T00:00:00Z",
            )
        ).id
        o3 = writer.upsert_media(
            p3,
            MediaOccurrenceRecord(
                source_key="original",
                index=0,
                media_type="image",
                role="original",
                declared_md5=md5_pickup,
                observed_at="2026-12-07T00:00:00Z",
            ),
        ).id
        record_location_check(
            db.connection,
            media_occurrence_id=o3,
            location_kind="local_pickup",
            locator="/tmp/pickup3.jpg",
            check_method="seed_match",
            status="present",
            checked_at="2026-12-07T00:00:00Z",
            observed_md5=md5_pickup,
        )
        # 4) metadata_only post
        p4 = writer.upsert_post(
            PostRecord(
                platform="gelbooru",
                native_id="4",
                canonical_url="https://gelbooru.com/index.php?page=post&s=view&id=4",
                availability="available",
                observed_at="2026-12-08T00:00:00Z",
            )
        ).id
        writer.upsert_media(
            p4,
            MediaOccurrenceRecord(
                source_key="original",
                index=0,
                media_type="image",
                role="original",
                declared_md5=md5_meta,
                observed_at="2026-12-08T00:00:00Z",
            ),
        )
        # 5) listed_without_occurrence post
        writer.upsert_post(
            PostRecord(
                platform="pixiv",
                native_id="5",
                canonical_url="https://www.pixiv.net/artworks/5",
                availability="available",
                observed_at="2026-12-09T00:00:00Z",
            )
        )
        acct_id = writer.upsert_account(
            AccountRecord(
                platform="pixiv",
                native_id="500",
                handle="artist500",
                observed_at="2026-12-09T00:00:00Z",
            )
        ).id
        writer.add_participant(p1, acct_id, "artist")
    return {"md5_v": md5_v, "sha_v": sha_v, "acct_id": str(acct_id)}


def test_p52_holdings_report_coverage_staleness_and_since(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    _seed_holdings_fixture(db_path)

    report = catalog_holdings_report(db_path, since="2026-12-06")
    assert report["scope"] == "catalog"
    assert report["summary"]["posts_total"] == 5
    assert report["summary"]["catalog_verified_assets_total"] == 1
    assert report["coverage_totals"] == {
        "file_verified": 1,
        "local_pickup_present": 1,
        "declared_md5_verified_elsewhere": 1,
        "metadata_only": 1,
        "listed_without_occurrence": 1,
    }
    assert report["staleness"]["unanchored_posts_with_occurrences"] == 0
    assert report["changes_since"]["posts_first_seen"] == 3  # Dec 7, 8, 9
    assert report["changes_since"]["assets_verified"] == 0  # Dec 5

    cli_main(["holdings", str(db_path), "--platform", "sankaku", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["posts_total"] == 1
    assert payload["coverage_totals"]["local_pickup_present"] == 1


def test_p51_workflows_cover_core_intents_offline(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    info = _seed_holdings_fixture(db_path)
    pickup_dir = tmp_path / "pickup"
    pickup_dir.mkdir()
    (pickup_dir / "item.jpg").write_bytes(b"verified")

    with CatalogDatabase(db_path) as db:
        budget = WorkflowBudget(max_requests=2, max_pages=2, max_records=20, max_seconds=30)

        # URL intent: separates fetchable vs x.com unfetchable vs invalid
        url_sum = run_url_intake(
            db,
            [
                "https://danbooru.donmai.us/posts/1",
                "https://x.com/artist/status/1607584223069863939",
                "https://unknown.invalid/foo",
            ],
            budget=budget,
        )
        assert url_sum.status == "planned"
        assert url_sum.steps[0].counts["fetchable"] == 1
        assert url_sum.steps[0].counts["resolved_unfetchable"] == 1
        assert url_sum.steps[0].counts["invalid"] == 1

        # Hash intent: finds asset + occurrences across both MD5 and SHA-256
        hash_sum = run_hash_intake(db, info["md5_v"], budget=budget)
        assert hash_sum.steps[0].counts["assets"] == 1
        assert hash_sum.steps[0].counts["occurrences"] == 2
        sha_sum = run_hash_intake(db, info["sha_v"], budget=budget)
        assert sha_sum.steps[0].counts["assets"] == 1

        # Local single-file intent: MUST NOT sweep sibling files!
        sibling = pickup_dir / "sibling.jpg"
        sibling.write_bytes(b"unrelated sibling")
        single_sum = run_file_intake(db, pickup_dir / "item.jpg", budget=budget, apply_links=True)
        assert single_sum.status == "complete"
        assert single_sum.steps[0].counts["files_seeded"] == 1
        assert single_sum.steps[1].counts["bytes_copied"] == 0
        assert single_sum.steps[1].counts["registered_source_roots"] == 0
        assert single_sum.provenance["discovery_session_id"] is not None
        seed_paths = {
            r[0] for r in db.connection.execute("SELECT source_path FROM discovery_file_seeds")
        }
        assert str(pickup_dir / "item.jpg") in seed_paths
        assert str(sibling) not in seed_paths

        # Live URL intent with zero fetchable URLs must return blocked (not complete).
        blocked_url = run_url_intake(
            db,
            ["https://x.com/artist/status/1607584223069863939"],
            budget=budget,
            live=True,
        )
        assert blocked_url.status == "blocked"

        # Subject intent (real account count + NO leaked open transaction!)
        subj_sum = run_subject_workflow(db, f"account:{info['acct_id']}", budget=budget)
        assert subj_sum.status == "complete"
        assert subj_sum.steps[0].counts["accounts"] == 1
        assert not db.connection.in_transaction
        with db.transaction():
            db.connection.execute("SELECT 1").fetchone()

        # Expand intent (offline holdings + plan)
        exp_sum = run_expansion_workflow(
            db,
            f"account:{info['acct_id']}",
            target=f"account:{info['acct_id']}",
            selection_note="workflow test",
            budget=budget,
        )
        assert exp_sum.status == "planned"
        assert exp_sum.provenance["plan_digest"]

        # Review summary intent (scalar running_runs_total + real queue totals)
        rev_sum = run_review_summary(db, budget=budget)
        assert rev_sum.status == "complete"
        assert rev_sum.steps[2].counts["unanchored_posts"] == 0
        assert rev_sum.steps[2].counts["running_runs_total"] == 0
        assert "propositions" in rev_sum.steps[1].counts


def test_p51_workflow_hash_rejects_bad_digest(tmp_path: Path) -> None:
    with (
        CatalogDatabase(tmp_path / "catalog.sqlite3") as db,
        pytest.raises(ValueError, match="32-char MD5 or 64-char SHA-256"),
    ):
        run_hash_intake(db, "not-a-hash")
