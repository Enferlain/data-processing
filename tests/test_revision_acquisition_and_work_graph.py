"""Regression tests for revision-aware acquisition, work graph, and scoped subject workflow."""

from __future__ import annotations

from pathlib import Path

from media_catalog.acquisition.planning import (
    AcquisitionSelection,
    check_planned_item_current,
    plan_acquisition,
)
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.catalog import CatalogWrites
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    AccountRecord,
    AssetRecord,
    MediaOccurrenceRecord,
    PostRecord,
)
from media_catalog.work_graph import WorkComponentIndex
from media_catalog.workflows import run_subject_workflow


def _seed_occ(
    writer: CatalogWriter,
    *,
    platform: str = "sankaku",
    native_id: str = "p1",
    url: str = "https://s.sankakucomplex.com/data/a.jpg?e=100&m=sig1",
    md5: str = "1" * 32,
    observed_at: str = "2026-12-01T00:00:00Z",
) -> tuple[int, int]:
    post = writer.upsert_post(
        PostRecord(platform=platform, native_id=native_id, observed_at=observed_at)
    )
    occ = writer.upsert_media(
        post.id,
        MediaOccurrenceRecord(
            source_key="original",
            index=0,
            media_type="image",
            role="original",
            remote_url=url,
            declared_md5=md5,
            observed_at=observed_at,
        ),
    )
    return post.id, occ.id


def test_signed_url_rotation_preserves_material_digest(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        with db.transaction():
            post_id, occ_id = _seed_occ(writer)
        plan_a = plan_acquisition(db, [AcquisitionSelection(occ_id, "primary")], max_items=1)
        item_a = plan_a.items[0]

        # Rotate volatile Sankaku signed params with identical content/hash.
        with db.transaction():
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://s.sankakucomplex.com/data/a.jpg?e=999&m=sig2",
                    declared_md5="1" * 32,
                    observed_at="2026-12-02T00:00:00Z",
                ),
            )
        current, reason = check_planned_item_current(db, item_a)
        assert (current, reason) == (True, None)
        plan_b = plan_acquisition(db, [AcquisitionSelection(occ_id, "primary")], max_items=1)
        assert plan_b.items[0].material_digest == item_a.material_digest


def test_revision_aware_satisfaction_a_b_a_and_exact_revision_binding(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        writes = CatalogWrites(db)
        with db.transaction():
            post_id, occ_id = _seed_occ(writer, md5="1" * 32)
            # Plan acquisition against revision A (1*32).
            plan_a = plan_acquisition(db, [AcquisitionSelection(occ_id, "primary")], max_items=1)
            item_a = plan_a.items[0]
            assert item_a.source_revision_id is not None

            # Concurrent metadata update advances occurrence to revision B (2*32)
            # BEFORE asset A finishes publishing.
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://s.sankakucomplex.com/data/b.jpg?e=200&m=sig2",
                    declared_md5="2" * 32,
                    observed_at="2026-12-02T00:00:00Z",
                ),
            )
            # Publish asset A bound explicitly to planned item_a.source_revision_id.
            asset_a = writes.link_asset(
                occ_id,
                AssetRecord(
                    sha256="a" * 64,
                    md5="1" * 32,
                    phash=None,
                    byte_size=10,
                    storage_kind="managed",
                    storage_path=None,
                    verification_method="acquisition",
                    verified_at="2026-12-02T00:00:01Z",
                ),
                relationship="downloaded",
                media_occurrence_revision_id=item_a.source_revision_id,
                variant_key="primary",
                declared_md5=item_a.declared_md5,
            )
            # Derivative sample must be classified as 'derivative', never 'hash_mismatch'.
            writes.link_asset(
                occ_id,
                AssetRecord(
                    sha256="d" * 64,
                    md5="9" * 32,
                    phash=None,
                    byte_size=5,
                    storage_kind="managed",
                    storage_path=None,
                    verification_method="acquisition",
                    verified_at="2026-12-02T00:00:02Z",
                ),
                relationship="sample",
                variant_key="sample",
            )

        # Asset A must be linked to rev A with matches_declared, NOT rev B.
        rev_row = db.connection.execute(
            """SELECT media_occurrence_revision_id, match_status
                 FROM occurrence_asset_revisions
                WHERE media_occurrence_id = ? AND asset_id = ?""",
            (occ_id, asset_a),
        ).fetchone()
        assert (int(rev_row[0]), str(rev_row[1])) == (item_a.source_revision_id, "matches_declared")

        # Planning revision B MUST NOT treat asset A as already acquired.
        plan_b = plan_acquisition(db, [AcquisitionSelection(occ_id, "primary")], max_items=1)
        assert plan_b.items[0].eligibility == "eligible"
        assert plan_b.items[0].satisfied_asset_id is None

        # A -> B -> A: reverting back to A reuses asset A cleanly.
        with db.transaction():
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://s.sankakucomplex.com/data/a.jpg?e=300&m=sig3",
                    declared_md5="1" * 32,
                    observed_at="2026-12-03T00:00:00Z",
                ),
            )
        plan_a2 = plan_acquisition(db, [AcquisitionSelection(occ_id, "primary")], max_items=1)
        assert plan_a2.items[0].eligibility == "already_satisfied"
        assert plan_a2.items[0].satisfied_asset_id == asset_a


def test_work_graph_ignores_obsolete_historical_assets_and_handles_legacy(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        writes = CatalogWrites(db)
        with db.transaction():
            # Post 1 starts at md5=1*32, gets verified asset A, then provider replaces with 2*32.
            p1, occ1 = _seed_occ(writer, native_id="p1", md5="1" * 32)
            rev_a = int(
                db.connection.execute(
                    """SELECT media_occurrence_revision_id
                         FROM media_occurrence_revision_observations
                        WHERE media_occurrence_id = ?""",
                    (occ1,),
                ).fetchone()[0]
            )
            writes.link_asset(
                occ1,
                AssetRecord(
                    sha256="a" * 64,
                    md5="1" * 32,
                    phash=None,
                    byte_size=10,
                    storage_kind="managed",
                    storage_path=None,
                    verification_method="acquisition",
                    verified_at="2026-12-01T00:00:01Z",
                ),
                relationship="downloaded",
                media_occurrence_revision_id=rev_a,
            )
            writer.upsert_media(
                p1,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://s.sankakucomplex.com/data/b.jpg",
                    declared_md5="2" * 32,
                    observed_at="2026-12-02T00:00:00Z",
                ),
            )
            # Post 2 carries the obsolete hash 1*32.
            p2, _ = _seed_occ(
                writer, platform="danbooru", native_id="p2", url="https://x/2.jpg", md5="1" * 32
            )
            # Post 3 & Post 4: legacy assets with NO occurrence_asset_revisions rows.
            p3, occ3 = _seed_occ(
                writer, platform="danbooru", native_id="p3", url="https://x/3.jpg", md5="3" * 32
            )
            p4, occ4 = _seed_occ(
                writer, platform="e621", native_id="p4", url="https://x/4.jpg", md5="3" * 32
            )
            aid3 = int(
                db.connection.execute(
                    """INSERT INTO assets (
                           verified_sha256, verified_md5, byte_size, storage_kind,
                           verification_method, verified_at
                       ) VALUES (?, ?, 10, 'managed', 'legacy', '2026-12-01T00:00:00Z')""",
                    ("3" * 64, "3" * 32),
                ).lastrowid
                or 0
            )
            db.connection.execute(
                """INSERT INTO occurrence_assets (
                       media_occurrence_id, asset_id, relationship, verification_source
                   ) VALUES (?, ?, 'downloaded', 'legacy'), (?, ?, 'downloaded', 'legacy')""",
                (occ3, aid3, occ4, aid3),
            )

        idx = WorkComponentIndex(db.connection)
        c1 = idx.component_for_post(p1)
        c2 = idx.component_for_post(p2)
        c3 = idx.component_for_post(p3)
        c4 = idx.component_for_post(p4)
        assert c1 is not None and c2 is not None
        # Replaced p1 (now 2*32) must NOT stay joined to p2 (1*32) via obsolete asset A!
        assert c1.key != c2.key
        # Legacy matching assets on p3 and p4 MUST still join cleanly.
        assert c3 is not None and c4 is not None and c3.key == c4.key


def test_subject_workflow_never_mutates_other_identities(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        with db.transaction():
            a1 = writer.upsert_account(
                AccountRecord("x", "101", "2026-12-01T00:00:00Z", handle="a1")
            ).id
            a2 = writer.upsert_account(
                AccountRecord("pixiv", "201", "2026-12-01T00:00:00Z", handle="a2")
            ).id
            b1 = writer.upsert_account(
                AccountRecord("x", "102", "2026-12-01T00:00:00Z", handle="b1")
            ).id
            b2 = writer.upsert_account(
                AccountRecord("pixiv", "202", "2026-12-01T00:00:00Z", handle="b2")
            ).id
            id_a = int(
                db.connection.execute(
                    "INSERT INTO identities (created_at) VALUES ('2026-12-01T00:00:00Z')"
                ).lastrowid
                or 0
            )
            db.connection.execute(
                "INSERT INTO identity_accounts (identity_id, account_id, added_at) "
                "VALUES (?, ?, '2026-12-01T00:00:00Z')",
                (id_a, a1),
            )
            db.connection.execute(
                """INSERT INTO account_match_candidates (
                       candidate_key, subject_account_id, target_account_id,
                       relation_kind, current_state, score, score_version,
                       score_components_json, created_at, updated_at
                   ) VALUES
                   (?, ?, ?, 'same_identity', 'pending', 70, 'v1', '{}',
                    '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z'),
                   (?, ?, ?, 'same_identity', 'pending', 70, 'v1', '{}',
                    '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
                ("a" * 64, a1, a2, "b" * 64, b1, b2),
            )
        summary = run_subject_workflow(db, f"account:{a1}", apply_resolve=True)
        assert summary.status == "complete"
        apply_step = next(s for s in summary.steps if s.step == "resolve_apply")
        assert apply_step.refs["scope"] == f"identity:{id_a}"
        # Unrelated candidate k-b must stay completely untouched!
        kb_state = db.connection.execute(
            "SELECT current_state FROM account_match_candidates WHERE candidate_key = ?",
            ("b" * 64,),
        ).fetchone()[0]
        assert kb_state == "pending"
