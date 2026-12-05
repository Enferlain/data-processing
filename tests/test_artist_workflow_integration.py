"""The end-to-end artist identity workflow (bead data-processing-ddw, final
shape): one integration test composing the REAL service stack — retention
seeding, index registration, the lexical pass, the work-graph pass, reviewed
confirmation, reversal, and the artist dossier — with no component-only
mocks and no network.

The scenario classes exercised in this composed flow: differently-named
shared-work artists (the work-graph pass creates the identity proposition
lexical cannot — the spellings disagree at every rung), collaborations
(pairwise lineages, never artist-set claims), ambiguous names (a genuine
homonym returns the choice list, never a silent merge), entry-point
convergence (every entry renders the merged identity after confirmation),
post-decision evidence (the reconsideration surface), and reversed
decisions (membership reverses and the surface splits again).

The remaining classes — renamed accounts, conflicting attribution, stale
observations — hold in their dedicated workflow tests (handle resolution,
entity-pair conflicts, temporal as-of); the class-to-test map lives on the
bead.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.lexical import LexicalPass
from media_catalog.discovery.queries import DiscoveryQueries
from media_catalog.discovery.review import MatchReviewService
from media_catalog.discovery.work_graph import WorkGraphPass
from media_catalog.persistence.support import inserted_id
from media_catalog.projections.dossier import build_artist_dossier
from media_catalog.relationships.materialize import materialize_works
from media_catalog.search_index.projection import ProjectionBuilder

NOW = "2026-01-01T00:00:00Z"

MD5_FIRST = "aa" * 16
MD5_SECOND = "bb" * 16
MD5_THIRD = "cc" * 16


def _platform_id(connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _entity(connection, platform_key: str, provider_id: str, names: tuple[str, ...]) -> int:
    cursor = connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                availability, first_seen_at, last_seen_at)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = ?),
                   ?, 'adapter-v1', 'available', ?, ?)""",
        (platform_key, provider_id, NOW, NOW),
    )
    entity_id = inserted_id(cursor)
    for name in names:
        connection.execute(
            """INSERT INTO attribution_names
                   (attribution_entity_id, name, name_kind, observed_at)
               VALUES (?, ?, 'primary', ?)""",
            (entity_id, name, NOW),
        )
    return entity_id


def _tag(connection, platform_key: str, name: str) -> int:
    cursor = connection.execute(
        """INSERT INTO tags (platform_id, category, name, normalization_version)
           VALUES (?, 'artist', ?, 'tag-norm-v1')""",
        (_platform_id(connection, platform_key), name),
    )
    return inserted_id(cursor)


def _link(connection, entity_id: int, tag_id: int) -> None:
    connection.execute(
        """INSERT INTO attribution_tag_links
               (attribution_entity_id, tag_id, observed_at, link_basis)
           VALUES (?, ?, ?, 'name_inferred')""",
        (entity_id, tag_id, NOW),
    )


def _post(connection, platform_key: str, native: str, md5: str) -> int:
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, platform_key), native, NOW, NOW),
    )
    post_id = inserted_id(cursor)
    connection.execute(
        """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, declared_md5, observed_at)
           VALUES (?, ?, 0, 'image/png', ?, ?)""",
        (post_id, f"{platform_key}:{native}:0", md5, NOW),
    )
    return post_id


def _tag_post(connection, post_id: int, tag_id: int) -> None:
    connection.execute(
        "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?)",
        (post_id, tag_id, NOW, NOW),
    )


def _shared_work(
    connection, index: int, e621_tag: int, danbooru_tags: tuple[int, ...], md5: str
) -> None:
    left = _post(connection, "e621", f"e{index}", md5)
    right = _post(connection, "danbooru", f"d{index}", md5)
    _tag_post(connection, left, e621_tag)
    for tag in danbooru_tags:
        _tag_post(connection, right, tag)


def _register_index(connection, tmp_path: Path) -> None:
    destination = tmp_path / "e621-lookup.sqlite"
    builder = ProjectionBuilder(
        provider="e621",
        destination=destination,
        artifact_path=destination.with_suffix(".artifact"),
        artifact_digest=hashlib.sha256(b"workflow-index").hexdigest(),
        snapshot_revision="workflow-test-v1-pending",
        builder_version="test-v1",
        capabilities=("artist_identifier",),
        count_table="artist_entries",
        artist_schema=True,
    )
    # An index artist that matches NOTHING in the pool: the lexical pass
    # runs and measures, and proposes nothing (the workflow's spellings
    # disagree at every rung — the work-graph pass must create the
    # proposition itself).
    builder.add_artist(
        artist_id=1,
        name="unrelated_index_artist",
        group_name=None,
        is_active=1,
        updated_at=None,
    )
    builder.commit(scope="full")
    connection.execute(
        """INSERT INTO search_index_registrations
               (target_name, provider, index_format, private_path,
                snapshot_revision, registered_at)
           VALUES ('e621-artists', 'e621', 'lookup-v1', ?, ?, ?)""",
        (str(destination), builder.snapshot_revision, NOW),
    )


def _seed(catalog: Path, tmp_path: Path) -> dict[str, int]:
    """The differently-named shared-work artists, a collaboration tag, a
    genuine homonym, and two registered shared works."""
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "kagura")
        danbooru_tag = _tag(connection, "danbooru", "kagurart")
        collab_tag = _tag(connection, "danbooru", "collabfriend")
        entity_a = _entity(connection, "e621", "606", ("kagura",))
        entity_b = _entity(connection, "danbooru", "42", ("kagurart",))
        _link(connection, entity_a, e621_tag)
        _link(connection, entity_b, danbooru_tag)
        # A genuine homonym on another platform: no joins, no works — a
        # name entry reaching it must return CHOICES, never a merge.
        entity_c = _entity(connection, "e926", "909", ("kagura",))
        _shared_work(connection, 0, e621_tag, (danbooru_tag, collab_tag), MD5_FIRST)
        _shared_work(connection, 1, e621_tag, (danbooru_tag,), MD5_SECOND)
        _register_index(connection, tmp_path)
        connection.commit()
    return {
        "entity_a": entity_a,
        "entity_b": entity_b,
        "entity_c": entity_c,
        "e621_tag": e621_tag,
        "danbooru_tag": danbooru_tag,
        "collab_tag": collab_tag,
    }


def test_workflow_composes_retention_to_dossier_across_entry_points(
    tmp_path: Path,
) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass
    ids = _seed(catalog, tmp_path)

    with CatalogDatabase(catalog) as database:
        connection = database.connection

        # The matching passes over the real retained data.
        lexical = LexicalPass(database, max_leads=10, max_candidates=10).run()
        # The HOMONYM pair (kagura on e621, kagura on e926 — identical
        # spelling, no joins, no works) is a legitimate lexical candidate
        # surfaced for review; the workflow pair's spellings disagree at
        # every rung, so lexical proposes NOTHING for it.
        assert lexical["candidates"]["total"] == 1
        graph = WorkGraphPass(database).run()

        # Differently-named shared-work artists: the work-graph pass
        # created the identity proposition on unique per-side resolution,
        # with the two distinct works counted.
        assert graph["candidates"]["created"] == 1
        candidate_id = int(
            connection.execute(
                """SELECT attribution_candidate_id FROM attribution_match_candidates
                    WHERE subject_attribution_id = ? AND target_attribution_id = ?""",
                (ids["entity_a"], ids["entity_b"]),
            ).fetchone()[0]
        )
        evidence = connection.execute(
            """SELECT e.evidence_kind, e.strength, e.components_json
                 FROM attribution_candidate_evidence ce
                 JOIN match_evidence e USING(evidence_id)
                WHERE ce.attribution_candidate_id = ?""",
            (candidate_id,),
        ).fetchall()
        by_kind = {row["evidence_kind"]: row for row in evidence}
        assert set(by_kind) == {"artist_pair_lineage"}
        import json as _json

        components = _json.loads(by_kind["artist_pair_lineage"]["components_json"])
        assert components["distinct_works"] == 2
        assert components["name_agreement"] is None  # never laundered
        assert by_kind["artist_pair_lineage"]["strength"] == "moderate"

        # The collaboration split pairwise: the collabfriend side reached
        # no retained entity, so its lineage surfaces in the report (the
        # alias queue) instead of any artist-set claim.
        assert graph["alias_queue"]["total"] == 1

        # Works materialize offline (the real service), enabling the work
        # entry point.
        materialize_works(database, clock=lambda: NOW)

        # Pre-confirmation: the homonym name returns CHOICES — two
        # clusters no evidence joins.
        homonym = build_artist_dossier(database, "name:kagura")
        assert homonym["status"] == "ambiguous"
        assert homonym["choice_count"] == 2

        # The reviewed confirmation (the only merge authority).
        service = MatchReviewService(database)
        confirmed = service.review(
            f"attribution:{candidate_id}",
            "confirmed",
            note="operator: workflow composition — 2 shared works, retained links both sides",
        )
        identity_id = int(confirmed["identity_id"])
        connection.commit()

        # EVERY entry point converges on the merged identity.
        work_id = int(
            connection.execute(
                """SELECT w.work_id FROM works w
                    JOIN posts p ON p.post_id = w.origin_post_id
                   WHERE p.native_post_id = 'e0'"""
            ).fetchone()[0]
        )
        for entry in (
            f"attribution:{ids['entity_a']}",
            f"attribution:{ids['entity_b']}",
            "name:kagurart",
            f"tag:{ids['e621_tag']}",
            f"tag:{ids['danbooru_tag']}",
            f"work:{work_id}",
            f"identity:{identity_id}",
        ):
            dossier = build_artist_dossier(database, entry)
            assert dossier["status"] == "resolved", entry
            members = sorted(
                member["attribution_entity_id"]
                for member in dossier["identity"]["attribution_entities"]
            )
            assert members == sorted([ids["entity_a"], ids["entity_b"]]), entry

        # The homonym still returns choices — confirmation joined the
        # workflow pair, not the homonym.
        homonym = build_artist_dossier(database, "name:kagura")
        assert homonym["status"] == "ambiguous"
        assert homonym["choice_count"] == 2

        # Post-decision evidence surfaces reconsideration without reopening.
        _shared_work(connection, 2, ids["e621_tag"], (ids["danbooru_tag"],), MD5_THIRD)
        connection.commit()
        grown = WorkGraphPass(database).run()
        assert grown["candidates"]["corroborated"] == 1
        detail = DiscoveryQueries(connection).candidate(f"attribution:{candidate_id}")
        detail_candidate = detail["candidate"]
        detail_reconsideration = detail["reconsideration"]
        assert isinstance(detail_candidate, dict)
        assert isinstance(detail_reconsideration, dict)
        assert detail_candidate["current_state"] == "confirmed"  # unchanged
        assert detail_reconsideration["new_evidence_since_decision"] is True

        # Reversal recomputes membership: the surface splits again.
        service.review(f"attribution:{candidate_id}", "rejected", note="operator: reversed")
        connection.commit()
        reversed_view = build_artist_dossier(database, f"attribution:{ids['entity_a']}")
        assert reversed_view["status"] == "resolved"
        assert reversed_view["identity"]["identity_id"] is None  # membership reversed
        after_name = build_artist_dossier(database, "name:kagurart")
        assert after_name["status"] == "resolved"
        assert after_name["identity"]["identity_id"] is None
