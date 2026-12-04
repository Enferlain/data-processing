"""Pure work-graph derivation tests (bead data-processing-jmo): work keys
and artist-pair lineage aggregation over the catalog's retained facts.

The invariants under test are the kernel's lineages-not-observations rule and
the bead's complication cases: N works over one artist pair are ONE lineage;
mirror copies and copied tag rows collapse into the works they restate;
collaborations split pairwise without artist-set claims; distinct works stay
separate from evidence-source dependence.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.work_graph import aggregate_lineages, derive_work_keys

NOW = "2026-01-01T00:00:00Z"


def _platform(connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _post(connection, platform_key: str, native: str, md5: str | None = None) -> int:
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform(connection, platform_key), native, NOW, NOW),
    )
    post_id = int(cursor.lastrowid)
    if md5 is not None:
        connection.execute(
            """INSERT INTO media_occurrences (post_id, source_key, media_index,
                                                  media_type, declared_md5, observed_at)
               VALUES (?, ?, 0, 'image/png', ?, ?)""",
            (post_id, f"{platform_key}:{native}:0", md5, NOW),
        )
    return post_id


def _tag(connection, platform_key: str, name: str, category: str = "artist") -> int:
    cursor = connection.execute(
        """INSERT INTO tags (platform_id, category, name, normalization_version)
           VALUES (?, ?, ?, 'tag-norm-v1')""",
        (_platform(connection, platform_key), category, name),
    )
    return int(cursor.lastrowid)


def _tag_post(connection, post_id: int, tag_id: int) -> None:
    connection.execute(
        "INSERT INTO post_tags (post_id, tag_id, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?)",
        (post_id, tag_id, NOW, NOW),
    )


def _relationship(
    connection,
    kind: str,
    subject: tuple[str, int],
    target: tuple[str, int],
    *,
    epistemic_status: str = "reviewed",
    review_state: str = "confirmed",
) -> None:
    key = hashlib.sha256(
        f"{kind}:{subject}:{target}:{epistemic_status}:{review_state}".encode()
    ).hexdigest()
    connection.execute(
        """INSERT INTO relationships
               (relationship_key, subject_kind, subject_id, relation_kind,
                target_kind, target_id, epistemic_status, review_state,
                created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            key,
            subject[0],
            subject[1],
            kind,
            target[0],
            target[1],
            epistemic_status,
            review_state,
            NOW,
            NOW,
        ),
    )


def _pair_label(connection, a: int, b: int, verdict: str = "same") -> None:
    connection.execute(
        """INSERT INTO pair_labels (post_a_id, post_b_id, queue_signal, verdict, labeled_at)
           VALUES (?, ?, 'test_signal', ?, ?)""",
        (min(a, b), max(a, b), verdict, NOW),
    )


def _catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def test_n_works_over_one_artist_pair_produce_one_lineage(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag = _tag(connection, "danbooru", "artist_x")
        for index, md5 in enumerate(("aa" * 16, "bb" * 16, "cc" * 16)):
            left = _post(connection, "e621", f"e{index}", md5)
            right = _post(connection, "danbooru", f"d{index}", md5)
            _tag_post(connection, left, e621_tag)
            _tag_post(connection, right, danbooru_tag)

        aggregation = aggregate_lineages(connection)

    assert aggregation.cross_platform_components == 3
    assert aggregation.artist_tagged_components == 3
    assert len(aggregation.lineages) == 1
    lineage = aggregation.lineages[0]
    assert lineage.distinct_works == 3  # three works, ONE lineage row's count
    assert lineage.post_pairs == 3
    assert lineage.multi_pair_works == 0
    assert lineage.name_agreement() == "exact"


def test_mirror_copies_collapse_into_the_works_they_restate(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag = _tag(connection, "danbooru", "artist_x")
        md5 = "aa" * 16
        e621_post = _post(connection, "e621", "e0", md5)
        # Two danbooru posts of the SAME work (a mirror copy): the tag rows
        # are copied metadata, but the work is still ONE distinct work.
        dan_a = _post(connection, "danbooru", "d0", md5)
        dan_b = _post(connection, "danbooru", "d1", md5)
        for post in (e621_post, dan_a, dan_b):
            _tag_post(connection, post, e621_tag if post == e621_post else danbooru_tag)

        aggregation = aggregate_lineages(connection)

    assert aggregation.artist_tagged_components == 1  # one component, one work
    assert len(aggregation.lineages) == 1
    lineage = aggregation.lineages[0]
    assert lineage.distinct_works == 1  # the pair collapses to one work
    assert lineage.post_pairs == 2
    assert lineage.multi_pair_works == 1  # the mirror is reported, not subtracted


def test_collaborations_split_pairwise_without_set_claims(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_a = _tag(connection, "e621", "artist_a")
        e621_b = _tag(connection, "e621", "artist_b")
        danbooru_c = _tag(connection, "danbooru", "artist_c")
        md5 = "aa" * 16
        left = _post(connection, "e621", "e0", md5)
        right = _post(connection, "danbooru", "d0", md5)
        _tag_post(connection, left, e621_a)
        _tag_post(connection, left, e621_b)  # collaboration: two artists, one work
        _tag_post(connection, right, danbooru_c)

        aggregation = aggregate_lineages(connection)

    keys = {lineage.key for lineage in aggregation.lineages}
    assert keys == {
        ("danbooru", "artist_c", "e621", "artist_a"),
        ("danbooru", "artist_c", "e621", "artist_b"),
    }
    for lineage in aggregation.lineages:
        # Each pair counts the work once; no artist-set equality claim exists
        # anywhere in the model — components carry exactly two spellings.
        assert lineage.distinct_works == 1
        assert lineage.post_pairs == 1


def test_same_work_relationship_merges_works_beyond_bytes(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag = _tag(connection, "danbooru", "artist_x")
        first_left = _post(connection, "e621", "e0", "aa" * 16)
        first_right = _post(connection, "danbooru", "d0", "aa" * 16)
        second_left = _post(connection, "e621", "e1", "bb" * 16)
        second_right = _post(connection, "danbooru", "d1", "bb" * 16)
        for post in (first_left, second_left):
            _tag_post(connection, post, e621_tag)
        for post in (first_right, second_right):
            _tag_post(connection, post, danbooru_tag)

        before = aggregate_lineages(connection)
        assert before.lineages[0].distinct_works == 2

        _relationship(connection, "same_work", ("post", first_left), ("post", second_left))
        after = aggregate_lineages(connection)

    assert after.lineages[0].distinct_works == 1


def test_descent_kinds_never_merge_works(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag = _tag(connection, "danbooru", "artist_x")
        first_left = _post(connection, "e621", "e0", "aa" * 16)
        first_right = _post(connection, "danbooru", "d0", "aa" * 16)
        second_left = _post(connection, "e621", "e1", "bb" * 16)
        second_right = _post(connection, "danbooru", "d1", "bb" * 16)
        for post in (first_left, second_left):
            _tag_post(connection, post, e621_tag)
        for post in (first_right, second_right):
            _tag_post(connection, post, danbooru_tag)

        # A variant is a DIFFERENT work: collapsing it would understate the
        # portfolio.
        _relationship(connection, "variant_of", ("post", first_left), ("post", second_left))
        aggregation = aggregate_lineages(connection)

    assert aggregation.lineages[0].distinct_works == 2


def test_pending_and_rejected_equivalence_never_merges(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag = _tag(connection, "danbooru", "artist_x")
        first_left = _post(connection, "e621", "e0", "aa" * 16)
        first_right = _post(connection, "danbooru", "d0", "aa" * 16)
        second_left = _post(connection, "e621", "e1", "bb" * 16)
        second_right = _post(connection, "danbooru", "d1", "bb" * 16)
        for post in (first_left, second_left):
            _tag_post(connection, post, e621_tag)
        for post in (first_right, second_right):
            _tag_post(connection, post, danbooru_tag)

        _relationship(
            connection,
            "same_work",
            ("post", first_left),
            ("post", second_left),
            epistemic_status="inferred",
            review_state="pending",
        )
        inferred = aggregate_lineages(connection)
        assert inferred.lineages[0].distinct_works == 2

        _relationship(
            connection,
            "same_work",
            ("post", first_right),
            ("post", second_right),
            review_state="rejected",
        )
        rejected = aggregate_lineages(connection)
        assert rejected.lineages[0].distinct_works == 2


def test_reviewed_same_labels_merge_without_bytes(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag = _tag(connection, "danbooru", "artist_x")
        first_left = _post(connection, "e621", "e0", "aa" * 16)
        first_right = _post(connection, "danbooru", "d0", "aa" * 16)
        second_left = _post(connection, "e621", "e1", "bb" * 16)
        second_right = _post(connection, "danbooru", "d1", "bb" * 16)
        for post in (first_left, second_left):
            _tag_post(connection, post, e621_tag)
        for post in (first_right, second_right):
            _tag_post(connection, post, danbooru_tag)

        # The operator labeled the two e621 depictions the same work; no
        # shared bytes ever connected them.
        _pair_label(connection, first_left, second_left)
        aggregation = aggregate_lineages(connection)

    assert aggregation.lineages[0].distinct_works == 1


def test_lineage_keys_are_canonical_regardless_of_insertion_order(
    tmp_path: Path,
) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        e621_tag = _tag(connection, "e621", "artist_x")
        danbooru_tag = _tag(connection, "danbooru", "artist_x")
        left = _post(connection, "danbooru", "d0", "aa" * 16)
        right = _post(connection, "e621", "e0", "aa" * 16)
        _tag_post(connection, left, danbooru_tag)
        _tag_post(connection, right, e621_tag)

        aggregation = aggregate_lineages(connection)

    assert aggregation.lineages[0].key == (
        "danbooru",
        "artist_x",
        "e621",
        "artist_x",
    )


def test_work_keys_are_deterministic_and_read_only(tmp_path: Path) -> None:
    path = _catalog(tmp_path)
    with CatalogDatabase(path) as database:
        connection = database.connection
        first = _post(connection, "e621", "e0", "aa" * 16)
        second = _post(connection, "danbooru", "d0", "aa" * 16)
        before = derive_work_keys(connection)
        again = derive_work_keys(connection)
        # Byte-identical posts share one work key.
        assert before[first] == before[second]
        assert again == before
