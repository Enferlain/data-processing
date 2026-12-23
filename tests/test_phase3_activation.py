"""Tests for Phase 3 activation, ongoing consistency, R10, undo/split, url_kind, and dossier."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_catalog.cli import main
from media_catalog.database import CatalogDatabase
from media_catalog.discovery.review import MatchReviewService
from media_catalog.persistence.metadata import (
    backfill_attribution_url_kinds,
    classify_attribution_url,
)
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.projections.dossier import build_artist_dossier
from media_catalog.records import (
    AssetRecord,
    AttributionRecord,
    MediaOccurrenceRecord,
    PostRecord,
)
from media_catalog.relationships.materialize import ensure_work_anchor
from media_catalog.relationships.seed import sync_parent_relation, sync_same_bytes_for_asset
from media_catalog.resolution.policy import R10_OFFICIAL_ACCOUNT_LINK, evaluate_r10_account
from media_catalog.resolution.report import resolution_state_report, run_resolution

NOW = "2026-12-23T10:00:00Z"


def _fresh_catalog(path: Path) -> Path:
    with CatalogDatabase(path):
        pass
    return path


def test_ongoing_works_anchoring_on_upsert_media(tmp_path: Path) -> None:
    path = _fresh_catalog(tmp_path / "works.sqlite3")
    with CatalogDatabase(path) as db, db.transaction():
        writer = CatalogWriter(db)
        post = writer.upsert_post(
            PostRecord(
                platform="danbooru",
                native_id="p-1",
                observed_at=NOW,
                canonical_url="https://danbooru.donmai.us/posts/1",
            )
        )
        occ1 = writer.upsert_media(
            post.id,
            MediaOccurrenceRecord(
                source_key="img:0",
                index=0,
                media_type="image/png",
                remote_url="https://cdn.donmai.us/1.png",
                observed_at=NOW,
            ),
        )
        assert (
            db.connection.execute(
                "SELECT COUNT(*) FROM works WHERE origin_post_id = ?", (post.id,)
            ).fetchone()[0]
            == 1
        )
        occ2 = writer.upsert_media(
            post.id,
            MediaOccurrenceRecord(
                source_key="img:1",
                index=1,
                media_type="image/png",
                remote_url="https://cdn.donmai.us/2.png",
                observed_at=NOW,
            ),
        )
        linked = db.connection.execute(
            """SELECT media_occurrence_id FROM work_representations wr
                 JOIN works w ON w.work_id = wr.work_id
                WHERE w.origin_post_id = ?
                ORDER BY media_occurrence_id""",
            (post.id,),
        ).fetchall()
        assert [int(r[0]) for r in linked] == [occ1.id, occ2.id]

        # ensure_work_anchor also links occurrences inserted directly after anchor creation.
        db.connection.execute(
            """INSERT INTO media_occurrences (
                   post_id, source_key, media_index, media_type, availability, observed_at
               ) VALUES (?, 'img:2', 2, 'image/png', 'available', ?)""",
            (post.id, NOW),
        )
        work_id = ensure_work_anchor(writer, db.connection, post.id, NOW)
        assert work_id is not None
        assert (
            db.connection.execute(
                "SELECT COUNT(*) FROM work_representations WHERE work_id = ?", (work_id,)
            ).fetchone()[0]
            == 3
        )


def test_incremental_same_bytes_parent_and_confirmed_post_relationships(tmp_path: Path) -> None:
    path = _fresh_catalog(tmp_path / "rels.sqlite3")
    with CatalogDatabase(path) as db, db.transaction():
        writer = CatalogWriter(db)
        p1 = writer.upsert_post(PostRecord(platform="danbooru", native_id="1", observed_at=NOW))
        p2 = writer.upsert_post(PostRecord(platform="e621", native_id="2", observed_at=NOW))
        o1 = writer.upsert_media(
            p1.id,
            MediaOccurrenceRecord(
                source_key="m:0",
                index=0,
                media_type="image/png",
                remote_url="https://a/1.png",
                observed_at=NOW,
            ),
        )
        o2 = writer.upsert_media(
            p2.id,
            MediaOccurrenceRecord(
                source_key="m:0",
                index=0,
                media_type="image/png",
                remote_url="https://b/2.png",
                observed_at=NOW,
            ),
        )
        asset = AssetRecord(
            sha256="a" * 64,
            md5="b" * 32,
            phash=None,
            byte_size=123,
            storage_kind="managed",
            storage_path=None,
            verified_at=NOW,
            verification_method="acquisition",
            detected_mime_type="image/png",
            detected_width=10,
            detected_height=10,
            detected_frame_count=1,
        )
        aid = writer.link_asset(o1.id, asset, relationship="downloaded")
        assert sync_same_bytes_for_asset(writer, db.connection, aid, NOW) == 0
        writer.link_asset(o2.id, asset, relationship="downloaded")
        assert sync_same_bytes_for_asset(writer, db.connection, aid, NOW) == 1
        assert sync_same_bytes_for_asset(writer, db.connection, aid, NOW) == 0

        assert sync_parent_relation(writer, p1.id, p2.id, NOW) == "inserted"
        assert sync_parent_relation(writer, p1.id, p2.id, NOW) == "existing"

        cand_id = int(
            db.connection.execute(
                """INSERT INTO post_match_candidates (
                       candidate_key, subject_post_id, target_post_id, relation_kind,
                       current_state, score, score_version, score_components_json,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, 'same_work', 'pending', 0.9, 'v1', '{}', ?, ?)""",
                ("c" * 64, p1.id, p2.id, NOW, NOW),
            ).lastrowid
        )
    with CatalogDatabase(path) as db:
        MatchReviewService(db).review(f"post:{cand_id}", "confirmed", note="same work")
        kinds = {
            str(r[0]) for r in db.connection.execute("SELECT relation_kind FROM relationships")
        }
        assert {"same_bytes", "parent_of", "same_work"}.issubset(kinds)


def test_r10_account_resolution_and_identity_split_undo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _fresh_catalog(tmp_path / "acct.sqlite3")
    with CatalogDatabase(path) as db, db.transaction():
        conn = db.connection
        px = int(
            conn.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
            ).fetchone()[0]
        )
        xp = int(
            conn.execute("SELECT platform_id FROM platforms WHERE platform_key = 'x'").fetchone()[0]
        )
        a1 = int(
            conn.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (?, 'px1', 'available', ?, ?)""",
                (px, NOW, NOW),
            ).lastrowid
        )
        a2 = int(
            conn.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (?, 'x2', 'available', ?, ?)""",
                (xp, NOW, NOW),
            ).lastrowid
        )
        run_id = int(
            conn.execute(
                """INSERT INTO discovery_runs (
                       extractor_version, canonicalizer_version, recognizer_version,
                       scoring_version, started_at, status
                   ) VALUES ('e1', 'c1', 'r1', 's1', ?, 'complete')""",
                (NOW,),
            ).lastrowid
        )
        link_id = int(
            conn.execute(
                """INSERT INTO external_links (
                       canonical_url, canonicalization_version, resolution_state
                   ) VALUES ('https://x.com/artist2', 'c1', 'recognized')"""
            ).lastrowid
        )
        lo_id = int(
            conn.execute(
                """INSERT INTO link_observations (
                       external_link_id, discovery_run_id, subject_kind, subject_account_id,
                       source_context, original_url, observed_at, extractor_version,
                       occurrence_digest
                   ) VALUES (?, ?, 'account', ?, 'account.website',
                             'https://x.com/artist2', ?, 'e1', ?)""",
                (link_id, run_id, a1, NOW, "2" * 64),
            ).lastrowid
        )
        ev_id = int(
            conn.execute(
                """INSERT INTO match_evidence (
                       evidence_digest, evidence_kind, stance, direction, strength,
                       detector, detector_version, link_observation_id,
                       explanation, components_json, observed_at
                   ) VALUES (?, 'official_link', 'supports', 'subject_to_target', 'strong',
                             'link-discovery', 'v1', ?, 'official', '{}', ?)""",
                ("d" * 64, lo_id, NOW),
            ).lastrowid
        )
        cand_id = int(
            conn.execute(
                """INSERT INTO account_match_candidates (
                       candidate_key, subject_account_id, target_account_id, relation_kind,
                       current_state, score, score_version, score_components_json,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, 'same_identity', 'pending', 0.95, 'v1', '{}', ?, ?)""",
                ("e" * 64, a1, a2, NOW, NOW),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO account_candidate_evidence "
            "(account_candidate_id, evidence_id) VALUES (?, ?)",
            (cand_id, ev_id),
        )

    with CatalogDatabase(path) as db:
        outcome = evaluate_r10_account(db.connection, cand_id)
        assert outcome.accepted is True
        assert outcome.rule_id == R10_OFFICIAL_ACCOUNT_LINK

        dry = run_resolution(db, apply=False)
        assert dry["account_candidates"]["would_confirm"] == 1
        assert dry["account_candidates"]["applied_confirms"] == 0

        applied = run_resolution(db, apply=True, auto_apply=True)
        assert applied["account_candidates"]["applied_confirms"] == 1
        ident_id = int(
            db.connection.execute(
                "SELECT identity_id FROM identity_accounts WHERE account_id = ?", (a1,)
            ).fetchone()[0]
        )
        assert (
            db.connection.execute(
                "SELECT identity_id FROM identity_accounts WHERE account_id = ?", (a2,)
            ).fetchone()[0]
            == ident_id
        )
        prov = db.connection.execute(
            """SELECT decision_author, rule_id FROM decision_provenance
                WHERE ledger = 'account_candidate_decisions'"""
        ).fetchone()
        assert (prov["decision_author"], prov["rule_id"]) == ("policy", R10_OFFICIAL_ACCOUNT_LINK)

    main(["identity", "show", str(path), str(ident_id), "--json"])
    shown = json.loads(capsys.readouterr().out)
    assert len(shown["accounts"]) == 2

    main(
        [
            "identity",
            "split",
            str(path),
            str(ident_id),
            "--detach-account",
            str(a2),
            "--note",
            "wrong merge",
            "--json",
        ]
    )
    split_out = json.loads(capsys.readouterr().out)
    assert split_out["reversed_count"] == 1
    with CatalogDatabase(path) as db:
        assert db.connection.execute("SELECT COUNT(*) FROM identity_accounts").fetchone()[0] == 0
        res = MatchReviewService(db).review(f"account:{cand_id}", "confirmed", note="recheck")
        assert res["identity_id"] is not None
        dec_id = int(res["decision_id"])

    main(
        [
            "identity",
            "undo",
            str(path),
            "--ledger",
            "account_candidate_decisions",
            "--decision-id",
            str(dec_id),
            "--note",
            "revert confirm",
            "--json",
        ]
    )
    undo_out = json.loads(capsys.readouterr().out)
    assert undo_out["decision"] == "pending"


def test_attribution_url_kind_classification_and_backfill(tmp_path: Path) -> None:
    assert classify_attribution_url("https://x.com/artist") == "social"
    assert classify_attribution_url("https://www.pixiv.net/users/1") == "portfolio"
    assert classify_attribution_url("https://skeb.jp/@artist") == "store_support"
    assert classify_attribution_url("https://youtube.com/@artist") == "streaming"
    assert classify_attribution_url("https://artist.carrd.co/") == "blog"
    assert classify_attribution_url("https://example.org/") == "website"
    assert classify_attribution_url("https://www.lofter.com/a") == "portfolio"
    assert classify_attribution_url("https://x.com./u") == "social"
    assert classify_attribution_url("pixiv.net/users/1") == "portfolio"
    assert classify_attribution_url("not-a-url") == "unknown"

    path = _fresh_catalog(tmp_path / "urls.sqlite3")
    with CatalogDatabase(path) as db, db.transaction():
        writer = CatalogWriter(db)
        ent = writer.upsert_attribution(
            AttributionRecord(
                platform="danbooru",
                native_id="a1",
                adapter_version="v1",
                observed_at=NOW,
                availability="available",
                primary_name="artist_one",
                urls=("https://x.com/a1",),
                domains=("example.com",),
            )
        )
        kinds = {
            str(r[0]): str(r[1])
            for r in db.connection.execute(
                "SELECT url, url_kind FROM attribution_urls WHERE attribution_entity_id = ?",
                (ent.id,),
            )
        }
        assert kinds["https://x.com/a1"] == "social"
        assert kinds["example.com"] == "domain"

        db.connection.execute(
            """INSERT INTO attribution_urls (attribution_entity_id, url, url_kind, observed_at)
               VALUES (?, 'https://www.pixiv.net/users/99', NULL, ?)""",
            (ent.id, NOW),
        )
    with CatalogDatabase(path) as db:
        rep = backfill_attribution_url_kinds(db)
        assert rep["updated"] == 1
        assert rep["remaining_null"] == 0
        assert (
            db.connection.execute(
                "SELECT url_kind FROM attribution_urls WHERE url LIKE '%pixiv%'"
            ).fetchone()[0]
            == "portfolio"
        )
        state = resolution_state_report(db.connection)
        assert "attribution_identity_conflicts" in state


def test_dossier_surfaces_same_bytes_and_enriched_pools_and_null_url_kind(tmp_path: Path) -> None:
    path = _fresh_catalog(tmp_path / "dossier.sqlite3")
    with CatalogDatabase(path) as db, db.transaction():
        writer = CatalogWriter(db)
        p1 = writer.upsert_post(PostRecord(platform="danbooru", native_id="10", observed_at=NOW))
        p2 = writer.upsert_post(PostRecord(platform="e621", native_id="20", observed_at=NOW))
        o1 = writer.upsert_media(
            p1.id,
            MediaOccurrenceRecord(
                source_key="m:0",
                index=0,
                media_type="image/png",
                remote_url="https://a/10.png",
                observed_at=NOW,
            ),
        )
        o2 = writer.upsert_media(
            p2.id,
            MediaOccurrenceRecord(
                source_key="m:0",
                index=0,
                media_type="image/png",
                remote_url="https://b/20.png",
                observed_at=NOW,
            ),
        )
        asset = AssetRecord(
            sha256="f" * 64,
            md5="1" * 32,
            phash=None,
            byte_size=50,
            storage_kind="managed",
            storage_path=None,
            verified_at=NOW,
            verification_method="acquisition",
            detected_mime_type="image/png",
            detected_width=8,
            detected_height=8,
            detected_frame_count=1,
        )
        aid = writer.link_asset(o1.id, asset, relationship="downloaded")
        writer.link_asset(o2.id, asset, relationship="downloaded")
        sync_same_bytes_for_asset(writer, db.connection, aid, NOW)
        writer.add_relation(p1.id, p2.id, "quote")

        ent = writer.upsert_attribution(
            AttributionRecord(
                platform="danbooru",
                native_id="art10",
                adapter_version="v1",
                observed_at=NOW,
                availability="available",
                primary_name="art10",
            )
        )
        danbooru_pid = int(
            db.connection.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
            ).fetchone()[0]
        )
        tag_id = int(
            db.connection.execute(
                """INSERT INTO tags (
                       platform_id, category, name, normalization_version
                   ) VALUES (?, 'artist', 'art10', 'danbooru-v1')""",
                (danbooru_pid,),
            ).lastrowid
        )
        db.connection.execute(
            """INSERT INTO attribution_tag_links (
                   attribution_entity_id, tag_id, observed_at, link_basis
               ) VALUES (?, ?, ?, 'name_inferred')""",
            (ent.id, tag_id, NOW),
        )
        db.connection.execute(
            """INSERT INTO attribution_urls (attribution_entity_id, url, url_kind, observed_at)
               VALUES (?, 'https://example.com/u', NULL, ?)""",
            (ent.id, NOW),
        )
        db.connection.execute(
            "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, ?)",
            (p1.id, tag_id, NOW, NOW),
        )
        db.connection.execute(
            """INSERT INTO post_pool_observations (
                   post_id, pool_native_id, observation_digest, observed_at
               ) VALUES (?, 'pool-7', ?, ?)""",
            (p1.id, "9" * 64, NOW),
        )

    with CatalogDatabase(path) as db:
        dossier = build_artist_dossier(db.connection, f"attribution:{ent.id}")
        related = dossier["related_works"]
        assert any(
            r["relation_kind"] == "same_bytes" for r in related["work_relationships"]["shown"]
        )
        assert any(r["relation_type"] == "quote" for r in related["parent_relations"]["shown"])
        assert related["pools"]["shown"][0]["platform"] == "danbooru"
        assert related["pools"]["shown"][0]["pool_native_id"] == "pool-7"
        assert related["pools"]["shown"][0]["member_count"] is None
        assert dossier["presences"]["artist_record_urls"]["shown"][0]["url_kind"] is None


def test_r10_abstains_on_contradicting_evidence_and_gates_digest(tmp_path: Path) -> None:
    path = _fresh_catalog(tmp_path / "r10_guard.sqlite3")
    with CatalogDatabase(path) as db, db.transaction():
        conn = db.connection
        px = int(
            conn.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
            ).fetchone()[0]
        )
        xp = int(
            conn.execute("SELECT platform_id FROM platforms WHERE platform_key = 'x'").fetchone()[0]
        )
        a1 = int(
            conn.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (?, 'px10', 'available', ?, ?)""",
                (px, NOW, NOW),
            ).lastrowid
        )
        a2 = int(
            conn.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (?, 'x20', 'available', ?, ?)""",
                (xp, NOW, NOW),
            ).lastrowid
        )
        sup_ev = int(
            conn.execute(
                """INSERT INTO match_evidence (
                       evidence_digest, evidence_kind, stance, direction, strength,
                       detector, detector_version, explanation, components_json, observed_at
                   ) VALUES (?, 'official_link', 'supports', 'subject_to_target', 'strong',
                             'link-discovery', 'v1', 'ok', '{}', ?)""",
                ("1" * 64, NOW),
            ).lastrowid
        )
        con_ev = int(
            conn.execute(
                """INSERT INTO match_evidence (
                       evidence_digest, evidence_kind, stance, direction, strength,
                       detector, detector_version, explanation, components_json, observed_at
                   ) VALUES (?, 'official_link', 'contradicts', 'subject_to_target', 'strong',
                             'link-discovery', 'v1', 'bad', '{}', ?)""",
                ("2" * 64, NOW),
            ).lastrowid
        )
        cand_id = int(
            conn.execute(
                """INSERT INTO account_match_candidates (
                       candidate_key, subject_account_id, target_account_id, relation_kind,
                       current_state, score, score_version, score_components_json,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, 'same_identity', 'pending', 0.9, 'v1', '{}', ?, ?)""",
                ("3" * 64, a1, a2, NOW, NOW),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO account_candidate_evidence (account_candidate_id, evidence_id) "
            "VALUES (?, ?), (?, ?)",
            (cand_id, sup_ev, cand_id, con_ev),
        )
    with CatalogDatabase(path) as db:
        outcome = evaluate_r10_account(db.connection, cand_id)
        assert outcome.accepted is False
        assert "contradicting" in outcome.reason
        dry = run_resolution(db, apply=False)
        assert dry["account_candidates"]["would_confirm"] == 0
        with pytest.raises(ValueError, match="does not match"):
            run_resolution(db, apply=True, acknowledge_dry_run="0" * 16)


def test_undo_rejects_superseded_or_non_confirmed_decision(tmp_path: Path) -> None:
    path = _fresh_catalog(tmp_path / "undo_guard.sqlite3")
    with CatalogDatabase(path) as db, db.transaction():
        conn = db.connection
        px = int(
            conn.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
            ).fetchone()[0]
        )
        xp = int(
            conn.execute("SELECT platform_id FROM platforms WHERE platform_key = 'x'").fetchone()[0]
        )
        a1 = int(
            conn.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (?, 'px11', 'available', ?, ?)""",
                (px, NOW, NOW),
            ).lastrowid
        )
        a2 = int(
            conn.execute(
                """INSERT INTO accounts (
                       platform_id, native_account_id, availability, first_seen_at, last_seen_at
                   ) VALUES (?, 'x21', 'available', ?, ?)""",
                (xp, NOW, NOW),
            ).lastrowid
        )
        cand_id = int(
            conn.execute(
                """INSERT INTO account_match_candidates (
                       candidate_key, subject_account_id, target_account_id, relation_kind,
                       current_state, score, score_version, score_components_json,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, 'same_identity', 'pending', 0.9, 'v1', '{}', ?, ?)""",
                ("4" * 64, a1, a2, NOW, NOW),
            ).lastrowid
        )
    with CatalogDatabase(path) as db:
        svc = MatchReviewService(db)
        first = svc.review(f"account:{cand_id}", "confirmed", note="first")
        svc.review(f"account:{cand_id}", "rejected", note="second")
        with pytest.raises(ValueError, match="superseded"):
            svc.undo_decision(
                "account_candidate_decisions", int(first["decision_id"]), note="too late"
            )
        with pytest.raises(ValueError, match="only supports --state pending"):
            svc.undo_decision("handle_binding_decisions", 1, new_state="rejected", note="bad state")
