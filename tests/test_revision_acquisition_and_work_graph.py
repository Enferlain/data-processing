"""Regression tests for revision-aware acquisition, work graph, and scoped subject workflow."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_catalog.acquisition.planning import (
    AcquisitionSelection,
    check_planned_item_current,
    plan_acquisition,
)
from media_catalog.database import CatalogDatabase
from media_catalog.labeling.queue import AUTO_IDENTICAL_NOTE, autoconfirm_identical_md5_pairs
from media_catalog.persistence.catalog import CatalogWrites
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    AccountRecord,
    AssetRecord,
    MediaOccurrenceRecord,
    PostRecord,
)
from media_catalog.relationships.seed import seed_relationships, sync_same_bytes_for_asset
from media_catalog.resolution.report import run_resolution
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
        # Unacknowledged apply_resolve=True must fail closed, matching resolve run --apply.
        with pytest.raises(ValueError, match="acknowledge-dry-run"):
            run_subject_workflow(db, f"account:{a1}", apply_resolve=True)

        summary = run_subject_workflow(db, f"account:{a1}", auto_apply=True)
        assert summary.status == "complete"
        apply_step = next(s for s in summary.steps if s.step == "resolve_apply")
        assert apply_step.refs["scope"] == f"identity:{id_a}"
        # Unrelated candidate k-b must stay completely untouched!
        kb_state = db.connection.execute(
            "SELECT current_state FROM account_match_candidates WHERE candidate_key = ?",
            ("b" * 64,),
        ).fetchone()[0]
        assert kb_state == "pending"


def _seed_r1_attribution_candidate(
    db: CatalogDatabase,
    writer: CatalogWriter,
    *,
    tag_name: str,
    native_account_id: str,
    handle: str,
    candidate_key: str,
) -> tuple[int, int, int]:
    """Create an identity-anchored attribution entity with an R1-confirmable candidate."""
    now = "2026-12-01T00:00:00Z"
    platform_id = int(
        db.connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
        ).fetchone()[0]
    )
    entity_id = int(
        db.connection.execute(
            """INSERT INTO attribution_entities (
                   platform_id, provider_attribution_id, adapter_version,
                   first_seen_at, last_seen_at
               ) VALUES (?, ?, 'test-v1', ?, ?)""",
            (platform_id, tag_name, now, now),
        ).lastrowid
        or 0
    )
    db.connection.execute(
        """INSERT INTO attribution_names (
               attribution_entity_id, name, name_kind, observed_at
           ) VALUES (?, ?, 'primary', ?)""",
        (entity_id, tag_name, now),
    )
    acct_id = writer.upsert_account(
        AccountRecord("x", native_account_id, now, handle=handle, display_name=tag_name)
    ).id
    identity_id = int(
        db.connection.execute("INSERT INTO identities (created_at) VALUES (?)", (now,)).lastrowid
        or 0
    )
    db.connection.execute(
        "INSERT INTO identity_attribution_entities (identity_id, attribution_entity_id, added_at) "
        "VALUES (?, ?, ?)",
        (identity_id, entity_id, now),
    )
    cid = int(
        db.connection.execute(
            """INSERT INTO attribution_match_candidates (
                   candidate_key, subject_attribution_id, target_account_id,
                   relation_kind, current_state, score, score_version,
                   score_components_json, created_at, updated_at
               ) VALUES (?, ?, ?, 'same_identity', 'pending', 70, 'v1', '{}', ?, ?)""",
            (candidate_key, entity_id, acct_id, now, now),
        ).lastrowid
        or 0
    )
    ev_id = writer.insert_relationship_evidence_row(
        evidence_kind="official_link",
        direction="subject_to_target",
        strength="strong",
        detector="test-link",
        detector_version="v1",
        observed_at=now,
        explanation="declared official profile link",
        components={"candidate_key": candidate_key},
    )
    db.connection.execute(
        "INSERT INTO attribution_candidate_evidence (attribution_candidate_id, evidence_id) "
        "VALUES (?, ?)",
        (cid, ev_id),
    )
    return identity_id, acct_id, cid


def test_subject_workflow_runs_full_policy_scoped_to_identity(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        with db.transaction():
            id_a, acct_a, cid_a = _seed_r1_attribution_candidate(
                db,
                writer,
                tag_name="alpha_artist",
                native_account_id="1001",
                handle="alpha_artist",
                candidate_key="1" * 64,
            )
            id_b, _acct_b, cid_b = _seed_r1_attribution_candidate(
                db,
                writer,
                tag_name="beta_artist",
                native_account_id="1002",
                handle="beta_artist",
                candidate_key="2" * 64,
            )
            # Attach acct_a to id_a so `workflow subject account:<acct_a>` resolves id_a.
            db.connection.execute(
                "INSERT INTO identity_accounts (identity_id, account_id, added_at) "
                "VALUES (?, ?, '2026-12-01T00:00:00Z')",
                (id_a, acct_a),
            )
        # Dry-run scoped to id_a must see only cid_a and never touch cid_b.
        dry = run_resolution(db, apply=False, identity_id=id_a)
        assert dry["scope"] == f"identity:{id_a}"
        assert dry["pending_total"] == 1
        assert dry["would_confirm"] == 1
        assert id_a != id_b

        summary = run_subject_workflow(
            db,
            f"account:{acct_a}",
            apply_resolve=True,
            acknowledge_dry_run=str(dry["report_digest"]),
        )
        assert summary.status == "complete"
        apply_step = next(s for s in summary.steps if s.step == "resolve_apply")
        assert apply_step.counts["evaluated_attribution_candidates"] == 1
        assert apply_step.counts["applied_confirms"] == 1
        assert apply_step.refs["applied_attribution_candidate_ids"] == [cid_a]

        states = dict(
            db.connection.execute(
                "SELECT attribution_candidate_id, current_state FROM attribution_match_candidates"
            ).fetchall()
        )
        assert states[cid_a] == "confirmed"
        assert states[cid_b] == "pending"


def test_same_bytes_and_auto_pair_labels_respect_a_b_a_replacement(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as db:
        writer = CatalogWriter(db)
        writes = CatalogWrites(db)
        md5_a = "1" * 32
        md5_b = "2" * 32
        with db.transaction():
            # Ensure p2 (danbooru) has post_id > p1 (sankaku), while occ_p2 has SMALLER id than
            # occ_p1? Insert p1 first, p2 second, then occ_p2 first, occ_p1 second!
            p1 = writer.upsert_post(
                PostRecord(platform="sankaku", native_id="s1", observed_at="2026-12-01T00:00:00Z")
            ).id
            p2 = writer.upsert_post(
                PostRecord(platform="danbooru", native_id="d1", observed_at="2026-12-01T00:00:00Z")
            ).id
            p3 = writer.upsert_post(
                PostRecord(platform="e621", native_id="e1", observed_at="2026-12-01T00:00:00Z")
            ).id
            occ2 = writer.upsert_media(
                p2,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://x/2.jpg",
                    declared_md5=md5_a.upper(),
                    observed_at="2026-12-01T00:00:00Z",
                ),
            ).id
            occ1 = writer.upsert_media(
                p1,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://s.sankakucomplex.com/data/a.jpg",
                    declared_md5=md5_a,
                    observed_at="2026-12-01T00:00:00Z",
                ),
            ).id
            # Manual verdict post (p4, different md5) stays linked even after p1 replaces bytes.
            p4 = writer.upsert_post(
                PostRecord(platform="pixiv", native_id="px1", observed_at="2026-12-01T00:00:00Z")
            ).id
            writer.upsert_media(
                p4,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://x/4.jpg",
                    declared_md5="3" * 32,
                    observed_at="2026-12-01T00:00:00Z",
                ),
            )
            # Derivative link on occ3 sharing the same asset bytes MUST NOT emit same_bytes.
            occ3 = writer.upsert_media(
                p3,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://x/3.jpg",
                    declared_md5=md5_a,
                    observed_at="2026-12-01T00:00:00Z",
                ),
            ).id
            # Empty md5 (legacy dirty row) & unavailable occurrence must never trigger auto labels.
            p_empty = writer.upsert_post(
                PostRecord(platform="gelbooru", native_id="g1", observed_at="2026-12-01T00:00:00Z")
            ).id
            db.connection.execute(
                """INSERT INTO media_occurrences (
                       post_id, source_key, media_index, media_type, role,
                       declared_md5, availability, observed_at
                   ) VALUES (?, 'original', 0, 'image', 'original', '', 'available',
                             '2026-12-01T00:00:00Z')""",
                (p_empty,),
            )
            assert occ2 < occ1 and p1 < p2
            # Verify asset A on both p1 and p2 while both are at rev A.
            asset_rec = AssetRecord(
                sha256="a" * 64,
                md5=md5_a,
                phash=None,
                byte_size=10,
                storage_kind="managed",
                storage_path=None,
                verification_method="acquisition",
                verified_at="2026-12-01T00:00:01Z",
            )
            rev1_a = int(
                db.connection.execute(
                    "SELECT media_occurrence_revision_id "
                    "FROM media_occurrence_revision_observations "
                    "WHERE media_occurrence_id = ?",
                    (occ1,),
                ).fetchone()[0]
            )
            rev2_a = int(
                db.connection.execute(
                    "SELECT media_occurrence_revision_id "
                    "FROM media_occurrence_revision_observations "
                    "WHERE media_occurrence_id = ?",
                    (occ2,),
                ).fetchone()[0]
            )
            aid = writes.link_asset(
                occ1, asset_rec, relationship="downloaded", media_occurrence_revision_id=rev1_a
            )
            writes.link_asset(
                occ2, asset_rec, relationship="downloaded", media_occurrence_revision_id=rev2_a
            )
            # Derivative link on occ3 sharing the same asset bytes MUST NOT emit same_bytes.
            writes.link_asset(occ3, asset_rec, relationship="sample", variant_key="sample")
            inserted = sync_same_bytes_for_asset(
                writer, db.connection, aid, "2026-12-01T00:00:02Z", occurrence_id=occ1
            )
            assert inserted == 1
            # Insert a manual human verdict (p1, p4) — must survive replacement.
            db.connection.execute(
                """INSERT INTO pair_labels (
                       post_a_id, post_b_id, queue_signal, verdict, relation_note, labeled_at
                   ) VALUES (?, ?, 'identical_md5', 'same', 'human verified',
                             '2026-12-01T00:00:02Z')""",
                (min(p1, p4), max(p1, p4)),
            )

        # Auto-confirm must succeed despite occ2 < occ1 and uppercase/lowercase md5!
        auto_count = autoconfirm_identical_md5_pairs(db.connection)
        assert auto_count == 3  # (p1, p2), (p1, p3), (p2, p3); p4 has md5_c
        note_12 = db.connection.execute(
            "SELECT relation_note FROM pair_labels WHERE post_a_id = ? AND post_b_id = ?",
            (p1, p2),
        ).fetchone()[0]
        assert note_12 == AUTO_IDENTICAL_NOTE

        # Initially p1, p2, p3 share a component.
        idx0 = WorkComponentIndex(db.connection)
        assert idx0.component_for_post(p1).key == idx0.component_for_post(p2).key  # type: ignore[union-attr]

        # Replace p1 from A -> B.
        with db.transaction():
            writer.upsert_media(
                p1,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://s.sankakucomplex.com/data/b.jpg",
                    declared_md5=md5_b,
                    observed_at="2026-12-02T00:00:00Z",
                ),
            )
        # Re-seeding or incremental sync MUST NOT create new same_bytes edges for superseded p1.
        with db.transaction():
            assert (
                sync_same_bytes_for_asset(
                    writer, db.connection, aid, "2026-12-02T00:00:01Z", occurrence_id=occ1
                )
                == 0
            )
        seeded = seed_relationships(db, clock=lambda: "2026-12-02T00:00:02Z")
        assert seeded["same_bytes"]["materialized"] == 0

        # Neither the persisted same_bytes edge nor the auto pair_label may glue p1 to p2!
        idx_b = WorkComponentIndex(db.connection)
        c1_b = idx_b.component_for_post(p1)
        c2_b = idx_b.component_for_post(p2)
        c4_b = idx_b.component_for_post(p4)
        assert c1_b is not None and c2_b is not None and c4_b is not None
        assert c1_b.key != c2_b.key
        # Human verdict between p1 and p4 stays unconditionally honored!
        assert c1_b.key == c4_b.key

        # Revert p1 back A -> B -> A: auto label and same_bytes reconnect cleanly!
        with db.transaction():
            writer.upsert_media(
                p1,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://s.sankakucomplex.com/data/a.jpg",
                    declared_md5=md5_a,
                    observed_at="2026-12-03T00:00:00Z",
                ),
            )
        idx_a2 = WorkComponentIndex(db.connection)
        c1_a2 = idx_a2.component_for_post(p1)
        c2_a2 = idx_a2.component_for_post(p2)
        assert c1_a2 is not None and c2_a2 is not None and c1_a2.key == c2_a2.key
