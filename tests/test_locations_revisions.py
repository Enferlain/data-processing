from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from media_catalog.cli import main as cli_main
from media_catalog.database import CatalogDatabase
from media_catalog.locations import (
    backfill_source_revisions,
    link_discovery_file_seeds,
    list_locations,
    list_source_revisions,
    record_location_check,
    verify_local_locations,
)
from media_catalog.persistence.support import (
    strip_volatile_url_params,
    strip_volatile_variants_json,
)
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    AssetRecord,
    MediaOccurrenceRecord,
    OccurrenceSourceRecord,
    PostRecord,
)


def _seed_post_and_occurrence(
    writer: CatalogWriter,
    *,
    platform: str = "danbooru",
    native_id: str = "1001",
    remote_url: str = "https://cdn.donmai.us/original/ab/cd/abcd.jpg",
    declared_md5: str | None = "a" * 32,
    observed_at: str = "2026-12-01T00:00:00Z",
    source_key: str = "original",
) -> tuple[int, int]:
    post = writer.upsert_post(
        PostRecord(
            platform=platform,
            native_id=native_id,
            canonical_url=f"https://example.invalid/posts/{native_id}",
            text="first caption",
            availability="available",
            observed_at=observed_at,
        )
    )
    occ = writer.upsert_media(
        post.id,
        MediaOccurrenceRecord(
            source_key=source_key,
            index=0,
            media_type="image",
            role="original",
            remote_url=remote_url,
            declared_md5=declared_md5,
            observed_at=observed_at,
        ),
    )
    return post.id, occ.id


def test_strip_volatile_params_is_provider_specific_and_handles_bad_urls() -> None:
    sankaku = (
        "https://v.sankakucomplex.com/data/97/8d/978d.jpg"
        "?e=1797454151&expires=1797454151&m=abc&token=secret#frag"
    )
    assert strip_volatile_url_params(sankaku) == "https://v.sankakucomplex.com/data/97/8d/978d.jpg"
    # Unknown hosts preserve query params verbatim (even when platform='sankaku').
    unknown = "https://example.org/item?page=post&m=123&e=2&token=item42&flag&sp=a%20b#frag"
    assert (
        strip_volatile_url_params(unknown, platform="sankaku")
        == "https://example.org/item?page=post&m=123&e=2&token=item42&flag&sp=a%20b"
    )
    # Trailing dot on Sankaku host must still strip signed params.
    sankaku_dot = "https://v.sankakucomplex.com./data/97/8d/978d.jpg?e=1&expires=2&m=x&token=sec"
    assert (
        strip_volatile_url_params(sankaku_dot)
        == "https://v.sankakucomplex.com./data/97/8d/978d.jpg"
    )
    # Explicit AWS v4 presign strips only its signature family.
    aws = "https://cdn.example.org/a.jpg?id=9&X-Amz-Signature=deadbeef&X-Amz-Expires=60"
    assert strip_volatile_url_params(aws) == "https://cdn.example.org/a.jpg?id=9"
    # Explicit CloudFront presign strips its signature family.
    cf = "https://cdn.example.org/a.jpg?v=2&Policy=abc&Signature=def&Key-Pair-Id=K123&Expires=999"
    assert strip_volatile_url_params(cf) == "https://cdn.example.org/a.jpg?v=2"
    # Userinfo stripped even on unknown hosts.
    assert strip_volatile_url_params("http://user:pass@example.com/a?id=1") == (
        "http://example.com/a?id=1"
    )
    assert strip_volatile_url_params("https://[bad") == "[redacted]"
    variants = json.dumps({"variants": [{"role": "original", "url": sankaku}]})
    scrubbed = json.loads(strip_volatile_variants_json(variants) or "{}")
    assert scrubbed["variants"][0]["url"] == "https://v.sankakucomplex.com/data/97/8d/978d.jpg"


def test_schema_57_tables_are_append_only_and_forbid_source_root_on_pickup(
    tmp_path: Path,
) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            post_id, occ_id = _seed_post_and_occurrence(writer)
            source_id = writer.add_occurrence_source(
                OccurrenceSourceRecord(
                    media_occurrence_id=occ_id,
                    managed_root_id=None,
                    source_kind="external",
                    relative_path="request:" + "0" * 64,
                    source_identity="0" * 64,
                    recorded_at="2026-12-01T00:00:00Z",
                )
            )
            record_location_check(
                database.connection,
                media_occurrence_id=occ_id,
                location_kind="local_pickup",
                locator="/mnt/e/grabber/a.jpg",
                check_method="stat",
                status="present",
                checked_at="2026-12-01T00:00:00Z",
            )
            with pytest.raises(sqlite3.IntegrityError):
                database.connection.execute(
                    """INSERT INTO location_checks (
                           media_occurrence_id, managed_root_id, location_kind, locator,
                           check_method, status, checked_at, check_digest
                       ) VALUES (?, 1, 'local_pickup', '/mnt/e/grabber/b.jpg',
                                 'stat', 'present', '2026-12-01T00:00:00Z', ?)""",
                    (occ_id, "b" * 64),
                )

        for table, pk, row_id in (
            ("post_revisions", "post_revision_id", post_id),
            ("post_revision_observations", "post_revision_observation_id", 1),
            ("media_occurrence_revisions", "media_occurrence_revision_id", occ_id),
            (
                "media_occurrence_revision_observations",
                "media_occurrence_revision_observation_id",
                1,
            ),
            ("occurrence_source_revisions", "occurrence_source_revision_id", source_id),
            (
                "occurrence_source_revision_observations",
                "occurrence_source_revision_observation_id",
                1,
            ),
            ("location_checks", "location_check_id", 1),
        ):
            assert row_id >= 1
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                database.connection.execute(f"UPDATE {table} SET {pk} = {pk}")
            with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
                database.connection.execute(f"DELETE FROM {table}")


def test_source_revisions_capture_changes_and_ignore_signed_token_rotation(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as database:
        writer = CatalogWriter(database)
        with database.transaction():
            post_id, occ_id = _seed_post_and_occurrence(
                writer,
                platform="sankaku",
                native_id="s1",
                remote_url=(
                    "https://v.sankakucomplex.com/data/aa/bb/aabb.jpg"
                    "?e=100&expires=100&m=sig1&token=tok1"
                ),
                declared_md5="1" * 32,
                observed_at="2026-12-01T00:00:00Z",
            )
            # Token rotation only -> MUST NOT create a spurious revision.
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url=(
                        "https://v.sankakucomplex.com/data/aa/bb/aabb.jpg"
                        "?e=999&expires=999&m=sig2&token=tok2"
                    ),
                    declared_md5="1" * 32,
                    observed_at="2026-12-02T00:00:00Z",
                ),
            )
            # Provider hash replacement -> captured even though keep-first stays '1'*32.
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url=(
                        "https://v.sankakucomplex.com/data/aa/bb/aabb.jpg"
                        "?e=1234&expires=1234&m=sig3&token=tok3"
                    ),
                    declared_md5="2" * 32,
                    observed_at="2026-12-03T00:00:00Z",
                ),
            )
            # Post edit -> revert back to original (A -> B -> A) must keep 2
            # deduplicated revisions and 3 chronological observations.
            writer.upsert_post(
                PostRecord(
                    platform="sankaku",
                    native_id="s1",
                    canonical_url="https://example.invalid/posts/s1",
                    text="edited caption",
                    availability="available",
                    observed_at="2026-12-03T00:00:00Z",
                )
            )
            writer.upsert_post(
                PostRecord(
                    platform="sankaku",
                    native_id="s1",
                    canonical_url="https://example.invalid/posts/s1",
                    text="first caption",
                    availability="available",
                    observed_at="2026-12-04T00:00:00Z",
                )
            )
            # Source identity update -> captured in occurrence_source_revisions.
            source_id = writer.add_occurrence_source(
                OccurrenceSourceRecord(
                    media_occurrence_id=occ_id,
                    managed_root_id=None,
                    source_kind="external",
                    relative_path="request:" + "c" * 64,
                    source_identity=None,
                    recorded_at="2026-12-01T00:00:00Z",
                )
            )
            writer.add_occurrence_source(
                OccurrenceSourceRecord(
                    media_occurrence_id=occ_id,
                    managed_root_id=None,
                    source_kind="external",
                    relative_path="request:" + "c" * 64,
                    source_identity="c" * 64,
                    recorded_at="2026-12-02T00:00:00Z",
                )
            )

        current_md5 = database.connection.execute(
            "SELECT declared_md5 FROM media_occurrences WHERE media_occurrence_id = ?",
            (occ_id,),
        ).fetchone()[0]
        assert current_md5 == "2" * 32

        # Pre-existing asset matching the first (now historical) declared MD5.
        writer.link_asset(
            occ_id,
            AssetRecord(
                sha256="a" * 64,
                md5="1" * 32,
                phash=None,
                byte_size=10,
                storage_kind="managed",
                storage_path=None,
                verification_method="test",
                verified_at="2026-12-01T00:00:00Z",
            ),
        )
        database.connection.commit()

    occ_payload = list_source_revisions(db_path, kind="occurrence", subject_id=occ_id)
    occ_revs = occ_payload["revisions"]
    assert len(occ_revs) == 2
    assert {r["declared_md5"] for r in occ_revs} == {"1" * 32, "2" * 32}
    assert occ_revs[0]["declared_md5"] == "2" * 32
    assert all("token=" not in (r["remote_url"] or "") for r in occ_revs)
    assert occ_payload["declared_hash_changed"] is True
    assert occ_payload["asset_hash_conflict"] is True
    assert occ_payload["matched_historical_revision"] is True
    assert len(occ_payload["asset_revisions"]) == 1
    assert occ_payload["asset_revisions"][0]["match_status"] == "hash_mismatch"
    assert len(occ_payload["observations"]) == 3

    # Flags MUST stay accurate even when limit=1 truncates the returned window.
    occ_trunc = list_source_revisions(db_path, kind="occurrence", subject_id=occ_id, limit=1)
    assert len(occ_trunc["observations"]) == 1
    assert len(occ_trunc["revisions"]) == 1
    assert occ_trunc["declared_hash_changed"] is True
    assert occ_trunc["asset_hash_conflict"] is True
    assert occ_trunc["matched_historical_revision"] is True

    post_payload = list_source_revisions(db_path, kind="post", subject_id=post_id)
    post_revs = post_payload["revisions"]
    assert len(post_revs) == 2
    assert {r["text_content"] for r in post_revs} == {"first caption", "edited caption"}
    # After A -> B -> A, latest revision by observation time is A ("first caption"), NOT B!
    assert post_revs[0]["text_content"] == "first caption"
    post_obs = post_payload["observations"]
    assert len(post_obs) == 3
    # Chronological A -> B -> A: first and last observation share the same revision_id!
    assert post_obs[0]["post_revision_id"] == post_obs[2]["post_revision_id"]
    assert post_obs[0]["post_revision_id"] != post_obs[1]["post_revision_id"]

    src_payload = list_source_revisions(db_path, kind="source", subject_id=source_id)
    assert len(src_payload["revisions"]) == 2
    assert {r["source_identity"] for r in src_payload["revisions"]} == {None, "c" * 64}
    assert src_payload["revisions"][0]["source_identity"] == "c" * 64
    assert len(src_payload["observations"]) == 2


def test_link_seeds_and_verify_local_locations_without_managed_roots(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    pickup_file = tmp_path / "pickup.jpg"
    pickup_bytes = b"hello local pickup"
    pickup_file.write_bytes(pickup_bytes)
    import hashlib

    md5 = hashlib.md5(pickup_bytes).hexdigest()
    sha256 = hashlib.sha256(pickup_bytes).hexdigest()

    with CatalogDatabase(db_path) as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _, occ_id = _seed_post_and_occurrence(writer, declared_md5=md5)
            # Pre-existing asset with matching SHA-256 should be linked automatically.
            asset_id = writer.link_asset(
                occ_id,
                AssetRecord(
                    sha256=sha256,
                    md5=md5,
                    phash=None,
                    byte_size=len(pickup_bytes),
                    storage_kind="managed",
                    storage_path=None,
                    verification_method="test",
                    verified_at="2026-12-01T00:00:00Z",
                ),
            )
            session_id = int(
                database.connection.execute(
                    """INSERT INTO discovery_sessions (
                           input_kind, status, started_at
                       ) VALUES ('file_seed', 'complete', '2026-12-01T00:00:00Z')"""
                ).lastrowid
                or 0
            )
            # Duplicate sighting for the same file + one unmatched seed.
            for ts in ("2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"):
                database.connection.execute(
                    """INSERT INTO discovery_file_seeds (
                           discovery_session_id, verified_md5, verified_sha256,
                           byte_size, source_path, observed_at
                       ) VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        session_id,
                        md5.upper(),
                        sha256.upper(),
                        len(pickup_bytes),
                        str(pickup_file),
                        ts,
                    ),
                )
            database.connection.execute(
                """INSERT INTO discovery_file_seeds (
                       discovery_session_id, verified_md5, verified_sha256,
                       byte_size, source_path, observed_at
                   ) VALUES (?, ?, ?, 10, '/nonexistent/unmatched.jpg', '2026-12-01T00:00:00Z')""",
                (session_id, "f" * 32, "e" * 64),
            )

        dry = link_discovery_file_seeds(database, apply=False)
        assert dry["matched_sightings"] == 1
        assert dry["unmatched_sightings"] == 1
        assert dry["already_in_assets"] == 1
        assert dry["checks_inserted"] == 0
        assert dry["registered_source_roots"] == 0
        assert dry["bytes_copied"] == 0

        applied = link_discovery_file_seeds(database, apply=True)
        assert applied["checks_inserted"] == 1
        reapplied = link_discovery_file_seeds(database, apply=True)
        assert reapplied["checks_inserted"] == 0
        assert database.connection.execute("SELECT COUNT(*) FROM managed_roots").fetchone()[0] == 0

        v_ok = verify_local_locations(
            database, hash_mode="sha256", apply=True, clock=lambda: "2026-12-05T00:00:00Z"
        )
        assert v_ok["status_counts"]["present"] == 1

        # Mutate file contents -> hash_mismatch recorded without erasing prior present rows.
        pickup_file.write_bytes(b"X" * len(pickup_bytes))
        v_bad = verify_local_locations(
            database, hash_mode="sha256", apply=True, clock=lambda: "2026-12-06T00:00:00Z"
        )
        assert v_bad["status_counts"]["hash_mismatch"] == 1

        # Delete file -> missing recorded without erasing history.
        pickup_file.unlink()
        v_miss = verify_local_locations(
            database, hash_mode="stat", apply=True, clock=lambda: "2026-12-07T00:00:00Z"
        )
        assert v_miss["status_counts"]["missing"] == 1

        # Backfill is idempotent.
        backfill_res = backfill_source_revisions(database)
        assert backfill_res == {
            "post_revisions_inserted": 0,
            "post_revision_observations_inserted": 0,
            "media_occurrence_revisions_inserted": 0,
            "media_occurrence_revision_observations_inserted": 0,
            "occurrence_source_revisions_inserted": 0,
            "occurrence_source_revision_observations_inserted": 0,
        }

        # Re-inserting an identical seed row must NOT duplicate seed_match checks.
        with database.transaction():
            database.connection.execute(
                """INSERT INTO discovery_file_seeds (
                       discovery_session_id, verified_md5, verified_sha256,
                       byte_size, source_path, observed_at
                   ) VALUES (?, ?, ?, ?, ?, '2026-12-09T00:00:00Z')""",
                (session_id, md5, sha256, len(pickup_bytes), str(pickup_file)),
            )
        relinked = link_discovery_file_seeds(database, apply=True)
        assert relinked["checks_inserted"] == 0

    history = list_locations(db_path, occurrence_id=occ_id)
    assert [row["status"] for row in history] == ["missing", "hash_mismatch", "present", "present"]
    assert all(row["asset_id"] == asset_id for row in history)
    assert all(row["managed_root_id"] is None for row in history)

    cli_main(["locations", "show", str(db_path), "--occurrence-id", str(occ_id), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 4


def test_link_seeds_reports_ambiguous_and_conflicting_md5_groups(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    shared_md5 = "d" * 32
    with CatalogDatabase(db_path) as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _seed_post_and_occurrence(writer, native_id="1", declared_md5=shared_md5)
            _seed_post_and_occurrence(writer, native_id="2", declared_md5=shared_md5)
            session_id = int(
                database.connection.execute(
                    """INSERT INTO discovery_sessions (
                           input_kind, status, started_at
                       ) VALUES ('file_seed', 'complete', '2026-12-01T00:00:00Z')"""
                ).lastrowid
                or 0
            )
            database.connection.execute(
                """INSERT INTO discovery_file_seeds (
                       discovery_session_id, verified_md5, verified_sha256,
                       byte_size, source_path, observed_at
                   ) VALUES (?, ?, ?, 10, '/tmp/f1.jpg', '2026-12-01T00:00:00Z')""",
                (session_id, shared_md5, "1" * 64),
            )
            database.connection.execute(
                """INSERT INTO discovery_file_seeds (
                       discovery_session_id, verified_md5, verified_sha256,
                       byte_size, source_path, observed_at
                   ) VALUES (?, ?, ?, 10, '/tmp/f2.jpg', '2026-12-01T00:00:00Z')""",
                (session_id, shared_md5, "2" * 64),
            )
        report = link_discovery_file_seeds(database, apply=False)
        assert report["matched_sightings"] == 2
        assert report["ambiguous_sightings"] == 2
        assert report["conflicting_seed_md5_groups"] == 1
        assert report["missing_files"] is None
        assert report["changed_files"] is None


def test_verify_keeps_baseline_after_stat_missing_mismatch_and_rejects_symlink(
    tmp_path: Path,
) -> None:
    import hashlib

    db_path = tmp_path / "catalog.sqlite3"
    real_file = tmp_path / "real.jpg"
    orig_bytes = b"0123456789abcdef"
    real_file.write_bytes(orig_bytes)
    md5 = hashlib.md5(orig_bytes).hexdigest()
    sha256 = hashlib.sha256(orig_bytes).hexdigest()

    with CatalogDatabase(db_path) as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _, occ_id = _seed_post_and_occurrence(writer, declared_md5=md5)
            record_location_check(
                database.connection,
                media_occurrence_id=occ_id,
                location_kind="local_pickup",
                locator=str(real_file),
                check_method="seed_match",
                status="present",
                checked_at="2026-12-01T00:00:00Z",
                observed_size=len(orig_bytes),
                observed_sha256=sha256,
                observed_md5=md5,
            )
        # stat check leaves NULL hashes on the newest row...
        v_stat = verify_local_locations(
            database, hash_mode="stat", apply=True, clock=lambda: "2026-12-02T00:00:00Z"
        )
        assert v_stat["status_counts"]["present"] == 1
        # ...mutating same-size bytes MUST still be caught by subsequent sha256 verify!
        real_file.write_bytes(b"X" * len(orig_bytes))
        v_sha = verify_local_locations(
            database, hash_mode="sha256", apply=True, clock=lambda: "2026-12-03T00:00:00Z"
        )
        assert v_sha["status_counts"]["hash_mismatch"] == 1
        # A second sha256 check must STILL compare against the original baseline, not bad bytes.
        v_sha2 = verify_local_locations(
            database, hash_mode="sha256", apply=True, clock=lambda: "2026-12-04T00:00:00Z"
        )
        assert v_sha2["status_counts"]["hash_mismatch"] == 1
        # Replacing the file with a symlink must report missing without following it.
        other = tmp_path / "other.jpg"
        other.write_bytes(orig_bytes)
        real_file.unlink()
        real_file.symlink_to(other)
        v_sym = verify_local_locations(
            database, hash_mode="sha256", apply=True, clock=lambda: "2026-12-05T00:00:00Z"
        )
        assert v_sym["status_counts"]["missing"] == 1


def test_r10_rejects_self_links_and_non_profile_evidence(tmp_path: Path) -> None:
    from media_catalog.records import AccountRecord
    from media_catalog.resolution.policy import evaluate_r10_account

    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            a1 = writer.upsert_account(
                AccountRecord(platform="x", native_id="100", observed_at="2026-12-01T00:00:00Z")
            ).id
            with pytest.raises(sqlite3.IntegrityError, match="target_account_id"):
                database.connection.execute(
                    """INSERT INTO account_match_candidates (
                           candidate_key, subject_account_id, target_account_id,
                           relation_kind, score, score_version, current_state,
                           created_at, updated_at
                       ) VALUES (?, ?, ?, 'same_identity', 70, 'v1', 'pending',
                                 '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
                    ("a" * 64, a1, a1),
                )
            a2 = writer.upsert_account(
                AccountRecord(platform="pixiv", native_id="200", observed_at="2026-12-01T00:00:00Z")
            ).id
            cand_id = int(
                database.connection.execute(
                    """INSERT INTO account_match_candidates (
                           candidate_key, subject_account_id, target_account_id,
                           relation_kind, score, score_version, current_state,
                           created_at, updated_at
                       ) VALUES (?, ?, ?, 'same_identity', 70, 'v1', 'pending',
                                 '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')""",
                    ("b" * 64, a1, a2),
                ).lastrowid
                or 0
            )
            ev_id = int(
                database.connection.execute(
                    """INSERT INTO match_evidence (
                           evidence_digest, stance, evidence_kind, direction, strength,
                           detector, detector_version, observed_at, explanation, components_json
                       ) VALUES (?, 'supports', 'official_link', 'subject_to_target', 'strong',
                                 'link-discovery', 'v1', '2026-12-01T00:00:00Z',
                                 'no profile link_observation', '{}')""",
                    ("c" * 64,),
                ).lastrowid
                or 0
            )
            database.connection.execute(
                """INSERT INTO account_candidate_evidence (account_candidate_id, evidence_id)
                   VALUES (?, ?)""",
                (cand_id, ev_id),
            )

        no_ctx_res = evaluate_r10_account(database.connection, cand_id)
        assert no_ctx_res.accepted is False
        assert "non-profile or mismatched-subject" in no_ctx_res.reason

        # Wrong subject_account_id on link_observations must also be rejected!
        with database.transaction():
            a3 = writer.upsert_account(
                AccountRecord(platform="x", native_id="300", observed_at="2026-12-01T00:00:00Z")
            ).id
            run_id = int(
                database.connection.execute(
                    """INSERT INTO discovery_runs (
                           extractor_version, canonicalizer_version, recognizer_version,
                           scoring_version, started_at, status
                       ) VALUES ('e1', 'c1', 'r1', 's1', '2026-12-01T00:00:00Z', 'complete')"""
                ).lastrowid
                or 0
            )
            link_id = int(
                database.connection.execute(
                    """INSERT INTO external_links (
                           canonical_url, canonicalization_version, resolution_state
                       ) VALUES ('https://pixiv.net/users/200', 'c1', 'recognized')"""
                ).lastrowid
                or 0
            )
            lo_id = int(
                database.connection.execute(
                    """INSERT INTO link_observations (
                           external_link_id, discovery_run_id, subject_kind, subject_account_id,
                           source_context, original_url, observed_at, extractor_version,
                           occurrence_digest
                       ) VALUES (?, ?, 'account', ?, 'account.bio',
                                 'https://pixiv.net/users/200', '2026-12-01T00:00:00Z',
                                 'e1', ?)""",
                    (link_id, run_id, a3, "9" * 64),
                ).lastrowid
                or 0
            )
            ev2 = int(
                database.connection.execute(
                    """INSERT INTO match_evidence (
                           evidence_digest, stance, evidence_kind, direction, strength,
                           detector, detector_version, link_observation_id,
                           observed_at, explanation, components_json
                       ) VALUES (?, 'supports', 'official_link', 'subject_to_target', 'strong',
                                 'link-discovery', 'v1', ?, '2026-12-01T00:00:00Z',
                                 'third-party account link', '{}')""",
                    ("8" * 64, lo_id),
                ).lastrowid
                or 0
            )
            database.connection.execute(
                """INSERT INTO account_candidate_evidence (account_candidate_id, evidence_id)
                   VALUES (?, ?)""",
                (cand_id, ev2),
            )
        wrong_subj = evaluate_r10_account(database.connection, cand_id)
        assert wrong_subj.accepted is False
        assert "mismatched-subject" in wrong_subj.reason


def test_dossier_locations_and_revisions_counts_latest_status(tmp_path: Path) -> None:
    from media_catalog.projections.dossier import build_artist_dossier
    from media_catalog.records import AccountRecord

    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            acct_id = writer.upsert_account(
                AccountRecord(
                    platform="danbooru",
                    native_id="777",
                    handle="artist777",
                    observed_at="2026-12-01T00:00:00Z",
                )
            ).id
            post_id, occ_id = _seed_post_and_occurrence(
                writer, platform="danbooru", native_id="p777", declared_md5="a" * 32
            )
            writer.add_participant(post_id, acct_id, "artist")
            # Occurrence gains a different declared_sha256 revision.
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://cdn.donmai.us/original/ab/cd/abcd.jpg",
                    declared_md5="a" * 32,
                    declared_sha256="1" * 64,
                    observed_at="2026-12-02T00:00:00Z",
                ),
            )
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://cdn.donmai.us/original/ab/cd/abcd.jpg",
                    declared_md5="a" * 32,
                    declared_sha256="2" * 64,
                    observed_at="2026-12-03T00:00:00Z",
                ),
            )
            for ts, status in (
                ("2026-12-01T00:00:00Z", "present"),
                ("2026-12-02T00:00:00Z", "present"),
                ("2026-12-03T00:00:00Z", "missing"),
            ):
                record_location_check(
                    database.connection,
                    media_occurrence_id=occ_id,
                    location_kind="local_pickup",
                    locator="/tmp/p777.jpg",
                    check_method="stat",
                    status=status,
                    checked_at=ts,
                )
        dossier = build_artist_dossier(database, f"account:{acct_id}")
        assert dossier["status"] == "resolved"
        summary = dossier["coverage"]["locations_and_revisions"]
        assert summary["location_checks"] == 3
        assert summary["local_pickup_present"] == 0
        assert summary["local_pickup_missing"] == 1
        assert summary["local_pickup_hash_mismatch"] == 0
        assert summary["declared_hash_changed_occurrences"] == 1
        assert "location_checks" in dossier["coverage"]["sources"]


def test_revision_integrity_tombstone_null_root_and_consumer_paths(tmp_path: Path) -> None:
    """Covers tombstone revisions, NULL-root source dedup, out-of-order replay,
    historical-only seed linking, and works export 'downloaded' assets."""
    from media_catalog.projections.works import build as build_works
    from media_catalog.tombstone import tombstone_posts

    db_path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(db_path) as database:
        writer = CatalogWriter(database)
        with database.transaction():
            post_id, occ_id = _seed_post_and_occurrence(writer, declared_md5="1" * 32)
            # Replace hash from 1*32 -> 2*32 at a later timestamp (keep-latest).
            updated = writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url="https://example.invalid/m/original.jpg",
                    declared_md5="2" * 32,
                    observed_at="2026-12-03T00:00:00Z",
                ),
            )
            assert updated.outcome == "updated"

            # Out-of-order partial update between t1 and t3 must coalesce against t1 (1*32),
            # NOT t3 (2*32), keeping replay order deterministic.
            writer.upsert_media(
                post_id,
                MediaOccurrenceRecord(
                    source_key="original",
                    index=0,
                    media_type="image",
                    role="original",
                    remote_url=None,
                    declared_md5=None,
                    alt_text="older note",
                    observed_at="2026-12-02T00:00:00Z",
                ),
            )
            ooo_rev = database.connection.execute(
                """SELECT r.declared_md5
                     FROM media_occurrence_revision_observations o
                     JOIN media_occurrence_revisions r
                       ON r.media_occurrence_revision_id = o.media_occurrence_revision_id
                    WHERE o.media_occurrence_id = ? AND o.observed_at = '2026-12-02T00:00:00Z'""",
                (occ_id,),
            ).fetchone()
            assert ooo_rev is not None
            assert ooo_rev[0] == "1" * 32

            # NULL-root occurrence_sources must deduplicate cleanly (no duplicate rows).
            src_a = writer.add_occurrence_source(
                OccurrenceSourceRecord(
                    media_occurrence_id=occ_id,
                    managed_root_id=None,
                    source_kind="external",
                    relative_path="request:dup",
                    source_identity=None,
                    recorded_at="2026-12-01T00:00:00Z",
                )
            )
            src_b = writer.add_occurrence_source(
                OccurrenceSourceRecord(
                    media_occurrence_id=occ_id,
                    managed_root_id=None,
                    source_kind="external",
                    relative_path="request:dup",
                    source_identity="d" * 64,
                    recorded_at="2026-12-02T00:00:00Z",
                )
            )
            assert src_a == src_b
            src_count = int(
                database.connection.execute(
                    "SELECT COUNT(*) FROM occurrence_sources WHERE relative_path = 'request:dup'"
                ).fetchone()[0]
            )
            assert src_count == 1

            # Seed matching the replaced historical MD5 (1*32) must still link as historical_only.
            session_id = int(
                database.connection.execute(
                    """INSERT INTO discovery_sessions (input_kind, status, started_at)
                       VALUES ('local_file', 'complete', '2026-12-04T00:00:00Z')"""
                ).lastrowid
                or 0
            )
            database.connection.execute(
                """INSERT INTO discovery_file_seeds (
                       discovery_session_id, verified_md5, verified_sha256,
                       byte_size, source_path, observed_at
                   ) VALUES (?, ?, ?, 123, '/tmp/old_version.jpg', '2026-12-04T00:00:00Z')""",
                (session_id, "1" * 32, "e" * 64),
            )

            # Real acquired asset with relationship='downloaded' must appear in works export.
            writer.link_asset(
                occ_id,
                AssetRecord(
                    sha256="f" * 64,
                    md5="2" * 32,
                    phash=None,
                    byte_size=456,
                    storage_kind="managed",
                    storage_path=None,
                    verification_method="acquisition",
                    verified_at="2026-12-04T00:00:00Z",
                    detected_width=800,
                    detected_height=600,
                ),
                relationship="downloaded",
            )

        linked = link_discovery_file_seeds(database, apply=True)
        assert linked["matched_sightings"] == 1
        assert linked["historical_only_sightings"] == 1

        works_res = build_works(database.connection, limit=10)
        assert len(works_res.rows) == 1
        reps = works_res.rows[0]["representations"]
        assert reps[0]["verified_sha256"] == "f" * 64

        tombstone_posts(database, [post_id], reason="bad test row")
        post_history = list_source_revisions(database, kind="post", subject_id=post_id)
        assert post_history["revisions"][0]["status"] == "error-tombstone"
        assert post_history["revisions"][0]["availability"] == "unavailable"
