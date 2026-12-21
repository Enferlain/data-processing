"""Attribution candidate confirmation joins identities (bead data-processing-nw9).

Confirming an attribution candidate used to flip state and stop.  These
tests pin the full participation: stable-id reference resolution (metadata-
empty account created, reference resolved, candidate retargeted with the
reference retained as claim provenance), identity membership with candidate
+ decision provenance (entities direct members, accounts members not
bridges), handle-reference deferral, conflict detection recorded append-only
and failing closed, reversal recomputing mixed account/entity components,
and query/eligibility surfaces.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService

NOW = "2026-11-05T12:00:00Z"

PIXIV_USER_URL = "https://www.pixiv.net/users/12345"
PIXIV_USER_URL_2 = "https://www.pixiv.net/users/67890"


def _seed_entity(catalog: Path, platform_key: str, provider_id: str, urls: tuple[str, ...]) -> int:
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        connection.execute(
            "INSERT OR IGNORE INTO platforms (platform_key) VALUES (?)", (platform_key,)
        )
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = ?),
                       ?, 'test-adapter-v1', 'available', ?, ?)""",
            (platform_key, provider_id, NOW, NOW),
        )
        entity_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.executemany(
            """INSERT INTO attribution_urls
                   (attribution_entity_id, url, observed_at) VALUES (?, ?, ?)""",
            [(entity_id, url, NOW) for url in urls],
        )
        connection.commit()
        return entity_id


def _seed_pixiv_account(catalog: Path, native_id: str) -> int:
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                       ?, ?, ?)""",
            (native_id, NOW, NOW),
        )
        connection.commit()
        return int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])


def _candidate_row(catalog: Path, entity_id: int) -> sqlite3.Row:
    with CatalogDatabase(catalog) as database:
        row = database.connection.execute(
            """SELECT c.attribution_candidate_id, c.target_account_id,
                      c.target_reference_id, c.current_state
                 FROM attribution_match_candidates c
                WHERE c.subject_attribution_id = ?""",
            (entity_id,),
        ).fetchone()
    assert row is not None, "attribution URL must become a candidate"
    return row


def _open(catalog: Path) -> CatalogDatabase:
    return CatalogDatabase(catalog)


def test_confirm_stable_reference_resolves_and_joins_identity(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL,))
    with _open(catalog) as database:
        DiscoveryService(database).discover()

    candidate = _candidate_row(catalog, entity_id)
    assert candidate["target_account_id"] is None  # reference-targeted
    reference_id = int(candidate["target_reference_id"])

    with _open(catalog) as database:
        reviewed = DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )
        assert reviewed["identity_id"] is not None
        connection = database.connection
        # The metadata-empty account exists from platform + native id only.
        account = connection.execute(
            """SELECT a.account_id, a.native_account_id, a.availability, p.platform_key
                 FROM accounts a JOIN platforms p USING(platform_id)
                WHERE p.platform_key = 'pixiv'"""
        ).fetchone()
        assert account is not None
        assert account["native_account_id"] == "12345"
        assert account["availability"] == "unknown"
        # The reference resolved and the candidate carries the account target
        # while RETAINING the reference (claim provenance).
        reference = connection.execute(
            "SELECT resolved_account_id FROM platform_references WHERE platform_reference_id = ?",
            (reference_id,),
        ).fetchone()
        assert int(reference["resolved_account_id"]) == int(account["account_id"])
        retargeted = connection.execute(
            """SELECT target_account_id, target_reference_id, current_state
                 FROM attribution_match_candidates
                WHERE attribution_candidate_id = ?""",
            (candidate["attribution_candidate_id"],),
        ).fetchone()
        assert int(retargeted["target_account_id"]) == int(account["account_id"])
        assert retargeted["target_reference_id"] == reference_id
        assert retargeted["current_state"] == "confirmed"
        # One identity holds the entity and the account; the entity carries
        # candidate + decision provenance.
        membership = connection.execute(
            """SELECT iae.identity_id, iae.attribution_candidate_id, iae.decision_id
                 FROM identity_attribution_entities iae
                WHERE iae.attribution_entity_id = ?""",
            (entity_id,),
        ).fetchone()
        assert membership is not None
        assert int(membership["attribution_candidate_id"]) == int(
            candidate["attribution_candidate_id"]
        )
        assert int(membership["decision_id"]) == int(reviewed["decision_id"])
        account_member = connection.execute(
            """SELECT identity_id FROM identity_accounts
                WHERE account_id = ?""",
            (account["account_id"],),
        ).fetchone()
        assert int(account_member["identity_id"]) == int(membership["identity_id"])
        # Account-side provenance stays NULL: the entity row carries it.
        provenance = connection.execute(
            """SELECT account_candidate_id, decision_id FROM identity_accounts
                WHERE account_id = ?""",
            (account["account_id"],),
        ).fetchone()
        assert provenance["account_candidate_id"] is None
        assert provenance["decision_id"] is None


def test_confirm_when_account_already_exists_creates_no_duplicate(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL,))
    _seed_pixiv_account(catalog, "12345")
    with _open(catalog) as database:
        DiscoveryService(database).discover()

    candidate = _candidate_row(catalog, entity_id)
    with _open(catalog) as database:
        DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )
        accounts = database.connection.execute(
            """SELECT COUNT(*) FROM accounts a JOIN platforms p USING(platform_id)
                WHERE p.platform_key = 'pixiv' AND a.native_account_id = '12345'"""
        ).fetchone()[0]
    assert accounts == 1
    with _open(catalog) as database:
        members = database.connection.execute("SELECT COUNT(*) FROM identity_accounts").fetchone()[
            0
        ]
    assert members == 1


def test_two_entities_join_one_identity_directly(tmp_path: Path) -> None:
    """e621 d-rex + danbooru d-rex confirmed to the same account: both
    entities are direct members of one identity — the account is a member,
    not a bridge, and no social account needed to pre-exist."""
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    e621_entity = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL,))
    danbooru_entity = _seed_entity(catalog, "danbooru", "9001", (PIXIV_USER_URL,))
    with _open(catalog) as database:
        DiscoveryService(database).discover()

    for entity_id in (e621_entity, danbooru_entity):
        candidate = _candidate_row(catalog, entity_id)
        with _open(catalog) as database:
            DiscoveryService(database).review(
                f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
            )
    with _open(catalog) as database:
        connection = database.connection
        identities = [
            int(row[0])
            for row in connection.execute(
                """SELECT identity_id FROM identity_attribution_entities
                    WHERE attribution_entity_id IN (?, ?)
                    ORDER BY attribution_entity_id""",
                (e621_entity, danbooru_entity),
            )
        ]
        assert identities[0] == identities[1], "both entities must share one identity"
        entity_members = connection.execute(
            "SELECT COUNT(*) FROM identity_attribution_entities"
        ).fetchone()[0]
        account_members = connection.execute("SELECT COUNT(*) FROM identity_accounts").fetchone()[0]
    assert entity_members == 2
    assert account_members == 1


def test_conflicting_stable_id_records_conflict_and_fails_closed(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    # The e621 entity claims two pixiv accounts; the danbooru entity claims
    # the second one first, so the e621 entity's second confirmation would
    # have to merge two different identities.
    first = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL, PIXIV_USER_URL_2))
    second = _seed_entity(catalog, "danbooru", "9001", (PIXIV_USER_URL_2,))
    with _open(catalog) as database:
        DiscoveryService(database).discover()

    with _open(catalog) as database:
        rows = database.connection.execute(
            """SELECT attribution_candidate_id, target_reference_id
                 FROM attribution_match_candidates
                WHERE subject_attribution_id = ? ORDER BY attribution_candidate_id""",
            (first,),
        ).fetchall()
        first_candidates = [dict(row) for row in rows]
    assert len(first_candidates) == 2
    second_candidate = _candidate_row(catalog, second)

    # First entity -> account 12345; second entity -> account 67890.
    with _open(catalog) as database:
        DiscoveryService(database).review(
            f"attribution:{first_candidates[0]['attribution_candidate_id']}", "confirmed"
        )
        DiscoveryService(database).review(
            f"attribution:{second_candidate['attribution_candidate_id']}", "confirmed"
        )

    # First entity -> account 67890: the entity is in one identity, the
    # account in another — conflicting stable ids.
    with _open(catalog) as database:
        with pytest.raises(ValueError, match="identity conflict"):
            DiscoveryService(database).review(
                f"attribution:{first_candidates[1]['attribution_candidate_id']}",
                "confirmed",
            )
        connection = database.connection
        # The conflict is recorded append-only; nothing confirmed.
        conflicts = connection.execute(
            """SELECT conflict_kind, detail FROM attribution_identity_conflicts"""
        ).fetchall()
        assert len(conflicts) == 1
        assert conflicts[0]["conflict_kind"] == "conflicting_stable_id"
        assert "identity" in str(conflicts[0]["detail"])
        state = connection.execute(
            "SELECT current_state FROM attribution_match_candidates"
            " WHERE attribution_candidate_id = ?",
            (first_candidates[1]["attribution_candidate_id"],),
        ).fetchone()
        assert state["current_state"] == "pending"
        decisions = connection.execute(
            "SELECT COUNT(*) FROM attribution_candidate_decisions"
            " WHERE attribution_candidate_id = ?",
            (first_candidates[1]["attribution_candidate_id"],),
        ).fetchone()[0]
        assert decisions == 0
        entities = connection.execute(
            "SELECT COUNT(*) FROM identity_attribution_entities"
        ).fetchone()[0]
    assert entities == 2  # only the two confirmed memberships


def test_rejected_prior_records_conflict_and_same_candidate_rereviews(
    tmp_path: Path,
) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL,))
    with _open(catalog) as database:
        DiscoveryService(database).discover()

    first_candidate = _candidate_row(catalog, entity_id)
    with _open(catalog) as database:
        DiscoveryService(database).review(
            f"attribution:{first_candidate['attribution_candidate_id']}", "rejected"
        )

    # A second candidate pairing the same entity with the same account
    # (new evidence would produce a new candidate row).
    with _open(catalog) as database:
        connection = database.connection
        cursor = connection.execute(
            """INSERT INTO attribution_match_candidates
                   (candidate_key, subject_attribution_id, target_reference_id,
                    relation_kind, current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'pending', 'calibrated-v1', ?, ?)""",
            (
                "b" * 64,
                entity_id,
                first_candidate["target_reference_id"],
                NOW,
                NOW,
            ),
        )
        second_id = int(cursor.lastrowid)
        connection.commit()

    with _open(catalog) as database:
        with pytest.raises(ValueError, match="rejected this same-identity pairing"):
            DiscoveryService(database).review(f"attribution:{second_id}", "confirmed")
        conflicts = database.connection.execute(
            "SELECT conflict_kind FROM attribution_identity_conflicts"
        ).fetchall()
        assert [row["conflict_kind"] for row in conflicts] == ["rejected_same_identity"]

        # Re-reviewing the SAME rejected candidate is a normal change of
        # mind, not a conflict: the confirm proceeds.
        reviewed = DiscoveryService(database).review(
            f"attribution:{first_candidate['attribution_candidate_id']}", "confirmed"
        )
        assert reviewed["identity_id"] is not None


def test_reversal_removes_membership_and_empties_identity(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL,))
    with _open(catalog) as database:
        DiscoveryService(database).discover()
    candidate = _candidate_row(catalog, entity_id)
    with _open(catalog) as database:
        DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )

    with _open(catalog) as database:
        DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "rejected"
        )
        connection = database.connection
        assert (
            connection.execute("SELECT COUNT(*) FROM identity_attribution_entities").fetchone()[0]
            == 0
        )
        assert connection.execute("SELECT COUNT(*) FROM identity_accounts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM identities").fetchone()[0] == 0
        # The decision ledger retains both decisions.
        decisions = connection.execute(
            """SELECT decision FROM attribution_candidate_decisions
                WHERE attribution_candidate_id = ? ORDER BY rowid""",
            (candidate["attribution_candidate_id"],),
        ).fetchall()
    assert [row["decision"] for row in decisions] == ["confirmed", "rejected"]


def test_reversal_keeps_residual_component(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL, PIXIV_USER_URL_2))
    with _open(catalog) as database:
        DiscoveryService(database).discover()
    with _open(catalog) as database:
        rows = database.connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE subject_attribution_id = ? ORDER BY attribution_candidate_id""",
            (entity_id,),
        ).fetchall()
        candidate_ids = [int(row[0]) for row in rows]
    assert len(candidate_ids) == 2
    for candidate_id in candidate_ids:
        with _open(catalog) as database:
            DiscoveryService(database).review(f"attribution:{candidate_id}", "confirmed")

    # Reverse one claim: the entity keeps the other account.
    with _open(catalog) as database:
        DiscoveryService(database).review(f"attribution:{candidate_ids[0]}", "rejected")
        connection = database.connection
        entity_row = connection.execute(
            "SELECT identity_id FROM identity_attribution_entities WHERE attribution_entity_id = ?",
            (entity_id,),
        ).fetchone()
        assert entity_row is not None
        identity_id = int(entity_row[0])
        account_members = connection.execute(
            "SELECT COUNT(*) FROM identity_accounts WHERE identity_id = ?",
            (identity_id,),
        ).fetchone()[0]
    assert account_members == 1


def test_account_side_reversal_keeps_entity_membership(tmp_path: Path) -> None:
    """The mixed-component rebuild: reversing an ACCOUNT candidate must not
    drop an account that an attribution claim still holds, and must not
    orphan the entity membership."""
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL,))
    with _open(catalog) as database:
        DiscoveryService(database).discover()
    candidate = _candidate_row(catalog, entity_id)
    with _open(catalog) as database:
        DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )
        pixiv_account_id = int(
            database.connection.execute(
                """SELECT a.account_id FROM accounts a JOIN platforms p USING(platform_id)
                WHERE p.platform_key = 'pixiv' AND a.native_account_id = '12345'"""
            ).fetchone()[0]
        )

    # A second account, joined to the pixiv account by an account candidate.
    with _open(catalog) as database:
        connection = database.connection
        connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'x'),
                       '9001', ?, ?)""",
            (NOW, NOW),
        )
        x_account_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO account_match_candidates
                   (candidate_key, subject_account_id, target_account_id, relation_kind,
                    current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'pending', 'calibrated-v1', ?, ?)""",
            ("c" * 64, pixiv_account_id, x_account_id, NOW, NOW),
        )
        account_candidate_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.commit()
        DiscoveryService(database).review(f"account:{account_candidate_id}", "confirmed")

        # Identity now spans the entity, pixiv, and x accounts.
        members = connection.execute(
            """SELECT COUNT(*) FROM identity_accounts ia
                 JOIN identity_attribution_entities iae USING(identity_id)
                WHERE iae.attribution_entity_id = ?""",
            (entity_id,),
        ).fetchone()[0]
        assert members == 2

        # Reverse the account candidate: the attribution claim still holds
        # the pixiv account, and the entity keeps its membership.
        DiscoveryService(database).review(f"account:{account_candidate_id}", "rejected")
        entity_row = connection.execute(
            "SELECT identity_id FROM identity_attribution_entities WHERE attribution_entity_id = ?",
            (entity_id,),
        ).fetchone()
        assert entity_row is not None
        pixiv_row = connection.execute(
            "SELECT identity_id FROM identity_accounts WHERE account_id = ?",
            (pixiv_account_id,),
        ).fetchone()
        x_row = connection.execute(
            "SELECT identity_id FROM identity_accounts WHERE account_id = ?",
            (x_account_id,),
        ).fetchone()
        assert pixiv_row is not None
        assert int(pixiv_row["identity_id"]) == int(entity_row["identity_id"])
        assert x_row is None  # the reversed account lost its membership


def test_match_show_reports_identity_members(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "24584", (PIXIV_USER_URL,))
    with _open(catalog) as database:
        DiscoveryService(database).discover()
    candidate = _candidate_row(catalog, entity_id)
    with _open(catalog) as database:
        shown = DiscoveryService(database).candidate(
            f"attribution:{candidate['attribution_candidate_id']}"
        )
    assert shown["identity"] is None  # pending: no membership yet

    with _open(catalog) as database:
        DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )
        shown = DiscoveryService(database).candidate(
            f"attribution:{candidate['attribution_candidate_id']}"
        )
    identity = shown["identity"]
    assert identity is not None
    assert [member["platform"] for member in identity["accounts"]] == ["pixiv"]
    assert identity["accounts"][0]["native_account_id"] == "12345"
    assert len(identity["attribution_entities"]) == 1
    assert identity["attribution_entities"][0]["attribution_entity_id"] == entity_id


def test_conflict_rows_are_append_only(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        _seed_entity_row(connection)
        connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                       '1', ?, ?)""",
            (NOW, NOW),
        )
        connection.execute(
            """INSERT INTO attribution_match_candidates
                   (candidate_key, subject_attribution_id, target_account_id,
                    relation_kind, current_state, score_version, created_at, updated_at)
               VALUES (?, 1, 1, 'same_identity', 'pending', 'v1', ?, ?)""",
            ("d" * 64, NOW, NOW),
        )
        candidate_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO attribution_identity_conflicts
                   (attribution_candidate_id, conflict_kind, detail, created_at)
               VALUES (?, 'rejected_same_identity', 'test', ?)""",
            (candidate_id, NOW),
        )
        conflict_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.commit()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE attribution_identity_conflicts SET detail = 'x'"
                " WHERE attribution_conflict_id = ?",
                (conflict_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM attribution_identity_conflicts WHERE attribution_conflict_id = ?",
                (conflict_id,),
            )


def test_membership_rows_are_append_safe_and_unique(tmp_path: Path) -> None:
    """identity_attribution_entities holds one identity per entity."""
    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog) as database:
        connection = database.connection
        connection.execute("INSERT INTO identities (created_at) VALUES (?)", (NOW,))
        first = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute("INSERT INTO identities (created_at) VALUES (?)", (NOW,))
        second = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        _seed_entity_row(connection)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO identity_attribution_entities
                       (identity_id, attribution_entity_id, added_at)
                   VALUES (?, 1, ?)""",
                (first, NOW),
            )
            connection.execute(
                """INSERT INTO identity_attribution_entities
                       (identity_id, attribution_entity_id, added_at)
                   VALUES (?, 1, ?)""",
                (second, NOW),
            )
            connection.commit()


def test_confirmed_entity_is_eligible_expansion_target(tmp_path: Path) -> None:
    """A confirmed e621 tag entity remains an eligible explicit
    library-expansion target after joining an identity."""
    from media_catalog.library import plan_library_expansion
    from media_catalog.persistence.writer import CatalogWriter
    from media_catalog.records import TagObservationRecord

    catalog = tmp_path / "catalog.sqlite3"
    with _open(catalog):
        pass
    entity_id = _seed_entity(catalog, "e621", "tag:12345", (PIXIV_USER_URL,))
    with _open(catalog) as database:
        writer = CatalogWriter(database)
        with database.transaction():
            writer.upsert_tag_record(
                TagObservationRecord(
                    platform="e621",
                    category="artist",
                    normalized_name="fluffy_foxy",
                    provider_spelling="fluffy_foxy",
                    observed_at=NOW,
                    normalization_version="provider-tag-v1",
                    provider_tag_id="12345",
                    native_category="artist",
                    native_category_code=1,
                )
            )
        DiscoveryService(database).discover()
    candidate = _candidate_row(catalog, entity_id)
    with _open(catalog) as database:
        reviewed = DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )
        assert reviewed["identity_id"] is not None
        pixiv_account_id = int(
            database.connection.execute(
                """SELECT a.account_id FROM accounts a
                     JOIN platforms p USING(platform_id)
                    WHERE p.platform_key = 'pixiv' AND a.native_account_id = '12345'"""
            ).fetchone()[0]
        )
        plan = plan_library_expansion(
            database,
            f"account:{pixiv_account_id}",
            target=f"attribution:{entity_id}",
            selection_note="operator selected the confirmed provider artist tag",
        )
    assert plan.executable is True


def _seed_entity_row(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT OR IGNORE INTO platforms (platform_key) VALUES ('e621')")
    connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                availability, first_seen_at, last_seen_at)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                   '24584', 'test-adapter-v1', 'available', ?, ?)""",
        (NOW, NOW),
    )
    connection.commit()
