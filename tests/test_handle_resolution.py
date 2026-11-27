"""The handle-resolution projection: temporal evidence, never a verdict.

Bead data-processing-onu, change backfill-x-handle-history.  Handle-kind
account references (an artist directory listing ``https://x.com/<handle>``
is a UNILATERAL claim) joined against recovered snapshot handle history:
candidate-account rows where the account itself was observed under the
claimed handle (corroboration), one unilateral row where no history shows
it, rename flags, claim provenance — and the projection writes nothing.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.support import inserted_id
from media_catalog.projections import handle_resolution
from media_catalog.projections.handle_resolution import build

EARLY = "2026-01-10T00:00:00Z"
LATE = "2026-03-15T00:00:00Z"


def _seed(connection: sqlite3.Connection) -> None:
    x_platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
    ).fetchone()["platform_id"]
    e621_platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'e621'"
    ).fetchone()["platform_id"]

    def account(native_id: str, *handle_states: tuple[str, str | None]) -> int:
        cursor = connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES (?, ?, ?, ?)""",
            (x_platform, native_id, EARLY, LATE),
        )
        account_id = inserted_id(cursor)
        for observed_at, handle in handle_states:
            connection.execute(
                """INSERT INTO account_snapshots
                       (account_id, observed_at, handle, snapshot_digest)
                   VALUES (?, ?, ?, ?)""",
                (
                    account_id,
                    observed_at,
                    handle,
                    hashlib.sha256(f"{native_id}-{observed_at}-{handle}".encode()).hexdigest(),
                ),
            )
        return account_id

    def reference(platform_id: int, native_identifier: str, *, resolved: int | None = None) -> int:
        cursor = connection.execute(
            """INSERT INTO platform_references
                   (platform_id, instance_host, object_kind, identifier_kind,
                    native_identifier, canonical_target_url, recognizer_name,
                    recognizer_version, resolved_account_id)
               VALUES (?, '', 'account', 'handle', ?, ?, 'url-recognizer', 'v1', ?)""",
            (platform_id, native_identifier, f"https://x.com/{native_identifier}", resolved),
        )
        return inserted_id(cursor)

    # d-rex's two X handles from the e621 artist directory: one account was
    # observed under the old handle then renamed; a second account holds the
    # same handle (case-variant) as its latest.
    account(  # renamed account: d_rex_art (early) -> d_rex_too (late)
        "9001", (EARLY, "d_rex_art"), (LATE, "d_rex_too")
    )
    account("9002", (EARLY, "D_REX_ART"))  # case-variant latest, never renamed

    d_rex_art = reference(x_platform, "d_rex_art")
    reference(x_platform, "nobody_here")
    reference(e621_platform, "somewhere_else")

    # The artist directory claim: attribution candidate targeting the
    # d_rex_art reference, subject the d-rex entity.
    entity = inserted_id(
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    first_seen_at, last_seen_at)
               VALUES (?, '24584', 'adapter-v1', ?, ?)""",
            (e621_platform, EARLY, LATE),
        )
    )
    connection.execute(
        """INSERT INTO attribution_names
               (attribution_entity_id, name, name_kind, observed_at)
           VALUES (?, 'd-rex', 'primary', ?)""",
        (entity, LATE),
    )
    connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_reference_id,
                relation_kind, current_state, score_version, created_at, updated_at)
           VALUES (?, ?, ?, 'same_identity', 'pending', 'calibrated-v1', ?, ?)""",
        ("a" * 64, entity, d_rex_art, LATE, LATE),
    )
    # A post-subject link observation seeing the same URL (claim provenance).
    link = inserted_id(
        connection.execute(
            """INSERT INTO external_links (canonical_url, canonicalization_version,
                                           resolution_state)
               VALUES ('https://x.com/d_rex_art', 'url-canonicalizer-v1', 'recognized')"""
        )
    )
    post = inserted_id(
        connection.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               VALUES (?, '3', ?, ?)""",
            (x_platform, EARLY, LATE),
        )
    )
    run = inserted_id(
        connection.execute(
            """INSERT INTO discovery_runs
                   (extractor_version, canonicalizer_version, recognizer_version,
                    scoring_version, started_at, status)
               VALUES ('extractor-v1', 'url-canonicalizer-v1', 'url-recognizer',
                       'calibrated-v1', ?, 'complete')""",
            (LATE,),
        )
    )
    connection.execute(
        """INSERT INTO link_observations
               (external_link_id, discovery_run_id, subject_kind, subject_post_id,
                source_context, original_url, observed_at, extractor_version,
                occurrence_digest)
           VALUES (?, ?, 'post', ?, 'post.text', 'https://x.com/d_rex_art', ?,
                   'extractor-v1', ?)""",
        (link, run, post, LATE, "b" * 64),
    )
    connection.execute(
        "INSERT INTO external_link_references VALUES (?, ?)",
        (link, d_rex_art),
    )
    connection.commit()


def _counts(connection: sqlite3.Connection) -> tuple[int, int, int]:
    accounts = connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    snapshots = connection.execute("SELECT COUNT(*) FROM account_snapshots").fetchone()[0]
    references = connection.execute(
        "SELECT COUNT(*) FROM platform_references WHERE resolved_account_id IS NOT NULL"
    ).fetchone()[0]
    return accounts, snapshots, references


def test_build_reports_corroborated_renamed_and_casefold_candidates(
    tmp_path: Path,
) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        _seed(connection)

        result = build(connection, limit=100)

    rows = result.rows
    # d_rex_art: two candidate accounts; nobody_here: unilateral; the e621
    # reference: unilateral too (no x account history shows it).
    assert len(rows) == 4
    assert result.included == 4
    d_rex_rows = [row for row in rows if row["claimed_handle"] == "d_rex_art"]
    assert len(d_rex_rows) == 2

    renamed = next(row for row in d_rex_rows if row["candidate_native_id"] == "9001")
    assert renamed["corroboration"] == "corroborated"
    assert renamed["first_observed_at"] == EARLY
    assert renamed["latest_handle"] == "d_rex_too"
    assert renamed["latest_handle_observed_at"] == LATE
    assert renamed["distinct_handle_count"] == 2
    assert renamed["renamed"] is True
    assert renamed["claims"]["attribution_claim_count"] == 1
    assert renamed["claims"]["attribution"][0]["subject_name"] == "d-rex"
    assert renamed["claims"]["attribution"][0]["state"] == "pending"
    assert renamed["claims"]["post_claim_count"] == 1

    case_variant = next(row for row in d_rex_rows if row["candidate_native_id"] == "9002")
    assert case_variant["renamed"] is False
    assert case_variant["latest_handle"] == "D_REX_ART"  # snapshot spelling kept
    assert case_variant["first_observed_at"] == EARLY

    unilateral = next(row for row in rows if row["claimed_handle"] == "nobody_here")
    assert unilateral["corroboration"] == "unilateral"
    assert unilateral["candidate_account_id"] is None
    assert unilateral["renamed"] is None
    assert unilateral["claims"]["attribution_claim_count"] == 0


def test_platform_filter_excludes_other_platforms(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        _seed(connection)
        before = _counts(connection)

        result = build(connection, limit=100, platform="x")
        after = _counts(connection)

    assert result.included == 3  # the two x handles; the e621 row filtered
    assert result.exclusions == [{"reason": "platform_filtered", "count": 1}]
    assert before == after


def test_limit_caps_rows_with_exclusion_counts(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        _seed(connection)

        result = build(connection, limit=2)

    assert result.included == 2
    assert result.exclusions == [{"reason": "excluded_by_limit", "count": 2}]


def test_projection_writes_nothing(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        _seed(connection)
        before = _counts(connection)
        resolved_before = connection.execute(
            "SELECT resolved_account_id FROM platform_references"
        ).fetchall()
        candidates_before = connection.execute(
            "SELECT current_state FROM attribution_match_candidates"
        ).fetchall()

        build(connection, limit=100)

        assert _counts(connection) == before
        assert (
            connection.execute("SELECT resolved_account_id FROM platform_references").fetchall()
            == resolved_before
        )
        assert (
            connection.execute("SELECT current_state FROM attribution_match_candidates").fetchall()
            == candidates_before
        )


def test_kind_registered_in_export_planning(tmp_path: Path) -> None:
    from media_catalog.projections.service import plan_export

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        _seed(database.connection)

    report = plan_export(catalog, kind=handle_resolution.KIND, limit=100)

    assert report["preview"] is True
    assert report["counts"]["included"] == 4
