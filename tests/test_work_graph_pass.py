"""Work-graph pass tests (bead data-processing-jmo): portfolio overlap into
reviewable artist-identity candidates.

Under test: unique-resolution creation, corroboration of existing pair
candidates with score compounding, the ambiguity rule (blocks creation,
never corroboration), strength tiers, rung-independent name disagreement,
the report-only alias-evidence queue, idempotent re-runs, and the separation
invariant — no work-domain row is ever written, nothing auto-confirms.
"""

from __future__ import annotations

import json
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.support import digest
from media_catalog.discovery.work_graph import WorkGraphPass

NOW = "2026-01-01T00:00:00Z"


def _platform(connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _post(connection, platform_key: str, native: str, md5: str) -> int:
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform(connection, platform_key), native, NOW, NOW),
    )
    post_id = int(cursor.lastrowid)
    connection.execute(
        """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, declared_md5, observed_at)
           VALUES (?, ?, 0, 'image/png', ?, ?)""",
        (post_id, f"{platform_key}:{native}:0", md5, NOW),
    )
    return post_id


def _tag(connection, platform_key: str, name: str) -> int:
    cursor = connection.execute(
        """INSERT INTO tags (platform_id, category, name, normalization_version)
           VALUES (?, 'artist', ?, 'tag-norm-v1')""",
        (_platform(connection, platform_key), name),
    )
    return int(cursor.lastrowid)


def _tag_post(connection, post_id: int, tag_id: int) -> None:
    connection.execute(
        "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?)",
        (post_id, tag_id, NOW, NOW),
    )


def _entity(connection, provider_id: str, names: tuple[str, ...]) -> int:
    cursor = connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                availability, first_seen_at, last_seen_at)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                   ?, 'adapter-v1', 'available', ?, ?)""",
        (provider_id, NOW, NOW),
    )
    entity_id = int(cursor.lastrowid)
    for name in names:
        connection.execute(
            """INSERT INTO attribution_names
                   (attribution_entity_id, name, name_kind, observed_at)
               VALUES (?, ?, 'primary', ?)""",
            (entity_id, name, NOW),
        )
    return entity_id


def _link(connection, entity_id: int, tag_id: int) -> None:
    connection.execute(
        """INSERT INTO attribution_tag_links
               (attribution_entity_id, tag_id, observed_at, link_basis)
           VALUES (?, ?, ?, 'name_inferred')""",
        (entity_id, tag_id, NOW),
    )


def _shared_work(connection, index: int, e621_tag: int, danbooru_tag: int, md5: str) -> None:
    left = _post(connection, "e621", f"e{index}", md5)
    right = _post(connection, "danbooru", f"d{index}", md5)
    _tag_post(connection, left, e621_tag)
    _tag_post(connection, right, danbooru_tag)


def _candidate_evidence(connection, candidate_id: int) -> list[dict]:
    return [
        {
            "kind": row[0],
            "strength": row[1],
            "components": json.loads(row[2]),
        }
        for row in connection.execute(
            """SELECT e.evidence_kind, e.strength, e.components_json
                 FROM attribution_candidate_evidence ce
                 JOIN match_evidence e USING(evidence_id)
                WHERE ce.attribution_candidate_id = ?
                ORDER BY e.evidence_id""",
            (candidate_id,),
        )
    ]


def _insert_lexical_candidate(connection, subject_id: int, target_id: int) -> int:
    """A producer's existing pair candidate (the vqv shape): pending, weak
    lexical evidence attached, scored."""
    cursor = connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_attribution_id,
                relation_kind, current_state, score, score_version, created_at, updated_at)
           VALUES (?, ?, ?, 'same_identity', 'pending', 10, 'lexical-calibrated-v1', ?, ?)""",
        (digest("lexical", subject_id, "attribution", target_id), subject_id, target_id, NOW, NOW),
    )
    candidate_id = int(cursor.lastrowid)
    connection.execute(
        """INSERT INTO match_evidence
               (evidence_digest, stance, evidence_kind, direction, strength, detector,
                detector_version, observed_at, explanation, components_json)
           VALUES (?, 'supports', 'lexical_name', 'symmetric', 'weak', 'lexical-ladder',
                   'vqv-v1', ?, 'names agree', '{}')""",
        (digest("lexical", subject_id, target_id, "exact"), NOW),
    )
    evidence_id = int(
        connection.execute(
            "SELECT evidence_id FROM match_evidence ORDER BY evidence_id DESC LIMIT 1"
        ).fetchone()[0]
    )
    connection.execute(
        "INSERT INTO attribution_candidate_evidence"
        " (attribution_candidate_id, evidence_id) VALUES (?, ?)",
        (candidate_id, evidence_id),
    )
    return candidate_id


def _catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def test_creates_candidate_on_unique_resolution(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        # Unique per-side resolution: each tag links to its own entity and
        # the two spellings disagree at every rung, so neither name pulls
        # the other side's entity in.
        e621_tag = _tag(connection, "e621", "kagura")
        danbooru_tag = _tag(connection, "danbooru", "kagurart")
        entity_a = _entity(connection, "e:1", ("kagura",))
        entity_b = _entity(connection, "d:1", ("kagurart",))
        _link(connection, entity_a, e621_tag)
        _link(connection, entity_b, danbooru_tag)
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)

        report = WorkGraphPass(database).run()

        assert report["candidates"]["created"] == 1
        row = connection.execute(
            """SELECT attribution_candidate_id, subject_attribution_id,
                      target_attribution_id, current_state, score
                 FROM attribution_match_candidates"""
        ).fetchone()
        assert row is not None
        candidate_id, subject, target, state, score = (
            int(row[0]),
            int(row[1]),
            int(row[2]),
            str(row[3]),
            int(row[4]),
        )
        assert {subject, target} == {entity_a, entity_b}
        assert state == "pending"  # nothing auto-confirms
        assert score == 10  # one weak row, factor 1.0

        evidence = _candidate_evidence(connection, candidate_id)
        assert len(evidence) == 1
        assert evidence[0]["kind"] == "artist_pair_lineage"
        assert evidence[0]["strength"] == "weak"
        components = evidence[0]["components"]
        assert components["distinct_works"] == 1
        assert components["tag_a"] == "kagurart"
        assert components["tag_b"] == "kagura"
        # Name disagreement is recorded rung-independently, never laundered.
        assert components["name_agreement"] is None
        assert components["multi_pair_works"] == 0


def test_corroborates_existing_pair_candidate(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "d-rex")
        danbooru_tag = _tag(connection, "danbooru", "d-rex")
        entity_a = _entity(connection, "e:1", ("d-rex",))
        entity_b = _entity(connection, "d:1", ("d-rex",))
        _link(connection, entity_a, e621_tag)
        existing = _insert_lexical_candidate(connection, entity_a, entity_b)
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)
        _shared_work(connection, 1, e621_tag, danbooru_tag, "bb" * 16)

        report = WorkGraphPass(database).run()

        assert report["candidates"]["created"] == 0
        assert report["candidates"]["corroborated"] == 1
        total = int(
            connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[0]
        )
        assert total == 1  # attach-or-create: ONE row per entity pair

        evidence = _candidate_evidence(connection, existing)
        kinds = {row["kind"] for row in evidence}
        assert kinds == {"lexical_name", "artist_pair_lineage"}
        lineage = next(r for r in evidence if r["kind"] == "artist_pair_lineage")
        assert lineage["strength"] == "moderate"  # two distinct works
        assert lineage["components"]["distinct_works"] == 2
        # Distinct kinds in distinct groups: 10 + 35 compound to 45.
        score = int(
            connection.execute(
                "SELECT score FROM attribution_match_candidates WHERE attribution_candidate_id = ?",
                (existing,),
            ).fetchone()[0]
        )
        assert score == 45


def test_ambiguity_blocks_creation_never_corroboration(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as as_database:
        connection = as_database.connection
        # The live d-rex shape: one e621 tag linked to BOTH entities, and
        # both entities named alike, so each side resolves to {a, b}.
        e621_tag = _tag(connection, "e621", "d-rex")
        danbooru_tag = _tag(connection, "danbooru", "d-rex")
        entity_a = _entity(connection, "e:1", ("d-rex",))
        entity_b = _entity(connection, "e:2", ("d-rex",))
        _link(connection, entity_a, e621_tag)
        _link(connection, entity_b, e621_tag)
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)

        report = WorkGraphPass(as_database).run()

        assert report["candidates"]["created"] == 0
        assert report["resolution"]["ambiguous_blocked_pairs"] == 1
        assert (
            int(
                connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[
                    0
                ]
            )
            == 0
        )

        # Corroboration is never blocked: the existing pair gains evidence.
        existing = _insert_lexical_candidate(connection, entity_a, entity_b)
        report = WorkGraphPass(as_database).run()
        assert report["candidates"]["corroborated"] == 1
        evidence = _candidate_evidence(connection, existing)
        assert any(row["kind"] == "artist_pair_lineage" for row in evidence)


def test_multi_work_lineage_is_moderate_single_work_is_weak(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "mira")
        danbooru_tag = _tag(connection, "danbooru", "miradan")
        entity_a = _entity(connection, "e:1", ("mira",))
        entity_b = _entity(connection, "d:1", ("miradan",))
        _link(connection, entity_a, e621_tag)
        _link(connection, entity_b, danbooru_tag)
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)

        first = WorkGraphPass(database).run()
        assert first["candidates"]["created"] == 1
        _shared_work(connection, 1, e621_tag, danbooru_tag, "bb" * 16)
        second = WorkGraphPass(database).run()

        assert second["candidates"]["created"] == 0
        assert second["candidates"]["corroborated"] == 1
        candidate_id = int(
            connection.execute(
                "SELECT attribution_candidate_id FROM attribution_match_candidates"
            ).fetchone()[0]
        )
        evidence = _candidate_evidence(connection, candidate_id)
        strengths = {row["strength"] for row in evidence}
        # The digest keys on the observed portfolio: the grown lineage
        # records a NEW observation (moderate, 2 works) while the historical
        # weak row stays retained — the ledger is append-only.
        assert strengths == {"weak", "moderate"}
        works_by_strength = {
            row["strength"]: row["components"]["distinct_works"] for row in evidence
        }
        assert works_by_strength["weak"] == 1
        assert works_by_strength["moderate"] == 2
        # Per-kind max inside the correlated group: only the moderate row
        # counts, so the score is 35, not 45.
        score = int(
            connection.execute(
                "SELECT score FROM attribution_match_candidates WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
        )
        assert score == 35


def test_name_disagreement_still_records_both_spellings(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "aoki6311")
        danbooru_tag = _tag(connection, "danbooru", "aoki_(fumomo)")
        entity_a = _entity(connection, "e:1", ("aoki6311",))
        entity_b = _entity(connection, "d:1", ("aoki_(fumomo)",))
        _link(connection, entity_a, e621_tag)
        _link(connection, entity_b, danbooru_tag)
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)

        report = WorkGraphPass(database).run()

        assert report["candidates"]["created"] == 1
        evidence = _candidate_evidence(
            connection,
            int(
                connection.execute(
                    "SELECT attribution_candidate_id FROM attribution_match_candidates"
                ).fetchone()[0]
            ),
        )
        components = evidence[0]["components"]
        # Rung-independent evidence: the disagreement is recorded, never
        # laundered into agreement, and the pair is NOT treated as a
        # verified alias.
        assert components["name_agreement"] is None
        assert components["tag_a"] == "aoki_(fumomo)"
        assert components["tag_b"] == "aoki6311"
        assert report["name_agreement"]["none"] == 1


def test_alias_queue_reports_unresolved_name_disagreement(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "0227")
        danbooru_tag = _tag(connection, "danbooru", "0227_(art_0227)")
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)

        report = WorkGraphPass(database).run()

        # No entity is reachable on either side: report-only queue, no
        # candidate, no link row, no verified alias.
        assert report["candidates"]["created"] == 0
        assert report["alias_queue"]["reported"] == 1
        entry = report["alias_queue"]["examples"][0]
        assert entry["lineage"] == (
            "danbooru",
            "0227_(art_0227)",
            "e621",
            "0227",
        )
        assert entry["distinct_works"] == 1
        assert (
            int(
                connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[
                    0
                ]
            )
            == 0
        )
        assert (
            int(connection.execute("SELECT COUNT(*) FROM attribution_tag_links").fetchone()[0]) == 0
        )


def test_rerun_is_idempotent(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "mira")
        danbooru_tag = _tag(connection, "danbooru", "miradan")
        entity_a = _entity(connection, "e:1", ("mira",))
        entity_b = _entity(connection, "d:1", ("miradan",))
        _link(connection, entity_a, e621_tag)
        _link(connection, entity_b, danbooru_tag)
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)

        first = WorkGraphPass(database).run()
        second = WorkGraphPass(database).run()

        candidates = int(
            connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[0]
        )
        evidence_rows = int(
            connection.execute("SELECT COUNT(*) FROM attribution_candidate_evidence").fetchone()[0]
        )
        distinct_evidence = int(
            connection.execute(
                "SELECT COUNT(DISTINCT evidence_id) FROM attribution_candidate_evidence"
            ).fetchone()[0]
        )
        assert candidates == 1
        assert evidence_rows == distinct_evidence == 1
        assert first["candidates"]["created"] == 1
        assert second["candidates"]["created"] == 0
        assert second["candidates"]["corroborated"] == 1  # same row, no new evidence

    # The pass commits its writes: the candidate and its evidence survive
    # the database closing (the CLI runs the pass once and reports).
    with CatalogDatabase(path) as reopened:
        persisted = reopened.connection.execute(
            """SELECT COUNT(*), (SELECT COUNT(*) FROM attribution_candidate_evidence)
                 FROM attribution_match_candidates"""
        ).fetchone()
    assert int(persisted[0]) == 1
    assert int(persisted[1]) == 1


def test_pass_never_writes_the_work_domain(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "mira")
        danbooru_tag = _tag(connection, "danbooru", "miradan")
        entity_a = _entity(connection, "e:1", ("mira",))
        entity_b = _entity(connection, "d:1", ("miradan",))
        _link(connection, entity_a, e621_tag)
        _link(connection, entity_b, danbooru_tag)
        _shared_work(connection, 0, e621_tag, danbooru_tag, "aa" * 16)

        before = {
            table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("pair_labels", "relationships", "works", "posts", "post_tags")
        }
        WorkGraphPass(database).run()
        after = {
            table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("pair_labels", "relationships", "works", "posts", "post_tags")
        }

        assert before == after


def test_max_candidates_limits_creation_only(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag_a = _tag(connection, "danbooru", "artist_y")
        danbooru_tag_b = _tag(connection, "danbooru", "artist_z")
        entity_a = _entity(connection, "e:1", ("artist_x",))
        _entity(connection, "d:1", ("artist_y",))
        _entity(connection, "d:2", ("artist_z",))
        _link(connection, entity_a, e621_tag)
        _shared_work(connection, 0, e621_tag, danbooru_tag_a, "aa" * 16)
        _shared_work(connection, 1, e621_tag, danbooru_tag_b, "bb" * 16)

        report = WorkGraphPass(database, max_candidates=1).run()

        assert report["candidates"]["created"] == 1
        assert report["stopped_reason"] == "candidate limit reached"
        assert (
            int(
                connection.execute("SELECT COUNT(*) FROM attribution_match_candidates").fetchone()[
                    0
                ]
            )
            == 1
        )
