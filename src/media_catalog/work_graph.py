"""Read-time work-key derivation and artist-pair lineage aggregation (jmo).

The work graph answers ONE question here: which posts depict the same work.
Artist identity is a different question answered elsewhere — attribution
candidates and review — and the two decision domains stay separate: this
module reads work-identity facts without writing any.

Work keys are derived at read time from retained, reviewed facts only:
byte-identical declared hashes, equivalence relationships in conclusion
statuses, and reviewed ``same`` pair labels — mirroring the dependence
policy's equivalence-only rule (a variant is a different work; collapsing
it would understate a portfolio).  Nothing is stamped onto retained rows.

A lineage is one artist pair over a platform pair: its corroboration is the
set of DISTINCT works the pair spans (the kernel lineages-not-observations
rule — N works over one artist pair are one lineage, never N observations).
Distinct works stay separate from evidence-source dependence: mirrors and
copied tag rows collapse into the works they restate, and the multi-post
count is reported alongside, never subtracted.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from media_catalog.lexical import strongest_rung

#: Equivalence kinds proving work identity.  Descent kinds (variant_of,
#: derived_from, ...) are deliberately absent: a variant is a different work.
WORK_EQUIVALENCE_KINDS = frozenset({"same_bytes", "same_work"})

#: Conclusion-grade epistemic statuses a work-identity edge may carry.
CONCLUSION_STATUSES = frozenset({"observed", "verified", "derived", "reviewed"})

_Node = tuple[str, int]


class _Components:
    """Union-find with deterministic min-root representatives."""

    def __init__(self) -> None:
        self._parent: dict[_Node, _Node] = {}

    def add(self, node: _Node) -> None:
        self._parent.setdefault(node, node)

    def find(self, node: _Node) -> _Node:
        parent = self._parent[node]
        if parent != node:
            self._parent[node] = self.find(parent)
        return self._parent[node]

    def union(self, first: _Node, second: _Node) -> None:
        self.add(first)
        self.add(second)
        a, b = self.find(first), self.find(second)
        if a != b:
            self._parent[max(a, b)] = min(a, b)


def derive_work_keys(connection: sqlite3.Connection) -> dict[int, int]:
    """Map every post to a canonical work key, derived at read time.

    Edges: post ↔ work anchors and representations; posts sharing a
    declared md5 (byte identity); ``same_bytes``/``same_work`` relationships
    in conclusion statuses excluding rejected; reviewed ``same`` pair labels.
    Read-only and deterministic; the same retained facts always derive the
    same keys.
    """
    components = _Components()
    for (post_id,) in connection.execute("SELECT post_id FROM posts"):
        components.add(("post", int(post_id)))
    for work_id, origin_post_id in connection.execute("SELECT work_id, origin_post_id FROM works"):
        components.union(("work", int(work_id)), ("post", int(origin_post_id)))
    for work_id, post_id in connection.execute(
        """SELECT wr.work_id, mo.post_id
             FROM work_representations wr
             JOIN media_occurrences mo ON mo.media_occurrence_id = wr.media_occurrence_id"""
    ):
        components.union(("work", int(work_id)), ("post", int(post_id)))
    # Byte identity: everything carrying the same declared md5 is one work.
    first_by_md5: dict[str, int] = {}
    for post_id, declared_md5 in connection.execute(
        """SELECT DISTINCT mo.post_id, mo.declared_md5
             FROM media_occurrences mo
            WHERE mo.declared_md5 IS NOT NULL AND mo.declared_md5 != ''
            ORDER BY mo.declared_md5, mo.post_id"""
    ):
        first = first_by_md5.setdefault(str(declared_md5), int(post_id))
        components.union(("post", int(post_id)), ("post", first))
    # Equivalence relationships: reviewed work identity beyond bytes.
    kind_marks = ", ".join("?" for _ in WORK_EQUIVALENCE_KINDS)
    status_marks = ", ".join("?" for _ in CONCLUSION_STATUSES)
    for row in connection.execute(
        f"""SELECT subject_kind, subject_id, target_kind, target_id
              FROM relationships
             WHERE relation_kind IN ({kind_marks})
               AND epistemic_status IN ({status_marks})
               AND review_state != 'rejected'
             ORDER BY relationship_id""",
        (*WORK_EQUIVALENCE_KINDS, *CONCLUSION_STATUSES),
    ):
        components.union(
            (str(row[0]), int(row[1])),
            (str(row[2]), int(row[3])),
        )
    # Reviewed operator ``same`` labels: the operator decided the pair is one
    # work.  Auto rows restate byte identity and land in the same components.
    for post_a, post_b in connection.execute(
        """SELECT post_a_id, post_b_id FROM pair_labels
            WHERE verdict = 'same' ORDER BY pair_label_id"""
    ):
        components.union(("post", int(post_a)), ("post", int(post_b)))
    return {
        int(post_id): components.find(("post", int(post_id)))[1]
        for (post_id,) in connection.execute("SELECT post_id FROM posts")
    }


@dataclass(frozen=True, slots=True)
class Lineage:
    """One artist pair's portfolio-overlap evidence over a platform pair."""

    platform_a: str
    tag_a: str
    platform_b: str
    tag_b: str
    tag_ids_a: frozenset[int]
    tag_ids_b: frozenset[int]
    works: frozenset[int]
    post_pairs: int
    multi_pair_works: int
    md5s: tuple[str, ...]

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.platform_a, self.tag_a, self.platform_b, self.tag_b)

    @property
    def distinct_works(self) -> int:
        return len(self.works)

    def name_agreement(self) -> str | None:
        """The strongest ladder rung at which the two spellings agree, or None."""
        return strongest_rung(self.tag_a, self.tag_b)


@dataclass(frozen=True, slots=True)
class Aggregation:
    """Lineages plus the pair-class measurement they derive from."""

    lineages: tuple[Lineage, ...]
    cross_platform_pairs: int
    artist_tagged_pairs: int


def aggregate_lineages(connection: sqlite3.Connection) -> Aggregation:
    """Aggregate cross-platform shared-work pairs into artist-pair lineages.

    Pairs are posts on different platforms sharing a declared md5 (byte
    identity); every cross pair of their artist-category tags forms one
    lineage per platform-pair/tag-pair.  Corroboration counts DISTINCT
    works: mirrors and repeated posts collapse through the work key, and
    ``multi_pair_works`` reports that collapse without reducing the count.
    """
    work_keys = derive_work_keys(connection)
    platform_by_tag: dict[int, str] = {
        int(tag_id): str(platform_key)
        for tag_id, platform_key in connection.execute(
            "SELECT t.tag_id, p.platform_key FROM tags t JOIN platforms p USING(platform_id)"
        )
    }
    artist_tags: dict[int, dict[int, str]] = {}
    for post_id, tag_id, name in connection.execute(
        """SELECT pt.post_id, pt.tag_id, t.name
             FROM post_tags pt JOIN tags t ON t.tag_id = pt.tag_id
            WHERE t.category = 'artist'"""
    ):
        artist_tags.setdefault(int(post_id), {})[int(tag_id)] = str(name)

    stats: dict[tuple[tuple[str, str], tuple[str, str]], dict[str, set[Any]]] = {}
    pairs: set[tuple[int, int]] = set()
    tagged_pairs: set[tuple[int, int]] = set()
    for post_a, post_b, declared_md5 in connection.execute(
        """SELECT DISTINCT m1.post_id, m2.post_id, m1.declared_md5
             FROM media_occurrences m1
             JOIN media_occurrences m2
               ON m1.declared_md5 = m2.declared_md5
              AND m1.media_occurrence_id < m2.media_occurrence_id
             JOIN posts p1 ON p1.post_id = m1.post_id
             JOIN posts p2 ON p2.post_id = m2.post_id
            WHERE m1.declared_md5 IS NOT NULL AND m1.declared_md5 != ''
              AND p1.platform_id != p2.platform_id
            ORDER BY m1.declared_md5, m1.post_id, m2.post_id"""
    ):
        a, b = min(int(post_a), int(post_b)), max(int(post_a), int(post_b))
        pairs.add((a, b))
        tags_a = artist_tags.get(a)
        tags_b = artist_tags.get(b)
        if not tags_a or not tags_b:
            continue
        tagged_pairs.add((a, b))
        work = work_keys[a]  # a and b share bytes: one work key
        for tag_a_id, tag_a_name in sorted(tags_a.items()):
            for tag_b_id, tag_b_name in sorted(tags_b.items()):
                left = (platform_by_tag[tag_a_id], tag_a_name)
                right = (platform_by_tag[tag_b_id], tag_b_name)
                left_ids = {tag_a_id}
                right_ids = {tag_b_id}
                if left > right:
                    left, right = right, left
                    left_ids, right_ids = right_ids, left_ids
                entry = stats.setdefault(
                    (left, right),
                    {
                        "tag_ids_a": set(),
                        "tag_ids_b": set(),
                        "works": set(),
                        "post_pairs": set(),
                        "md5s": set(),
                    },
                )
                entry["tag_ids_a"] |= left_ids
                entry["tag_ids_b"] |= right_ids
                entry["works"].add(work)
                entry["post_pairs"].add((a, b))
                entry["md5s"].add(str(declared_md5))

    lineages: list[Lineage] = []
    for (left, right), entry in sorted(stats.items()):
        works = entry["works"]
        post_pairs = entry["post_pairs"]
        pairs_per_work: dict[int, set[tuple[int, int]]] = {}
        for a, b in post_pairs:
            pairs_per_work.setdefault(work_keys[a], set()).add((a, b))
        multi = sum(1 for members in pairs_per_work.values() if len(members) > 1)
        lineages.append(
            Lineage(
                platform_a=left[0],
                tag_a=left[1],
                platform_b=right[0],
                tag_b=right[1],
                tag_ids_a=frozenset(entry["tag_ids_a"]),
                tag_ids_b=frozenset(entry["tag_ids_b"]),
                works=frozenset(works),
                post_pairs=len(post_pairs),
                multi_pair_works=multi,
                md5s=tuple(sorted(entry["md5s"])),
            )
        )
    return Aggregation(
        lineages=tuple(lineages),
        cross_platform_pairs=len(pairs),
        artist_tagged_pairs=len(tagged_pairs),
    )
