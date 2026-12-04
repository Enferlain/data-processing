"""The offline lexical retrieval pass (bead data-processing-vqv).

Pool → ladder → probes the registered artist indexes; hits record as leads
(artist-page URL, snapshot revision), retained-entity name agreement
produces reviewable candidates with ``lexical_name`` evidence, and every
run measures its rungs.  Cross-provider agreement is evidence, never
same-provider competition.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.lexical import LexicalPass
from media_catalog.search_index.projection import ProjectionBuilder

NOW = "2026-11-05T12:00:00Z"


def _builder(destination: Path, provider: str, digest: str) -> ProjectionBuilder:
    return ProjectionBuilder(
        provider=provider,
        destination=destination,
        artifact_path=destination.with_suffix(".artifact"),
        artifact_digest=digest,
        snapshot_revision=f"{digest[:12]}-test-v1-pending",
        builder_version="test-v1",
        capabilities=("artist_identifier",),
        count_table="artist_entries",
        artist_schema=True,
    )


def _seed(catalog: Path, tmp_path: Path) -> tuple[int, int, int, dict[str, int]]:
    """A catalog with two name-agreeing entities, an account identifier, and
    two tiny artist indexes; returns (entity_a, entity_b, account_id, ids)."""
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # Entities: e621 entity named "butterchalk" and a danbooru entity
        # named "Butter_Chalk" (agreement at the compact rung).
        for platform_key, provider_id, _name in (
            ("e621", "tag:606", "butterchalk"),
            ("danbooru", "42", "Butter_Chalk"),
        ):
            connection.execute(
                """INSERT OR IGNORE INTO platforms (platform_key) VALUES (?)""",
                (platform_key,),
            )
            connection.execute(
                """INSERT INTO attribution_entities
                       (platform_id, provider_attribution_id, adapter_version,
                        availability, first_seen_at, last_seen_at)
                   VALUES ((SELECT platform_id FROM platforms WHERE platform_key = ?),
                           ?, 'adapter-v1', 'available', ?, ?)""",
                (platform_key, provider_id, NOW, NOW),
            )
        entity_a = int(
            connection.execute(
                """SELECT attribution_entity_id FROM attribution_entities
                    WHERE provider_attribution_id = 'tag:606'"""
            ).fetchone()[0]
        )
        entity_b = int(
            connection.execute(
                """SELECT attribution_entity_id FROM attribution_entities
                    WHERE provider_attribution_id = '42'"""
            ).fetchone()[0]
        )
        connection.execute(
            """INSERT INTO attribution_names (attribution_entity_id, name, name_kind,
                                              observed_at)
               VALUES (?, 'butterchalk', 'primary', ?)""",
            (entity_a, NOW),
        )
        connection.execute(
            """INSERT INTO attribution_names (attribution_entity_id, name, name_kind,
                                              observed_at)
               VALUES (?, 'Butter_Chalk', 'primary', ?)""",
            (entity_b, NOW),
        )
        # An x account whose HISTORICAL handle name-agrees with entity_a.
        connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'x'),
                       '9001', ?, ?)""",
            (NOW, NOW),
        )
        account_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, handle,
                                              snapshot_digest)
               VALUES (?, ?, 'butterchalk', ?)""",
            (account_id, NOW, hashlib.sha256(b"acct").hexdigest()),
        )
        # An artist-category tag name-agreeing with entity_b (linked via a
        # tag link so it stands for entity_b).
        connection.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       'artist', 'butter_chalk', 'tag-norm-v1')"""
        )
        tag_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO attribution_tag_links
                   (attribution_entity_id, tag_id, observed_at, link_basis)
               VALUES (?, ?, ?, 'name_inferred')""",
            (entity_b, tag_id, NOW),
        )
        connection.commit()
        ids = {
            "entity_a": entity_a,
            "entity_b": entity_b,
            "account_id": account_id,
            "tag_id": tag_id,
        }

        # Two tiny artist indexes: both list an artist the pool reaches.
        for provider, name in (("e621", "butterchalk"), ("danbooru", "butter_chalk")):
            destination = tmp_path / f"{provider}-lookup.sqlite"
            builder = _builder(destination, provider, hashlib.sha256(provider.encode()).hexdigest())
            builder.add_artist(
                artist_id=1,
                name=name,
                group_name=None,
                is_active=1,
                updated_at=None,
                other_names=("bchalk",) if provider == "e621" else (),
                urls=(("https://x.com/bchalk34", 1),) if provider == "e621" else (),
            )
            builder.commit(scope="full")
            revision = builder.snapshot_revision
            connection.execute(
                """INSERT INTO search_index_registrations
                       (target_name, provider, index_format, private_path,
                        snapshot_revision, registered_at)
                   VALUES (?, ?, 'lookup-v1', ?, ?, ?)""",
                (f"{provider}-artists", provider, str(destination), revision, NOW),
            )
        connection.commit()
    return entity_a, entity_b, account_id, ids


def test_lexical_pass_records_candidates_leads_and_measurement(
    tmp_path: Path,
) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    entity_a, entity_b, account_id, ids = _seed(catalog, tmp_path)

    with CatalogDatabase(catalog) as database:
        report = LexicalPass(database, max_leads=100, max_candidates=100).run()

        connection = database.connection
        # Entity-entity candidate: the two entities agree at the separator
        # rung (butterchalk vs Butter_Chalk), pending with lexical evidence.
        pair = connection.execute(
            """SELECT attribution_candidate_id, current_state, score
                 FROM attribution_match_candidates
                WHERE subject_attribution_id = ? AND target_attribution_id = ?""",
            (min(entity_a, entity_b), max(entity_a, entity_b)),
        ).fetchone()
        if pair is None:
            pair = connection.execute(
                """SELECT attribution_candidate_id, current_state, score
                     FROM attribution_match_candidates
                    WHERE subject_attribution_id = ? AND target_attribution_id = ?""",
                (max(entity_a, entity_b), min(entity_a, entity_b)),
            ).fetchone()
        assert pair is not None
        assert pair["current_state"] == "pending"
        evidence = connection.execute(
            """SELECT e.evidence_kind, e.strength, e.detector, e.components_json
                 FROM attribution_candidate_evidence ce
                 JOIN match_evidence e USING(evidence_id)
                WHERE ce.attribution_candidate_id = ?""",
            (pair["attribution_candidate_id"],),
        ).fetchone()
        assert evidence["evidence_kind"] == "lexical_name"
        assert evidence["strength"] == "weak"
        assert evidence["detector"] == "lexical-ladder"
        assert '"rung": "compact"' in evidence["components_json"]

        # Entity-account candidate: the account's handle agrees with the
        # entity name at the exact rung.
        account_pair = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE subject_attribution_id = ? AND target_account_id = ?""",
            (entity_a, account_id),
        ).fetchone()
        assert account_pair is not None

        # Leads: one per provider index artist, artist-page URL, revision.
        leads = connection.execute(
            """SELECT provider, matched_url, snapshot_revision
                 FROM discovery_artist_leads ORDER BY provider"""
        ).fetchall()
        by_provider = {row["provider"]: row for row in leads}
        assert set(by_provider) == {"e621", "danbooru"}
        assert by_provider["e621"]["matched_url"].startswith("https://e621.net/artists/")
        assert by_provider["danbooru"]["matched_url"].startswith(
            "https://danbooru.donmai.us/artists/"
        )
        assert "-test-v1-full" in by_provider["e621"]["snapshot_revision"]

        # The measurement carries every rung and cross-provider agreement.
        assert set(report["per_rung"]) == {"exact", "nfkc", "separator", "compact"}
        assert report["indexes"]["e621"]["artists_hit"] == 1
        assert report["indexes"]["danbooru"]["artists_hit"] == 1
        assert report["cross_provider"]["agreement_keys"] >= 1
        assert report["candidates"]["total"] >= 2
        assert report["stopped_reason"] is None
        assert ids


def test_lexical_pass_rerun_is_idempotent(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    _seed(catalog, tmp_path)

    with CatalogDatabase(catalog) as database:
        first = LexicalPass(database, max_leads=100, max_candidates=100).run()
        second = LexicalPass(database, max_leads=100, max_candidates=100).run()
        connection = database.connection

        # No duplicate leads, no duplicate candidates or evidence.
        lead_pairs = connection.execute(
            """SELECT provider, artist_native_id, COUNT(*) AS n
                 FROM discovery_artist_leads GROUP BY provider, artist_native_id"""
        ).fetchall()
        assert all(int(row["n"]) == 1 for row in lead_pairs)
        evidence_rows = connection.execute(
            "SELECT COUNT(DISTINCT evidence_id) AS distinct_ids, COUNT(*) AS rows"
            " FROM attribution_candidate_evidence"
        ).fetchone()
        assert evidence_rows["distinct_ids"] == evidence_rows["rows"]
        assert second["leads"]["existing"] == 2  # both leads already recorded
        assert first["candidates"]["total"] == second["candidates"]["total"]


def test_lexical_pass_reports_same_provider_ambiguity(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        connection.execute("INSERT OR IGNORE INTO platforms (platform_key) VALUES ('e621')")
        connection.execute(
            """INSERT INTO attribution_entities
                   (platform_id, provider_attribution_id, adapter_version,
                    availability, first_seen_at, last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       'tag:606', 'adapter-v1', 'available', ?, ?)""",
            (NOW, NOW),
        )
        entity_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO attribution_names (attribution_entity_id, name, name_kind,
                                              observed_at)
               VALUES (?, 'bchalk', 'primary', ?)""",
            (entity_id, NOW),
        )
        # Two DISTINCT e621 artists named bchalk: same-provider competition.
        destination = tmp_path / "e621-lookup.sqlite"
        builder = _builder(destination, "e621", hashlib.sha256(b"ambig").hexdigest())
        for artist_id in (1, 2):
            builder.add_artist(
                artist_id=artist_id,
                name="bchalk",
                group_name=None,
                is_active=1,
                updated_at=None,
                other_names=(),
                urls=(),
            )
        builder.commit(scope="full")
        revision = builder.snapshot_revision
        connection.execute(
            """INSERT INTO search_index_registrations
                   (target_name, provider, index_format, private_path,
                    snapshot_revision, registered_at)
               VALUES ('e621-artists', 'e621', 'lookup-v1', ?, ?, ?)""",
            (str(destination), revision, NOW),
        )
        connection.commit()

        report = LexicalPass(database, max_leads=100, max_candidates=100).run()

    # The ambiguity distribution reports 2 artists under one key; the
    # measurement carries it rather than silently deduplicating.
    distribution = report["indexes"]["e621"]["ambiguity_distribution"]
    assert distribution.get("2") == 1
    # Candidates stay within the retained-catalog bucket (MAX_BUCKET).
    assert report["candidates"]["too_ambiguous_keys"] == 0


def test_lexical_pass_requires_an_artist_index(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    import pytest

    with CatalogDatabase(catalog) as database, pytest.raises(ValueError, match="no artist"):
        LexicalPass(database).run()


# ── review round 3 (bead data-processing-gcz) ─────────────────────────────


def _seed_entity(connection, platform_key: str, provider_id: str, names: tuple[str, ...]) -> int:
    connection.execute(
        """INSERT OR IGNORE INTO platforms (platform_key) VALUES (?)""", (platform_key,)
    )
    cursor = connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                availability, first_seen_at, last_seen_at)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = ?),
                   ?, 'adapter-v1', 'available', ?, ?)""",
        (platform_key, provider_id, NOW, NOW),
    )
    entity_id = int(cursor.lastrowid)
    for name in names:
        connection.execute(
            """INSERT INTO attribution_names (attribution_entity_id, name, name_kind,
                                              observed_at)
               VALUES (?, ?, 'primary', ?)""",
            (entity_id, name, NOW),
        )
    return entity_id


def _register_index(connection, tmp_path: Path, provider: str, source: str) -> None:
    import hashlib as _hashlib

    destination = tmp_path / f"{provider}-lookup-{source}.sqlite"
    builder = _builder(
        destination, provider, _hashlib.sha256(f"{provider}-{source}".encode()).hexdigest()
    )
    if source == "converge":
        builder.add_artist(
            artist_id=1,
            name="butterchalk",
            group_name=None,
            is_active=1,
            updated_at=None,
        )
    elif source == "alias-inactive":
        # The artist RECORD is inactive; only its alias matches the pool.
        builder.add_artist(
            artist_id=7,
            name="unrelated_primary",
            group_name=None,
            is_active=0,
            updated_at=None,
            other_names=("retired_spelling",),
        )
    elif source == "multi-origin":
        builder.add_artist(
            artist_id=9,
            name="butterchalk",
            group_name=None,
            is_active=1,
            updated_at=None,
        )
    builder.commit(scope="full")
    connection.execute(
        """INSERT INTO search_index_registrations
               (target_name, provider, index_format, private_path,
                snapshot_revision, registered_at)
           VALUES (?, ?, 'lookup-v1', ?, ?, ?)""",
        (
            f"{provider}-artists-{source}",
            provider,
            str(destination),
            builder.snapshot_revision,
            NOW,
        ),
    )


def test_lexical_attaches_to_existing_pair_candidate(tmp_path: Path) -> None:
    """Convergence (finding 1): an existing pair candidate — any producer's
    row, either orientation — receives the lexical evidence; the pass never
    creates a second row for the same identity proposition."""
    from media_catalog.discovery.support import digest

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a = _seed_entity(connection, "e621", "e:1", ("butterchalk",))
        entity_b = _seed_entity(connection, "danbooru", "d:1", ("butterchalk",))
        # A foreign producer's row, REVERSED relative to discovery order.
        connection.execute(
            """INSERT INTO attribution_match_candidates
                   (candidate_key, subject_attribution_id, target_attribution_id,
                    relation_kind, current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'pending', 'url-claims-v1', ?, ?)""",
            (digest("url-claim", entity_b, entity_a), entity_b, entity_a, NOW, NOW),
        )
        connection.commit()
        _register_index(connection, tmp_path, "e621", "converge")
        connection.commit()

        report = LexicalPass(database, max_leads=10, max_candidates=10).run()

        assert report["candidates"]["existing"]["entity_entity"] == 1
        assert report["candidates"]["inserted"]["entity_entity"] == 0
        rows = connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[0]
        assert int(rows) == 1  # ONE row per proposition
        evidence = connection.execute(
            """SELECT COUNT(*) FROM match_evidence WHERE evidence_kind = 'lexical_name'"""
        ).fetchone()[0]
        assert int(evidence) == 1  # evidence attached to the existing row


def test_lexical_convergence_preserves_decided_state(tmp_path: Path) -> None:
    """A rejected candidate gains lexical evidence without re-opening:
    convergence never changes review state."""
    from media_catalog.discovery.support import digest

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a = _seed_entity(connection, "e621", "e:1", ("butterchalk",))
        entity_b = _seed_entity(connection, "danbooru", "d:1", ("butterchalk",))
        connection.execute(
            """INSERT INTO attribution_match_candidates
                   (candidate_key, subject_attribution_id, target_attribution_id,
                    relation_kind, current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'rejected', 'url-claims-v1', ?, ?)""",
            (digest("url-claim", entity_a, entity_b), entity_a, entity_b, NOW, NOW),
        )
        connection.commit()
        _register_index(connection, tmp_path, "e621", "converge")
        connection.commit()

        LexicalPass(database, max_leads=10, max_candidates=10).run()

        state = str(
            connection.execute("SELECT current_state FROM attribution_match_candidates").fetchone()[
                0
            ]
        )
        assert state == "rejected"  # never re-opened by a matching pass
        rows = int(
            connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[0]
        )
        assert rows == 1


def test_inactive_artist_matched_through_alias_keeps_status(tmp_path: Path) -> None:
    """Finding 6c: is_active comes from the artist RECORD, never from the
    alias row that matched."""
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # A pool tag spelling that matches only the inactive artist's alias.
        connection.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       'artist', 'retired_spelling', 'tag-norm-v1')"""
        )
        connection.commit()
        _register_index(connection, tmp_path, "e621", "alias-inactive")
        connection.commit()

        LexicalPass(database, max_leads=10, max_candidates=10).run()

        lead = connection.execute(
            "SELECT is_active, matched_url_origin FROM discovery_artist_leads"
        ).fetchone()
        assert lead is not None
        assert int(lead["is_active"]) == 0  # the record's status, not the alias's
        assert str(lead["matched_url_origin"]) == "generated"


def test_lead_records_every_matching_origin(tmp_path: Path) -> None:
    """Finding 3: two distinct pool identifiers matching one index artist
    record ONE lead with TWO origins — kind, stable reference, raw spelling,
    matched index name, rung — never a redundant lead, never a dropped
    match."""
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # Two pool spellings both matching the index artist 'butterchalk':
        # a tag and an entity name.
        connection.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       'artist', 'butterchalk', 'tag-norm-v1')"""
        )
        _seed_entity(connection, "e621", "e:1", ("butterchalk",))
        connection.commit()
        _register_index(connection, tmp_path, "e621", "multi-origin")
        connection.commit()

        LexicalPass(database, max_leads=10, max_candidates=10).run()

        leads = connection.execute(
            "SELECT discovery_artist_lead_id FROM discovery_artist_leads"
        ).fetchall()
        assert len(leads) == 1  # one lead, never one per match
        origins = connection.execute(
            """SELECT origin_kind, origin_reference, origin_raw, matched_index_name,
                      matched_rung, matched_name_kind
                 FROM discovery_artist_lead_origins
                WHERE discovery_artist_lead_id = ?
                ORDER BY origin_kind, origin_reference""",
            (int(leads[0][0]),),
        ).fetchall()
        assert len(origins) == 2
        by_kind = {str(row["origin_kind"]): row for row in origins}
        assert set(by_kind) == {"tag", "entity_name"}
        assert by_kind["tag"]["origin_reference"].startswith("tag:")
        assert by_kind["entity_name"]["origin_reference"].startswith("attribution:")
        assert by_kind["tag"]["origin_raw"] == "butterchalk"
        assert by_kind["entity_name"]["origin_raw"] == "butterchalk"
        assert by_kind["tag"]["matched_rung"] == "exact"
        assert by_kind["tag"]["matched_name_kind"] == "primary"

        # Re-run: idempotent — the lead is not duplicated, the origins are
        # not duplicated.
        LexicalPass(database, max_leads=10, max_candidates=10).run()
        assert (
            int(connection.execute("SELECT COUNT(*) FROM discovery_artist_leads").fetchone()[0])
            == 1
        )
        assert (
            int(
                connection.execute("SELECT COUNT(*) FROM discovery_artist_lead_origins").fetchone()[
                    0
                ]
            )
            == 2
        )


def test_multi_linked_tag_probes_all_entities(tmp_path: Path) -> None:
    """Finding 6a: a tag linked to two entities stands for BOTH — the pool
    item carries every link.  The discriminating shape: the entities carry
    DISTINCT names (so they never pair through them), and an account handle
    agrees with the TAG spelling — both linked entities must reach the
    handle as separate candidates.  The old LIMIT-1 pick silently saw only
    one."""
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity_a = _seed_entity(connection, "e621", "e:1", ("alpha",))
        entity_b = _seed_entity(connection, "e621", "e:2", ("beta",))
        cursor = connection.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       'artist', 'd-rex', 'tag-norm-v1')"""
        )
        tag_id = int(cursor.lastrowid)
        for entity_id in (entity_a, entity_b):
            connection.execute(
                """INSERT INTO attribution_tag_links
                       (attribution_entity_id, tag_id, observed_at, link_basis)
                   VALUES (?, ?, ?, 'name_inferred')""",
                (entity_id, tag_id, NOW),
            )
        connection.execute("""INSERT OR IGNORE INTO platforms (platform_key) VALUES ('x')""")
        account = connection.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'x'),
                       '9001', ?, ?)""",
            (NOW, NOW),
        )
        snapshot_digest = "deadbeef" * 8
        connection.execute(
            """INSERT INTO account_snapshots (account_id, observed_at, handle,
                                              snapshot_digest)
               VALUES (?, ?, 'd-rex', ?)""",
            (int(account.lastrowid), NOW, snapshot_digest),
        )
        connection.commit()
        _register_index(connection, tmp_path, "e621", "multi-origin")
        connection.commit()

        LexicalPass(database, max_leads=10, max_candidates=10).run()

        # BOTH linked entities reach the handle: two entity-account
        # propositions, each with its own candidate row.
        pairs = connection.execute(
            """SELECT subject_attribution_id, target_account_id
                 FROM attribution_match_candidates
                WHERE target_account_id IS NOT NULL"""
        ).fetchall()
        subjects = {int(row[0]) for row in pairs}
        assert subjects == {entity_a, entity_b}
        assert len(pairs) == 2
        # The shared tag link also proposes the entity-entity pair: both
        # entities' names transitively agree through the tag, so the fix
        # surfaces that ambiguity as ONE pending candidate for review
        # instead of hiding it behind an arbitrary single link.
        entity_pairs = connection.execute(
            """SELECT subject_attribution_id, target_attribution_id
                 FROM attribution_match_candidates
                WHERE target_attribution_id IS NOT NULL"""
        ).fetchall()
        assert len(entity_pairs) == 1
        assert {int(entity_pairs[0][0]), int(entity_pairs[0][1])} == {entity_a, entity_b}


def test_candidate_limit_keeps_lexical_measurement_complete(tmp_path: Path) -> None:
    """Finding 6d: the candidate budget gates creation only — the
    population is fully counted and the skipped-creation count reported."""
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # Three independent name-agreeing entity pairs.
        for index in range(3):
            _seed_entity(connection, "e621", f"e:{index}", (f"artist_{index}",))
            _seed_entity(connection, "danbooru", f"d:{index}", (f"artist_{index}",))
        connection.commit()
        _register_index(connection, tmp_path, "e621", "converge")
        connection.commit()

        budgeted = LexicalPass(database, max_leads=10, max_candidates=1).run()

        assert budgeted["stopped_reason"] == "candidate limit reached"
        assert budgeted["candidates"]["inserted"]["entity_entity"] == 1
        # Measurement complete: the run reports the creation budget gap
        # rather than truncating the population count.
        assert budgeted["candidates"]["creation_skipped_by_limit"] >= 1
        created = int(
            connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[0]
        )
        assert created == 1


def test_lead_origin_migration_replays_without_losing_children(tmp_path: Path) -> None:
    """The 0048 rebuild is replay-safe (bead data-processing-gcz): the repair
    path rewinds user_version and replays the chain, and the leads table has
    two ON DELETE CASCADE children (origins, promotions).  Replaying the
    migration over a fully-shaped catalog must preserve every child row —
    the naive DROP would have cascaded through 5,445 live origins."""
    import sqlite3 as _sqlite3

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        session = connection.execute(
            """INSERT INTO discovery_sessions
                   (input_kind, live_authorized, status, step_count, started_at)
               VALUES ('lexical', 0, 'complete', 0, ?)""",
            (NOW,),
        )
        lead = connection.execute(
            """INSERT INTO discovery_artist_leads
                   (discovery_session_id, provider, artist_native_id, artist_name,
                    other_names, matched_url, matched_url_origin, is_active,
                    snapshot_revision, recorded_at)
               VALUES (?, 'e621', '77', 'butterchalk', '', 'https://e621.net/artists/77',
                       'generated', 1, 'rev-v1', ?)""",
            (int(session.lastrowid), NOW),
        )
        lead_id = int(lead.lastrowid)
        for reference in ("tag:5", "attribution:9"):
            connection.execute(
                """INSERT INTO discovery_artist_lead_origins
                       (discovery_artist_lead_id, origin_kind, origin_reference,
                        origin_raw, matched_index_name, matched_rung, matched_name_kind,
                        recorded_at)
                   VALUES (?, 'tag', ?, 'butterchalk', 'butterchalk', 'exact',
                           'primary', ?)""",
                (lead_id, reference, NOW),
            )
        run = connection.execute(
            """INSERT INTO remote_runs
                   (platform_id, instance_host, operation, target, adapter_version,
                    schema_version, status, request_budget, page_budget, record_budget,
                    time_budget_seconds, started_at)
               VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                       '', 'fetch_attribution', '77', 'e621-native-v2', 'v2',
                       'complete', 1, 1, 250, 60, ?)""",
            (NOW,),
        )
        connection.execute(
            """INSERT INTO discovery_lead_promotions
                   (discovery_artist_lead_id, remote_run_id, attribution_entity_id,
                    status, reason, promoted_at)
               VALUES (?, ?, NULL, 'failed', 'test', ?)""",
            (lead_id, int(run.lastrowid), NOW),
        )
        connection.commit()
        assert connection.execute("PRAGMA user_version").fetchone()[0] >= 48

    # Rewind: reopening replays migration 0048 over the fully-shaped catalog
    # (the repair path's contract).
    raw = _sqlite3.connect(catalog)
    raw.execute("PRAGMA user_version = 47")
    raw.commit()
    raw.close()

    with CatalogDatabase(catalog) as database:  # migrate() replays 0048
        connection = database.connection
        assert connection.execute("PRAGMA user_version").fetchone()[0] >= 48
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        leads = int(connection.execute("SELECT COUNT(*) FROM discovery_artist_leads").fetchone()[0])
        origins = connection.execute(
            "SELECT origin_reference FROM discovery_artist_lead_origins ORDER BY origin_reference"
        ).fetchall()
        promotions = int(
            connection.execute("SELECT COUNT(*) FROM discovery_lead_promotions").fetchone()[0]
        )
        origin = str(
            connection.execute("SELECT matched_url_origin FROM discovery_artist_leads").fetchone()[
                0
            ]
        )
        assert leads == 1  # no duplicated or lost leads
        assert [str(row["origin_reference"]) for row in origins] == [
            "attribution:9",
            "tag:5",
        ]  # both children survived the replay
        assert promotions == 1
        assert origin == "generated"  # the column re-derives its default
