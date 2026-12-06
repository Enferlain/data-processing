"""The artist identity review-queue projection (change
``add-artist-identity-review``): proposition grouping, artist/identity
grouping, claim-source classification, conflict/temporal flags, ordering, and
read-only behavior."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.support import digest
from media_catalog.persistence.support import inserted_id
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
    connection: sqlite3.Connection, handle: str, *, resolved_account_id: int | None = None
) -> int:
    cursor = connection.execute(
        """INSERT INTO platform_references
               (platform_id, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version, resolved_account_id)
           VALUES (?, 'account', 'handle', ?, ?, 'platform-recognizers-v1', 'x-ref-v1', ?)""",
        (_platform_id(connection, "x"), handle, f"https://x.com/{handle}", resolved_account_id),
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
        # The merge-conflict proposition surfaces before the clean one; the
        # clean one's corroboration is temporal (held at claim time), so it
        # carries no uncertainty flag.
        assert first["flags"]["merge_conflict"] is True
        assert second["flags"]["merge_conflict"] is False
        assert second["flags"]["temporal_uncertainty"] is False
        assert second["target"]["classification"] == "temporal"
        assert second["name_match"] is True  # cleanartist ≡ handle cleanartist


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
