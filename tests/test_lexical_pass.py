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
