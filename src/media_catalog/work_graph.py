"""Read-time work-equivalence components and artist-pair lineage aggregation
(jmo, corrected in review round 3).

The work graph answers ONE question here: which posts depict the same work.
Artist identity is a different question answered elsewhere — attribution
candidates and review — and the two decision domains stay separate: this
module reads work-identity facts without writing any.

Work components are derived at read time from retained, reviewed facts only:
byte-identical declared hashes, equivalence relationships in conclusion
statuses, and reviewed ``same`` pair labels — mirroring the dependence
policy's equivalence-only rule (a variant is a different work; collapsing it
would understate a portfolio).  Lineages are enumerated over COMPONENTS, not
over shared-md5 pairs: equivalent works with different bytes produce portfolio
evidence too (review round 3, finding 5), while the binding kinds — declared
hash agreement, reviewed relationship, operator label — stay distinguishable
so added coverage is measured against the shared-md5 baseline instead of
silently merging into it.  Nothing is stamped onto retained rows.

A lineage is one artist pair over a platform pair: its corroboration is the
set of DISTINCT components the pair spans (the kernel
lineages-not-observations rule — N works over one artist pair are one
lineage, never N observations).  Distinct works stay separate from
evidence-source dependence: mirrors and copied tag rows collapse into the
works they restate, and the multi-post count is reported alongside, never
subtracted.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from media_catalog.lexical import strongest_rung

#: Equivalence kinds proving work identity.  Descent kinds (variant_of,
#: derived_from, ...) are deliberately absent: a variant is a different work.
WORK_EQUIVALENCE_KINDS = frozenset({"same_bytes", "same_work"})

#: Relationships on occurrence_assets representing derivatives rather than the
#: occurrence's canonical bytes.
DERIVATIVE_RELATIONSHIPS = frozenset({"sample", "preview", "thumbnail", "derivative"})

#: File-verified byte identity: the acquisition channel's verified md5s
#: bind works exactly like provider-declared ones (operator feedback
#: 2026-12-15: account-side posts whose hashes are only verified, never
#: declared, must join work components — otherwise the acceptance rules
#: counting components cannot see the account side at all).
VERIFIED_BINDING = "verified"

#: Conclusion-grade epistemic statuses a work-identity edge may carry.
CONCLUSION_STATUSES = frozenset({"observed", "verified", "derived", "reviewed"})

#: Binding kinds: how a component's posts were proven the same work.  The
#: distinction between declared hash agreement, reviewed relationship, and
#: operator label is part of the measurement, never collapsed.
MD5_BINDING = "md5"
RELATIONSHIP_BINDING = "relationship"
LABEL_BINDING = "label"

_Node = tuple[str, int]


@dataclass(frozen=True, slots=True)
class WorkComponent:
    """One derived work: its member posts and how they were bound."""

    key: int
    posts: tuple[int, ...]
    bindings: frozenset[str]


class _Components:
    """Union-find with deterministic min-root representatives and
    per-merge binding-kind tracking."""

    def __init__(self) -> None:
        self._parent: dict[_Node, _Node] = {}
        self._bindings: dict[_Node, set[str]] = {}

    def add(self, node: _Node) -> None:
        self._parent.setdefault(node, node)

    def find(self, node: _Node) -> _Node:
        parent = self._parent[node]
        if parent != node:
            self._parent[node] = self.find(parent)
        return self._parent[node]

    def union(self, first: _Node, second: _Node, binding: str | None = None) -> None:
        self.add(first)
        self.add(second)
        a, b = self.find(first), self.find(second)
        if binding is not None:
            # Bindings live on roots so they always read through find().
            self._bindings.setdefault(a, set()).add(binding)
        if a == b:
            return
        root, other = (a, b) if a < b else (b, a)
        self._parent[other] = root
        merged = self._bindings.setdefault(root, set())
        merged |= self._bindings.get(other, set())

    def bindings(self, node: _Node) -> frozenset[str]:
        return frozenset(self._bindings.get(self.find(node), set()))


@dataclass(frozen=True, slots=True)
class CurrentVerifiedLink:
    """One occurrence-asset link currently valid for exact byte identity."""

    post_id: int
    media_occurrence_id: int
    asset_id: int
    relationship: str
    verified_md5: str | None
    verified_sha256: str | None


def current_verified_occurrence_assets(
    connection: sqlite3.Connection,
    *,
    asset_id: int | None = None,
) -> list[CurrentVerifiedLink]:
    """Return occurrence-asset links valid for the occurrence's current revision.

    Shared authoritative contract for both ``work_graph`` and
    ``relationships.seed``:
    - Excludes explicit derivative relationships (sample/preview/thumbnail/derivative).
    - When ``occurrence_asset_revisions`` rows exist for a link, accepts it only
      when the occurrence's latest revision matches with ``matches_declared`` or
      ``no_declared_hash`` (or a metadata-only revision bump after a prior
      ``matches_declared`` where the current declared hash still agrees and does
      not conflict). Never accepts ``hash_mismatch``, ``derivative``, or
      superseded revisions.
    - For legacy links with NO ``occurrence_asset_revisions`` rows, does not
      invent history; skips only if the link conflicts with the occurrence's
      current declared hash.
    """
    if asset_id is not None:
        asset_int_param = int(asset_id)
        latest_sql = """
            SELECT oa.media_occurrence_id,
                   (SELECT o.media_occurrence_revision_id
                      FROM media_occurrence_revision_observations o
                     WHERE o.media_occurrence_id = oa.media_occurrence_id
                     ORDER BY o.observed_at DESC,
                              o.media_occurrence_revision_observation_id DESC
                     LIMIT 1)
              FROM (SELECT DISTINCT media_occurrence_id
                      FROM occurrence_assets
                     WHERE asset_id = ?) oa"""
        latest_params: tuple[int, ...] = (asset_int_param,)
        revs_sql = """
            SELECT r.media_occurrence_id, r.asset_id, r.relationship,
                   r.media_occurrence_revision_id, r.match_status
              FROM occurrence_asset_revisions r
             WHERE r.media_occurrence_id IN (
                       SELECT oa.media_occurrence_id FROM occurrence_assets oa
                        WHERE oa.asset_id = ?
                   )
               AND r.asset_id = ?"""
        revs_params: tuple[int, ...] = (asset_int_param, asset_int_param)
        links_sql = """
            SELECT mo.post_id, mo.media_occurrence_id, oa.asset_id, oa.relationship,
                   LOWER(mo.declared_md5), LOWER(mo.declared_sha256),
                   LOWER(a.verified_md5), LOWER(a.verified_sha256),
                   LOWER(COALESCE(mo.role, ''))
              FROM media_occurrences mo
              JOIN occurrence_assets oa ON oa.media_occurrence_id = mo.media_occurrence_id
              JOIN assets a ON a.asset_id = oa.asset_id
             WHERE oa.asset_id = ?
               AND ((a.verified_md5 IS NOT NULL AND a.verified_md5 != '')
                    OR (a.verified_sha256 IS NOT NULL AND a.verified_sha256 != ''))"""
        links_params: tuple[int, ...] = (asset_int_param,)
    else:
        latest_sql = """
            SELECT media_occurrence_id, media_occurrence_revision_id
              FROM media_occurrence_revision_observations
             ORDER BY media_occurrence_id, observed_at DESC,
                      media_occurrence_revision_observation_id DESC"""
        latest_params = ()
        revs_sql = """
            SELECT media_occurrence_id, asset_id, relationship,
                   media_occurrence_revision_id, match_status
              FROM occurrence_asset_revisions"""
        revs_params = ()
        links_sql = """
            SELECT mo.post_id, mo.media_occurrence_id, oa.asset_id, oa.relationship,
                   LOWER(mo.declared_md5), LOWER(mo.declared_sha256),
                   LOWER(a.verified_md5), LOWER(a.verified_sha256),
                   LOWER(COALESCE(mo.role, ''))
              FROM media_occurrences mo
              JOIN occurrence_assets oa ON oa.media_occurrence_id = mo.media_occurrence_id
              JOIN assets a ON a.asset_id = oa.asset_id
             WHERE (a.verified_md5 IS NOT NULL AND a.verified_md5 != '')
                OR (a.verified_sha256 IS NOT NULL AND a.verified_sha256 != '')"""
        links_params = ()

    latest_rev_by_occ: dict[int, int] = {}
    for occ_id, rev_id in connection.execute(latest_sql, latest_params):
        if rev_id is not None:
            latest_rev_by_occ.setdefault(int(occ_id), int(rev_id))
    rev_status_by_link: dict[tuple[int, int, str], dict[int, str]] = {}
    for occ_id, row_asset_id, rel, rev_id, match_status in connection.execute(
        revs_sql, revs_params
    ):
        rev_status_by_link.setdefault((int(occ_id), int(row_asset_id), str(rel)), {})[
            int(rev_id)
        ] = str(match_status)

    valid: list[CurrentVerifiedLink] = []
    for (
        post_id,
        occ_id,
        row_asset_id,
        rel,
        dec_md5,
        dec_sha,
        ver_md5,
        ver_sha,
        occ_role,
    ) in connection.execute(links_sql, links_params):
        rel_str = str(rel)
        if rel_str.lower() in DERIVATIVE_RELATIONSHIPS:
            continue
        occ_int = int(occ_id)
        asset_int = int(row_asset_id)
        ver_md5_str = str(ver_md5) if ver_md5 else None
        ver_sha_str = str(ver_sha) if ver_sha else None
        dec_md5_str = str(dec_md5) if dec_md5 else None
        dec_sha_str = str(dec_sha) if dec_sha else None
        link_revs = rev_status_by_link.get((occ_int, asset_int, rel_str))
        if link_revs is not None:
            current_rev_id = latest_rev_by_occ.get(occ_int)
            status = link_revs.get(current_rev_id) if current_rev_id is not None else None
            if status in {"hash_mismatch", "derivative"}:
                continue
            if status is None:
                if str(occ_role) in DERIVATIVE_RELATIONSHIPS:
                    continue
                # Allow metadata-only revision bumps (e.g. alt_text / URL rotation)
                # when a prior revision was verified as 'matches_declared' AND the
                # current revision's declared hash still agrees (never on mismatch
                # or hashless revision).
                has_match = "matches_declared" in link_revs.values()
                current_agrees = (
                    bool(dec_md5_str) and bool(ver_md5_str) and dec_md5_str == ver_md5_str
                ) or (bool(dec_sha_str) and bool(ver_sha_str) and dec_sha_str == ver_sha_str)
                current_conflicts = (
                    bool(dec_md5_str) and bool(ver_md5_str) and dec_md5_str != ver_md5_str
                ) or (bool(dec_sha_str) and bool(ver_sha_str) and dec_sha_str != ver_sha_str)
                if not (has_match and current_agrees and not current_conflicts):
                    continue
        else:
            if dec_md5_str and ver_md5_str and dec_md5_str != ver_md5_str:
                continue
            if dec_sha_str and ver_sha_str and dec_sha_str != ver_sha_str:
                continue
        valid.append(
            CurrentVerifiedLink(
                post_id=int(post_id),
                media_occurrence_id=occ_int,
                asset_id=asset_int,
                relationship=rel_str,
                verified_md5=ver_md5_str,
                verified_sha256=ver_sha_str,
            )
        )
    return valid


def _build_components(connection: sqlite3.Connection) -> _Components:
    components = _Components()
    for (post_id,) in connection.execute("SELECT post_id FROM posts"):
        components.add(("post", int(post_id)))
    for work_id, origin_post_id in connection.execute("SELECT work_id, origin_post_id FROM works"):
        # Work anchors are structural: a post, its occurrences, and its work
        # anchor are one node for lineage purposes (no binding kind).
        components.union(("work", int(work_id)), ("post", int(origin_post_id)))
    for work_id, post_id in connection.execute(
        """SELECT wr.work_id, mo.post_id
             FROM work_representations wr
             JOIN media_occurrences mo ON mo.media_occurrence_id = wr.media_occurrence_id"""
    ):
        components.union(("work", int(work_id)), ("post", int(post_id)))
    # Byte identity by hash VALUE: declared and file-verified hashes of the
    # same value join ONE component (operator feedback 2026-12-15) — the
    # account side of an overlap often carries only verified hashes while
    # the mirror side declares them, and separate registries would never
    # connect the two.  Binding kinds stay distinct in the measurement.
    value_post_kinds: dict[str, dict[int, set[str]]] = {}
    current_md5s_by_post: dict[int, set[str]] = {}
    for post_id, declared_md5 in connection.execute(
        """SELECT DISTINCT mo.post_id, mo.declared_md5
             FROM media_occurrences mo
            WHERE mo.declared_md5 IS NOT NULL AND mo.declared_md5 != ''"""
    ):
        md5_lower = str(declared_md5).lower()
        post_int = int(post_id)
        value_post_kinds.setdefault(md5_lower, {}).setdefault(post_int, set()).add(MD5_BINDING)
        current_md5s_by_post.setdefault(post_int, set()).add(md5_lower)
    # Revision-aware verified-byte associations (shared contract with
    # relationships.seed so persisted same_bytes and read-time components agree).
    valid_assets_by_occ: dict[int, set[int]] = {}
    for link in current_verified_occurrence_assets(connection):
        valid_assets_by_occ.setdefault(link.media_occurrence_id, set()).add(link.asset_id)
        if link.verified_md5:
            value_post_kinds.setdefault(link.verified_md5, {}).setdefault(link.post_id, set()).add(
                VERIFIED_BINDING
            )
    for posts in value_post_kinds.values():
        if len(posts) < 2:
            continue
        ordered = sorted(posts)
        kinds = set().union(*posts.values())
        for post_id in ordered[1:]:
            for binding in sorted(kinds):
                components.union(("post", ordered[0]), ("post", post_id), binding)
    # Equivalence relationships: reviewed work identity beyond bytes.
    # For hash-seeded same_bytes rows (review_state != 'confirmed' or backed by
    # asset-sha256 evidence), ignore edges whose endpoints no longer share a
    # currently valid verified asset after a provider replacement.  Check
    # evidence inline only for confirmed same_bytes rows to avoid scanning
    # relationship_evidence/match_evidence across all relationships.
    kind_marks = ", ".join("?" for _ in WORK_EQUIVALENCE_KINDS)
    status_marks = ", ".join("?" for _ in CONCLUSION_STATUSES)
    for row in connection.execute(
        f"""SELECT r.subject_kind, r.subject_id, r.relation_kind,
                   r.target_kind, r.target_id, r.review_state,
                   CASE WHEN r.relation_kind = 'same_bytes'
                             AND r.review_state = 'confirmed'
                        THEN EXISTS (
                            SELECT 1
                              FROM relationship_evidence re
                              JOIN match_evidence me ON me.evidence_id = re.evidence_id
                             WHERE re.relationship_id = r.relationship_id
                               AND me.detector = 'asset-sha256'
                        )
                        ELSE 0
                   END AS is_seeded_sha256
              FROM relationships r
             WHERE r.relation_kind IN ({kind_marks})
               AND r.epistemic_status IN ({status_marks})
               AND r.review_state != 'rejected'
             ORDER BY r.relationship_id""",
        (*WORK_EQUIVALENCE_KINDS, *CONCLUSION_STATUSES),
    ):
        subj_kind, subj_id = str(row[0]), int(row[1])
        rel_kind = str(row[2])
        tgt_kind, tgt_id = str(row[3]), int(row[4])
        review_state = str(row[5])
        is_seeded_sha256 = bool(row[6])
        if (
            rel_kind == "same_bytes"
            and subj_kind == "media_occurrence"
            and tgt_kind == "media_occurrence"
            and (review_state != "confirmed" or is_seeded_sha256)
        ):
            subj_assets = valid_assets_by_occ.get(subj_id)
            tgt_assets = valid_assets_by_occ.get(tgt_id)
            if not subj_assets or not tgt_assets or not (subj_assets & tgt_assets):
                continue
        components.union((subj_kind, subj_id), (tgt_kind, tgt_id), RELATIONSHIP_BINDING)
    # Reviewed operator ``same`` labels: the operator decided the pair is one
    # work.  Auto-confirmed identical_md5 rows only reflect byte identity at
    # labeling time, so they bind only while both posts still share a current
    # declared_md5 (human verdicts stay unconditionally honored).
    for post_a, post_b, queue_signal, relation_note in connection.execute(
        """SELECT post_a_id, post_b_id, queue_signal, relation_note
             FROM pair_labels
            WHERE verdict = 'same'
            ORDER BY pair_label_id"""
    ):
        a_id, b_id = int(post_a), int(post_b)
        is_auto_md5 = (
            str(queue_signal) == "identical_md5"
            and isinstance(relation_note, str)
            and relation_note.startswith("auto:")
        )
        if is_auto_md5:
            md5s_a = current_md5s_by_post.get(a_id)
            md5s_b = current_md5s_by_post.get(b_id)
            if not md5s_a or not md5s_b or not (md5s_a & md5s_b):
                continue
        components.union(("post", a_id), ("post", b_id), LABEL_BINDING)
    return components


def work_components(connection: sqlite3.Connection) -> list[WorkComponent]:
    """Every derived work component — singletons included (an unconnected
    post is its own work) — with its binding kinds.  Read-only and
    deterministic."""
    components = _build_components(connection)
    posts_by_root: dict[_Node, list[int]] = {}
    for (post_id,) in connection.execute("SELECT post_id FROM posts"):
        posts_by_root.setdefault(components.find(("post", int(post_id))), []).append(int(post_id))
    return [
        WorkComponent(
            key=root[1],
            posts=tuple(sorted(posts)),
            bindings=components.bindings(root),
        )
        for root, posts in sorted(posts_by_root.items())
    ]


def derive_work_keys(connection: sqlite3.Connection) -> dict[int, int]:
    """Map every post to its component's canonical key, derived at read
    time.  Read-only and deterministic; the same retained facts always derive
    the same keys."""
    components = _build_components(connection)
    return {
        int(post_id): components.find(("post", int(post_id)))[1]
        for (post_id,) in connection.execute("SELECT post_id FROM posts")
    }


@dataclass(frozen=True, slots=True)
class SharedComponent:
    """One work component proven to span two post sets."""

    key: int
    bindings: frozenset[str]


class WorkComponentIndex:
    """Post-rooted lookup over the derived work components — the shared
    surface the resolution policy counts TRUE works through (operator
    feedback 2026-12-15: acceptance rules must count distinct work
    components, never raw md5s, so versions and multiple pages of one
    work cannot inflate a threshold).  Read-only; build once per run."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        components = _build_components(connection)
        self._find = {
            int(post_id): components.find(("post", int(post_id)))
            for (post_id,) in connection.execute("SELECT post_id FROM posts")
        }
        self._bindings = {root: components.bindings(root) for root in set(self._find.values())}
        self._posts_by_key: dict[int, set[int]] = {}
        for post_id, root in self._find.items():
            self._posts_by_key.setdefault(root[1], set()).add(post_id)

    def shared_between(self, posts_a: set[int], posts_b: set[int]) -> list[SharedComponent]:
        """The components containing at least one post of each side."""
        roots_a = {self._find[post] for post in posts_a if post in self._find}
        roots_b = {self._find[post] for post in posts_b if post in self._find}
        return [
            SharedComponent(key=root[1], bindings=self._bindings.get(root, frozenset()))
            for root in sorted(roots_a & roots_b)
        ]

    def component_for_post(self, post_id: int) -> SharedComponent | None:
        """The work component containing a post, or None if the post is
        unknown to the index."""
        root = self._find.get(int(post_id))
        if root is None:
            return None
        return SharedComponent(key=root[1], bindings=self._bindings.get(root, frozenset()))

    def posts_of(self, component_key: int) -> frozenset[int]:
        """The posts of the component with this key (the coverage readers'
        reverse lookup; empty for an unknown key)."""
        return frozenset(self._posts_by_key.get(int(component_key), ()))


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
    bindings: frozenset[str]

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
    """Lineages plus the component measurement they derive from."""

    lineages: tuple[Lineage, ...]
    cross_platform_components: int
    artist_tagged_components: int
    binding_kinds: dict[str, int]


def aggregate_lineages(connection: sqlite3.Connection) -> Aggregation:
    """Aggregate work-equivalence components into artist-pair lineages.

    Each multi-platform component contributes, for every unordered platform
    pair among its posts, one lineage entry per artist-tag cross-product pair;
    the component counts as ONE distinct work (mirrors collapse inside it).
    Components bound only by shared md5 reproduce the previous shared-md5
    pair join exactly; relationship- and label-bound components are the added
    coverage, counted separately in ``binding_kinds``.
    """
    platform_by_post = {
        int(post_id): str(platform_key)
        for post_id, platform_key in connection.execute(
            "SELECT p.post_id, pl.platform_key FROM posts p"
            " JOIN platforms pl ON pl.platform_id = p.platform_id"
        )
    }
    artist_tags: dict[int, dict[int, str]] = {}
    for post_id, tag_id, name in connection.execute(
        """SELECT pt.post_id, pt.tag_id, t.name
             FROM post_tags pt
             JOIN tags t ON t.tag_id = pt.tag_id
            WHERE t.category = 'artist'"""
    ):
        artist_tags.setdefault(int(post_id), {})[int(tag_id)] = str(name)

    stats: dict[tuple[tuple[str, str], tuple[str, str]], dict[str, Any]] = {}
    cross_platform = 0
    artist_tagged = 0
    binding_counts: dict[str, int] = {}
    for component in work_components(connection):
        kinds = component.bindings
        bucket = "+".join(sorted(kinds)) if kinds else "unbound"
        binding_counts[bucket] = binding_counts.get(bucket, 0) + 1
        platforms = {platform_by_post.get(post) for post in component.posts}
        platforms.discard(None)
        if len(platforms) < 2:
            continue
        cross_platform += 1
        posts_by_platform: dict[str, list[int]] = {}
        for post in component.posts:
            platform = platform_by_post.get(post)
            if platform is not None:
                posts_by_platform.setdefault(platform, []).append(post)
        tags_by_platform: dict[str, dict[int, str]] = {}
        for platform, posts in posts_by_platform.items():
            tags: dict[int, str] = {}
            for post in posts:
                tags.update(artist_tags.get(post, {}))
            tags_by_platform[platform] = tags
        if sum(1 for tags in tags_by_platform.values() if tags) < 2:
            continue
        artist_tagged += 1
        names = sorted(tags_by_platform)
        for index_a, platform_a in enumerate(names):
            for platform_b in names[index_a + 1 :]:
                left_posts = posts_by_platform[platform_a]
                right_posts = posts_by_platform[platform_b]
                pairs = len(left_posts) * len(right_posts)
                for tag_a_id, tag_a_name in sorted(tags_by_platform[platform_a].items()):
                    for tag_b_id, tag_b_name in sorted(tags_by_platform[platform_b].items()):
                        left = (platform_a, tag_a_name)
                        right = (platform_b, tag_b_name)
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
                                "post_pairs": 0,
                                "multi_pair_works": 0,
                                "bindings": set(),
                            },
                        )
                        entry["tag_ids_a"] |= left_ids
                        entry["tag_ids_b"] |= right_ids
                        entry["works"].add(component.key)
                        entry["post_pairs"] += pairs
                        if pairs > 1:
                            entry["multi_pair_works"] += 1
                        entry["bindings"] |= kinds

    lineages: list[Lineage] = []
    for (left, right), entry in sorted(stats.items()):
        lineages.append(
            Lineage(
                platform_a=left[0],
                tag_a=left[1],
                platform_b=right[0],
                tag_b=right[1],
                tag_ids_a=frozenset(entry["tag_ids_a"]),
                tag_ids_b=frozenset(entry["tag_ids_b"]),
                works=frozenset(entry["works"]),
                post_pairs=int(entry["post_pairs"]),
                multi_pair_works=int(entry["multi_pair_works"]),
                bindings=frozenset(entry["bindings"]),
            )
        )
    return Aggregation(
        lineages=tuple(lineages),
        cross_platform_components=cross_platform,
        artist_tagged_components=artist_tagged,
        binding_kinds=binding_counts,
    )
