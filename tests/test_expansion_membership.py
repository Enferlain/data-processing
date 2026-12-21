"""Library expansion composition across membership (bead data-processing-9gm).

Operator review finding 4: four composition gaps — attribution entities
could not seed expansion, numeric e621 records stayed ineligible despite
retained tag links, the sibling enumeration dropped accounts membered
exclusively through attribution decisions, and post seeds ignored resolved
artist membership.  These tests pin the composed behavior.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from media_catalog.adapters.e621.config import ADAPTER_VERSION
from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService
from media_catalog.library import plan_library_expansion
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    AccountRecord,
    AttributionRecord,
    PostRecord,
    TagObservationRecord,
)

NOW = "2026-11-05T12:00:00Z"
TAG_ID = "12345"


def _e621_tag(
    writer: CatalogWriter,
    *,
    provider_tag_id: str = TAG_ID,
    name: str = "fluffy_foxy",
) -> None:
    writer.upsert_tag_record(
        TagObservationRecord(
            platform="e621",
            category="artist",
            normalized_name=name,
            provider_spelling=name,
            observed_at=NOW,
            normalization_version="provider-tag-v1",
            provider_tag_id=provider_tag_id,
            native_category="artist",
            native_category_code=1,
        )
    )


def _e621_entity(writer: CatalogWriter, provider_id: str, urls: tuple[str, ...]) -> int:
    return writer.upsert_attribution(
        AttributionRecord(
            "e621",
            provider_id,
            ADAPTER_VERSION,
            NOW,
            primary_name="fluffy_foxy",
            urls=urls,
        )
    ).id


def _tag_id(connection: sqlite3.Connection, provider_tag_id: str) -> int:
    return int(
        connection.execute(
            "SELECT tag_id FROM tags WHERE provider_tag_id = ?", (provider_tag_id,)
        ).fetchone()[0]
    )


def _insert_entity_pair_candidate(connection: sqlite3.Connection, subject: int, target: int) -> int:
    cursor = connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_attribution_id,
                relation_kind, current_state, score_version, created_at, updated_at)
           VALUES (?, ?, ?, 'same_identity', 'pending', 'calibrated-v1', ?, ?)""",
        ("e" * 64, subject, target, NOW, NOW),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def test_attribution_entity_seed_plans_its_identity_members(tmp_path: Path) -> None:
    """Finding 4a: an entity seed anchors 'everything confirmed to be artist
    X' — the seed resolves as an explicit target and its identity's account
    and entity members enumerate under CONFIRMED authority."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _e621_tag(writer)
            seed_entity = _e621_entity(
                writer, f"tag:{TAG_ID}", ("https://www.pixiv.net/users/1001",)
            )
            _e621_tag(writer, provider_tag_id="77777", name="fluffy_foxy_2")
            sibling_entity = _e621_entity(
                writer, "tag:77777", ("https://www.pixiv.net/users/1002",)
            )
        DiscoveryService(database).discover()
        connection = database.connection

        pair_id = _insert_entity_pair_candidate(connection, seed_entity, sibling_entity)
        connection.commit()
        DiscoveryService(database).review(f"attribution:{pair_id}", "confirmed")
        # The seed's directory URL candidates the pixiv account: confirming
        # it adds the account to the same identity.
        account_candidate = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE subject_attribution_id = ? AND target_reference_id IS NOT NULL""",
            (seed_entity,),
        ).fetchone()
        assert account_candidate is not None
        DiscoveryService(database).review(
            f"attribution:{account_candidate['attribution_candidate_id']}", "confirmed"
        )

        plan = plan_library_expansion(database, f"attribution:{seed_entity}")

    explicit = [choice for choice in plan.choices if choice.authority.mode.value == "explicit"]
    assert len(explicit) == 1
    assert explicit[0].target.catalog_id == seed_entity
    confirmed = [choice for choice in plan.choices if choice.authority.mode.value == "confirmed"]
    confirmed_by_kind = {
        choice.target.catalog_id
        for choice in confirmed
        if choice.target.kind.value == "attribution"
    }
    assert confirmed_by_kind == {sibling_entity}
    account_confirmed = [choice for choice in confirmed if choice.target.kind.value == "account"]
    assert len(account_confirmed) == 1
    # The account was membered through the attribution decision: its
    # reference cites that candidate, not a fabricated account candidate.
    assert account_confirmed[0].authority.reference is not None
    assert account_confirmed[0].authority.reference.startswith("attribution_candidate:")


def test_entity_seed_without_capability_surfaces_exclusion(tmp_path: Path) -> None:
    """A capability-less entity seed plans zero targets and names the
    reason (x declares no attribution expansion capability)."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        connection = database.connection
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'x'),
                       'x-entity-1', 'test-v1', 'available', ?, ?)""",
            (NOW, NOW),
        )
        entity_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.commit()

        plan = plan_library_expansion(database, f"attribution:{entity_id}")

    assert plan.choices == ()
    assert any(exclusion["source"] == f"attribution:{entity_id}" for exclusion in plan.exclusions)


def test_numeric_e621_record_resolves_through_tag_link(tmp_path: Path) -> None:
    """Finding 4b: a plain-numeric e621 artist record (a promoted lead shape)
    with exactly one retained artist tag link is executable with that tag."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _e621_tag(writer)
            # Numeric identity: the yaa-promoted shape.
            entity_id = _e621_entity(writer, "115103", ())
            connection = database.connection
            tag_id = _tag_id(connection, TAG_ID)
            # The vnq writer links the entity to its artist tag.
            connection.execute(
                """INSERT INTO attribution_tag_links
                       (attribution_entity_id, tag_id, observed_at, link_basis)
                   VALUES (?, ?, ?, 'name_inferred')""",
                (entity_id, tag_id, NOW),
            )
            connection.commit()

        plan = plan_library_expansion(database, f"attribution:{entity_id}")

    explicit = [choice for choice in plan.choices if choice.authority.mode.value == "explicit"]
    assert len(explicit) == 1
    assert explicit[0].target.native_id == f"tag:{TAG_ID}"
    assert explicit[0].target.kind.value == "attribution"
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        selected = plan_library_expansion(
            database,
            f"attribution:{entity_id}",
            target=f"attribution:{entity_id}",
            selection_note="operator selected the numeric record",
        )
    assert selected.executable is True


def test_numeric_e621_record_with_ambiguous_links_fails_closed(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _e621_tag(writer, provider_tag_id=TAG_ID, name="fluffy_foxy")
            _e621_tag(writer, provider_tag_id="77777", name="fluffy_foxy_2")
            entity_id = _e621_entity(writer, "115103", ())
            connection = database.connection
            for provider_id in (TAG_ID, "77777"):
                connection.execute(
                    """INSERT INTO attribution_tag_links
                           (attribution_entity_id, tag_id, observed_at, link_basis)
                       VALUES (?, ?, ?, 'name_inferred')""",
                    (entity_id, _tag_id(connection, provider_id), NOW),
                )
            connection.commit()

        plan = plan_library_expansion(database, f"attribution:{entity_id}")

    assert plan.choices == ()
    assert any("ambiguous artist tag links" in exclusion["reason"] for exclusion in plan.exclusions)


def test_attribution_membered_account_sibling_cites_attribution_decision(
    tmp_path: Path,
) -> None:
    """Finding 4c: an account that joined the identity exclusively through an
    attribution decision (NULL account-candidate provenance) enumerates as a
    sibling citing the confirming attribution candidate and decision."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _e621_tag(writer)
            entity_id = _e621_entity(writer, f"tag:{TAG_ID}", ("https://www.pixiv.net/users/1001",))
        DiscoveryService(database).discover()
        connection = database.connection

        # The pixiv account joined ONLY through the attribution confirm.
        attribution_candidate = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE subject_attribution_id = ? AND target_reference_id IS NOT NULL""",
            (entity_id,),
        ).fetchone()
        attribution_review = DiscoveryService(database).review(
            f"attribution:{attribution_candidate['attribution_candidate_id']}", "confirmed"
        )
        pixiv_account_id = int(
            connection.execute(
                """SELECT a.account_id FROM accounts a JOIN platforms p USING(platform_id)
                    WHERE p.platform_key = 'pixiv' AND a.native_account_id = '1001'"""
            ).fetchone()[0]
        )
        # The membership row carries no account-candidate provenance.
        membership = connection.execute(
            "SELECT account_candidate_id FROM identity_accounts WHERE account_id = ?",
            (pixiv_account_id,),
        ).fetchone()
        assert membership["account_candidate_id"] is None

        # A second pixiv account joined the same identity via an ACCOUNT
        # candidate (sibling targets must live on capability platforms —
        # pixiv is the account-enumerable platform).
        sibling_account_id = writer.upsert_account(AccountRecord("pixiv", "1002", NOW)).id
        connection.execute(
            """INSERT INTO account_match_candidates
                   (candidate_key, subject_account_id, target_account_id, relation_kind,
                    current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'pending', 'calibrated-v1', ?, ?)""",
            ("c" * 64, sibling_account_id, pixiv_account_id, NOW, NOW),
        )
        account_candidate_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.commit()
        account_review = DiscoveryService(database).review(
            f"account:{account_candidate_id}", "confirmed"
        )

        # An UNRELATED attribution decision in the same identity: a second
        # entity joined via an entity-pair candidate (operator review round
        # 2, finding 3).  The membered account's provenance must cite only
        # the candidate that CONNECTS it (target = this account), never this
        # entity-pair decision.
        _e621_tag(writer, provider_tag_id="77777", name="fluffy_foxy_2")
        unrelated_entity = _e621_entity(writer, "tag:77777", ())
        connection.commit()
        unrelated_pair_id = _insert_entity_pair_candidate(connection, entity_id, unrelated_entity)
        connection.commit()
        DiscoveryService(database).review(f"attribution:{unrelated_pair_id}", "confirmed")

        # Seeding from the attribution-membered account: the sibling cites
        # its account candidate; seeding from the sibling: the
        # attribution-membered account cites the CONNECTING attribution
        # decision, never the unrelated entity-pair decision.
        plan_from_membered = plan_library_expansion(database, f"account:{pixiv_account_id}")
        plan_from_candidate = plan_library_expansion(database, f"account:{sibling_account_id}")

    candidate_siblings = [
        choice
        for choice in plan_from_membered.choices
        if choice.target.kind.value == "account" and choice.target.catalog_id == sibling_account_id
    ]
    assert len(candidate_siblings) == 1
    assert candidate_siblings[0].authority.reference == (
        f"account_candidate:{account_candidate_id}/decision:{account_review['decision_id']}"
    )
    membered_siblings = [
        choice
        for choice in plan_from_candidate.choices
        if choice.target.kind.value == "account" and choice.target.catalog_id == pixiv_account_id
    ]
    # The old INNER JOIN dropped this sibling entirely; it now enumerates.
    assert len(membered_siblings) == 1
    assert membered_siblings[0].authority.mode.value == "confirmed"
    assert membered_siblings[0].authority.reference == (
        f"attribution_candidate:{attribution_candidate['attribution_candidate_id']}"
        f"/decision:{attribution_review['decision_id']}"
    )


def test_post_seed_consumes_resolved_artist_membership(tmp_path: Path) -> None:
    """Finding 4d: a post seed's participant account's confirmed identity's
    attribution-entity members surface as CONFIRMED targets."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _e621_tag(writer)
            entity_id = _e621_entity(writer, f"tag:{TAG_ID}", ("https://www.pixiv.net/users/1001",))
            post_id = writer.upsert_post(
                PostRecord("danbooru", "5001", NOW, canonical_url="https://example.test/p")
            ).id
        DiscoveryService(database).discover()
        connection = database.connection

        # A pixiv author participant.
        connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'),
                       '1001', ?, ?)""",
            (NOW, NOW),
        )
        participant_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO post_participants (post_id, account_id, role, review_state)
               VALUES (?, ?, 'author', 'observed')""",
            (post_id, participant_id),
        )
        # The participant's identity holds the e621 entity (attribution
        # confirm against the entity's pixiv directory URL).
        candidate = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE subject_attribution_id = ? AND target_reference_id IS NOT NULL""",
            (entity_id,),
        ).fetchone()
        assert candidate is not None
        connection.commit()
        review = DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )

        plan = plan_library_expansion(database, f"post:{post_id}")

    membership_choices = [
        choice
        for choice in plan.choices
        if choice.target.kind.value == "attribution" and choice.target.catalog_id == entity_id
    ]
    assert len(membership_choices) == 1
    assert membership_choices[0].authority.mode.value == "confirmed"
    assert membership_choices[0].authority.reference == (
        f"attribution_candidate:{candidate['attribution_candidate_id']}"
        f"/decision:{review['decision_id']}"
    )
    # The observed-authorship participant remains an explicit choice.
    assert any(
        choice.source_kind == "observed_authorship"
        for choice in plan.choices
        if choice.target.kind.value == "account"
    )


def test_post_seed_consumes_tag_implied_attribution(tmp_path: Path) -> None:
    """Operator review round 2, finding 4: a post carrying an artist tag
    linked (through a retained tag link, the vnq bridge) to an attribution
    entity surfaces the entity as an observed attribution, and its
    confirmed identity's members as CONFIRMED targets — even with no
    participants and no external artist references."""
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            _e621_tag(writer)
            entity_id = _e621_entity(writer, f"tag:{TAG_ID}", ("https://www.pixiv.net/users/1001",))
            # A post on e621 carrying the artist tag — no participants, no
            # external artist references: only the tag-implied chain.
            post_id = writer.upsert_post(
                PostRecord("e621", "7001", NOW, canonical_url="https://e621.net/posts/7001")
            ).id
            tag_id = _tag_id(database.connection, TAG_ID)
            database.connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (post_id, tag_id, NOW, NOW),
            )
        # The vnq writer linked the entity to its artist tag (exactly-one
        # name match) — verify the chain input exists.
        connection = database.connection
        assert (
            connection.execute(
                """SELECT COUNT(*) FROM attribution_tag_links
                    WHERE attribution_entity_id = ?""",
                (entity_id,),
            ).fetchone()[0]
            == 1
        )
        # Confirm the entity's directory claim so its identity holds the
        # pixiv account too.
        DiscoveryService(database).discover()
        candidate = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE subject_attribution_id = ? AND target_reference_id IS NOT NULL""",
            (entity_id,),
        ).fetchone()
        assert candidate is not None
        connection.commit()
        review = DiscoveryService(database).review(
            f"attribution:{candidate['attribution_candidate_id']}", "confirmed"
        )
        pixiv_account_id = int(
            connection.execute(
                """SELECT a.account_id FROM accounts a JOIN platforms p USING(platform_id)
                    WHERE p.platform_key = 'pixiv' AND a.native_account_id = '1001'"""
            ).fetchone()[0]
        )

        plan = plan_library_expansion(database, f"post:{post_id}")

    entity_choices = [
        choice
        for choice in plan.choices
        if choice.target.kind.value == "attribution" and choice.target.catalog_id == entity_id
    ]
    # The tag-implied entity surfaces as an observed attribution (the
    # post_tag source names the chain); only OTHER identity members
    # enumerate as confirmed siblings.
    assert len(entity_choices) == 1
    assert entity_choices[0].authority.mode.value == "explicit"
    assert entity_choices[0].source_kind == "observed_attribution"
    assert entity_choices[0].source_reference == f"post_tag:{tag_id}"

    # The identity's account member (membered through the attribution
    # decision) enumerates with its connecting provenance.
    account_choices = [
        choice
        for choice in plan.choices
        if choice.target.kind.value == "account" and choice.target.catalog_id == pixiv_account_id
    ]
    assert len(account_choices) == 1
    assert account_choices[0].authority.mode.value == "confirmed"
    assert account_choices[0].authority.reference == (
        f"attribution_candidate:{candidate['attribution_candidate_id']}"
        f"/decision:{review['decision_id']}"
    )
    # With no participants there are no observed-authorship choices: the
    # chain ran on the tag alone.
    assert not any(choice.source_kind == "observed_authorship" for choice in plan.choices)
