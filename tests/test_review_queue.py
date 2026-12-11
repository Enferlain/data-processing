"""The artist identity review-queue projection (change
``add-artist-identity-review``): proposition grouping, artist/identity
grouping, claim-source classification, conflict/temporal flags, ordering, and
read-only behavior."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.support import digest
from media_catalog.persistence.support import inserted_id
from media_catalog.projections.handle_resolution import reference_corroboration
from media_catalog.projections.review_queue import build_review_queue

NOW = "2026-01-01T00:00:00Z"
LATER = "2026-06-01T00:00:00Z"


def _catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def _platform_id(connection: sqlite3.Connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _seed_entity(
    connection: sqlite3.Connection, platform: str, native_id: str, primary: str, aliases: list[str]
) -> int:
    cursor = connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version, availability,
                first_seen_at, last_seen_at)
           VALUES (?, ?, 'adapter-v1', 'available', ?, ?)""",
        (_platform_id(connection, platform), native_id, NOW, NOW),
    )
    entity_id = inserted_id(cursor)
    connection.execute(
        "INSERT INTO attribution_names (attribution_entity_id, name, name_kind, observed_at)"
        " VALUES (?, ?, 'primary', ?)",
        (entity_id, primary, NOW),
    )
    for alias in aliases:
        connection.execute(
            "INSERT INTO attribution_names (attribution_entity_id, name, name_kind, observed_at)"
            " VALUES (?, ?, 'alias', ?)",
            (entity_id, alias, NOW),
        )
    return entity_id


def _seed_identity(connection: sqlite3.Connection, members: list[int]) -> int:
    cursor = connection.execute("INSERT INTO identities (created_at) VALUES (?)", (NOW,))
    identity = inserted_id(cursor)
    for member in members:
        connection.execute(
            """INSERT INTO identity_attribution_entities
                   (identity_id, attribution_entity_id, added_at) VALUES (?, ?, ?)""",
            (identity, member, NOW),
        )
    return identity


def _seed_account(connection: sqlite3.Connection, platform: str, native_id: str) -> int:
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, platform), native_id, NOW, NOW),
    )
    return inserted_id(cursor)


def _seed_snapshot(
    connection: sqlite3.Connection,
    account_id: int,
    *,
    observed_at: str,
    handle: str | None = None,
    display_name: str | None = None,
    bio: str | None = None,
    website_url: str | None = None,
) -> int:
    cursor = connection.execute(
        """INSERT INTO account_snapshots
               (account_id, observed_at, handle, display_name, bio, website_url, snapshot_digest)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            account_id,
            observed_at,
            handle,
            display_name,
            bio,
            website_url,
            digest("snapshot", account_id, observed_at, handle),
        ),
    )
    return inserted_id(cursor)


def _seed_post(
    connection: sqlite3.Connection, platform: str, native_id: str, account_id: int
) -> int:
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, platform), native_id, NOW, NOW),
    )
    post_id = inserted_id(cursor)
    connection.execute(
        "INSERT INTO post_participants (post_id, account_id, role, review_state)"
        " VALUES (?, ?, 'author', 'observed')",
        (post_id, account_id),
    )
    return post_id


def _seed_discovery_run(connection: sqlite3.Connection) -> int:
    cursor = connection.execute(
        """INSERT INTO discovery_runs
               (extractor_version, canonicalizer_version, recognizer_version, scoring_version,
                started_at, status, scanned_count, observed_count, recognized_count,
                unresolved_count, existing_count, failed_count)
           VALUES ('catalog-links-v1', 'url-canonicalizer-v2', 'platform-recognizers-v1',
                   'link-evidence-v2', ?, 'complete', 0, 0, 0, 0, 0, 0)""",
        (NOW,),
    )
    return inserted_id(cursor)


def _seed_link_observation(
    connection: sqlite3.Connection,
    run_id: int,
    *,
    source_context: str,
    original_url: str,
    observed_at: str = NOW,
    subject_attribution_id: int | None = None,
    subject_account_id: int | None = None,
) -> tuple[int, int]:
    """Seed one external link + one observation of it; returns
    (link_observation_id, external_link_id)."""
    cursor = connection.execute(
        """INSERT INTO external_links (canonical_url, canonicalization_version, resolution_state)
           VALUES (?, 'url-canonicalizer-v2', 'unresolved')""",
        (original_url,),
    )
    external_link_id = inserted_id(cursor)
    cursor = connection.execute(
        """INSERT INTO link_observations
               (external_link_id, discovery_run_id, subject_kind, subject_account_id,
                subject_attribution_id, source_context, original_url, observed_at,
                extractor_version, occurrence_digest)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'catalog-links-v1', ?)""",
        (
            external_link_id,
            run_id,
            "account" if subject_account_id is not None else "attribution",
            subject_account_id,
            subject_attribution_id,
            source_context,
            original_url,
            observed_at,
            f"obs-{external_link_id}-{source_context}",
        ),
    )
    return inserted_id(cursor), external_link_id


def _seed_handle_reference(
    connection: sqlite3.Connection,
    handle: str,
    *,
    resolved_account_id: int | None = None,
    identifier_kind: str = "handle",
) -> int:
    cursor = connection.execute(
        """INSERT INTO platform_references
               (platform_id, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version, resolved_account_id)
           VALUES (?, 'account', ?, ?, ?, 'platform-recognizers-v1', 'x-ref-v1', ?)""",
        (
            _platform_id(connection, "x"),
            identifier_kind,
            handle,
            f"https://x.com/{handle}",
            resolved_account_id,
        ),
    )
    return inserted_id(cursor)


def _reference_observation(
    connection: sqlite3.Connection,
    run_id: int,
    reference_id: int,
    external_link_id: int,
    *,
    source_context: str,
    observed_at: str = NOW,
    subject_attribution_id: int | None = None,
) -> int:
    """Observation of an existing external link that a platform reference
    recognized — the directory-claim path (attribution url → reference)."""
    connection.execute(
        "INSERT OR IGNORE INTO external_link_references (external_link_id, platform_reference_id)"
        " VALUES (?, ?)",
        (external_link_id, reference_id),
    )
    cursor = connection.execute(
        """INSERT INTO link_observations
               (external_link_id, discovery_run_id, subject_kind, subject_attribution_id,
                source_context, original_url, observed_at, extractor_version, occurrence_digest)
           VALUES (?, ?, 'attribution', ?, ?, ?, ?, 'catalog-links-v1', ?)""",
        (
            external_link_id,
            run_id,
            subject_attribution_id,
            source_context,
            f"https://x.com/claim-{reference_id}",
            observed_at,
            f"obs-ref-{external_link_id}-{reference_id}-{observed_at}",
        ),
    )
    return inserted_id(cursor)


def _seed_candidate(
    connection: sqlite3.Connection,
    subject_id: int,
    *,
    target_account_id: int | None = None,
    target_reference_id: int | None = None,
    target_attribution_id: int | None = None,
    score: int = 70,
    state: str = "pending",
    evidence_observations: list[tuple[int, int]] | None = None,
) -> int:
    """One candidate row; evidence_observations is a list of
    (link_observation_id, external_link_id) the candidate's evidence rows
    attach to."""
    from media_catalog.discovery.support import digest

    key = digest(
        "attribution",
        subject_id,
        target_attribution_id or 0,
        target_account_id or 0,
        target_reference_id or 0,
    )
    cursor = connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_attribution_id,
                target_account_id, target_reference_id, relation_kind, current_state,
                score, score_version, evidence_generation, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, 'same_identity', ?, ?, 'calibrated-evidence-v3', 1, ?, ?)""",
        (
            key,
            subject_id,
            target_attribution_id,
            target_account_id,
            target_reference_id,
            state,
            score,
            NOW,
            NOW,
        ),
    )
    candidate_id = inserted_id(cursor)
    for observation_id, external_link_id in evidence_observations or []:
        evidence_digest = digest("official", candidate_id, observation_id)
        cursor = connection.execute(
            """INSERT INTO match_evidence
                   (evidence_digest, stance, evidence_kind, direction, strength, detector,
                    detector_version, link_observation_id, observed_at, explanation)
               VALUES (?, 'supports', 'official_link', 'subject_to_target', 'strong',
                       'link-discovery', 'catalog-links-v1', ?, ?, 'test evidence')""",
            (evidence_digest, observation_id, NOW),
        )
        evidence_id = inserted_id(cursor)
        connection.execute(
            "INSERT INTO attribution_candidate_evidence (attribution_candidate_id, evidence_id)"
            " VALUES (?, ?)",
            (candidate_id, evidence_id),
        )
        del external_link_id
    return candidate_id


def _seed_lexical_candidate(
    connection: sqlite3.Connection, subject_id: int, target_account_id: int
) -> int:
    from media_catalog.discovery.support import digest

    key = digest("lexical", subject_id, target_account_id)
    cursor = connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_account_id, relation_kind,
                current_state, score, score_version, evidence_generation, created_at, updated_at)
           VALUES (?, ?, ?, 'same_identity', 'pending', 10, 'calibrated-evidence-v3', 1, ?, ?)""",
        (key, subject_id, target_account_id, NOW, NOW),
    )
    candidate_id = inserted_id(cursor)
    cursor = connection.execute(
        """INSERT INTO match_evidence
               (evidence_digest, stance, evidence_kind, direction, strength, detector,
                detector_version, observed_at, explanation)
           VALUES (?, 'supports', 'lexical_name', 'subject_to_target', 'weak',
                   'lexical-ladder', 'lexical-v1', ?, 'test lexical evidence')""",
        (digest("lexev", candidate_id), NOW),
    )
    connection.execute(
        "INSERT INTO attribution_candidate_evidence (attribution_candidate_id, evidence_id)"
        " VALUES (?, ?)",
        (candidate_id, inserted_id(cursor)),
    )
    return candidate_id


# ── 1.1 proposition and artist grouping ─────────────────────────────────


def test_restating_rows_consolidate_into_one_proposition(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="artist_one")
        # The real restatement shape: two distinct claimed spellings of the
        # same URL, both resolving to ONE account — two candidate rows for
        # one proposition.
        reference_a = _seed_handle_reference(connection, "artist_one", resolved_account_id=account)
        reference_b = _seed_handle_reference(connection, "artist_one_", resolved_account_id=account)
        obs_a, link_a = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/artist_one",
            subject_attribution_id=entity,
        )
        _reference_observation(
            connection,
            run_id,
            reference_a,
            link_a,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        obs_b, link_b = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/artist_one_",
            subject_attribution_id=entity,
        )
        _reference_observation(
            connection,
            run_id,
            reference_b,
            link_b,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        first = _seed_candidate(
            connection,
            entity,
            target_account_id=account,
            target_reference_id=reference_a,
            evidence_observations=[(obs_a, link_a)],
        )
        second = _seed_candidate(
            connection,
            entity,
            target_account_id=account,
            target_reference_id=reference_b,
            evidence_observations=[(obs_b, link_b)],
        )
        connection.commit()

        queue = build_review_queue(connection)
        assert queue["totals"]["candidates"] == 2
        assert queue["totals"]["propositions"] == 1
        proposition = queue["propositions"][0]
        # Both candidate rows consolidated with their decision-path tokens.
        assert {row["candidate_id"] for row in proposition["candidate_rows"]} == {first, second}
        assert {row["match_ref"] for row in proposition["candidate_rows"]} == {
            f"attribution:{first}",
            f"attribution:{second}",
        }
        for row in proposition["candidate_rows"]:
            assert row["evidence_generation"] == 1
            assert row["review_revision"] == 0
        assert proposition["target"]["kind"] == "account"
        assert proposition["target"]["account_id"] == account
        assert proposition["confirmable"] is True


def test_identity_members_group_under_one_artist(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        danbooru_entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        e621_entity = _seed_entity(connection, "e621", "e:1", "artist_one", [])
        _seed_identity(connection, [danbooru_entity, e621_entity])
        reference = _seed_handle_reference(connection, "claimed_handle")
        _seed_candidate(connection, danbooru_entity, target_reference_id=reference)
        _seed_candidate(connection, e621_entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        # Both entities' propositions under ONE identity-keyed artist group.
        assert queue["totals"]["artists"] == 1
        group = queue["artists"][0]
        assert group["identity_ids"]
        assert set(group["entity_ids"]) == {danbooru_entity, e621_entity}
        assert group["proposition_count"] == 2


# ── 1.2 claim-source classification ────────────────────────────────────


def test_directory_claim_and_account_self_claim_are_independent_directions(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", ["artist_alias"])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(
            connection,
            account,
            observed_at=NOW,
            handle="artist_one",
            display_name="Artist One",
            bio="commissions open",
            website_url="https://artist-one.example",
        )
        reference = _seed_handle_reference(connection, "artist_one", resolved_account_id=account)
        # The directory claim: an attribution.url observation recognizing the reference.
        _, directory_link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/artist_one",
            subject_attribution_id=entity,
        )
        directory_obs = _reference_observation(
            connection,
            run_id,
            reference,
            directory_link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        # The account self-claim: a bio observation on the account's snapshot.
        bio_obs, _bio_link = _seed_link_observation(
            connection,
            run_id,
            source_context="account.bio",
            original_url="https://danbooru.donmai.us/artists/1",
            subject_account_id=account,
        )
        _seed_candidate(
            connection,
            entity,
            target_account_id=account,
            evidence_observations=[(directory_obs, directory_link), (bio_obs, _bio_link)],
        )
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert set(proposition["claim_sources"]) == {"directory_claim", "account_self_claim"}
        assert proposition["independent_directions"] == 2
        assert proposition["target"]["kind"] == "account"
        assert proposition["confirmable"] is True
        assert proposition["target"]["handle"] == "artist_one"
        assert proposition["target"]["bio"] == "commissions open"
        assert proposition["subject"]["aliases"] == ["artist_alias"]


def test_restatements_of_one_source_do_not_inflate_independence(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        run_id = _seed_discovery_run(connection)
        reference = _seed_handle_reference(connection, "artist_one")
        _, directory_link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/artist_one",
            subject_attribution_id=entity,
        )
        first_obs = _reference_observation(
            connection,
            run_id,
            reference,
            directory_link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        second_obs = _reference_observation(
            connection,
            run_id,
            reference,
            directory_link,
            source_context="attribution.url",
            subject_attribution_id=entity,
            observed_at=LATER,
        )
        _seed_candidate(
            connection,
            entity,
            target_reference_id=reference,
            evidence_observations=[(first_obs, directory_link), (second_obs, directory_link)],
        )
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        # Two observations of ONE source link: one direction, restatement reported.
        assert proposition["independent_directions"] == 1
        assert proposition["distinct_sources"] == 1
        assert proposition["restated_rows"] == 1


# ── 1.3 conflicts, bridges, temporal uncertainty ────────────────────────


def test_cross_platform_bridge_is_not_competition(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        danbooru_entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        e621_entity = _seed_entity(connection, "e621", "e:1", "artist_one", [])
        reference = _seed_handle_reference(connection, "shared_handle")
        _seed_candidate(connection, danbooru_entity, target_reference_id=reference)
        _seed_candidate(connection, e621_entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        assert queue["totals"]["by_flag"]["cross_platform_bridge"] == 2
        assert queue["totals"]["by_flag"]["same_platform_competition"] == 0
        for proposition in queue["propositions"]:
            assert proposition["flags"]["cross_platform_bridge"] is True
            assert proposition["flags"]["same_platform_competition"] is False


def test_same_platform_competition_is_flagged(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        first = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        second = _seed_entity(connection, "danbooru", "d:2", "artist_two", [])
        reference = _seed_handle_reference(connection, "contested_handle")
        _seed_candidate(connection, first, target_reference_id=reference)
        _seed_candidate(connection, second, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        assert queue["totals"]["by_flag"]["same_platform_competition"] == 2
        for proposition in queue["propositions"]:
            assert proposition["flags"]["same_platform_competition"] is True
            assert proposition["flags"]["cross_platform_bridge"] is False


def test_merge_conflict_between_confirmed_identities_is_flagged(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        target_entity = _seed_entity(connection, "e621", "e:1", "artist_two", [])
        _seed_identity(connection, [subject])
        _seed_identity(connection, [target_entity])
        _seed_candidate(connection, subject, target_attribution_id=target_entity)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["kind"] == "entity"
        assert proposition["confirmable"] is True
        assert proposition["flags"]["merge_conflict"] is True


def test_historical_handle_corroboration_flags_temporal_uncertainty(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        # The account only acquired the handle AFTER the claim observed it.
        _seed_snapshot(connection, account, observed_at=LATER, handle="reused_handle")
        reference = _seed_handle_reference(connection, "reused_handle")
        _, directory_link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/reused_handle",
            observed_at=NOW,
            subject_attribution_id=entity,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            directory_link,
            source_context="attribution.url",
            observed_at=NOW,
            subject_attribution_id=entity,
        )
        _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["kind"] == "handle"
        assert proposition["target"]["classification"] == "historical"
        assert proposition["flags"]["temporal_uncertainty"] is True
        # A bare handle target cannot take the confirm decision (the service
        # fail-closed rule), and the corroborating account is surfaced as
        # the bind hint.
        assert proposition["confirmable"] is False
        assert proposition["target"]["corroborating_account_id"] == account


def test_unilateral_handle_stays_flagged_as_uncertainty(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        reference = _seed_handle_reference(connection, "dead_handle")
        _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["classification"] == "unilateral"
        assert proposition["flags"]["temporal_uncertainty"] is True
        assert proposition["confirmable"] is False
        assert proposition["target"]["corroborating_account_id"] is None


# ── 1.4 ordering and read-only behavior ────────────────────────────────


def test_flagged_propositions_order_first(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        clean_subject = _seed_entity(connection, "danbooru", "d:1", "cleanartist", [])
        conflict_subject = _seed_entity(connection, "danbooru", "d:2", "conflicted", [])
        conflict_target = _seed_entity(connection, "e621", "e:2", "other_side", [])
        _seed_identity(connection, [conflict_subject])
        _seed_identity(connection, [conflict_target])
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="cleanartist")
        run_id = _seed_discovery_run(connection)
        clean_reference = _seed_handle_reference(
            connection, "cleanartist", resolved_account_id=account
        )
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/cleanartist",
            subject_attribution_id=clean_subject,
        )
        clean_obs = _reference_observation(
            connection,
            run_id,
            clean_reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=clean_subject,
        )
        _seed_candidate(
            connection,
            clean_subject,
            target_account_id=account,
            target_reference_id=clean_reference,
            score=70,
            evidence_observations=[(clean_obs, link)],
        )
        _seed_candidate(
            connection, conflict_subject, target_attribution_id=conflict_target, score=70
        )
        connection.commit()

        queue = build_review_queue(connection)
        first, second = queue["propositions"]
        # Actionable first (operator follow-up finding 7): the immediately
        # confirmable account-target proposition leads its lane; the
        # merge-conflict proposition sits in the conflict lane behind it,
        # never crowding out useful candidates.
        assert first["lane"] == "confirmable"
        assert first["flags"]["merge_conflict"] is False
        assert first["name_match"] is True  # cleanartist ≡ handle cleanartist
        assert second["lane"] == "conflict"
        assert second["flags"]["merge_conflict"] is True


def test_build_is_read_only(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        reference = _seed_handle_reference(connection, "artist_one")
        _seed_candidate(connection, entity, target_reference_id=reference)
        confirmed_target = _seed_entity(connection, "e621", "e:1", "artist_two", [])
        _seed_candidate(
            connection, entity, target_attribution_id=confirmed_target, state="confirmed"
        )
        connection.commit()

        before = connection.execute(
            """SELECT attribution_candidate_id, current_state, evidence_generation, review_revision
                 FROM attribution_match_candidates ORDER BY attribution_candidate_id"""
        ).fetchall()
        references_before = connection.execute(
            "SELECT platform_reference_id, resolved_account_id FROM platform_references"
        ).fetchall()
        membership_before = connection.execute(
            "SELECT identity_id, attribution_entity_id FROM identity_attribution_entities"
        ).fetchall()
        decisions_before = connection.execute(
            "SELECT COUNT(*) FROM attribution_candidate_decisions"
        ).fetchone()[0]

        build_review_queue(connection)

        after = connection.execute(
            """SELECT attribution_candidate_id, current_state, evidence_generation, review_revision
                 FROM attribution_match_candidates ORDER BY attribution_candidate_id"""
        ).fetchall()
        references_after = connection.execute(
            "SELECT platform_reference_id, resolved_account_id FROM platform_references"
        ).fetchall()
        membership_after = connection.execute(
            "SELECT identity_id, attribution_entity_id FROM identity_attribution_entities"
        ).fetchall()
        decisions_after = connection.execute(
            "SELECT COUNT(*) FROM attribution_candidate_decisions"
        ).fetchone()[0]
        assert list(before) == list(after)
        assert list(references_before) == list(references_after)
        assert list(membership_before) == list(membership_after)
        assert decisions_before == decisions_after


# ── 2.1 CLI surface ───────────────────────────────────────────────────


def _queue_fixture(tmp_path: Path) -> tuple[Path, list[dict]]:
    """A catalog with one flagged (merge-conflict) and one clean
    name-matched proposition; returns (catalog, direct-queue-propositions)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        clean_subject = _seed_entity(connection, "danbooru", "d:1", "cleanartist", [])
        conflict_subject = _seed_entity(connection, "danbooru", "d:2", "conflicted", [])
        conflict_target = _seed_entity(connection, "e621", "e:2", "other_side", [])
        _seed_identity(connection, [conflict_subject])
        _seed_identity(connection, [conflict_target])
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="cleanartist")
        run_id = _seed_discovery_run(connection)
        clean_reference = _seed_handle_reference(
            connection, "cleanartist", resolved_account_id=account
        )
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/cleanartist",
            subject_attribution_id=clean_subject,
        )
        clean_obs = _reference_observation(
            connection,
            run_id,
            clean_reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=clean_subject,
        )
        _seed_candidate(
            connection,
            clean_subject,
            target_reference_id=clean_reference,
            score=70,
            evidence_observations=[(clean_obs, link)],
        )
        _seed_candidate(
            connection, conflict_subject, target_attribution_id=conflict_target, score=70
        )
        connection.commit()
        direct = build_review_queue(connection, state="pending")
    return catalog, direct["propositions"]


def test_cli_queue_renders_the_shared_projection_ordering(tmp_path: Path) -> None:
    """The CLI consumes the same projection as every other surface: the
    rendered propositions are the projection's, in its ordering, unsorted."""
    import argparse

    from media_catalog.cli_commands.review import execute

    catalog, direct = _queue_fixture(tmp_path)
    result = execute(
        argparse.Namespace(
            command="review",
            review_command="queue",
            catalog=catalog,
            state="pending",
            artist=None,
            limit=None,
            json=True,
        )
    )
    assert result["state"] == "pending"
    assert result["totals"]["propositions"] == len(direct)
    rendered_subjects = [p["subject"]["entity_id"] for p in result["propositions"]]
    direct_subjects = [p["subject"]["entity_id"] for p in direct]
    assert rendered_subjects == direct_subjects


def test_cli_queue_filters_narrow_without_resorting(tmp_path: Path) -> None:
    import argparse

    from media_catalog.cli_commands.review import execute

    catalog, direct = _queue_fixture(tmp_path)
    # The --artist filter keeps only that group's propositions, in order.
    result = execute(
        argparse.Namespace(
            command="review",
            review_command="queue",
            catalog=catalog,
            state="pending",
            artist="cleanartist@danbooru",
            limit=None,
            json=True,
        )
    )
    assert [p["subject"]["label"] for p in result["propositions"]] == ["cleanartist@danbooru"]
    # --limit bounds the rendered set.
    result = execute(
        argparse.Namespace(
            command="review",
            review_command="queue",
            catalog=catalog,
            state="pending",
            artist=None,
            limit=1,
            json=True,
        )
    )
    assert len(result["propositions"]) == 1
    assert result["propositions"][0]["subject"]["entity_id"] == direct[0]["subject"]["entity_id"]


def test_review_group_registers_on_the_parser() -> None:
    from media_catalog.cli import build_parser

    parser = build_parser()
    arguments = parser.parse_args(["review", "queue", "some-catalog.sqlite3"])
    assert arguments.review_command == "queue"
    assert arguments.state == "pending"
    assert arguments.limit is None
    assert arguments.artist is None


# ── operator follow-up round 2: canonical policy, lanes, artworks ─────


JAN = "2026-01-01T00:00:00Z"
MAR = "2026-03-01T00:00:00Z"
JUN = "2026-06-01T00:00:00Z"
AUG = "2026-08-01T00:00:00Z"


def _seed_tagged_post(
    connection: sqlite3.Connection, platform: str, native_id: str, entity_id: int
) -> int:
    """A post attributed to an entity ONLY through booru tagging: an artist
    tag linked to the entity, the post tagged with it — no account
    participant."""
    cursor = connection.execute(
        "INSERT INTO tags (platform_id, name, category, normalization_version, created_at)"
        " VALUES (?, ?, 'artist', 'provider-tag-v1', ?)",
        (_platform_id(connection, platform), f"tag:{native_id}", NOW),
    )
    tag_id = inserted_id(cursor)
    connection.execute(
        "INSERT INTO attribution_tag_links (attribution_entity_id, tag_id, observed_at)"
        " VALUES (?, ?, ?)",
        (entity_id, tag_id, NOW),
    )
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, platform), native_id, NOW, NOW),
    )
    post_id = inserted_id(cursor)
    connection.execute(
        "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?)",
        (post_id, tag_id, NOW, NOW),
    )
    return post_id


def test_canonical_window_renamed_away_is_historical(tmp_path: Path) -> None:
    """Finding 3, the distinguishing case the first-only rule got wrong:
    the account held the claimed handle in January and RENAMED AWAY in
    June; the directory claim was observed in August.  The claimed
    handle's observation window on the account does not contain the claim
    (last < claim), so corroboration is historical — the first-only rule
    would have called it temporal (first <= claim)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        account = _seed_account(connection, "x", "900")
        # The claimed handle: observed January, renamed away by June.
        _seed_snapshot(connection, account, observed_at=JAN, handle="renamed_away")
        _seed_snapshot(connection, account, observed_at=JUN, handle="new_handle")
        reference = _seed_handle_reference(connection, "renamed_away")
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/renamed_away",
            observed_at=AUG,
            subject_attribution_id=entity,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=AUG,
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection,
            entity,
            target_reference_id=reference,
            evidence_observations=[(_obs, link)],
        )
        connection.commit()

        corroboration = reference_corroboration(connection, reference)
        assert corroboration["classification"] == "historical"
        assert corroboration["candidates"][0]["renamed"] is True
        assert corroboration["candidates"][0]["corroboration"] == "historical"

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["classification"] == "historical"
        assert proposition["flags"]["temporal_uncertainty"] is True
        assert proposition["lane"] == "needs_binding"
        assert proposition["confirmable"] is False


def test_canonical_window_containing_claim_is_temporal(tmp_path: Path) -> None:
    """Finding 3, the positive window case: the account held the handle
    January through June and the claim was observed in March — inside the
    window — so corroboration is temporal and no uncertainty flag fires."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=JAN, handle="held_long")
        _seed_snapshot(connection, account, observed_at=JUN, handle="held_long")
        reference = _seed_handle_reference(connection, "held_long")
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/held_long",
            observed_at=MAR,
            subject_attribution_id=entity,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=MAR,
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection,
            entity,
            target_reference_id=reference,
            evidence_observations=[(_obs, link)],
        )
        connection.commit()

        corroboration = reference_corroboration(connection, reference)
        assert corroboration["classification"] == "temporal"
        assert corroboration["ambiguous"] is False

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["classification"] == "temporal"
        assert proposition["flags"]["temporal_uncertainty"] is False


def test_ambiguous_handle_lands_in_conflict_lane(tmp_path: Path) -> None:
    """Findings 3+7: two accounts' histories show the claimed handle
    (possible reuse) — the corroboration is ambiguous, no bind hint is
    offered (binding would be a coin flip), and the proposition sits in
    the conflict lane."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        first_account = _seed_account(connection, "x", "900")
        second_account = _seed_account(connection, "x", "901")
        _seed_snapshot(connection, first_account, observed_at=JAN, handle="contested")
        _seed_snapshot(connection, second_account, observed_at=MAR, handle="contested")
        reference = _seed_handle_reference(connection, "contested")
        _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        corroboration = reference_corroboration(connection, reference)
        assert corroboration["ambiguous"] is True
        assert len(corroboration["candidates"]) == 2

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["ambiguous"] is True
        assert proposition["target"]["corroborating_account_id"] is None
        assert proposition["flags"]["temporal_uncertainty"] is True
        assert proposition["lane"] == "conflict"
        assert proposition["confirmable"] is False


def test_account_target_in_another_identity_flags_merge_conflict(tmp_path: Path) -> None:
    """Finding 4: the target is a resolved ACCOUNT already belonging to a
    different confirmed identity (identity_accounts) — the proposition
    must flag the merge conflict, not just entity targets."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        _seed_identity(connection, [subject])
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="claimed_handle")
        # A DIFFERENT confirmed identity already owns the account.
        other_entity = _seed_entity(connection, "e621", "e:1", "someone_else", [])
        other_identity = _seed_identity(connection, [other_entity])
        connection.execute(
            "INSERT INTO identity_accounts (identity_id, account_id, added_at) VALUES (?, ?, ?)",
            (other_identity, account, NOW),
        )
        reference = _seed_handle_reference(
            connection, "claimed_handle", resolved_account_id=account
        )
        _seed_candidate(
            connection, subject, target_account_id=account, target_reference_id=reference
        )
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["kind"] == "account"
        assert proposition["target"]["identity_ids"] == [other_identity]
        assert proposition["flags"]["merge_conflict"] is True
        assert proposition["lane"] == "conflict"


def test_same_identity_members_claiming_one_target_flag_same_artist(tmp_path: Path) -> None:
    """Finding 5: two entities that are CONFIRMED members of one identity
    claiming the same target are the same artist's own representations
    agreeing — same_artist_claims, never competition or bridge."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        danbooru_entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        e621_entity = _seed_entity(connection, "e621", "e:1", "artist_one", [])
        _seed_identity(connection, [danbooru_entity, e621_entity])
        reference = _seed_handle_reference(connection, "shared_handle")
        _seed_candidate(connection, danbooru_entity, target_reference_id=reference)
        _seed_candidate(connection, e621_entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        assert queue["totals"]["by_flag"]["same_artist_claims"] == 2
        assert queue["totals"]["by_flag"]["cross_platform_bridge"] == 0
        assert queue["totals"]["by_flag"]["same_platform_competition"] == 0
        for proposition in queue["propositions"]:
            assert proposition["flags"]["same_artist_claims"] is True
            assert proposition["flags"]["same_platform_competition"] is False
            assert proposition["flags"]["cross_platform_bridge"] is False


def test_unflagged_proposition_is_not_counted_as_flagged(tmp_path: Path) -> None:
    """Finding 6: the flagged total reads flag VALUES — a queue where no
    proposition carries a true flag reports zero flagged (the old
    nonempty-dict truthiness counted every proposition)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=JAN, handle="held_long")
        _seed_snapshot(connection, account, observed_at=JUN, handle="held_long")
        reference = _seed_handle_reference(connection, "held_long", resolved_account_id=account)
        _seed_candidate(
            connection, entity, target_account_id=account, target_reference_id=reference
        )
        connection.commit()

        queue = build_review_queue(connection)
        assert queue["totals"]["propositions"] == 1
        assert queue["totals"]["flagged"] == 0
        assert queue["propositions"][0]["lane"] == "confirmable"


def test_unresolved_claims_order_behind_actionable_candidates(tmp_path: Path) -> None:
    """Finding 7: a dead-handle claim (no account ever observed holding it)
    lands in the unresolved lane and never orders ahead of an immediately
    confirmable candidate."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        dead_subject = _seed_entity(connection, "danbooru", "d:1", "dead_claims", [])
        dead_reference = _seed_handle_reference(connection, "dead_handle")
        _seed_candidate(connection, dead_subject, target_reference_id=dead_reference)
        clean_subject = _seed_entity(connection, "danbooru", "d:2", "cleanartist", [])
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="cleanartist")
        clean_reference = _seed_handle_reference(
            connection, "cleanartist", resolved_account_id=account
        )
        _seed_candidate(
            connection,
            clean_subject,
            target_account_id=account,
            target_reference_id=clean_reference,
        )
        connection.commit()

        queue = build_review_queue(connection)
        assert queue["totals"]["by_lane"] == {
            "confirmable": 1,
            "conflict": 0,
            "needs_binding": 0,
            "unresolved": 1,
        }
        first, second = queue["propositions"]
        assert first["lane"] == "confirmable"
        assert second["lane"] == "unresolved"
        assert second["confirmable"] is False


def test_tag_attributed_artwork_appears_without_any_account(tmp_path: Path) -> None:
    """Finding 1: booru tag-based attribution (post_tags joined to
    attribution_tag_links) supplies subject artwork even when no account is
    attributed, and the total separates known-but-undisplayable from
    none-at-all."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        tagged = _seed_entity(connection, "danbooru", "d:1", "tagged_artist", [])
        _seed_tagged_post(connection, "danbooru", "700", tagged)
        untagged = _seed_entity(connection, "danbooru", "d:2", "empty_artist", [])
        tagged_reference = _seed_handle_reference(connection, "tagged_artist")
        empty_reference = _seed_handle_reference(connection, "empty_artist")
        _seed_candidate(connection, tagged, target_reference_id=tagged_reference)
        _seed_candidate(connection, untagged, target_reference_id=empty_reference)
        connection.commit()

        queue = build_review_queue(connection)
        by_label = {p["subject"]["label"]: p for p in queue["propositions"]}
        tagged_prop = by_label["tagged_artist@danbooru"]
        assert tagged_prop["representative_posts"]["subject_total"] == 1
        assert tagged_prop["representative_posts"]["subject"]  # the tagged post
        # No tag and no account: honestly none, not "cannot display".
        empty_prop = by_label["empty_artist@danbooru"]
        assert empty_prop["representative_posts"]["subject_total"] == 0
        assert empty_prop["representative_posts"]["subject"] == []


def test_deferred_decision_marks_the_proposition_for_the_deferred_lane(tmp_path: Path):
    """Finding 7: recording a defer (a `pending` decision) through the real
    review service marks the proposition deferred — revisit it in the
    deferred view instead of re-seeing it in the default flow."""
    from media_catalog.discovery.review import MatchReviewService

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        reference = _seed_handle_reference(connection, "artist_one")
        candidate_id = _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        assert queue["totals"]["deferred"] == 0
        assert queue["propositions"][0]["deferred"] is False

        MatchReviewService(database).review(f"attribution:{candidate_id}", "pending")
        queue = build_review_queue(connection)
        assert queue["totals"]["deferred"] == 1
        assert queue["propositions"][0]["deferred"] is True


def test_stable_id_reference_is_confirmable_without_temporal_uncertainty(tmp_path: Path) -> None:
    """A stable-id reference (a numeric platform account id) pins the
    account: confirm materializes it through the review service's own
    contract, so it is confirmable.  The live haku89 pixiv case caught the
    queue calling a unilateral stable-id claim temporally uncertain and
    the UI rendering READY TO CONFIRM beside an "unresolvable today"
    reason — handle-window corroboration questions do not apply to a
    stable id."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "stable_artist", [])
        reference = _seed_handle_reference(connection, "9153585", identifier_kind="stable_id")
        _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["lane"] == "confirmable"
        assert proposition["confirmable"] is True
        assert proposition["flags"]["temporal_uncertainty"] is False


def test_materialized_stable_id_profile_names_the_account(tmp_path: Path) -> None:
    """Bead data-processing-ryw: when profile acquisition has already
    materialized the stable-id account (handle, display name, snapshot),
    the confirmable claim surfaces WHO the confirm joins — not a bare
    number — for the operator's judgment."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "profiled_artist", [])
        account = _seed_account(connection, "pixiv", "54642")
        _seed_snapshot(connection, account, observed_at=NOW, handle="m_tomoyohi")
        reference = _seed_handle_reference(connection, "54642", identifier_kind="stable_id")
        # The stable-id claim targets the pixiv platform, not x.
        connection.execute(
            "UPDATE platform_references SET platform_id = ? WHERE platform_reference_id = ?",
            (_platform_id(connection, "pixiv"), reference),
        )
        _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        by_label = {p["subject"]["label"]: p for p in queue["propositions"]}
        proposition = by_label["profiled_artist@danbooru"]
        assert proposition["target"]["kind"] == "handle"
        assert proposition["target"]["identifier_kind"] == "stable_id"
        assert proposition["target"]["materialized"] == {
            "account_id": account,
            "handle": "m_tomoyohi",
            "display_name": None,
            "observed_at": NOW,
        }
        # An unmaterialized stable-id claim names nobody.
        bare = _seed_handle_reference(connection, "99999", identifier_kind="stable_id")
        connection.execute(
            "UPDATE platform_references SET platform_id = ? WHERE platform_reference_id = ?",
            (_platform_id(connection, "pixiv"), bare),
        )
        bare_claimer = _seed_entity(connection, "danbooru", "d:2", "bare_claimer", [])
        _seed_candidate(connection, bare_claimer, target_reference_id=bare)
        connection.commit()
        queue = build_review_queue(connection)
        by_label = {p["subject"]["label"]: p for p in queue["propositions"]}
        assert "materialized" not in by_label["bare_claimer@danbooru"]["target"]


# ── operator follow-up round 3: circularity, bind impact, counts ──────


def _seed_lineage_evidence(
    connection: sqlite3.Connection, candidate_id: int, distinct_works: int
) -> None:
    """Attach a work-graph lineage evidence row carrying its own
    distinct-work measurement to a candidate."""
    cursor = connection.execute(
        """INSERT INTO match_evidence
               (evidence_digest, stance, evidence_kind, direction, strength, detector,
                detector_version, observed_at, explanation, components_json)
           VALUES (?, 'supports', 'artist_pair_lineage', 'symmetric', 'moderate',
                   'work-graph', 'jmo-v1', ?, 'pair lineage', ?)""",
        (
            digest("lineage", candidate_id, distinct_works),
            NOW,
            json.dumps({"distinct_works": distinct_works}),
        ),
    )
    connection.execute(
        "INSERT INTO attribution_candidate_evidence (attribution_candidate_id, evidence_id)"
        " VALUES (?, ?)",
        (candidate_id, inserted_id(cursor)),
    )


def test_bound_handle_artwork_is_inferred_never_confirmed_evidence(tmp_path: Path) -> None:
    """Round 3, finding 1: artwork from an account resolved through a
    reviewed handle binding — identity membership NOT confirmed — must be
    reported as inferred attribution, never as confirmed subject-side
    evidence, and must not corroborate the proposal through shared
    works."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "circartist", [])
        target = _seed_entity(connection, "e621", "e:1", "otherartist", [])
        confirmed_account = _seed_account(connection, "x", "901")
        bound_account = _seed_account(connection, "x", "900")
        confirmed_post = _seed_post(connection, "x", "p-confirmed", confirmed_account)
        bound_post = _seed_post(connection, "x", "p-bound", bound_account)
        _seed_candidate(connection, subject, target_account_id=confirmed_account, state="confirmed")
        # The reviewed binding: the subject's claimed handle resolves to
        # bound_account — but no confirmed membership anywhere.
        reference = _seed_handle_reference(
            connection, "circclaimed", resolved_account_id=bound_account
        )
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/circclaimed",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _seed_candidate(connection, subject, target_attribution_id=target)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        posts = proposition["representative_posts"]
        assert posts["subject"] == [confirmed_post]
        assert posts["subject_total"] == 1
        assert posts["subject_inferred"] == [bound_post]
        assert posts["subject_inferred_total"] == 1
        # The bound account's artwork never corroborates the proposal.
        assert posts["shared_work_ids"] == []
        assert posts["shared_works_total"] == 0
        assert posts["target"] == []
        assert posts["target_total"] == 0


def test_proposed_target_account_never_feeds_the_subject_side(tmp_path: Path) -> None:
    """Round 3, finding 1, the circular case: the proposed target account
    also resolves from the subject's claimed reference — its artwork is
    the TARGET side of this very proposition and must never leak back
    into the subject side (not even as inferred attribution)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "circartist", [])
        account = _seed_account(connection, "x", "900")
        account_post = _seed_post(connection, "x", "p-target", account)
        reference = _seed_handle_reference(connection, "circclaimed", resolved_account_id=account)
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/circclaimed",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _seed_candidate(
            connection,
            subject,
            target_account_id=account,
            target_reference_id=reference,
            evidence_observations=[(obs, link)],
        )
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["kind"] == "account"
        assert proposition["target"]["account_id"] == account
        posts = proposition["representative_posts"]
        assert posts["subject"] == []
        assert posts["subject_total"] == 0
        assert posts["subject_inferred"] == []
        assert posts["subject_inferred_total"] == 0
        assert posts["target"] == [account_post]
        assert posts["target_total"] == 1


def test_confirmed_member_target_never_self_corroborates(tmp_path: Path) -> None:
    """Round 3, finding 1, the settled-membership case: the proposed
    target account is ALREADY a confirmed identity member of the
    subject's identity with attributed artwork.  Its posts are the
    PROPOSED attribution — they stay on the target pane and never enter
    the subject side or shared works, so an account never corroborates a
    proposal of itself (subject tags overlapping the target still
    would)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "member_artist", [])
        identity = _seed_identity(connection, [subject])
        account = _seed_account(connection, "x", "900")
        account_post = _seed_post(connection, "x", "p-member", account)
        connection.execute(
            "INSERT INTO identity_accounts (identity_id, account_id, added_at) VALUES (?, ?, ?)",
            (identity, account, NOW),
        )
        _seed_candidate(connection, subject, target_account_id=account)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["target"]["kind"] == "account"
        assert proposition["target"]["account_id"] == account
        assert proposition["target"]["identity_ids"] == [identity]
        posts = proposition["representative_posts"]
        # The account's artwork lives ONLY on the target side.
        assert posts["subject"] == []
        assert posts["subject_total"] == 0
        assert posts["subject_inferred"] == []
        assert posts["subject_inferred_total"] == 0
        assert posts["target"] == [account_post]
        assert posts["target_total"] == 1
        assert posts["shared_works_total"] == 0
        assert posts["shared_work_ids"] == []


def test_bind_impact_discloses_every_other_claim_on_the_reference(tmp_path: Path) -> None:
    """Round 3, finding 2: a handle binding retargets reference-wide —
    each proposition claiming the reference lists the OTHER pending
    claims its bind would also retarget, so the operator approves with
    the full impact in view."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        danbooru_claimer = _seed_entity(connection, "danbooru", "d:1", "claimera", [])
        e621_claimer = _seed_entity(connection, "e621", "e:1", "claimerb", [])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="twin_handle")
        _seed_snapshot(connection, account, observed_at=LATER, handle="twin_handle")
        reference = _seed_handle_reference(connection, "twin_handle")
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/twin_handle",
            observed_at=MAR,
            subject_attribution_id=danbooru_claimer,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=MAR,
            subject_attribution_id=danbooru_claimer,
        )
        _seed_candidate(
            connection,
            danbooru_claimer,
            target_reference_id=reference,
            evidence_observations=[(obs, link)],
        )
        _seed_candidate(connection, e621_claimer, target_reference_id=reference)
        connection.commit()

        queue = build_review_queue(connection)
        by_label = {p["subject"]["label"]: p for p in queue["propositions"]}
        assert len(by_label) == 2
        first, second = by_label["claimera@danbooru"], by_label["claimerb@e621"]
        assert first["bind_impact"] == [{"label": "claimerb@e621", "lane": second["lane"]}]
        assert second["bind_impact"] == [{"label": "claimera@danbooru", "lane": first["lane"]}]


def test_portfolio_overlap_count_reports_distinct_works_not_evidence_rows(
    tmp_path: Path,
) -> None:
    """Round 3, finding 3: the overlap count comes from the work-graph
    lineage evidence's own distinct-work measurement — two rows claiming
    5 and 3 shared works report 5 (the strongest pair), never 2 (the
    number of evidence rows)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "overlap_artist", [])
        target = _seed_entity(connection, "e621", "e:1", "overlap_peer", [])
        candidate = _seed_candidate(connection, subject, target_attribution_id=target)
        _seed_lineage_evidence(connection, candidate, distinct_works=5)
        _seed_lineage_evidence(connection, candidate, distinct_works=3)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        assert proposition["portfolio_overlap"] is True
        assert proposition["portfolio_overlap_count"] == 5
        lineage_rows = [
            row for row in proposition["evidence"] if row["evidence_kind"] == "artist_pair_lineage"
        ]
        assert sorted(row["distinct_works"] for row in lineage_rows) == [3, 5]


def test_shared_works_total_is_exact_with_a_bounded_sample(tmp_path: Path) -> None:
    """Round 3, finding 3: the shared-work overlap over the attributed
    posts reports an EXACT distinct count with a bounded display sample —
    six shared works report 6, and the sample list stays at the
    representative bound of 4."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "shared_artist", [])
        target = _seed_entity(connection, "e621", "e:1", "shared_peer", [])
        subject_account = _seed_account(connection, "x", "900")
        target_account = _seed_account(connection, "x", "901")
        _seed_candidate(connection, subject, target_account_id=subject_account, state="confirmed")
        _seed_candidate(connection, target, target_account_id=target_account, state="confirmed")
        for index in range(6):
            subject_post = _seed_post(connection, "x", f"s{index}", subject_account)
            target_post = _seed_post(connection, "x", f"t{index}", target_account)
            cursor = connection.execute(
                "INSERT INTO works (origin_post_id, work_kind, created_at) VALUES (?, 'single', ?)",
                (subject_post, NOW),
            )
            work_id = inserted_id(cursor)
            cursor = connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image/png', ?, ?)""",
                (target_post, f"x:t{index}:0", f"md5-{index}", NOW),
            )
            occurrence_id = inserted_id(cursor)
            connection.execute(
                "INSERT INTO work_representations (work_id, media_occurrence_id, added_at)"
                " VALUES (?, ?, ?)",
                (work_id, occurrence_id, NOW),
            )
        _seed_candidate(connection, subject, target_attribution_id=target)
        connection.commit()

        queue = build_review_queue(connection)
        proposition = queue["propositions"][0]
        posts = proposition["representative_posts"]
        assert posts["shared_works_total"] == 6
        assert len(posts["shared_work_ids"]) == 4


def test_deferred_leaves_lane_counts_until_new_generation_arrives(tmp_path: Path) -> None:
    """Round 3, finding 4: a defer hides the proposition from ordinary
    lane counts (revisit through the deferred view only); when materially
    new evidence advances the generation past the recorded deferral, the
    proposition re-enters ordinary review."""
    from media_catalog.discovery.review import MatchReviewService

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "def_artist", [])
        reference = _seed_handle_reference(connection, "dead_handle")
        candidate = _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        MatchReviewService(database).review(f"attribution:{candidate}", "pending")
        queue = build_review_queue(connection)
        assert queue["totals"]["deferred"] == 1
        assert queue["totals"]["by_lane"]["unresolved"] == 0
        assert queue["propositions"][0]["deferred"] is True

        # Materially new evidence: the pipeline advances the generation.
        connection.execute(
            "UPDATE attribution_match_candidates SET evidence_generation = 2"
            " WHERE attribution_candidate_id = ?",
            (candidate,),
        )
        connection.commit()
        queue = build_review_queue(connection)
        assert queue["totals"]["deferred"] == 0
        assert queue["totals"]["by_lane"]["unresolved"] == 1
        assert queue["propositions"][0]["deferred"] is False


# ── unresolved-claim acquisition diagnosis (operator follow-up) ────────


def _seed_fetch_account_run(
    connection: sqlite3.Connection,
    handle: str,
    *,
    status: str,
    outcome: str | None,
    operation: str = "fetch_account",
) -> int:
    """One recorded X acquisition probe (remote_runs, x_enrichment origin)
    — the ledger the acquisition status reads.  ``operation`` selects the
    profile-lookup probe (fetch_account) or the oEmbed existence check
    (check_existence)."""
    cursor = connection.execute(
        """INSERT INTO remote_runs
               (platform_id, operation, target, adapter_version, schema_version,
                status, termination_outcome, origin_kind, origin_reference,
                started_at, finished_at,
                request_budget, page_budget, record_budget, time_budget_seconds)
           VALUES (?, ?, ?, 'fxtwitter-client-v1', 'fxtwitter-v2',
                   ?, ?, 'x_enrichment', ?, ?, ?,
                   1, 1, 1, 60)""",
        (
            _platform_id(connection, "x"),
            operation,
            handle,
            status,
            outcome,
            digest("x-enrichment-claim", handle.casefold()),
            NOW,
            NOW,
        ),
    )
    return inserted_id(cursor)


def test_unresolved_claim_carries_its_acquisition_probe_status(tmp_path: Path) -> None:
    """The operator must never discover by hand that an "unresolvable"
    claim was simply never probed: every x-handle claim carries its
    acquisition history — never queried, resolved, transport failure,
    unverified not-found, and (bead data-processing-fjf) the two-source
    verdicts: live lookup miss (the oEmbed oracle confirms the account)
    and confirmed unavailable (BOTH sources not-found) — and non-x
    platforms carry none (no acquisition channel exists for them)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        never = _seed_entity(connection, "danbooru", "d:1", "never_probed", [])
        never_ref = _seed_handle_reference(connection, "never_handle")
        _seed_candidate(connection, never, target_reference_id=never_ref)
        gone = _seed_entity(connection, "danbooru", "d:2", "gone_artist", [])
        gone_ref = _seed_handle_reference(connection, "gone_handle")
        _seed_candidate(connection, gone, target_reference_id=gone_ref)
        missed = _seed_entity(connection, "danbooru", "d:6", "missed_artist", [])
        missed_ref = _seed_handle_reference(connection, "missed_handle")
        _seed_candidate(connection, missed, target_reference_id=missed_ref)
        dead = _seed_entity(connection, "danbooru", "d:7", "dead_artist", [])
        dead_ref = _seed_handle_reference(connection, "dead_handle")
        _seed_candidate(connection, dead, target_reference_id=dead_ref)
        flaky = _seed_entity(connection, "danbooru", "d:3", "flaky_artist", [])
        flaky_ref = _seed_handle_reference(connection, "flaky_handle")
        _seed_candidate(connection, flaky, target_reference_id=flaky_ref)
        sync = _seed_entity(connection, "danbooru", "d:4", "sync_artist", [])
        sync_ref = _seed_handle_reference(connection, "sync_handle")
        _seed_candidate(connection, sync, target_reference_id=sync_ref)
        other = _seed_entity(connection, "danbooru", "d:5", "other_artist", [])
        other_ref = _seed_handle_reference(connection, "pixiv_handle", identifier_kind="handle")
        # Non-x platform reference (pixiv): reseed the platform id.
        connection.execute(
            "UPDATE platform_references SET platform_id = ? WHERE platform_reference_id = ?",
            (_platform_id(connection, "pixiv"), other_ref),
        )
        _seed_candidate(connection, other, target_reference_id=other_ref)
        # gone: profile lookup not-found, second source not answered yet.
        _seed_fetch_account_run(connection, "gone_handle", status="failed", outcome="unavailable")
        # missed: profile lookup not-found, oEmbed says the account is LIVE.
        _seed_fetch_account_run(connection, "missed_handle", status="failed", outcome="unavailable")
        _seed_fetch_account_run(
            connection,
            "missed_handle",
            status="complete",
            outcome="success",
            operation="check_existence",
        )
        # dead: both sources not-found.
        _seed_fetch_account_run(connection, "dead_handle", status="failed", outcome="unavailable")
        _seed_fetch_account_run(
            connection,
            "dead_handle",
            status="complete",
            outcome="unavailable",
            operation="check_existence",
        )
        _seed_fetch_account_run(
            connection, "flaky_handle", status="failed", outcome="transient_provider"
        )
        _seed_fetch_account_run(connection, "sync_handle", status="complete", outcome="success")
        connection.commit()

        queue = build_review_queue(connection)
        by_handle = {
            p["target"].get("claimed_handle"): p["target"].get("acquisition")
            for p in queue["propositions"]
        }
        assert by_handle["never_handle"] == {"status": "never_queried"}
        assert by_handle["gone_handle"]["status"] == "unavailable_unverified"
        # Live lookup miss: kept open for reciprocal evidence, with the
        # oEmbed check's own observation date.
        assert by_handle["missed_handle"]["status"] == "live_lookup_miss"
        assert by_handle["missed_handle"]["checked_at"] == NOW
        # Both sources not-found: the strongest dead-today verdict.
        assert by_handle["dead_handle"]["status"] == "confirmed_unavailable"
        assert by_handle["dead_handle"]["checked_at"] == NOW
        assert by_handle["flaky_handle"]["status"] == "transient_failure"
        assert by_handle["sync_handle"]["status"] == "resolved"
        # Non-x platform: no acquisition channel, no claim to carry one.
        assert by_handle["pixiv_handle"] is None


def test_acquisition_status_is_live_across_rebuilds(tmp_path: Path) -> None:
    """The probe status rides on the target LIVE, never through the
    session's corroboration cache: an operator-gated acquisition run can
    land between two queue builds and the next build must reflect it
    (the whole point of the diagnosis — a claim probed after a session
    started must stop showing "never queried")."""
    from test_identity_review import _media_root

    from media_catalog.labeling.identity_review import IdentityReviewState

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "live_artist", [])
        reference = _seed_handle_reference(connection, "late_handle")
        _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()

        state = IdentityReviewState(database, _media_root(tmp_path))
        assert state.current()["target"]["acquisition"]["status"] == "never_queried"
        # The profile probe lands between builds.
        _seed_fetch_account_run(connection, "late_handle", status="failed", outcome="unavailable")
        connection.commit()
        state.refresh()
        acquisition = state.current()["target"]["acquisition"]
        assert acquisition["status"] == "unavailable_unverified"
        assert acquisition["finished_at"]
        # The second-source existence check lands between builds too
        # (bead data-processing-fjf): the verdict upgrades to a live
        # lookup miss on the next refresh.
        _seed_fetch_account_run(
            connection,
            "late_handle",
            status="complete",
            outcome="success",
            operation="check_existence",
        )
        connection.commit()
        state.refresh()
        acquisition = state.current()["target"]["acquisition"]
        assert acquisition["status"] == "live_lookup_miss"
        assert acquisition["checked_at"]
