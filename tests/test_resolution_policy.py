"""The automated resolution policy (add-automated-identity-resolution):
rule acceptance over evidence combinations, conflict gating, temporal
ownership semantics, machine-decision provenance with operator precedence,
dry-run/apply gating, and idempotence.  Regression anchors: the
murakami_suigun → pixiv shape (R1), reciprocal declaration (R2), the
d-rex historical/unilateral claims that must never resolve from a handle
alone, ambiguous handles that must never bind, and portfolio overlap as
evidence-only (butterchalk)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from test_review_queue import (
    AUG,
    LATER,
    NOW,
    _catalog,
    _platform_id,
    _reference_observation,
    _seed_account,
    _seed_candidate,
    _seed_discovery_run,
    _seed_entity,
    _seed_handle_reference,
    _seed_link_observation,
    _seed_post,
    _seed_snapshot,
)

from media_catalog.database import CatalogDatabase
from media_catalog.resolution.policy import (
    R1_DECLARED_LINK_ALIAS,
    R2_RECIPROCAL_LINK,
    R3_CURRENT_HANDLE_BIND,
    R4_HISTORICAL_WINDOW,
    R6_CURRENT_PROFILE_ALIAS,
    R7_CURRENT_PROFILE_RECIPROCAL,
    R8_PORTFOLIO_LINK,
    R9_ENTITY_PORTFOLIO,
)
from media_catalog.resolution.report import run_resolution
from media_catalog.work_graph import WorkComponentIndex


def _seed_murakami_candidate(
    connection: sqlite3.Connection, *, handle: str = "msuigun", display: str = "村上水軍"
) -> tuple[int, int]:
    """The canonical R1 shape: a danbooru entity declaring a pixiv profile
    (official_link evidence), the profile materialized with a snapshot whose
    metadata matches the entity's aliases.  Returns (entity_id, candidate_id)."""
    entity = _seed_entity(
        connection,
        "danbooru",
        "d:1",
        "murakami_suigun",
        ["murakami_suigun_no_yakata", handle, display],
    )
    account = _seed_account(connection, "pixiv", "6756759")
    _seed_snapshot(connection, account, observed_at=LATER, handle=handle, display_name=display)
    run_id = _seed_discovery_run(connection)
    obs, link = _seed_link_observation(
        connection,
        run_id,
        source_context="attribution.url",
        original_url="https://www.pixiv.net/users/6756759",
        subject_attribution_id=entity,
    )
    candidate = _seed_candidate(
        connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
    )
    return entity, candidate


def _seed_reciprocal_candidate(connection: sqlite3.Connection) -> tuple[int, int]:
    """The R2 shape: the artist's declared danbooru page is the SAME platform
    reference the target account's retained profile links back to."""
    entity = _seed_entity(connection, "danbooru", "d:2", "reciprocal_artist", [])
    account = _seed_account(connection, "pixiv", "1000")
    _seed_snapshot(connection, account, observed_at=LATER, handle="reciprocal")
    run_id = _seed_discovery_run(connection)
    # The entity's attribution URL observed from the artist record.
    obs, link = _seed_link_observation(
        connection,
        run_id,
        source_context="attribution.url",
        original_url="https://danbooru.donmai.us/artists/2002",
        subject_attribution_id=entity,
    )
    reference_id = _seed_artist_reference(connection, "https://danbooru.donmai.us/artists/2002")
    _reference_observation(
        connection,
        run_id,
        reference_id,
        link,
        source_context="attribution.url",
        subject_attribution_id=entity,
    )
    # The pixiv profile links back to the SAME danbooru artist page: the
    # account's profile scan observed the SAME external link (the one the
    # artist record's URL produced), so the discovery ledger carries an
    # account-subject observation resolving through
    # external_link_references to the artist's platform reference — the
    # reciprocal declaration.  (The profile-acquisition channel's
    # account_external_links rows carry provider-metadata canonicalization
    # and never get reference rows; the discovery ledger is the join that
    # resolves.)
    connection.execute(
        """INSERT INTO link_observations
               (external_link_id, discovery_run_id, subject_kind, subject_account_id,
                source_context, original_url, observed_at, extractor_version,
                occurrence_digest)
           VALUES (?, ?, 'account', ?, 'account.profile', ?, ?, 'catalog-links-v1', ?)""",
        (
            link,
            run_id,
            account,
            "https://danbooru.donmai.us/artists/2002",
            LATER,
            f"obs-{link}-account.profile",
        ),
    )
    candidate = _seed_candidate(
        connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
    )
    return entity, candidate


def _seed_artist_reference(connection: sqlite3.Connection, url: str) -> int:
    cursor = connection.execute(
        """INSERT INTO platform_references
               (platform_id, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version)
           VALUES (?, 'artist', 'stable_id', '2002', ?, 'platform-recognizers-v1',
                   'x-ref-v1')""",
        (_platform_id(connection, "danbooru"), url),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def test_r1_resolves_the_murakami_shape(tmp_path: Path) -> None:
    """Declared link + materialized profile whose metadata matches retained
    aliases + no conflicts → the policy confirms with full provenance."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _entity, candidate_id = _seed_murakami_candidate(connection)
        connection.commit()

        # Dry-run: reports the resolution, writes no decisions.
        dry = run_resolution(database, apply=False)
        assert dry["would_confirm"] == 1
        assert dry["rules"][R1_DECLARED_LINK_ALIAS]["would_accept"] == 1
        example = dry["rules"][R1_DECLARED_LINK_ALIAS]["examples"][0]
        assert example["target"] == "6756759"
        assert example["inputs"]["alias_rung"] == "exact"
        assert (
            connection.execute("SELECT count(*) FROM attribution_candidate_decisions").fetchone()[0]
            == 0
        )

        # Apply with the dry-run digest: the decision lands through the
        # reviewed machinery with policy provenance.
        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_confirms"]) == 1
        row = connection.execute(
            """SELECT dp.decision_author, dp.policy_version, dp.rule_id, dp.inputs_json
                 FROM attribution_candidate_decisions d
                 JOIN decision_provenance dp
                   ON dp.ledger = 'attribution_candidate_decisions'
                  AND dp.decision_id = d.attribution_decision_id"""
        ).fetchone()
        assert row["decision_author"] == "policy"
        assert row["policy_version"] == "resolution-policy-v8"
        assert row["rule_id"] == R1_DECLARED_LINK_ALIAS
        assert json.loads(row["inputs_json"])["observed_value"] == "msuigun"
        # The identity exists and holds both members — downstream works.
        assert (
            connection.execute("SELECT count(*) FROM identity_attribution_entities").fetchone()[0]
            == 1
        )
        # The candidate is confirmed and left the pending population.
        assert (
            connection.execute(
                "SELECT current_state FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
            == "confirmed"
        )

        # Idempotence: a re-run plans nothing new.
        second = run_resolution(database, apply=False)
        assert second["would_confirm"] == 0
        assert second["pending_total"] == 0


def test_r1_abstains_without_alias_agreement(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "someartist", [])
        account = _seed_account(connection, "pixiv", "2000")
        _seed_snapshot(connection, account, observed_at=LATER, handle="unrelated_handle")
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://www.pixiv.net/users/2000",
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_confirm"] == 0
        assert report["abstained_total"] == 1


def test_r1_circular_handle_agreement_is_not_independent(tmp_path: Path) -> None:
    """The squatter shape: a candidate retargeted from a bound handle claim
    keeps its reference — the account's observed HANDLE equals the claimed
    handle by construction of the bind, and the claimed handle is itself
    one of the artist's aliases.  Handle agreement that merely restates
    the claim must not confirm; a differing display-name agreement still
    counts."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:7", "squatted_artist", ["stolen_handle"])
        account = _seed_account(connection, "x", "800")
        # The account currently holds the claimed handle and shows NO
        # display-name agreement with any retained name.
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="stolen_handle",
            display_name="Unrelated Display",
        )
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/stolen_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "stolen_handle", resolved_account_id=account)
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        # The retargeted candidate: account target, reference retained as
        # claim provenance — the post-bind shape.
        _seed_candidate(
            connection,
            entity,
            target_account_id=account,
            target_reference_id=reference,
            evidence_observations=[(_obs, link)],
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_confirm"] == 0
        # The handle agreement materialized (it IS agreement with an alias)
        # but the rule abstained on circularity.
        assert report["evidence_materialized"]["alias_agreement"] == 1
        assert report["rules"][R1_DECLARED_LINK_ALIAS]["abstained"] == 1


def test_r1_conflict_gate_fails_closed(tmp_path: Path) -> None:
    """A standing identity contradiction blocks the rule: the subject entity
    and the target account already belong to DIFFERENT confirmed
    identities — the same conflict family the reviewed confirm path
    enforces."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _entity, candidate_id = _seed_murakami_candidate(connection)
        account = connection.execute(
            "SELECT target_account_id FROM attribution_match_candidates"
            " WHERE attribution_candidate_id = ?",
            (candidate_id,),
        ).fetchone()[0]
        # The entity sits in one confirmed identity, the account in another.
        first_identity = int(
            connection.execute("INSERT INTO identities (created_at) VALUES (?)", (NOW,)).lastrowid
        )
        connection.execute(
            """INSERT INTO identity_attribution_entities
                   (identity_id, attribution_entity_id, added_at)
               VALUES (?, ?, ?)""",
            (first_identity, _entity, NOW),
        )
        second_identity = int(
            connection.execute("INSERT INTO identities (created_at) VALUES (?)", (NOW,)).lastrowid
        )
        connection.execute(
            """INSERT INTO identity_accounts
                   (identity_id, account_id, added_at)
               VALUES (?, ?, ?)""",
            (second_identity, account, NOW),
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_confirm"] == 0


def test_same_platform_competition_blocks_r1(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _entity, candidate_id = _seed_murakami_candidate(connection)
        account = connection.execute(
            "SELECT target_account_id FROM attribution_match_candidates"
            " WHERE attribution_candidate_id = ?",
            (candidate_id,),
        ).fetchone()[0]
        other_entity = _seed_entity(connection, "danbooru", "d:9", "imposter_artist", [])
        _seed_candidate(connection, other_entity, target_account_id=account)
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_confirm"] == 0


def test_same_identity_claimants_are_not_competition(tmp_path: Path) -> None:
    """Operator feedback 2026-12-15: the competition gate compared raw
    entity ids, so two provider representations of ONE artist (operator-
    merged into a confirmed identity) blocked each other forever.  Two
    same-identity claimants are one artist, not a contested target: R1
    resolves the well-supported claim while the weak sibling simply
    abstains on its own evidence."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity, candidate_id = _seed_murakami_candidate(connection)
        account = int(
            connection.execute(
                "SELECT target_account_id FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
        )
        # The second representation of the SAME artist.
        sibling_entity = _seed_entity(connection, "e621", "e:9", "murakami_suigun", [])
        _seed_candidate(connection, sibling_entity, target_account_id=account)
        # The operator merged both representations into one identity.
        from media_catalog.discovery.review import MatchReviewService

        merge_candidate = _seed_candidate(connection, entity, target_attribution_id=sibling_entity)
        connection.commit()  # seeding holds an implicit transaction; review opens its own
        MatchReviewService(database).review(
            f"attribution:{merge_candidate}", "confirmed", note="same artist, two records"
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        # No competition: the well-supported claim resolves.
        assert report["would_confirm"] == 1


def test_rejection_through_one_representation_blocks_the_sibling(tmp_path: Path) -> None:
    """A rejection recorded through one representation of the artist must
    fail-close confirms through its same-identity siblings — otherwise a
    rejected pairing could be re-entered by confirming through the other
    provider's record of the same artist."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity, candidate_id = _seed_murakami_candidate(connection)
        account = int(
            connection.execute(
                "SELECT target_account_id FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
        )
        sibling_entity = _seed_entity(
            connection, "e621", "e:10", "murakami_suigun", ["msuigun", "村上水軍"]
        )
        merge_candidate = _seed_candidate(connection, entity, target_attribution_id=sibling_entity)
        connection.commit()  # seeding holds an implicit transaction; review opens its own
        from media_catalog.discovery.review import MatchReviewService

        service = MatchReviewService(database)
        service.review(f"attribution:{merge_candidate}", "confirmed", note="one artist")
        # The operator REJECTED this artist->account pairing through the
        # first representation.
        service.review(f"attribution:{candidate_id}", "rejected", note="wrong account")
        # The sibling representation claims the same account with full
        # evidence (alias agreement, declared link).
        sibling_candidate = _seed_murakami_candidate_for(
            connection, sibling_entity, account, handle="msuigun", display="村上水軍"
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_confirm"] == 0
        # The conflict family fires through the identity-peer expansion:
        # the rejection entered through one representation fails-close
        # the claim made through its sibling.
        conflicts = service.evaluation_conflicts(sibling_candidate)
        assert any(kind == "rejected_same_identity" for kind, _ in conflicts)


def _seed_murakami_candidate_for(
    connection: sqlite3.Connection,
    entity: int,
    account: int,
    *,
    handle: str,
    display: str,
) -> int:
    """A full R1-evidence claim (declared link + matching snapshot) for a
    GIVEN entity and account — the sibling-claim seeding for conflict
    tests."""
    _seed_snapshot(connection, account, observed_at=LATER, handle=handle, display_name=display)
    run_id = _seed_discovery_run(connection)
    obs, link = _seed_link_observation(
        connection,
        run_id,
        source_context="attribution.url",
        original_url=f"https://www.pixiv.net/users/{account}",
        subject_attribution_id=entity,
    )
    return _seed_candidate(
        connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
    )


def test_r2_reciprocal_declaration_resolves(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _entity, _candidate_id = _seed_reciprocal_candidate(connection)
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["rules"][R2_RECIPROCAL_LINK]["would_accept"] == 1
        assert dry["evidence_materialized"]["reciprocal_link"] == 1
        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_confirms"]) == 1
        assert applied["applied_confirms"][0]["rule_id"] == R2_RECIPROCAL_LINK


def test_r2_self_referential_profile_link_is_not_corroboration(tmp_path: Path) -> None:
    """The squatter shape for reciprocals: the artist claims @handle, the
    account currently holds @handle, and the account's only 'reciprocal'
    is its own profile URL on its own platform — which resolves to the
    very reference the claim asserts.  A squatter's profile satisfies it
    exactly as well as the artist's, so it must not confirm; only the
    artist's OTHER claimed records (bio/website links to a different
    platform) count."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:13", "squatter_target_artist", [])
        account = _seed_account(connection, "x", "980")
        _seed_snapshot(connection, account, observed_at=NOW, handle="claimed_handle")
        run_id = _seed_discovery_run(connection)
        # The artist claims @claimed_handle on x (the claim under evaluation).
        _claim_obs, claim_link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/claimed_handle",
            subject_attribution_id=entity,
        )
        handle_reference = _seed_handle_reference(connection, "claimed_handle")
        _reference_observation(
            connection,
            run_id,
            handle_reference,
            claim_link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        # The account's ONLY link is its own profile URL: the same external
        # link row resolving to the same handle reference.
        connection.execute(
            """INSERT INTO link_observations
                   (external_link_id, discovery_run_id, subject_kind, subject_account_id,
                    source_context, original_url, observed_at, extractor_version,
                    occurrence_digest)
               VALUES (?, ?, 'account', ?, 'account.profile', ?, ?, 'catalog-links-v1', ?)""",
            (
                claim_link,
                run_id,
                account,
                "https://x.com/claimed_handle",
                LATER,
                f"obs-{claim_link}-account.profile",
            ),
        )
        _seed_candidate(
            connection,
            entity,
            target_account_id=account,
            evidence_observations=[(_claim_obs, claim_link)],
        )
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["rules"][R2_RECIPROCAL_LINK]["would_accept"] == 0
        assert dry["would_confirm"] == 0
        # The circular profile link produces no reciprocal evidence at all.
        assert dry["evidence_materialized"]["reciprocal_link"] == 0


def test_r3_binds_current_handle_ownership(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:3", "handle_artist", [])
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="current_handle")
        # The claim is observed inside the handle's window (temporal).
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/current_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "current_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
            observed_at=NOW,
        )
        candidate = _seed_candidate(
            connection, entity, target_reference_id=reference, evidence_observations=[(_obs, link)]
        )
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["would_bind"] == 1
        assert dry["would_confirm"] == 0  # the bind retargets; confirms come next run
        assert (
            connection.execute("SELECT count(*) FROM handle_binding_decisions").fetchone()[0] == 0
        )

        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_binds"]) == 1
        binding = connection.execute(
            """SELECT dp.decision_author, dp.policy_version, dp.rule_id
                 FROM handle_binding_decisions d
                 JOIN decision_provenance dp
                   ON dp.ledger = 'handle_binding_decisions'
                  AND dp.decision_id = d.handle_binding_decision_id"""
        ).fetchone()
        assert binding["decision_author"] == "policy"
        assert binding["rule_id"] == R3_CURRENT_HANDLE_BIND
        assert (
            connection.execute(
                "SELECT resolved_account_id FROM platform_references"
                " WHERE platform_reference_id = ?",
                (reference,),
            ).fetchone()[0]
            == account
        )
        # The pending claim was retargeted to the account.
        assert (
            connection.execute(
                "SELECT target_account_id FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate,),
            ).fetchone()[0]
            == account
        )

        # The NEXT run sees the retargeted candidate as an account target.
        after = run_resolution(database, apply=False)
        assert after["pending_total"] == 1
        assert after["rules"][R3_CURRENT_HANDLE_BIND]["would_accept"] == 0


def test_r3_never_binds_an_ambiguous_handle(tmp_path: Path) -> None:
    """Two accounts' history shows the claimed handle: binding would be
    ambiguous — the rule abstains and nothing is written."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:4", "contested_artist", [])
        first = _seed_account(connection, "x", "900")
        second = _seed_account(connection, "x", "901")
        _seed_snapshot(connection, first, observed_at=NOW, handle="reused_handle")
        _seed_snapshot(connection, second, observed_at=LATER, handle="reused_handle")
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/reused_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "reused_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection, entity, target_reference_id=reference, evidence_observations=[(_obs, link)]
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_bind"] == 0
        assert report["rules"][R3_CURRENT_HANDLE_BIND]["abstained"] == 1


def test_r3_never_binds_when_the_claim_predates_the_handle_window(tmp_path: Path) -> None:
    """The squatter-after-rename shape: the account CURRENTLY holds the
    claimed handle, but its history shows the handle only from LATER —
    the claim was observed at NOW, before the window opened.  Current
    equality is historical, not proven ownership at claim time; R3
    abstains and the bind is recorded nowhere."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:8", "temporal_artist", [])
        account = _seed_account(connection, "x", "950")
        # The account took the handle at LATER — AFTER the claim at NOW.
        _seed_snapshot(connection, account, observed_at=LATER, handle="late_handle")
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/late_handle",
            subject_attribution_id=entity,
            observed_at=NOW,
        )
        reference = _seed_handle_reference(connection, "late_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
            observed_at=NOW,
        )
        _seed_candidate(
            connection, entity, target_reference_id=reference, evidence_observations=[(_obs, link)]
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        # Without the temporal guard this would bind: latest equality
        # holds and exactly one account shows the handle.
        assert report["would_bind"] == 0
        assert report["rules"][R3_CURRENT_HANDLE_BIND]["abstained"] == 1
        # Apply mode changes nothing: no binding, no retarget.
        applied = run_resolution(database, apply=True, acknowledge_dry_run=report["report_digest"])
        assert applied["applied_binds"] == []
        assert (
            connection.execute(
                "SELECT resolved_account_id FROM platform_references"
                " WHERE platform_reference_id = ?",
                (reference,),
            ).fetchone()[0]
            is None
        )


def test_r4_historical_claim_records_but_never_resolves(tmp_path: Path) -> None:
    """The d-rex anchor: an account held the handle only outside the claim
    window.  The temporal evidence records; the claim stays pending; and a
    dead handle (unilateral) is never proof a claim was false."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "e621", "e:24584", "d-rex", ["d_rex_too"])
        holder = _seed_account(connection, "x", "1385825855339962369")
        # The holder carried this handle at LATER but has moved on at AUG.
        _seed_snapshot(connection, holder, observed_at=LATER, handle="D_rex_art")
        _seed_snapshot(connection, holder, observed_at=AUG, handle="d_rex_too")
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/D_rex_art",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "D_rex_art")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
            observed_at=NOW,
        )
        candidate = _seed_candidate(
            connection, entity, target_reference_id=reference, evidence_observations=[(_obs, link)]
        )
        connection.commit()

        dry = run_resolution(database, apply=False)
        # The temporal window materialized with the historical classification.
        assert dry["evidence_materialized"]["temporal_window"] == 1
        assert dry["would_bind"] == 0
        assert dry["would_confirm"] == 0
        assert dry["rules"][R4_HISTORICAL_WINDOW]["abstained"] == 1

        # Even in apply mode, nothing resolves the historical claim.
        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert applied["applied_binds"] == []
        assert applied["applied_confirms"] == []
        assert (
            connection.execute(
                "SELECT current_state FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate,),
            ).fetchone()[0]
            == "pending"
        )
        assert (
            connection.execute("SELECT count(*) FROM handle_binding_decisions").fetchone()[0] == 0
        )


def test_r5_portfolio_overlap_is_evidence_only(tmp_path: Path) -> None:
    """The butterchalk anchor: shared md5s between the entity's attributed
    works and the target account's posts attach as evidence but never
    resolve a candidate alone (mirror aggregators make account-level
    attribution ambiguous)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:5", "butterchalk", [])
        account = _seed_account(connection, "x", "700")
        # The artist tag, linked to the entity once.
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', 'butterchalk', 'test-v1')""",
                (_platform_id(connection, "danbooru"),),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        # Two works attributed to the entity on danbooru, each sharing a
        # declared md5 with one of the target account's x posts.
        for native, md5 in (("p1", "a" * 32), ("p2", "b" * 32)):
            post = _seed_post(connection, "x", native, account)
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (post, f"{native}:p0", md5, NOW),
            )
            mirrored = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, "danbooru"), f"m-{native}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (mirrored, f"m-{native}:p0", md5, NOW),
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (mirrored, tag, NOW, NOW),
            )
        _seed_candidate(connection, entity, target_account_id=account)
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["evidence_materialized"]["portfolio_overlap"] == 1
        assert dry["would_confirm"] == 0  # never standalone acceptance
        assert dry["abstained_total"] == 1


def test_r5_verified_asset_md5s_count_as_portfolio_overlap(tmp_path: Path) -> None:
    """The verification channel's file-verified md5s reach the account arm
    when provider-declared md5s are absent (x posts declare none)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:6", "verified_artist", [])
        account = _seed_account(connection, "x", "701")
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', 'verified_artist', 'test-v1')""",
                (_platform_id(connection, "danbooru"),),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        for native, md5 in (("p1", "c" * 32), ("p2", "d" * 32)):
            # The account's x post: NO declared md5, but a verified asset.
            post = _seed_post(connection, "x", native, account)
            occurrence = int(
                connection.execute(
                    """INSERT INTO media_occurrences
                           (post_id, source_key, media_index, media_type, observed_at)
                       VALUES (?, ?, 0, 'image', ?)""",
                    (post, f"{native}:p0", NOW),
                ).lastrowid
            )
            asset = int(
                connection.execute(
                    """INSERT INTO assets
                           (verified_sha256, verified_md5, storage_kind, verification_method,
                            verified_at)
                       VALUES (?, ?, 'managed', 'byte-verification-v1', ?)""",
                    (md5 * 2, md5, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO occurrence_assets
                       (media_occurrence_id, asset_id, relationship, verification_source)
                   VALUES (?, ?, 'identical', 'byte-verification-v1')""",
                (occurrence, asset),
            )
            # The entity-attributed danbooru mirror declares the same md5.
            mirrored = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, "danbooru"), f"m-{native}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (mirrored, f"m-{native}:p0", md5, NOW),
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (mirrored, tag, NOW, NOW),
            )
        _seed_candidate(connection, entity, target_account_id=account)
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["evidence_materialized"]["portfolio_overlap"] == 1
        assert dry["would_confirm"] == 0  # still evidence only


def test_r8_declared_link_plus_verified_work_overlap_confirms(tmp_path: Path) -> None:
    """The operator's follow-up shape: the provider-declared link corroborated
    by VERIFIED WORK OVERLAP instead of name matching.  The account's handle
    and display match nothing (R1 abstains), no reciprocal exists (R2
    abstains), but three attributed works share file-verified md5s with the
    account's posts — R8 confirms where no other rule can."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:14", "portfolio_artist", [])
        account = _seed_account(connection, "x", "970")
        # The snapshot matches NO retained name: R1 must abstain.
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="unrelated_handle",
            display_name="Totally Different",
        )
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/unrelated_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "unrelated_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        candidate_id = _seed_candidate(
            connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
        )
        # The entity's artist tag, linked once.
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', 'portfolio_artist', 'test-v1')""",
                (_platform_id(connection, "danbooru"),),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        # Three works: attributed to the entity on danbooru (declared md5),
        # posted by the account on x (file-VERIFIED asset md5).
        for index, md5 in enumerate((("e" * 32), ("f" * 32), ("9" * 32))):
            native = f"r8p{index}"
            post = _seed_post(connection, "x", native, account)
            occurrence = int(
                connection.execute(
                    """INSERT INTO media_occurrences
                           (post_id, source_key, media_index, media_type, observed_at)
                       VALUES (?, ?, 0, 'image', ?)""",
                    (post, f"{native}:p0", NOW),
                ).lastrowid
            )
            asset = int(
                connection.execute(
                    """INSERT INTO assets
                           (verified_sha256, verified_md5, storage_kind, verification_method,
                            verified_at)
                       VALUES (?, ?, 'managed', 'byte-verification-v1', ?)""",
                    (md5 * 2, md5, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO occurrence_assets
                       (media_occurrence_id, asset_id, relationship, verification_source)
                   VALUES (?, ?, 'identical', 'byte-verification-v1')""",
                (occurrence, asset),
            )
            mirrored = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, "danbooru"), f"m-{native}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (mirrored, f"m-{native}:p0", md5, NOW),
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (mirrored, tag, NOW, NOW),
            )
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["rules"][R1_DECLARED_LINK_ALIAS]["would_accept"] == 0  # no alias agreement
        assert dry["rules"][R2_RECIPROCAL_LINK]["would_accept"] == 0  # no reciprocal
        assert dry["rules"][R8_PORTFOLIO_LINK]["would_accept"] == 1
        assert dry["would_confirm"] == 1

        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_confirms"]) == 1
        assert applied["applied_confirms"][0]["rule_id"] == R8_PORTFOLIO_LINK
        row = connection.execute(
            """SELECT dp.rule_id, dp.inputs_json FROM attribution_candidate_decisions d
                 JOIN decision_provenance dp
                   ON dp.ledger='attribution_candidate_decisions'
                  AND dp.decision_id = d.attribution_decision_id"""
        ).fetchone()
        assert row["rule_id"] == R8_PORTFOLIO_LINK
        inputs = json.loads(row["inputs_json"])
        assert inputs["file_verified_component_count"] == 3
        assert inputs["shared_component_total"] == 3
        assert (
            connection.execute(
                "SELECT current_state FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
            == "confirmed"
        )


def test_r8_requires_three_shared_works(tmp_path: Path) -> None:
    """Two shared works are corroboration, not resolution: below the
    threshold R8 abstains and the candidate stays pending (the overlap
    still materializes as weak portfolio evidence)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:15", "thin_artist", [])
        account = _seed_account(connection, "x", "971")
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="thin_handle",
            display_name="No Match",
        )
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/thin_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "thin_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
        )
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', 'thin_artist', 'test-v1')""",
                (_platform_id(connection, "danbooru"),),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        for index, md5 in enumerate((("a" * 32), ("b" * 32))):
            native = f"thin{index}"
            post = _seed_post(connection, "x", native, account)
            occurrence = int(
                connection.execute(
                    """INSERT INTO media_occurrences
                           (post_id, source_key, media_index, media_type, observed_at)
                       VALUES (?, ?, 0, 'image', ?)""",
                    (post, f"{native}:p0", NOW),
                ).lastrowid
            )
            asset = int(
                connection.execute(
                    """INSERT INTO assets
                           (verified_sha256, verified_md5, storage_kind, verification_method,
                            verified_at)
                       VALUES (?, ?, 'managed', 'byte-verification-v1', ?)""",
                    (md5 * 2, md5, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO occurrence_assets
                       (media_occurrence_id, asset_id, relationship, verification_source)
                   VALUES (?, ?, 'identical', 'byte-verification-v1')""",
                (occurrence, asset),
            )
            mirrored = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, "danbooru"), f"m-{native}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (mirrored, f"m-{native}:p0", md5, NOW),
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (mirrored, tag, NOW, NOW),
            )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_confirm"] == 0
        assert report["rules"][R8_PORTFOLIO_LINK]["abstained"] >= 1
        assert (
            connection.execute("SELECT count(*) FROM attribution_candidate_decisions").fetchone()[0]
            == 0
        )


def test_r8_multi_page_work_counts_as_one_component(tmp_path: Path) -> None:
    """Operator feedback 2026-12-15: R8 counted distinct md5s, so ONE work
    with 3 pages — mirrored page-per-post on the booru side, 3 page
    occurrences on the account side — satisfied the 3-work threshold from
    a single work.  Components through the work-equivalence machinery
    bind the pages into ONE work; the threshold demands 3 distinct WORKS."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:16", "multipage_artist", [])
        account = _seed_account(connection, "pixiv", "960")
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="renamed_handle",
            display_name="No Overlap",
        )
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://www.pixiv.net/users/960",
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
        )
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', 'multipage_artist', 'test-v1')""",
                (_platform_id(connection, "danbooru"),),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        # ONE work: the account's artwork post carries 3 page occurrences
        # with 3 file-verified md5s; the entity side mirrors each page as
        # its own danbooru post (the booru page-per-post convention).
        post = _seed_post(connection, "pixiv", "mp1", account)
        for index, md5 in enumerate((("c" * 32), ("d" * 32), ("e" * 32))):
            occurrence = int(
                connection.execute(
                    """INSERT INTO media_occurrences
                           (post_id, source_key, media_index, media_type, observed_at)
                       VALUES (?, ?, ?, 'image', ?)""",
                    (post, f"mp1:p{index}", index, NOW),
                ).lastrowid
            )
            asset = int(
                connection.execute(
                    """INSERT INTO assets
                           (verified_sha256, verified_md5, storage_kind, verification_method,
                            verified_at)
                       VALUES (?, ?, 'managed', 'byte-verification-v1', ?)""",
                    (md5 * 2, md5, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO occurrence_assets
                       (media_occurrence_id, asset_id, relationship, verification_source)
                   VALUES (?, ?, 'identical', 'byte-verification-v1')""",
                (occurrence, asset),
            )
            mirrored = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, "danbooru"), f"m-mp{index}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (mirrored, f"m-mp{index}:p0", md5, NOW),
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (mirrored, tag, NOW, NOW),
            )
        connection.commit()

        report = run_resolution(database, apply=False)
        # 3 matching md5s, but ONE work component: the pages bind through
        # byte identity to the same account post.
        assert report["rules"][R8_PORTFOLIO_LINK]["would_accept"] == 0
        assert report["would_confirm"] == 0
        assert (
            connection.execute("SELECT count(*) FROM attribution_candidate_decisions").fetchone()[0]
            == 0
        )


def test_r8_declared_only_components_do_not_confirm(tmp_path: Path) -> None:
    """Operator feedback 2026-12-17: the component-counting refactor must
    not relax the account-side verification requirement.  Three works share
    md5 values between the entity's attributed posts and the account's
    posts, but BOTH sides only declare the values — the acquisition
    channel never verified bytes anywhere.  The shared components exist
    (md5-bound), yet none is file-verified on the account side: R8
    abstains and the candidate stays pending."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:17", "declared_only_artist", [])
        account = _seed_account(connection, "x", "972")
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="declared_handle",
            display_name="No Match",
        )
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/declared_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "declared_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
        )
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', 'declared_only_artist', 'test-v1')""",
                (_platform_id(connection, "danbooru"),),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        entity_posts: set[int] = set()
        account_posts: set[int] = set()
        for index, md5 in enumerate((("1" * 32), ("2" * 32), ("3" * 32))):
            native = f"decl{index}"
            post = _seed_post(connection, "x", native, account)
            account_posts.add(post)
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (post, f"{native}:p0", md5, NOW),
            )
            mirrored = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, "danbooru"), f"m-{native}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (mirrored, f"m-{native}:p0", md5, NOW),
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (mirrored, tag, NOW, NOW),
            )
            entity_posts.add(mirrored)
        connection.commit()

        # The overlap is real: three shared md5-bound components.
        shared = WorkComponentIndex(connection).shared_between(entity_posts, account_posts)
        assert len(shared) == 3
        assert all("verified" not in component.bindings for component in shared)

        # But it is declared-only: no account-side bytes, no confirmation.
        report = run_resolution(database, apply=False)
        assert report["rules"][R8_PORTFOLIO_LINK]["would_accept"] == 0
        assert report["would_confirm"] == 0
        assert (
            connection.execute("SELECT count(*) FROM attribution_candidate_decisions").fetchone()[0]
            == 0
        )


def test_r8_relationship_bound_components_do_not_confirm(tmp_path: Path) -> None:
    """The other non-verified binding shape: three works bound by REVIEWED
    same_work relationships between the entity's attributed posts and the
    account's posts — structural equivalence with no bytes and no declared
    hashes.  The shared components exist (relationship-bound; R9 consumes
    this shape), yet none is file-verified on the account side: R8
    abstains and the candidate stays pending."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:18", "structural_artist", [])
        account = _seed_account(connection, "x", "973")
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="structural_handle",
            display_name="No Match",
        )
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/structural_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "structural_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        _seed_candidate(
            connection, entity, target_account_id=account, evidence_observations=[(obs, link)]
        )
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', 'structural_artist', 'test-v1')""",
                (_platform_id(connection, "danbooru"),),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        entity_posts = set()
        account_posts = set()
        for index in range(3):
            native = f"rel{index}"
            post = _seed_post(connection, "x", native, account)
            account_posts.add(post)
            mirrored = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, "danbooru"), f"m-{native}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (mirrored, tag, NOW, NOW),
            )
            entity_posts.add(mirrored)
            key = hashlib.sha256(
                f"same_work:('post', {post}):('post', {mirrored}):reviewed:confirmed".encode()
            ).hexdigest()
            connection.execute(
                """INSERT INTO relationships
                       (relationship_key, subject_kind, subject_id, relation_kind,
                        target_kind, target_id, epistemic_status, review_state,
                        created_at, updated_at)
                   VALUES (?, 'post', ?, 'same_work', 'post', ?, 'reviewed', 'confirmed', ?, ?)""",
                (key, post, mirrored, NOW, NOW),
            )
        connection.commit()

        shared = WorkComponentIndex(connection).shared_between(entity_posts, account_posts)
        assert len(shared) == 3
        assert all("verified" not in component.bindings for component in shared)

        report = run_resolution(database, apply=False)
        assert report["rules"][R8_PORTFOLIO_LINK]["would_accept"] == 0
        assert report["would_confirm"] == 0
        assert (
            connection.execute("SELECT count(*) FROM attribution_candidate_decisions").fetchone()[0]
            == 0
        )


def _seed_r9_pair(
    connection: sqlite3.Connection,
    *,
    shared_md5s: tuple[str, ...],
    name_a: str,
    name_b: str,
    platform_b: str = "e621",
) -> tuple[int, int]:
    """The R9 shape: two entities (different platforms), each attributed
    works carrying the SAME declared md5s — the booru mirror convention.
    Returns (entity_a, entity_b)."""
    entity_a = _seed_entity(connection, "danbooru", "d:r9a", name_a, [])
    entity_b = _seed_entity(connection, platform_b, f"{platform_b[:2]}:r9b", name_b, [])
    for entity, platform, prefix, tag_name in (
        (entity_a, "danbooru", "da", f"{name_a}_da"),
        (entity_b, platform_b, "db", f"{name_b}_db"),
    ):
        tag = int(
            connection.execute(
                """INSERT INTO tags (platform_id, category, name, normalization_version)
                   VALUES (?, 'artist', ?, 'test-v1')""",
                (_platform_id(connection, platform), tag_name),
            ).lastrowid
        )
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at)
               VALUES (?, ?, ?)""",
            (entity, tag, NOW),
        )
        for index, md5 in enumerate(shared_md5s):
            post = int(
                connection.execute(
                    """INSERT INTO posts
                           (platform_id, native_post_id, first_seen_at, last_seen_at)
                       VALUES (?, ?, ?, ?)""",
                    (_platform_id(connection, platform), f"{prefix}p{index}", NOW, NOW),
                ).lastrowid
            )
            connection.execute(
                """INSERT INTO media_occurrences
                       (post_id, source_key, media_index, media_type, declared_md5, observed_at)
                   VALUES (?, ?, 0, 'image', ?, ?)""",
                (post, f"{prefix}p{index}:p0", md5, NOW),
            )
            connection.execute(
                """INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, ?)""",
                (post, tag, NOW, NOW),
            )
    return entity_a, entity_b


def test_r9_confirms_cross_platform_entity_pair_from_shared_works(
    tmp_path: Path,
) -> None:
    """Operator item 3: the conservative entity-entity combination — >=3
    shared work components across a CROSS-PLATFORM pair + name agreement
    at a conservative rung + no conflicts — confirms through the reviewed
    machinery with full provenance (the butterchalk shape, at scale)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a, entity_b = _seed_r9_pair(
            connection,
            shared_md5s=(("f" * 32), ("a" * 32), ("b" * 32)),
            name_a="cafin_artist",
            name_b="cafin_artist",
        )
        candidate_id = _seed_candidate(connection, entity_a, target_attribution_id=entity_b)
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["rules"][R9_ENTITY_PORTFOLIO]["would_accept"] == 1
        assert dry["would_confirm"] == 1
        example = dry["rules"][R9_ENTITY_PORTFOLIO]["examples"][0]
        assert example["inputs"]["shared_component_count"] == 3
        assert example["inputs"]["name_agreement"] == "exact"

        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_confirms"]) == 1
        assert applied["applied_confirms"][0]["rule_id"] == R9_ENTITY_PORTFOLIO
        row = connection.execute(
            """SELECT dp.rule_id, dp.inputs_json FROM attribution_candidate_decisions d
                 JOIN decision_provenance dp
                   ON dp.ledger = 'attribution_candidate_decisions'
                  AND dp.decision_id = d.attribution_decision_id"""
        ).fetchone()
        assert row["rule_id"] == R9_ENTITY_PORTFOLIO
        inputs = json.loads(row["inputs_json"])
        assert inputs["shared_component_count"] == 3
        assert inputs["matched_names"] == ["cafin_artist", "cafin_artist"]
        # Both entities joined one identity.
        identities = {
            int(r[0])
            for r in connection.execute(
                """SELECT identity_id FROM identity_attribution_entities
                   WHERE attribution_entity_id IN (?, ?)""",
                (entity_a, entity_b),
            )
        }
        assert len(identities) == 1
        assert (
            connection.execute(
                "SELECT current_state FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
            == "confirmed"
        )


def test_r9_same_platform_entity_pair_abstains(tmp_path: Path) -> None:
    """A same-platform entity pair is the provider's own records; only a
    CROSS-PLATFORM pair carries independent corroboration."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a, entity_b = _seed_r9_pair(
            connection,
            shared_md5s=(("f" * 32), ("a" * 32), ("b" * 32)),
            name_a="same_platform_artist",
            name_b="same_platform_artist",
            platform_b="danbooru",
        )
        _seed_candidate(connection, entity_a, target_attribution_id=entity_b)
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["rules"][R9_ENTITY_PORTFOLIO]["would_accept"] == 0
        assert report["would_confirm"] == 0


def test_r9_requires_name_agreement(tmp_path: Path) -> None:
    """The collaboration-collision guard: two artists sharing three
    collaborative works but sharing NO retained name are exactly the
    collision shape — work overlap alone never confirms an entity pair."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a, entity_b = _seed_r9_pair(
            connection,
            shared_md5s=(("f" * 32), ("a" * 32), ("b" * 32)),
            name_a="collab_artist_one",
            name_b="collab_artist_two",
        )
        _seed_candidate(connection, entity_a, target_attribution_id=entity_b)
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["rules"][R9_ENTITY_PORTFOLIO]["would_accept"] == 0
        assert (
            connection.execute("SELECT count(*) FROM attribution_candidate_decisions").fetchone()[0]
            == 0
        )


def test_r9_below_threshold_abstains(tmp_path: Path) -> None:
    """Two shared works corroborate; three are the threshold."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a, entity_b = _seed_r9_pair(
            connection,
            shared_md5s=(("f" * 32), ("a" * 32)),
            name_a="thin_pair_artist",
            name_b="thin_pair_artist",
        )
        _seed_candidate(connection, entity_a, target_attribution_id=entity_b)
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["rules"][R9_ENTITY_PORTFOLIO]["would_accept"] == 0


def _seed_r6_candidate(
    connection: sqlite3.Connection,
    *,
    handle: str,
    display_name: str,
    retained_names: list[str],
) -> tuple[int, int, int]:
    """The R6 shape: a handle claim observed at NOW whose sole corroborating
    account first shows the handle at LATER (temporally unresolved)."""
    entity = _seed_entity(connection, "danbooru", "d:9", retained_names[0], retained_names[1:])
    account = _seed_account(connection, "x", "990")
    _seed_snapshot(connection, account, observed_at=LATER, handle=handle, display_name=display_name)
    run_id = _seed_discovery_run(connection)
    _obs, link = _seed_link_observation(
        connection,
        run_id,
        source_context="attribution.url",
        original_url=f"https://x.com/{handle}",
        subject_attribution_id=entity,
    )
    reference = _seed_handle_reference(connection, handle)
    _reference_observation(
        connection,
        run_id,
        reference,
        link,
        source_context="attribution.url",
        subject_attribution_id=entity,
        observed_at=NOW,
    )
    candidate = _seed_candidate(
        connection, entity, target_reference_id=reference, evidence_observations=[(_obs, link)]
    )
    return entity, account, candidate


def test_r6_binds_temporally_unresolved_claim_from_current_profile(tmp_path: Path) -> None:
    """Current profile ownership + differing-value alias agreement binds a
    claim whose observed window opened after the claim (thin acquisition
    history), where R3 must abstain.  The bind retargets the candidate;
    the identity rules confirm it on the next run."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _entity, account, candidate_id = _seed_r6_candidate(
            connection,
            handle="yuma_art",
            display_name="祐馬",
            retained_names=["yuma_artist", "祐馬"],
        )
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["rules"][R3_CURRENT_HANDLE_BIND]["would_accept"] == 0
        assert dry["rules"][R6_CURRENT_PROFILE_ALIAS]["would_accept"] == 1
        assert dry["would_bind"] == 1
        assert dry["would_confirm"] == 0
        assert (
            connection.execute("SELECT count(*) FROM handle_binding_decisions").fetchone()[0] == 0
        )

        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_binds"]) == 1
        assert applied["applied_binds"][0]["platform_reference_id"]
        binding = connection.execute(
            """SELECT dp.decision_author, dp.rule_id, dp.inputs_json
                 FROM handle_binding_decisions d
                 JOIN decision_provenance dp
                   ON dp.ledger = 'handle_binding_decisions'
                  AND dp.decision_id = d.handle_binding_decision_id"""
        ).fetchone()
        assert binding["decision_author"] == "policy"
        assert binding["rule_id"] == R6_CURRENT_PROFILE_ALIAS
        inputs = json.loads(binding["inputs_json"])
        assert inputs["claimed_handle"] == "yuma_art"
        assert inputs["display_name"] == "祐馬"
        assert inputs["matched_name"] == "祐馬"
        assert inputs["alias_rung"] == "exact"
        # The candidate retargeted to the account; the next run confirms it
        # under R1 (declared link + differing-value alias agreement).
        assert (
            connection.execute(
                "SELECT target_account_id FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
            == account
        )
        after = run_resolution(database, apply=False)
        assert after["would_confirm"] == 1


def test_r6_requires_differing_value_corroboration(tmp_path: Path) -> None:
    """A squatter showing the bare handle proves nothing: when the current
    display name merely restates the claimed handle, R6 abstains."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_r6_candidate(
            connection,
            handle="yuma_art",
            display_name="yuma_art",
            retained_names=["yuma_artist", "yuma_art"],
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_bind"] == 0
        assert report["rules"][R6_CURRENT_PROFILE_ALIAS]["abstained"] >= 1
        assert (
            connection.execute("SELECT count(*) FROM handle_binding_decisions").fetchone()[0] == 0
        )


def test_r6_leaves_temporal_claims_to_r3(tmp_path: Path) -> None:
    """When the claim time falls INSIDE the observed window, that is R3's
    shape — R6 abstains rather than double-binding."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:10", "window_artist", ["祐馬"])
        account = _seed_account(connection, "x", "991")
        _seed_snapshot(
            connection, account, observed_at=NOW, handle="window_art", display_name="祐馬"
        )
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/window_art",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "window_art")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
            observed_at=NOW,
        )
        _seed_candidate(
            connection, entity, target_reference_id=reference, evidence_observations=[(_obs, link)]
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["rules"][R3_CURRENT_HANDLE_BIND]["would_accept"] == 1
        assert report["rules"][R6_CURRENT_PROFILE_ALIAS]["would_accept"] == 0
        assert report["would_bind"] == 1


def test_r7_binds_temporally_unresolved_claim_from_reciprocal(tmp_path: Path) -> None:
    """Annotated display names ('name | commissions open') leave R6 nothing
    to corroborate with at rung reach; the account's reciprocal declaration
    — its retained links resolve to the artist's own claimed record —
    binds instead, and the retargeted claim confirms under R2 next run."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:11", "commissions_artist", [])
        account = _seed_account(connection, "x", "992")
        # Display merely restates the claimed handle: R6 must abstain.
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="commissions_art",
            display_name="commissions_art",
        )
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/commissions_art",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "commissions_art")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
            observed_at=NOW,
        )
        # The artist's danbooru page: claimed by the entity...
        page_url = "https://danbooru.donmai.us/artists/2002"
        artist_reference = _seed_artist_reference(connection, page_url)
        _page_obs, page_link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url=page_url,
            subject_attribution_id=entity,
        )
        _reference_observation(
            connection,
            run_id,
            artist_reference,
            page_link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        # ...and linked from the account's profile (the reciprocal half).
        connection.execute(
            """INSERT INTO link_observations
                   (external_link_id, discovery_run_id, subject_kind, subject_account_id,
                    source_context, original_url, observed_at, extractor_version,
                    occurrence_digest)
               VALUES (?, ?, 'account', ?, 'account.profile', ?, ?, 'catalog-links-v1', ?)""",
            (page_link, run_id, account, page_url, LATER, f"obs-{page_link}-account.profile"),
        )
        candidate_id = _seed_candidate(
            connection,
            entity,
            target_reference_id=reference,
            evidence_observations=[(_obs, link), (_page_obs, page_link)],
        )
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["rules"][R6_CURRENT_PROFILE_ALIAS]["would_accept"] == 0
        assert dry["rules"][R7_CURRENT_PROFILE_RECIPROCAL]["would_accept"] == 1
        assert dry["would_bind"] == 1
        assert dry["would_confirm"] == 0

        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_binds"]) == 1
        binding = connection.execute(
            """SELECT dp.decision_author, dp.rule_id, dp.inputs_json
                 FROM handle_binding_decisions d
                 JOIN decision_provenance dp
                   ON dp.ledger = 'handle_binding_decisions'
                  AND dp.decision_id = d.handle_binding_decision_id"""
        ).fetchone()
        assert binding["decision_author"] == "policy"
        assert binding["rule_id"] == R7_CURRENT_PROFILE_RECIPROCAL
        inputs = json.loads(binding["inputs_json"])
        assert inputs["claimed_handle"] == "commissions_art"
        assert inputs["reciprocal_identifier"] == "2002"
        # The claim retargeted to the account; the next run materializes the
        # reciprocal evidence on the account-targeted shape and R2 confirms.
        assert (
            connection.execute(
                "SELECT target_account_id FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
            == account
        )
        after = run_resolution(database, apply=False)
        assert after["rules"][R2_RECIPROCAL_LINK]["would_accept"] == 1
        assert after["would_confirm"] == 1


def test_r7_without_reciprocal_abstains(tmp_path: Path) -> None:
    """Current ownership alone binds nothing: without a reciprocal
    declaration a restating display name is not corroboration — and the
    account's OWN profile URL (a self-referential link resolving to the
    claimed handle) is not one either: a squatter's profile satisfies it
    exactly as well."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:12", "bare_artist", [])
        account = _seed_account(connection, "x", "993")
        _seed_snapshot(
            connection,
            account,
            observed_at=LATER,
            handle="bare_handle",
            display_name="bare_handle",
        )
        run_id = _seed_discovery_run(connection)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/bare_handle",
            subject_attribution_id=entity,
        )
        reference = _seed_handle_reference(connection, "bare_handle")
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
            observed_at=NOW,
        )
        # The account's own profile URL: a self-referential 'reciprocal'
        # that resolves to the very reference the claim asserts.
        connection.execute(
            """INSERT INTO link_observations
                   (external_link_id, discovery_run_id, subject_kind, subject_account_id,
                    source_context, original_url, observed_at, extractor_version,
                    occurrence_digest)
               VALUES (?, ?, 'account', ?, 'account.profile', ?, ?, 'catalog-links-v1', ?)""",
            (
                link,
                run_id,
                account,
                "https://x.com/bare_handle",
                LATER,
                f"obs-{link}-account.profile",
            ),
        )
        _seed_candidate(
            connection, entity, target_reference_id=reference, evidence_observations=[(_obs, link)]
        )
        connection.commit()

        report = run_resolution(database, apply=False)
        assert report["would_bind"] == 0
        assert report["rules"][R6_CURRENT_PROFILE_ALIAS]["abstained"] >= 1
        assert report["rules"][R7_CURRENT_PROFILE_RECIPROCAL]["abstained"] >= 1
        assert (
            connection.execute("SELECT count(*) FROM handle_binding_decisions").fetchone()[0] == 0
        )


def test_operator_reversal_outranks_the_policy(tmp_path: Path) -> None:
    """An operator decision on a policy-confirmed candidate rebuilds the
    identity component; the machine decision row remains as history."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _entity, candidate_id = _seed_murakami_candidate(connection)
        connection.commit()
        dry = run_resolution(database, apply=False)
        run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert (
            connection.execute("SELECT count(*) FROM identity_attribution_entities").fetchone()[0]
            == 1
        )

        from media_catalog.discovery.review import MatchReviewService

        service = MatchReviewService(database)
        service.review(f"attribution:{candidate_id}", "rejected", note="operator override")
        # The component rebuilds: membership recomputed from the remaining
        # confirmed decisions (none), decisions retained.
        assert (
            connection.execute("SELECT count(*) FROM identity_attribution_entities").fetchone()[0]
            == 0
        )
        decisions = connection.execute(
            """SELECT COALESCE(dp.decision_author, 'operator') AS decision_author,
                      d.decision
                 FROM attribution_candidate_decisions d
                 LEFT JOIN decision_provenance dp
                   ON dp.ledger = 'attribution_candidate_decisions'
                  AND dp.decision_id = d.attribution_decision_id
                ORDER BY d.attribution_decision_id"""
        ).fetchall()
        assert [(row["decision_author"], row["decision"]) for row in decisions] == [
            ("policy", "confirmed"),
            ("operator", "rejected"),
        ]


def test_policy_resolutions_flow_to_the_review_queue(tmp_path: Path) -> None:
    """The queue is the abstention surface: after an apply run, the
    policy-confirmed candidate leaves the pending queue, and a pending
    sibling of the same artist names the rule that settled its kin."""
    from media_catalog.labeling.identity_review import IdentityReviewState
    from media_catalog.projections.review_queue import build_review_queue

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity, candidate_id = _seed_murakami_candidate(connection)
        # A sibling claim of the SAME artist that stays pending: a bare
        # handle reference no account history corroborates.
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/murakami_unresolved",
            subject_attribution_id=entity,
        )
        unresolved_reference = _seed_handle_reference(connection, "murakami_unresolved")
        _reference_observation(
            connection,
            run_id,
            unresolved_reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=entity,
        )
        sibling = _seed_candidate(
            connection,
            entity,
            target_reference_id=unresolved_reference,
            evidence_observations=[(obs, link)],
        )
        del sibling
        connection.commit()

        dry = run_resolution(database, apply=False)
        assert dry["would_confirm"] == 1
        applied = run_resolution(database, apply=True, acknowledge_dry_run=dry["report_digest"])
        assert len(applied["applied_confirms"]) == 1
        connection.commit()

        queue = build_review_queue(database.connection, state="pending")
        # The confirmed proposition left the queue; the sibling remains
        # and names the policy rule that settled its kin.
        assert queue["totals"]["propositions"] == 1
        pending_proposition = queue["propositions"][0]
        assert pending_proposition["policy_resolved_siblings"] == [R1_DECLARED_LINK_ALIAS]
        state = IdentityReviewState(database, tmp_path / "media")
        page = state.page()
        assert page is not None
        assert "policy already settled other claim(s) of this artist" in page
        assert R1_DECLARED_LINK_ALIAS in page
        # The confirmed candidate is not among the pending rows.
        assert all(
            row["candidate_id"] != candidate_id
            for row in queue["propositions"][0]["candidate_rows"]
        )


def test_apply_gate_requires_the_validated_digest(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_murakami_candidate(connection)
        connection.commit()

        with pytest.raises(ValueError, match="requires --acknowledge-dry-run"):
            run_resolution(database, apply=True)

        with pytest.raises(ValueError, match="does not match"):
            run_resolution(database, apply=True, acknowledge_dry_run="deadbeef")


def test_auto_mode_applies_without_per_batch_acknowledgement(tmp_path: Path) -> None:
    """The integrated workflow mode: evaluate and apply in one run, no
    digest acknowledgement (valid only after the policy's initial
    operator validation).  Provenance, bounding, and idempotence are
    unchanged."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_murakami_candidate(connection)
        connection.commit()

        result = run_resolution(database, apply=True, auto_apply=True)
        assert result["mode"] == "apply"
        assert result["auto_apply"] is True
        assert len(result["applied_confirms"]) == 1
        assert result["applied_confirms"][0]["rule_id"] == R1_DECLARED_LINK_ALIAS
        assert (
            connection.execute("SELECT count(*) FROM identity_attribution_entities").fetchone()[0]
            == 1
        )

        # Idempotent: a second auto run resolves nothing already resolved.
        again = run_resolution(database, apply=True, auto_apply=True)
        assert again["applied_confirms"] == []
        assert again["applied_binds"] == []


def test_resolution_cli_dispatch(monkeypatch, tmp_path: Path, capsys) -> None:
    """`catalog resolve run` wires the mode flags to the run."""
    import media_catalog.resolution.report as report_module
    from media_catalog.cli import main

    calls: list[dict[str, Any]] = []

    def fake_run(_database, **kwargs):
        calls.append(kwargs)
        return {
            "policy_version": "resolution-policy-v8",
            "mode": "apply" if kwargs.get("apply") else "dry-run",
            "report_digest": "abc123",
        }

    monkeypatch.setattr(report_module, "run_resolution", fake_run)
    catalog = _catalog(tmp_path)
    main(["resolve", "run", str(catalog), "--dry-run", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "dry-run"
    assert calls == [
        {"apply": False, "acknowledge_dry_run": None, "max_candidates": 500, "auto_apply": False}
    ]

    main(
        [
            "resolve",
            "run",
            str(catalog),
            "--apply",
            "--acknowledge-dry-run",
            "abc123",
            "--max-candidates",
            "25",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "apply"
    assert calls[-1] == {
        "apply": True,
        "acknowledge_dry_run": "abc123",
        "max_candidates": 25,
        "auto_apply": False,
    }

    main(["resolve", "run", str(catalog), "--auto", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "apply"
    assert calls[-1] == {
        "apply": True,
        "acknowledge_dry_run": None,
        "max_candidates": 500,
        "auto_apply": True,
    }
