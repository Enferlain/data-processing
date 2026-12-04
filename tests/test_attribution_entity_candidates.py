"""Direct attribution-to-attribution candidates (bead data-processing-eiw).

Two attribution entities claiming the same identity had no direct review
path: the candidate schema was account-targeted only.  An artist directory
listing another provider's artist record now candidates the entity pair,
confirmation joins them into one identity directly (no intermediary
account), conflicts and reversal behave like every other target family.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService

NOW = "2026-11-05T12:00:00Z"

DANBOORU_ARTIST_URL = "https://danbooru.donmai.us/artists/42"


def _seed_entities(catalog: Path) -> tuple[int, int]:
    """An e621 artist entity whose directory URLs list a danbooru artist
    record, and the retained danbooru entity for that record."""
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        connection.execute("INSERT OR IGNORE INTO platforms (platform_key) VALUES ('e621')")
        connection.execute("INSERT OR IGNORE INTO platforms (platform_key) VALUES ('danbooru')")
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    instance_host, availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       '24584', 'e621-native-v2', '', 'available', ?, ?)""",
            (NOW, NOW),
        )
        e621_entity = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    instance_host, availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'),
                       '42', 'danbooru-native-v2', 'danbooru.donmai.us',
                       'available', ?, ?)""",
            (NOW, NOW),
        )
        danbooru_entity = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO attribution_urls (attribution_entity_id, url, observed_at)
               VALUES (?, ?, ?)""",
            (e621_entity, DANBOORU_ARTIST_URL, NOW),
        )
        connection.execute(
            """INSERT INTO attribution_names (attribution_entity_id, name, name_kind,
                                              observed_at)
               VALUES (?, 'd-rex', 'primary', ?)""",
            (e621_entity, NOW),
        )
        connection.commit()
        return e621_entity, danbooru_entity


def _entity_candidate_row(connection: sqlite3.Connection, subject_id: int) -> sqlite3.Row:
    row = connection.execute(
        """SELECT c.attribution_candidate_id, c.target_attribution_id,
                  c.target_reference_id, c.target_account_id, c.current_state
             FROM attribution_match_candidates c
            WHERE c.subject_attribution_id = ?
              AND c.target_attribution_id IS NOT NULL""",
        (subject_id,),
    ).fetchone()
    assert row is not None, "entity-pair candidate must exist"
    return row


def test_artist_directory_listing_candidates_the_entity_pair(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    e621_entity, danbooru_entity = _seed_entities(catalog)
    with CatalogDatabase(catalog) as database:
        report = DiscoveryService(database).discover()
        assert report.status == "complete"
        connection = database.connection
        row = _entity_candidate_row(connection, e621_entity)
        assert int(row["target_attribution_id"]) == danbooru_entity
        assert row["target_reference_id"] is None  # resolved target
        assert row["target_account_id"] is None  # no account involved
        assert row["current_state"] == "pending"
        evidence = connection.execute(
            """SELECT e.evidence_kind, e.stance, e.strength
                 FROM attribution_candidate_evidence ce
                 JOIN match_evidence e USING (evidence_id)
                WHERE ce.attribution_candidate_id = ?""",
            (row["attribution_candidate_id"],),
        ).fetchall()
        assert evidence and evidence[0]["evidence_kind"] == "official_link"
        assert evidence[0]["stance"] == "supports"
        # The reference is retained on the observation for provenance.
        reference = connection.execute(
            """SELECT object_kind, identifier_kind FROM platform_references
                WHERE platform_reference_id = (
                    SELECT platform_reference_id FROM link_observations
                     WHERE subject_attribution_id = ?)""",
            (e621_entity,),
        ).fetchone()
        assert reference["object_kind"] == "artist"
        assert reference["identifier_kind"] == "stable_id"


def test_confirm_entity_pair_joins_identity_without_an_account(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    e621_entity, danbooru_entity = _seed_entities(catalog)
    with CatalogDatabase(catalog) as database:
        DiscoveryService(database).discover()
        connection = database.connection
        row = _entity_candidate_row(connection, e621_entity)

        reviewed = DiscoveryService(database).review(
            f"attribution:{row['attribution_candidate_id']}", "confirmed"
        )
        assert reviewed["identity_id"] is not None

        # Two entity members, zero accounts: no intermediary account exists.
        members = connection.execute(
            """SELECT attribution_entity_id, attribution_candidate_id, decision_id
                 FROM identity_attribution_entities
                WHERE identity_id = ? ORDER BY attribution_entity_id""",
            (reviewed["identity_id"],),
        ).fetchall()
        assert [int(member["attribution_entity_id"]) for member in members] == sorted(
            (e621_entity, danbooru_entity)
        )
        assert all(
            int(member["attribution_candidate_id"]) == int(row["attribution_candidate_id"])
            for member in members
        )
        assert all(int(member["decision_id"]) == int(reviewed["decision_id"]) for member in members)
        accounts = connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        assert accounts == 0
        # match-show reports the entity members.
        shown = DiscoveryService(database).candidate(
            f"attribution:{row['attribution_candidate_id']}"
        )
        assert shown["identity"] is not None
        assert len(shown["identity"]["attribution_entities"]) == 2
        assert shown["identity"]["accounts"] == []


def test_entity_pair_cross_identity_conflict_fails_closed(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    e621_entity, danbooru_entity = _seed_entities(catalog)
    with CatalogDatabase(catalog) as database:
        # Pre-member the two entities into different identities.
        connection = database.connection
        for entity in (e621_entity, danbooru_entity):
            connection.execute("INSERT INTO identities (created_at) VALUES (?)", (NOW,))
            identity = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
            connection.execute(
                """INSERT INTO identity_attribution_entities
                       (identity_id, attribution_entity_id, added_at)
                   VALUES (?, ?, ?)""",
                (identity, entity, NOW),
            )
        connection.commit()

        DiscoveryService(database).discover()
        row = _entity_candidate_row(connection, e621_entity)
        with pytest.raises(ValueError, match="identity conflict"):
            DiscoveryService(database).review(
                f"attribution:{row['attribution_candidate_id']}", "confirmed"
            )
        conflicts = connection.execute(
            "SELECT conflict_kind FROM attribution_identity_conflicts"
        ).fetchall()
        assert [conflict["conflict_kind"] for conflict in conflicts] == ["conflicting_stable_id"]
        state = connection.execute(
            "SELECT current_state FROM attribution_match_candidates"
            " WHERE attribution_candidate_id = ?",
            (row["attribution_candidate_id"],),
        ).fetchone()
        assert state["current_state"] == "pending"


def test_entity_pair_rejected_prior_records_conflict(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    e621_entity, danbooru_entity = _seed_entities(catalog)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        DiscoveryService(database).discover()
        row = _entity_candidate_row(connection, e621_entity)
        # Reject the pair on this candidate...
        DiscoveryService(database).review(
            f"attribution:{row['attribution_candidate_id']}", "rejected"
        )
        # ...then a SECOND candidate for the same pair (new evidence would
        # produce a new candidate row) tries to confirm.
        connection.execute(
            """INSERT INTO attribution_match_candidates
                   (candidate_key, subject_attribution_id, target_attribution_id,
                    relation_kind, current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'pending', 'calibrated-v1', ?, ?)""",
            ("e" * 64, e621_entity, danbooru_entity, NOW, NOW),
        )
        second_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.commit()
        with pytest.raises(ValueError, match="rejected this same-identity entity pairing"):
            DiscoveryService(database).review(f"attribution:{second_id}", "confirmed")
        conflicts = connection.execute(
            "SELECT conflict_kind FROM attribution_identity_conflicts"
        ).fetchall()
        assert [conflict["conflict_kind"] for conflict in conflicts] == ["rejected_same_identity"]
        # Re-reviewing the SAME rejected candidate is a normal change of mind.
        reviewed = DiscoveryService(database).review(
            f"attribution:{row['attribution_candidate_id']}", "confirmed"
        )
        assert reviewed["identity_id"] is not None


def test_entity_pair_reversal_recomputes_membership(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    e621_entity, _danbooru_entity = _seed_entities(catalog)
    with CatalogDatabase(catalog) as database:
        DiscoveryService(database).discover()
        connection = database.connection
        row = _entity_candidate_row(connection, e621_entity)
        reviewed = DiscoveryService(database).review(
            f"attribution:{row['attribution_candidate_id']}", "confirmed"
        )
        identity_id = int(reviewed["identity_id"])

        # Reversal empties the identity, ledger retained.
        DiscoveryService(database).review(
            f"attribution:{row['attribution_candidate_id']}", "rejected"
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM identity_attribution_entities").fetchone()[0]
            == 0
        )
        assert connection.execute("SELECT COUNT(*) FROM identities").fetchone()[0] == 0
        decisions = connection.execute(
            """SELECT decision FROM attribution_candidate_decisions
                WHERE attribution_candidate_id = ? ORDER BY rowid""",
            (row["attribution_candidate_id"],),
        ).fetchall()
        assert [decision["decision"] for decision in decisions] == [
            "confirmed",
            "rejected",
        ]
        assert identity_id


def test_mixed_component_survives_entity_pair_reversal(tmp_path: Path) -> None:
    """An entity pair joined with an account through one entity: reversing
    the entity-pair candidate keeps the entity+account component."""
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    e621_entity, _danbooru_entity = _seed_entities(catalog)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # A pixiv account claim on the e621 entity.
        connection.execute(
            """INSERT INTO attribution_urls (attribution_entity_id, url, observed_at)
               VALUES (?, 'https://www.pixiv.net/users/1001', ?)""",
            (e621_entity, NOW),
        )
        connection.commit()
        DiscoveryService(database).discover()

        entity_pair_row = _entity_candidate_row(connection, e621_entity)
        account_row = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE subject_attribution_id = ?
                  AND target_reference_id IS NOT NULL
                  AND target_attribution_id IS NULL""",
            (e621_entity,),
        ).fetchone()
        assert account_row is not None

        # Confirm both: entity+entity+account in ONE identity.
        pair_review = DiscoveryService(database).review(
            f"attribution:{entity_pair_row['attribution_candidate_id']}", "confirmed"
        )
        account_review = DiscoveryService(database).review(
            f"attribution:{account_row['attribution_candidate_id']}", "confirmed"
        )
        assert int(account_review["identity_id"]) == int(pair_review["identity_id"])

        # Reverse the entity pair: the e621 entity keeps its account claim,
        # the danbooru entity drops out.
        DiscoveryService(database).review(
            f"attribution:{entity_pair_row['attribution_candidate_id']}", "rejected"
        )
        remaining_entities = connection.execute(
            "SELECT attribution_entity_id FROM identity_attribution_entities"
            " ORDER BY attribution_entity_id"
        ).fetchall()
        assert [int(entity["attribution_entity_id"]) for entity in remaining_entities] == [
            e621_entity
        ]
        accounts = connection.execute("SELECT COUNT(*) FROM identity_accounts").fetchone()[0]
        assert accounts == 1


def test_unresolved_artist_reference_confirms_after_retention(tmp_path: Path) -> None:
    """The reference-retained path: an artist reference whose record is not
    yet retained candidates by reference; confirming fails closed until the
    artist is fetched, then retargets and joins."""
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        connection.execute("INSERT OR IGNORE INTO platforms (platform_key) VALUES ('e621')")
        connection.execute("INSERT OR IGNORE INTO platforms (platform_key) VALUES ('danbooru')")
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    instance_host, availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       '24584', 'e621-native-v2', '', 'available', ?, ?)""",
            (NOW, NOW),
        )
        e621_entity = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        # The danbooru artist record is NOT retained yet.
        connection.execute(
            """INSERT INTO attribution_urls (attribution_entity_id, url, observed_at)
               VALUES (?, ?, ?)""",
            (e621_entity, DANBOORU_ARTIST_URL, NOW),
        )
        connection.commit()
        DiscoveryService(database).discover()

        row = connection.execute(
            """SELECT attribution_candidate_id, target_attribution_id,
                      target_reference_id
                 FROM attribution_match_candidates
                WHERE subject_attribution_id = ?""",
            (e621_entity,),
        ).fetchone()
        assert row is not None
        assert row["target_attribution_id"] is None  # unresolved at generation
        assert row["target_reference_id"] is not None

        with pytest.raises(ValueError, match="no retained entity"):
            DiscoveryService(database).review(
                f"attribution:{row['attribution_candidate_id']}", "confirmed"
            )

        # The artist record is fetched (retained) — confirm now retargets.
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    instance_host, availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'),
                       '42', 'danbooru-native-v2', 'danbooru.donmai.us',
                       'available', ?, ?)""",
            (NOW, NOW),
        )
        connection.commit()
        reviewed = DiscoveryService(database).review(
            f"attribution:{row['attribution_candidate_id']}", "confirmed"
        )
        assert reviewed["identity_id"] is not None
        retargeted = connection.execute(
            """SELECT target_attribution_id, target_reference_id
                 FROM attribution_match_candidates
                WHERE attribution_candidate_id = ?""",
            (row["attribution_candidate_id"],),
        ).fetchone()
        assert retargeted["target_attribution_id"] is not None
        assert retargeted["target_reference_id"] is not None  # provenance kept


def test_entity_target_check_and_trigger(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        connection.execute("INSERT OR IGNORE INTO platforms (platform_key) VALUES ('e621')")
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       '1', 'v1', 'available', ?, ?)""",
            (NOW, NOW),
        )
        entity = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        # All-null targets still fail the CHECK.
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute(
                """INSERT INTO attribution_match_candidates
                       (candidate_key, subject_attribution_id, relation_kind,
                        current_state, score_version, created_at, updated_at)
                   VALUES (?, ?, 'same_identity', 'pending', 'v1', ?, ?)""",
                ("f" * 64, entity, NOW, NOW),
            )
        # Entity target accepted.
        connection.execute(
            """INSERT INTO attribution_match_candidates
                   (candidate_key, subject_attribution_id, target_attribution_id,
                    relation_kind, current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'pending', 'v1', ?, ?)""",
            ("a" * 64, entity, entity, NOW, NOW),
        )
        assert (
            int(
                connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[
                    0
                ]
            )
            == 1
        )
        # The storage guard 0046 dropped and 0047 restored: candidate rows
        # are never deletable (operator review round 2, finding 5).
        with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
            connection.execute(
                "DELETE FROM attribution_match_candidates WHERE attribution_candidate_id = ?",
                (
                    int(
                        connection.execute(
                            "SELECT attribution_candidate_id FROM attribution_match_candidates"
                        ).fetchone()[0]
                    ),
                ),
            )


# ── review round 3, finding 6e (bead data-processing-gcz) ─────────────────


def _insert_pair_candidate_directly(
    connection: sqlite3.Connection, subject_id: int, target_id: int
) -> int:
    from media_catalog.discovery.support import digest

    cursor = connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_attribution_id,
                relation_kind, current_state, evidence_generation,
                score_version, created_at, updated_at)
           VALUES (?, ?, ?, 'same_identity', 'pending', 0, 'test-v1', ?, ?)""",
        (digest("test", subject_id, target_id), subject_id, target_id, NOW, NOW),
    )
    return int(cursor.lastrowid)


def _add_evidence_row(connection: sqlite3.Connection, candidate_id: int, digest_value: str) -> None:
    from media_catalog.discovery.support import digest as _digest

    connection.execute(
        """INSERT INTO match_evidence
               (evidence_digest, stance, evidence_kind, direction, strength, detector,
                detector_version, observed_at, explanation, components_json)
           VALUES (?, 'supports', 'artist_pair_lineage', 'symmetric', 'weak',
                   'work-graph', 'jmo-v2', ?, 'later evidence', '{}')""",
        (_digest("late", digest_value), NOW),
    )
    evidence_id = int(
        connection.execute(
            "SELECT evidence_id FROM match_evidence WHERE evidence_digest = ?",
            (_digest("late", digest_value),),
        ).fetchone()[0]
    )
    connection.execute(
        """INSERT INTO attribution_candidate_evidence
               (attribution_candidate_id, evidence_id) VALUES (?, ?)""",
        (candidate_id, evidence_id),
    )


def test_match_show_flags_new_evidence_after_decision(tmp_path: Path) -> None:
    """Decided candidate + later evidence: the reconsideration block
    reports the last decision, its generation, the current generation, and
    the growth — informationally; the state never changes on its own."""
    from media_catalog.discovery import DiscoveryQueries
    from media_catalog.discovery.review import MatchReviewService

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject_id, target_id = _seed_entities(catalog)
        candidate_id = _insert_pair_candidate_directly(connection, subject_id, target_id)
        connection.commit()

        service = MatchReviewService(database)
        service.review(f"attribution:{candidate_id}", "confirmed", note="operator decision")
        connection.commit()

        # Pre-growth: decided, no new evidence.
        before = DiscoveryQueries(connection).candidate(f"attribution:{candidate_id}")
        assert before["reconsideration"] == {
            "decided": True,
            "last_decision": "confirmed",
            "decision_evidence_generation": 0,
            "current_evidence_generation": 0,
            "new_evidence_since_decision": False,
        }

        # Evidence arrives AFTER the decision: generation grows, state does
        # not move.
        _add_evidence_row(connection, candidate_id, "growth")
        connection.execute(
            "UPDATE attribution_match_candidates SET evidence_generation = 1"
            " WHERE attribution_candidate_id = ?",
            (candidate_id,),
        )
        connection.commit()

        after = DiscoveryQueries(connection).candidate(f"attribution:{candidate_id}")
        block = after["reconsideration"]
        assert block["decided"] is True
        assert block["last_decision"] == "confirmed"
        assert block["decision_evidence_generation"] == 0
        assert block["current_evidence_generation"] == 1
        assert block["new_evidence_since_decision"] is True
        assert after["candidate"]["current_state"] == "confirmed"  # unchanged


def test_matches_listing_flags_decided_candidates_with_new_evidence(tmp_path: Path) -> None:
    """The listing surfaces the same signal per row; undecided candidates
    report cleanly."""
    from media_catalog.discovery import DiscoveryQueries
    from media_catalog.discovery.review import MatchReviewService

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject_id, target_id = _seed_entities(catalog)
        decided = _insert_pair_candidate_directly(connection, subject_id, target_id)
        undecided = _insert_pair_candidate_directly(connection, target_id, subject_id)
        connection.commit()

        MatchReviewService(database).review(f"attribution:{decided}", "rejected")
        connection.commit()

        _add_evidence_row(connection, decided, "late-a")
        connection.execute(
            "UPDATE attribution_match_candidates SET evidence_generation = 1"
            " WHERE attribution_candidate_id = ?",
            (decided,),
        )
        connection.commit()

        listing = DiscoveryQueries(connection).candidates(kind="attribution")
        flags = {
            item["match_ref"]: item["new_evidence_since_decision"] for item in listing["results"]
        }
        assert flags[f"attribution:{decided}"] is True
        assert flags[f"attribution:{undecided}"] is False
