"""Attribution-disagreement projection tests (OpenSpec attribution-disagreement-report).

One row per linked post pair whose artist attributions no confirmed identity
joins; participants and tag-implied attribution entities both count; a
confirmed identity join, missing end attribution, rejected relationships, and
the row limit are excluded with counted reasons; the projection is offline,
read-only, and digest-reproducible.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.projections import plan_export, run_export
from media_catalog.projections.output import parse_jsonl
from media_catalog.records import RelationshipRecord

NOW = "2026-10-21T00:00:00Z"


def _seed(catalog: Path) -> dict[str, int]:
    """Two danbooru posts, artist participants, one reposted_from link."""

    with CatalogDatabase(catalog) as database:
        c = database.connection
        c.execute(
            "INSERT OR IGNORE INTO platforms (platform_key, display_name) "
            "VALUES ('danbooru', 'Danbooru')"
        )
        platform = int(
            c.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
            ).fetchone()[0]
        )
        # A third platform so one attribution can come from elsewhere.
        c.execute(
            "INSERT OR IGNORE INTO platforms (platform_key, display_name) "
            "VALUES ('aibooru', 'AIBooru')"
        )
        other_platform = int(
            c.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'aibooru'"
            ).fetchone()[0]
        )
        ids: dict[str, int] = {"platform": platform, "other_platform": other_platform}
        for native in ("5001", "5002"):
            c.execute(
                """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
                   VALUES (?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
                (platform, native),
            )
            ids[native] = int(
                c.execute(
                    "SELECT post_id FROM posts WHERE native_post_id = ?", (native,)
                ).fetchone()[0]
            )
        # Artist accounts: the original's artist on danbooru, the repost's
        # attributed account imported from the X archive (same platform row is
        # fine; native ids differ).
        for native, post in (("artist-original", "5001"), ("artist-repost", "5002")):
            c.execute(
                """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                         last_seen_at)
                   VALUES (?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
                (platform, native),
            )
            ids[native] = int(
                c.execute(
                    "SELECT account_id FROM accounts WHERE native_account_id = ?",
                    (native,),
                ).fetchone()[0]
            )
            c.execute(
                "INSERT INTO account_snapshots (account_id, observed_at, handle, "
                "snapshot_digest) VALUES (?, '2026-01-01T00:00:00Z', ?, ?)",
                (ids[native], native, hashlib.sha256(native.encode()).hexdigest()),
            )
            c.execute(
                "INSERT INTO post_participants (post_id, account_id, role, review_state) "
                "VALUES (?, ?, 'artist', 'observed')",
                (ids[post], ids[native]),
            )
        # A tag-implied attribution entity on the repost end: an attribution
        # entity linked to a tag the repost carries. Primary name collides with
        # the original side's participant name -> exercises the name hint.
        c.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES (?, 'artist', 'artist-original', 'tag-norm-v1')""",
            (platform,),
        )
        tag = int(c.execute("SELECT tag_id FROM tags").fetchone()[0])
        c.execute(
            "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at) "
            "VALUES (?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (ids["5002"], tag),
        )
        c.execute(
            """INSERT INTO attribution_entities (platform_id, provider_attribution_id,
                                                  adapter_version, first_seen_at, last_seen_at)
               VALUES (?, 'artist-entity-1', 'test-v1', '2026-01-01T00:00:00Z',
                       '2026-01-01T00:00:00Z')""",
            (platform,),
        )
        entity = int(
            c.execute("SELECT attribution_entity_id FROM attribution_entities").fetchone()[0]
        )
        c.execute(
            "INSERT INTO attribution_names (attribution_entity_id, name, name_kind, "
            "observed_at) VALUES (?, 'artist-original', 'primary', "
            "'2026-01-01T00:00:00Z')",
            (entity,),
        )
        c.execute(
            "INSERT INTO attribution_tag_links (attribution_entity_id, tag_id, observed_at) "
            "VALUES (?, ?, '2026-01-01T00:00:00Z')",
            (entity, tag),
        )
        database.connection.commit()
        return ids


def _link(catalog: Path, *, rejected: bool = False) -> int:
    ids_recorded = _read_ids(catalog)
    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        result = writer.insert_relationship(
            RelationshipRecord(
                subject_kind="post",
                subject_id=ids_recorded["5002"],
                relation_kind="reposted_from",
                target_kind="post",
                target_id=ids_recorded["5001"],
                epistemic_status="observed",
                created_at=NOW,
            )
        )
        if rejected:
            writer.record_relationship_review(
                result.id, decision="rejected", decided_at=NOW, note="test"
            )
        database.connection.commit()
        return result.id


def _read_ids(catalog: Path) -> dict[str, int]:
    with CatalogDatabase.open_read_only(catalog) as database:
        return {
            "5001": int(
                database.connection.execute(
                    "SELECT post_id FROM posts WHERE native_post_id = '5001'"
                ).fetchone()[0]
            ),
            "5002": int(
                database.connection.execute(
                    "SELECT post_id FROM posts WHERE native_post_id = '5002'"
                ).fetchone()[0]
            ),
            "artist-original": int(
                database.connection.execute(
                    "SELECT account_id FROM accounts WHERE native_account_id = 'artist-original'"
                ).fetchone()[0]
            ),
            "artist-repost": int(
                database.connection.execute(
                    "SELECT account_id FROM accounts WHERE native_account_id = 'artist-repost'"
                ).fetchone()[0]
            ),
        }


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_unjoined_attributions_surface_as_one_row(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    ids = _seed(catalog)
    relationship_id = _link(catalog)
    result = run_export(
        catalog,
        kind="attribution-disagreements",
        out_dir=tmp_path / "out",
        clock=lambda: NOW,
    )
    rows = parse_jsonl(tmp_path / "out" / "attribution-disagreements-projection.jsonl")
    assert result["counts"]["included"] == 1
    assert len(rows) == 1
    row = rows[0]
    assert row["relationship_id"] == relationship_id
    assert row["relation_kind"] == "reposted_from"
    assert row["epistemic_status"] == "observed"
    assert row["subject"]["post_id"] == ids["5002"]
    subject_identities = {
        (i["identity_kind"], i["native_id"]) for i in row["subject"]["attribution"]
    }
    assert subject_identities == {
        ("participant", "artist-repost"),
        ("attribution_entity", "artist-entity-1"),
    }
    assert row["target"]["attribution"] == [
        {
            "identity_kind": "participant",
            "platform": "danbooru",
            "native_id": "artist-original",
            "primary_name": "artist-original",
            "review_state": "observed",
            "source_post_id": ids["5001"],
        }
    ]
    # The tag-implied entity's primary name equals the original participant's
    # handle: the hint fires, weakly.
    assert row["name_match"] is True


def test_confirmed_identity_join_excludes_the_pair(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    _seed(catalog)
    _link(catalog)
    ids = _read_ids(catalog)
    with CatalogDatabase(catalog) as database:
        c = database.connection
        c.execute("INSERT INTO identities (created_at) VALUES ('2026-01-01T00:00:00Z')")
        identity = int(c.execute("SELECT identity_id FROM identities").fetchone()[0])
        for account_id in (ids["artist-original"], ids["artist-repost"]):
            c.execute(
                "INSERT INTO identity_accounts (identity_id, account_id, added_at) "
                "VALUES (?, ?, '2026-01-01T00:00:00Z')",
                (identity, account_id),
            )
        database.connection.commit()
    plan = plan_export(catalog, kind="attribution-disagreements")
    assert plan["counts"] == {
        "included": 0,
        "excluded": [{"reason": "confirmed_identity_join", "count": 1}],
    }


def test_missing_attribution_rejected_relationship_and_limit(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    _seed(catalog)
    _link(catalog)
    ids = _read_ids(catalog)
    with CatalogDatabase(catalog) as database:
        # Remove the original end's attribution -> missing on one end.
        database.connection.execute(
            "DELETE FROM post_participants WHERE post_id = ?", (ids["5001"],)
        )
        database.connection.commit()
    plan = plan_export(catalog, kind="attribution-disagreements")
    assert plan["counts"]["excluded"] == [{"reason": "attribution_missing_on_end", "count": 1}]

    catalog2 = tmp_path / "rejected.sqlite3"
    ids2 = _seed(catalog2)
    _link(catalog2, rejected=True)
    assert ids2  # fixture ran
    plan2 = plan_export(catalog2, kind="attribution-disagreements")
    assert plan2["counts"]["excluded"] == [{"reason": "rejected_relationship", "count": 1}]

    catalog3 = tmp_path / "limit.sqlite3"
    _seed(catalog3)
    _link(catalog3)
    plan3 = plan_export(catalog3, kind="attribution-disagreements", limit=1)
    assert plan3["counts"] == {"included": 1, "excluded": []}


def test_projection_is_read_only_and_reproducible(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    _seed(catalog)
    _link(catalog)
    before = _file_sha(catalog)
    first = run_export(
        catalog, kind="attribution-disagreements", out_dir=tmp_path / "one", clock=lambda: NOW
    )
    second = run_export(
        catalog, kind="attribution-disagreements", out_dir=tmp_path / "two", clock=lambda: NOW
    )
    assert _file_sha(catalog) == before
    assert first["spec_digest"] == second["spec_digest"]
    assert first["selection_digest"] == second["selection_digest"]
    assert {f["content_digest"] for f in first["files"]} == {
        f["content_digest"] for f in second["files"]
    }
    # Manifest states the report-only policy surface.
    assert first["policies"]["field_source"].startswith("participants_and_tag_implied")


def _seed_works(catalog: Path, ids: dict[str, int]) -> tuple[int, int, int]:
    """A cross-platform member post, two works, one extra representation.

    Work B (origin post 5002) also represents the aibooru member post via its
    occurrence, so aggregation must merge evidence across member posts while
    keeping per-entry provenance and platform namespaces (r8b).
    """
    with CatalogDatabase(catalog) as database:
        c = database.connection
        c.execute(
            """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
               VALUES (?, '6001', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            (ids["other_platform"],),
        )
        member_post = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        c.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, observed_at)
               VALUES (?, 'work-member', 0, 'image/png', '2026-01-01T00:00:00Z')""",
            (member_post,),
        )
        member_occurrence = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        # an aibooru-platform account of the same artist: per-entry platform
        # namespaces must survive aggregation
        c.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                     last_seen_at)
               VALUES (?, 'artist-repost', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            (ids["other_platform"],),
        )
        aibooru_account = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        c.execute(
            "INSERT INTO account_snapshots (account_id, observed_at, handle, "
            "snapshot_digest) VALUES (?, '2026-01-01T00:00:00Z', 'artist-repost', ?)",
            (aibooru_account, hashlib.sha256(b"aibooru-repost").hexdigest()),
        )
        c.execute(
            "INSERT INTO post_participants (post_id, account_id, role, review_state) "
            "VALUES (?, ?, 'artist', 'observed')",
            (member_post, aibooru_account),
        )
        # the same danbooru account also attributed on the member post: same
        # identity, platform, and name on two member posts — source_post_id
        # keeps both rows distinct
        c.execute(
            "INSERT INTO post_participants (post_id, account_id, role, review_state) "
            "VALUES (?, ?, 'artist', 'observed')",
            (member_post, ids["artist-repost"]),
        )
        c.execute(
            "INSERT INTO works (origin_post_id, work_kind, created_at) "
            "VALUES (?, 'single', '2026-01-02T00:00:00Z')",
            (ids["5001"],),
        )
        work_a = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        c.execute(
            "INSERT INTO works (origin_post_id, work_kind, created_at) "
            "VALUES (?, 'single', '2026-01-02T00:00:00Z')",
            (ids["5002"],),
        )
        work_b = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        c.execute(
            "INSERT INTO work_representations (work_id, media_occurrence_id, added_at) "
            "VALUES (?, ?, '2026-01-02T00:00:00Z')",
            (work_b, member_occurrence),
        )
        database.connection.commit()
        return work_a, work_b, member_post


def test_work_level_pair_resolves_member_post_evidence(tmp_path: Path) -> None:
    """Materialized candidates produce WORK-level relationships; the
    projection resolves each end to member-post attribution with per-entry
    provenance (source_post_id) and intact platform namespaces (r8b)."""
    catalog = tmp_path / "catalog.sqlite3"
    ids = _seed(catalog)
    work_a, work_b, member_post = _seed_works(catalog, ids)
    with CatalogDatabase(catalog) as database:
        writer = CatalogWriter(database)
        result = writer.insert_relationship(
            RelationshipRecord(
                subject_kind="work",
                subject_id=work_b,
                relation_kind="same_work",
                target_kind="work",
                target_id=work_a,
                epistemic_status="observed",
                created_at=NOW,
            )
        )
        database.connection.commit()
        relationship_id = result.id
    out = tmp_path / "work-out"
    run_export(catalog, kind="attribution-disagreements", out_dir=out, clock=lambda: NOW)
    rows = parse_jsonl(out / "attribution-disagreements-projection.jsonl")
    assert len(rows) == 1
    row = rows[0]
    assert row["relationship_id"] == relationship_id
    assert row["relation_kind"] == "same_work"
    # anchors are the works' origin posts; the writer orients same_work
    # canonically, so resolve the ends by anchor instead of insertion order
    ends = {row["subject"]["post_id"]: row["subject"], row["target"]["post_id"]: row["target"]}
    assert set(ends) == {ids["5001"], ids["5002"]}
    original_end = ends[ids["5001"]]
    repost_end = ends[ids["5002"]]
    # every attribution entry names the member post its evidence came from
    repost_entries = repost_end["attribution"]
    assert {
        (entry["platform"], entry["native_id"], entry["source_post_id"]) for entry in repost_entries
    } == {
        ("danbooru", "artist-repost", ids["5002"]),
        ("danbooru", "artist-repost", member_post),
        ("aibooru", "artist-repost", member_post),
        ("danbooru", "artist-entity-1", ids["5002"]),
    }
    # platform namespaces survive: the cross-platform account is visible
    assert {entry["platform"] for entry in repost_entries} == {"danbooru", "aibooru"}
    # the same danbooru identity on two member posts stays two
    # provenance-distinct rows (source_post_id in the dedup key)
    same_identity_rows = [
        e
        for e in repost_entries
        if e["native_id"] == "artist-repost" and e["platform"] == "danbooru"
    ]
    assert len(same_identity_rows) == 2
    assert {e["source_post_id"] for e in same_identity_rows} == {ids["5002"], member_post}
    original_entries = original_end["attribution"]
    assert {
        (entry["platform"], entry["native_id"], entry["source_post_id"])
        for entry in original_entries
    } == {("danbooru", "artist-original", ids["5001"])}
    # the tag-implied entity's name equals the target participant's: hint fires
    assert row["name_match"] is True


def test_unsupported_endpoint_kinds_report_as_exclusions(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite3"
    ids = _seed(catalog)
    _seed_works(catalog, ids)
    with CatalogDatabase(catalog) as database:
        c = database.connection
        c.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, observed_at)
               VALUES (?, 'occ-a', 0, 'image/png', '2026-01-01T00:00:00Z')""",
            (ids["5001"],),
        )
        occurrence_a = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        c.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                              media_type, observed_at)
               VALUES (?, 'occ-b', 0, 'image/png', '2026-01-01T00:00:00Z')""",
            (ids["5002"],),
        )
        occurrence_b = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        c.execute(
            """INSERT INTO relationships (relationship_key, subject_kind, subject_id,
                        relation_kind, target_kind, target_id, epistemic_status,
                        review_state, created_at, updated_at)
               VALUES (?, 'media_occurrence', ?, 'same_work', 'media_occurrence', ?,
                       'observed', 'confirmed', '2026-01-02T00:00:00Z',
                       '2026-01-02T00:00:00Z')""",
            ("m" * 64, occurrence_b, occurrence_a),
        )
        database.connection.commit()
    out = tmp_path / "unsupported-out"
    result = run_export(catalog, kind="attribution-disagreements", out_dir=out, clock=lambda: NOW)
    reasons = {e["reason"]: e["count"] for e in result["counts"]["excluded"]}
    assert reasons.get("unsupported_endpoint_kind", 0) >= 2


def test_entity_membership_excludes_the_pair(tmp_path: Path) -> None:
    """Bead data-processing-3ig: a tag-implied attribution entity on one end
    sharing a confirmed identity with the other end's participant account
    (or entity) excludes the pair — membership joins span member types."""
    # Mixed: the repost end's tag-implied entity + the original end's
    # participant account in one identity.
    catalog = tmp_path / "mixed.sqlite3"
    _seed(catalog)
    _link(catalog)
    ids = _read_ids(catalog)
    with CatalogDatabase(catalog) as database:
        c = database.connection
        entity = int(
            c.execute("SELECT attribution_entity_id FROM attribution_entities").fetchone()[0]
        )
        c.execute("INSERT INTO identities (created_at) VALUES ('2026-01-01T00:00:00Z')")
        identity = int(c.execute("SELECT identity_id FROM identities").fetchone()[0])
        c.execute(
            "INSERT INTO identity_attribution_entities (identity_id,"
            " attribution_entity_id, added_at) VALUES (?, ?, '2026-01-01T00:00:00Z')",
            (identity, entity),
        )
        c.execute(
            "INSERT INTO identity_accounts (identity_id, account_id, added_at)"
            " VALUES (?, ?, '2026-01-01T00:00:00Z')",
            (identity, ids["artist-original"]),
        )
        database.connection.commit()
    plan = plan_export(catalog, kind="attribution-disagreements")
    assert plan["counts"] == {
        "included": 0,
        "excluded": [{"reason": "confirmed_identity_join", "count": 1}],
    }

    # Entity x entity: a second tag-implied entity on the original end,
    # both entities in one identity.
    catalog2 = tmp_path / "entities.sqlite3"
    _seed(catalog2)
    _link(catalog2)
    with CatalogDatabase(catalog2) as database:
        c = database.connection
        first_entity = int(
            c.execute("SELECT attribution_entity_id FROM attribution_entities").fetchone()[0]
        )
        platform = int(
            c.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
            ).fetchone()[0]
        )
        c.execute(
            """INSERT INTO tags (platform_id, category, name, normalization_version)
               VALUES (?, 'artist', 'artist-repost', 'tag-norm-v1')""",
            (platform,),
        )
        tag = int(c.execute("SELECT tag_id FROM tags WHERE name = 'artist-repost'").fetchone()[0])
        ids2 = _read_ids(catalog2)
        c.execute(
            "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at)"
            " VALUES (?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (ids2["5001"], tag),
        )
        c.execute(
            """INSERT INTO attribution_entities (platform_id, provider_attribution_id,
                                                  adapter_version, first_seen_at, last_seen_at)
               VALUES (?, 'artist-entity-2', 'test-v1', '2026-01-01T00:00:00Z',
                       '2026-01-01T00:00:00Z')""",
            (platform,),
        )
        second_entity = int(
            c.execute(
                "SELECT attribution_entity_id FROM attribution_entities"
                " WHERE provider_attribution_id = 'artist-entity-2'"
            ).fetchone()[0]
        )
        c.execute(
            "INSERT INTO attribution_tag_links (attribution_entity_id, tag_id, observed_at)"
            " VALUES (?, ?, '2026-01-01T00:00:00Z')",
            (second_entity, tag),
        )
        c.execute("INSERT INTO identities (created_at) VALUES ('2026-01-01T00:00:00Z')")
        identity = int(c.execute("SELECT identity_id FROM identities").fetchone()[0])
        for entity in (first_entity, second_entity):
            c.execute(
                "INSERT INTO identity_attribution_entities (identity_id,"
                " attribution_entity_id, added_at) VALUES (?, ?, '2026-01-01T00:00:00Z')",
                (identity, entity),
            )
        database.connection.commit()
    plan2 = plan_export(catalog2, kind="attribution-disagreements")
    assert plan2["counts"] == {
        "included": 0,
        "excluded": [{"reason": "confirmed_identity_join", "count": 1}],
    }


def test_native_ids_do_not_join_across_platforms(tmp_path: Path) -> None:
    """Equal native identifiers on different platforms are different
    accounts: the confirmed join is platform-qualified."""
    catalog = tmp_path / "platforms.sqlite3"
    _seed(catalog)
    _link(catalog)
    ids = _read_ids(catalog)
    with CatalogDatabase(catalog) as database:
        c = database.connection
        # The original end's artist account also exists on pixiv with the
        # SAME native id as the repost end's danbooru artist.
        pixiv = int(
            c.execute("SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'").fetchone()[
                0
            ]
        )
        c.execute(
            """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                      last_seen_at)
               VALUES (?, 'artist-repost', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            (pixiv,),
        )
        pixiv_account = int(c.execute("SELECT last_insert_rowid()").fetchone()[0])
        c.execute("INSERT INTO identities (created_at) VALUES ('2026-01-01T00:00:00Z')")
        identity = int(c.execute("SELECT identity_id FROM identities").fetchone()[0])
        # Only the pixiv same-native-id account is membered: a platform-blind
        # join would exclude the pair, the platform-qualified one must not.
        c.execute(
            "INSERT INTO identity_accounts (identity_id, account_id, added_at)"
            " VALUES (?, ?, '2026-01-01T00:00:00Z')",
            (identity, pixiv_account),
        )
        database.connection.commit()
    assert ids
    plan = plan_export(catalog, kind="attribution-disagreements")
    assert plan["counts"]["included"] == 1
    assert plan["counts"]["excluded"] == []
