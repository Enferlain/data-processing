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

import pytest

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.support import inserted_id
from media_catalog.projections import handle_resolution
from media_catalog.projections.handle_resolution import build

EARLY = "2026-01-10T00:00:00Z"
MID = "2026-02-01T00:00:00Z"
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


def test_build_reports_historical_lag_renamed_and_casefold_candidates(
    tmp_path: Path,
) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        _seed(connection)

        result = build(connection, limit=100)

    rows = result.rows
    # d_rex_art: two candidate accounts (ambiguous); nobody_here: unilateral;
    # the e621 reference: unilateral too (no x account history shows it).
    assert len(rows) == 4
    assert result.included == 4
    d_rex_rows = [row for row in rows if row["claimed_handle"] == "d_rex_art"]
    assert len(d_rex_rows) == 2

    renamed = next(row for row in d_rex_rows if row["candidate_native_id"] == "9001")
    # The claim was observed LATE but the account's d_rex_art window closed
    # at EARLY (it renamed to d_rex_too) — the directory listing lags the
    # rename: HISTORICAL agreement, not ownership at claim time (operator
    # review round 2, finding 2), flagged ambiguous (two candidates).
    assert renamed["corroboration"] == "historical"
    assert renamed["claim_observed_at"] == LATE
    assert renamed["first_observed_at"] == EARLY
    assert renamed["claimed_handle_last_observed_at"] == EARLY
    assert renamed["latest_handle"] == "d_rex_too"
    assert renamed["latest_handle_observed_at"] == LATE
    assert renamed["distinct_handle_count"] == 2
    assert renamed["renamed"] is True
    assert renamed["ambiguous"] is True
    assert renamed["claims"]["attribution_claim_count"] == 1
    assert renamed["claims"]["attribution"][0]["subject_name"] == "d-rex"
    assert renamed["claims"]["attribution"][0]["state"] == "pending"
    assert renamed["claims"]["post_claim_count"] == 1

    case_variant = next(row for row in d_rex_rows if row["candidate_native_id"] == "9002")
    # Same lag: the handle's window closed before the claim was observed.
    assert case_variant["corroboration"] == "historical"
    assert case_variant["renamed"] is False
    assert case_variant["ambiguous"] is True
    assert case_variant["latest_handle"] == "D_REX_ART"  # snapshot spelling kept
    assert case_variant["first_observed_at"] == EARLY

    unilateral = next(row for row in rows if row["claimed_handle"] == "nobody_here")
    assert unilateral["corroboration"] == "unilateral"
    assert unilateral["candidate_account_id"] is None
    assert unilateral["renamed"] is None
    assert unilateral["ambiguous"] is False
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


# ── platform scoping and temporal semantics (bead data-processing-ql8) ──


def _platform_leak_seed(connection: sqlite3.Connection) -> None:
    """An x handle reference and a same-named handle on a PIXIV account."""
    x_platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
    ).fetchone()["platform_id"]
    pixiv_platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
    ).fetchone()["platform_id"]
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at, last_seen_at)
           VALUES (?, '1001', ?, ?)""",
        (pixiv_platform, EARLY, LATE),
    )
    pixiv_account = inserted_id(cursor)
    connection.execute(
        """INSERT INTO account_snapshots (account_id, observed_at, handle, snapshot_digest)
           VALUES (?, ?, 'd_rex_art', ?)""",
        (pixiv_account, EARLY, hashlib.sha256(b"pixiv-d-rex-art").hexdigest()),
    )
    connection.execute(
        """INSERT INTO platform_references
               (platform_id, instance_host, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version)
           VALUES (?, '', 'account', 'handle', 'd_rex_art', 'https://x.com/d_rex_art',
                   'url-recognizer', 'v1')""",
        (x_platform,),
    )
    connection.commit()


def test_cross_platform_same_name_account_never_candidates(tmp_path: Path) -> None:
    """A handle is a platform-namespaced label: a pixiv account holding the
    same handle string does not candidate for an x.com reference."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        _platform_leak_seed(connection)
        result = build(connection, limit=100)

    assert result.included == 1
    row = result.rows[0]
    assert row["corroboration"] == "unilateral"
    assert row["candidate_account_id"] is None


def test_historical_corroboration_marks_reuse_risk(tmp_path: Path) -> None:
    """The account acquired the handle only AFTER the claim was observed:
    agreement without temporal compatibility — historical, not temporal."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        x_platform = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
        ).fetchone()["platform_id"]
        cursor = connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES (?, '7001', ?, ?)""",
            (x_platform, EARLY, LATE),
        )
        account_id = inserted_id(cursor)
        # The account only shows the handle at LATE...
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, handle, snapshot_digest)
               VALUES (?, ?, 'acquired_late', ?)""",
            (account_id, LATE, hashlib.sha256(b"late-handle").hexdigest()),
        )
        connection.execute(
            """INSERT INTO platform_references
                   (platform_id, instance_host, object_kind, identifier_kind,
                    native_identifier, canonical_target_url, recognizer_name,
                    recognizer_version)
               VALUES (?, '', 'account', 'handle', 'acquired_late',
                       'https://x.com/acquired_late', 'url-recognizer', 'v1')""",
            (x_platform,),
        )
        reference_id = int(
            connection.execute(
                """SELECT platform_reference_id FROM platform_references
                    WHERE native_identifier = 'acquired_late'"""
            ).fetchone()[0]
        )
        # ...while the claim was observed at EARLY.
        connection.execute(
            """INSERT INTO external_links (canonical_url, canonicalization_version,
                                           resolution_state)
               VALUES ('https://x.com/acquired_late', 'url-canonicalizer-v1', 'recognized')"""
        )
        connection.execute(
            """INSERT INTO discovery_runs
                   (extractor_version, canonicalizer_version, recognizer_version,
                    scoring_version, started_at, status)
               VALUES ('extractor-v1', 'url-canonicalizer-v1', 'url-recognizer',
                       'calibrated-v1', ?, 'complete')""",
            (EARLY,),
        )
        connection.execute(
            """INSERT INTO link_observations
                   (external_link_id, discovery_run_id, subject_kind, subject_account_id,
                    source_context, original_url, observed_at, extractor_version,
                    occurrence_digest)
               VALUES ((SELECT external_link_id FROM external_links
                         WHERE canonical_url = 'https://x.com/acquired_late'),
                       (SELECT discovery_run_id FROM discovery_runs), 'account',
                       (SELECT account_id FROM accounts WHERE native_account_id = '7001'),
                       'account.bio', 'https://x.com/acquired_late', ?, 'extractor-v1', ?)""",
            (EARLY, "c" * 64),
        )
        connection.execute(
            """INSERT INTO external_link_references VALUES (
                   (SELECT external_link_id FROM external_links
                     WHERE canonical_url = 'https://x.com/acquired_late'), ?)""",
            (reference_id,),
        )
        connection.commit()

        result = build(connection, limit=100)

    assert result.included == 1
    row = result.rows[0]
    assert row["corroboration"] == "historical"
    assert row["claim_observed_at"] == EARLY
    assert row["first_observed_at"] == LATE
    assert row["ambiguous"] is False


# ── the reviewed binding operation (bead data-processing-ql8) ───────────


def _binding_fixture(connection: sqlite3.Connection) -> tuple[int, int, int]:
    """The d-rex shape: a renamed x account, a directory claim against the
    old handle, and a pending attribution candidate targeting the claim.
    Returns (reference_id, account_id, entity_id)."""
    x_platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
    ).fetchone()["platform_id"]
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                  last_seen_at)
           VALUES (?, '9001', ?, ?)""",
        (x_platform, EARLY, LATE),
    )
    account_id = inserted_id(cursor)
    # The handle's observation window spans EARLY..MID; the rename closes it.
    for observed_at, handle in (
        (EARLY, "d_rex_art"),
        (MID, "d_rex_art"),
        (LATE, "d_rex_too"),
    ):
        connection.execute(
            """INSERT INTO account_snapshots
                   (account_id, observed_at, handle, snapshot_digest)
               VALUES (?, ?, ?, ?)""",
            (
                account_id,
                observed_at,
                handle,
                hashlib.sha256(f"{observed_at}-{handle}".encode()).hexdigest(),
            ),
        )
    connection.execute(
        """INSERT INTO platform_references
               (platform_id, instance_host, object_kind, identifier_kind,
                native_identifier, canonical_target_url, recognizer_name,
                recognizer_version)
           VALUES (?, '', 'account', 'handle', 'd_rex_art', 'https://x.com/d_rex_art',
                   'url-recognizer', 'v1')""",
        (x_platform,),
    )
    reference_id = int(
        connection.execute(
            """SELECT platform_reference_id FROM platform_references
                WHERE native_identifier = 'd_rex_art'"""
        ).fetchone()[0]
    )
    # The artist entity + its directory claim (a pending attribution candidate).
    e621_platform = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = 'e621'"
    ).fetchone()["platform_id"]
    connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                first_seen_at, last_seen_at)
           VALUES (?, '24584', 'adapter-v1', ?, ?)""",
        (e621_platform, EARLY, LATE),
    )
    entity_id = int(
        connection.execute("SELECT attribution_entity_id FROM attribution_entities").fetchone()[0]
    )
    connection.execute(
        """INSERT INTO attribution_names (attribution_entity_id, name, name_kind,
                                          observed_at)
           VALUES (?, 'd-rex', 'primary', ?)""",
        (entity_id, EARLY),
    )
    connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_reference_id, relation_kind,
                current_state, score_version, created_at, updated_at)
           VALUES (?, ?, ?, 'same_identity', 'pending', 'calibrated-v1', ?, ?)""",
        ("a" * 64, entity_id, reference_id, LATE, LATE),
    )
    # The claim observation (artist directory URL seen at MID — inside the
    # handle's observation window, before the rename).
    connection.execute(
        """INSERT INTO external_links (canonical_url, canonicalization_version,
                                       resolution_state)
           VALUES ('https://x.com/d_rex_art', 'url-canonicalizer-v1', 'recognized')"""
    )
    connection.execute(
        """INSERT INTO discovery_runs
               (extractor_version, canonicalizer_version, recognizer_version,
                scoring_version, started_at, status)
           VALUES ('extractor-v1', 'url-canonicalizer-v1', 'url-recognizer',
                   'calibrated-v1', ?, 'complete')""",
        (MID,),
    )
    connection.execute(
        """INSERT INTO link_observations
               (external_link_id, discovery_run_id, subject_kind, subject_attribution_id,
                source_context, original_url, observed_at, extractor_version,
                occurrence_digest)
           VALUES ((SELECT external_link_id FROM external_links
                     WHERE canonical_url = 'https://x.com/d_rex_art'),
                   (SELECT discovery_run_id FROM discovery_runs), 'attribution', ?,
                   'attribution.url', 'https://x.com/d_rex_art', ?, 'extractor-v1', ?)""",
        (entity_id, MID, "d" * 64),
    )
    connection.execute(
        """INSERT INTO external_link_references VALUES (
               (SELECT external_link_id FROM external_links
                 WHERE canonical_url = 'https://x.com/d_rex_art'), ?)""",
        (reference_id,),
    )
    connection.commit()
    return reference_id, account_id, entity_id


def test_bind_confirm_release_workflow_without_manual_sql(tmp_path: Path) -> None:
    """The supported end-to-end path the legacy likes import unlocks:
    temporal evidence -> reviewed binding -> normal confirmation -> one
    identity (entity + account) -> release reverses the live state while
    the confirmed decision and membership stand."""
    from media_catalog.discovery import DiscoveryService

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        reference_id, account_id, entity_id = _binding_fixture(connection)
        service = DiscoveryService(database)

        # The report shows the temporal candidate (renamed, unambiguous).
        result = build(connection, limit=100)
        assert result.included == 1
        assert result.rows[0]["corroboration"] == "temporal"
        assert result.rows[0]["renamed"] is True
        assert result.rows[0]["candidate_account_id"] == account_id

        # Binding retargets the pending candidate and resolves the reference.
        bound = service.bind_handle_reference(
            reference_id, account_id, note="operator: artist's own handle"
        )
        assert bound["decision"] == "bound"
        assert bound["candidates_retargeted"] == 1
        assert bound["evidence_first_observed_at"] == EARLY
        assert bound["evidence_last_observed_at"] == MID
        assert bound["claim_observed_at"] == MID
        reference = connection.execute(
            "SELECT resolved_account_id FROM platform_references WHERE platform_reference_id = ?",
            (reference_id,),
        ).fetchone()
        assert int(reference["resolved_account_id"]) == account_id
        candidate = connection.execute(
            """SELECT target_account_id, target_reference_id, current_state
                 FROM attribution_match_candidates"""
        ).fetchone()
        assert int(candidate["target_account_id"]) == account_id
        assert candidate["target_reference_id"] == reference_id  # provenance kept

        # The normal stable-id confirmation now works — one identity.
        candidate_id = int(
            connection.execute(
                "SELECT attribution_candidate_id FROM attribution_match_candidates"
            ).fetchone()[0]
        )
        confirmed = service.review(f"attribution:{candidate_id}", "confirmed")
        assert confirmed["identity_id"] is not None
        members = connection.execute(
            """SELECT account_id FROM identity_accounts
                WHERE identity_id = ?""",
            (confirmed["identity_id"],),
        ).fetchall()
        assert [int(row["account_id"]) for row in members] == [account_id]
        entity_member = connection.execute(
            """SELECT attribution_entity_id FROM identity_attribution_entities
                WHERE identity_id = ?""",
            (confirmed["identity_id"],),
        ).fetchone()
        assert int(entity_member["attribution_entity_id"]) == entity_id

        # Release reverses the live binding state only: the confirmed
        # candidate keeps its decision and membership.
        released = service.release_handle_reference(reference_id)
        assert released["decision"] == "released"
        assert released["candidates_untargeted"] == 0  # none pending anymore
        reference = connection.execute(
            "SELECT resolved_account_id FROM platform_references WHERE platform_reference_id = ?",
            (reference_id,),
        ).fetchone()
        assert reference["resolved_account_id"] is None
        ledger = connection.execute(
            """SELECT decision FROM handle_binding_decisions
                WHERE platform_reference_id = ? ORDER BY rowid""",
            (reference_id,),
        ).fetchall()
        assert [row["decision"] for row in ledger] == ["bound", "released"]
        still_member = connection.execute(
            """SELECT COUNT(*) FROM identity_accounts WHERE account_id = ?""",
            (account_id,),
        ).fetchone()[0]
        assert still_member == 1


def test_bind_rediscover_release_leaves_no_stale_target(tmp_path: Path) -> None:
    """Operator review round 2, finding 1: the candidate generator used to
    clear target_reference_id when a reference resolved, so a re-discovery
    between bind and release stranded the account target — release predi-
    cates on the reference, and confirm would accept the stale target. The
    full cycle must leave the candidate pending with NO account target."""
    from media_catalog.discovery import DiscoveryService

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        reference_id, account_id, _entity_id = _binding_fixture(connection)
        service = DiscoveryService(database)

        # Bind: the reference resolves and the candidate retargets.
        service.bind_handle_reference(reference_id, account_id)
        candidate_id = int(
            connection.execute(
                "SELECT attribution_candidate_id FROM attribution_match_candidates"
            ).fetchone()[0]
        )

        # A re-discovery observes the same directory URL while the binding
        # is live: the generator upserts the resolved candidate — and MUST
        # retain the reference (claim provenance), not clear it.
        service.discover()
        row = connection.execute(
            """SELECT target_account_id, target_reference_id, current_state
                 FROM attribution_match_candidates
                WHERE attribution_candidate_id = ?""",
            (candidate_id,),
        ).fetchone()
        assert int(row["target_account_id"]) == account_id
        assert row["target_reference_id"] == reference_id

        # Release: the live state reverses — no stale confirmable target.
        released = service.release_handle_reference(reference_id)
        assert released["decision"] == "released"
        assert released["candidates_untargeted"] == 1
        row = connection.execute(
            """SELECT target_account_id, target_reference_id, current_state
                 FROM attribution_match_candidates
                WHERE attribution_candidate_id = ?""",
            (candidate_id,),
        ).fetchone()
        assert row["target_account_id"] is None
        assert row["target_reference_id"] == reference_id
        assert row["current_state"] == "pending"

        # Confirming after release fails closed on the handle reference —
        # no stale target survives the cycle.
        with pytest.raises(ValueError, match="handle reference"):
            service.review(f"attribution:{candidate_id}", "confirmed")

        # A later re-discovery of the unresolved reference must not
        # resurrect anything (COALESCE keeps the released NULL).
        service.discover()
        row = connection.execute(
            """SELECT target_account_id FROM attribution_match_candidates
                WHERE attribution_candidate_id = ?""",
            (candidate_id,),
        ).fetchone()
        assert row["target_account_id"] is None


def test_binding_fail_closed_guards(tmp_path: Path) -> None:
    from media_catalog.discovery import DiscoveryService

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        reference_id, account_id, _entity_id = _binding_fixture(connection)
        service = DiscoveryService(database)

        # No handle history: a fresh x account cannot bind.
        x_platform = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'x'"
        ).fetchone()["platform_id"]
        other = inserted_id(
            connection.execute(
                """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                          last_seen_at)
                   VALUES (?, '7002', ?, ?)""",
                (x_platform, EARLY, LATE),
            )
        )
        connection.commit()
        with pytest.raises(ValueError, match="no temporal evidence"):
            service.bind_handle_reference(reference_id, other)

        # Wrong platform: a pixiv account never binds an x reference.
        pixiv_platform = connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
        ).fetchone()["platform_id"]
        pixiv_account = inserted_id(
            connection.execute(
                """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                          last_seen_at)
                   VALUES (?, '1001', ?, ?)""",
                (pixiv_platform, EARLY, LATE),
            )
        )
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, handle,
                                              snapshot_digest)
               VALUES (?, ?, 'd_rex_art', ?)""",
            (pixiv_account, EARLY, hashlib.sha256(b"pixiv").hexdigest()),
        )
        connection.commit()
        with pytest.raises(ValueError, match="platform does not match"):
            service.bind_handle_reference(reference_id, pixiv_account)

        # Unknown reference / non-handle reference fail closed.
        with pytest.raises(ValueError, match="not found"):
            service.bind_handle_reference(999999, account_id)
        # A stable-id reference never enters the binding path.
        connection.execute(
            """INSERT INTO platform_references
                   (platform_id, instance_host, object_kind, identifier_kind,
                    native_identifier, canonical_target_url, recognizer_name,
                    recognizer_version)
               VALUES (?, '', 'account', 'stable_id', '1001',
                       'https://www.pixiv.net/users/1001', 'pixiv-user', 'v1')""",
            (pixiv_platform,),
        )
        stable_reference_id = int(
            connection.execute(
                """SELECT platform_reference_id FROM platform_references
                    WHERE identifier_kind = 'stable_id'"""
            ).fetchone()[0]
        )
        connection.commit()
        with pytest.raises(ValueError, match="only handle-kind"):
            service.bind_handle_reference(stable_reference_id, account_id)
        with pytest.raises(ValueError, match="not bound"):
            service.release_handle_reference(reference_id)

        # Binding a different account requires release first.
        service.bind_handle_reference(reference_id, account_id)
        with pytest.raises(ValueError, match="already bound"):
            service.bind_handle_reference(reference_id, other)
        # Double release fails.
        service.release_handle_reference(reference_id)
        with pytest.raises(ValueError, match="not bound"):
            service.release_handle_reference(reference_id)


def test_binding_decision_ledger_is_append_only(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        reference_id, account_id, _entity_id = _binding_fixture(connection)
        connection.execute(
            """INSERT INTO handle_binding_decisions
                   (platform_reference_id, account_id, decision, decided_at)
               VALUES (?, ?, 'bound', ?)""",
            (reference_id, account_id, LATE),
        )
        decision_id = int(
            connection.execute(
                "SELECT handle_binding_decision_id FROM handle_binding_decisions"
            ).fetchone()[0]
        )
        connection.commit()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE handle_binding_decisions SET note = 'x'"
                " WHERE handle_binding_decision_id = ?",
                (decision_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM handle_binding_decisions WHERE handle_binding_decision_id = ?",
                (decision_id,),
            )
