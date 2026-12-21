"""Offline similarity-experiment corpus report (change
``add-similarity-corpus-report``).

The deferred matching experiments need material CANDIDATES over the verified
corpus: copies (the same work on more than one platform), versions (distinct
bytes of one work), and hard negatives (distinct works sharing an artist).
This is candidate generation, never benchmark ground truth (operator
feedback 2026-12-21): distinct work components are hard-negative candidates,
not established true negatives; distinct hashes within one component are
version candidates, not established equivalent representations.  Every
entry names its binding evidence — the retained fact that groups it — and
corroboration stays a review act outside this report.  Every input is
retained fact — work components (the same read-time derivation the
resolution policy counts through), byte verification (``occurrence_assets``
→ ``assets.verified_md5``), and identity attribution — so the report derives
them offline and read-only, exactly like the portfolio report.  It issues no
provider request and writes no catalog state; no model or embedding is
computed here.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import Any

from media_catalog.work_graph import work_components

#: Default listing cap per category: totals are always exact, listings are
#: bounded (the identity pools reach five digits), and the cap is stated in
#: the output so the unlisted remainder is an explicit count.
DEFAULT_LIST_LIMIT = 25

#: Authorship roles that attribute a post to a confirmed identity — the same
#: restriction the harvest scope uses: an uploader's participation is
#: involvement, not authorship.
_AUTHORSHIP_ROLES = ("author", "creator")


def _bounded(entries: Sequence[dict[str, Any]], limit: int) -> dict[str, Any]:
    """One category's report block: exact total, capped listing, stated cap."""

    return {
        "total": len(entries),
        "list_limit": limit,
        "listed": list(entries[:limit]),
    }


def similarity_corpus_report(
    connection: sqlite3.Connection, *, list_limit: int = DEFAULT_LIST_LIMIT
) -> dict[str, Any]:
    """The similarity-experiment material categories, derived offline.

    Deterministic over unchanged retained facts: every listing is sorted by
    stable key (asset id, component key, post id, identity id) and totals are
    exact — never a truncated listing mistaken for the population.
    """

    if list_limit <= 0:
        raise ValueError("list limit must be positive")

    # Occurrence → (asset, verified hash), verified assets only.
    occ_asset: dict[int, tuple[int, str]] = {}
    for occ_id, asset_id, md5 in connection.execute(
        """SELECT oa.media_occurrence_id, a.asset_id, a.verified_md5
             FROM occurrence_assets oa
             JOIN assets a ON a.asset_id = oa.asset_id
            WHERE a.verified_md5 IS NOT NULL AND a.verified_md5 != ''"""
    ):
        occ_asset[int(occ_id)] = (int(asset_id), str(md5))

    # Post → its verified occurrences' (occurrence, platform) pairs.
    occ_by_post: dict[int, list[tuple[int, str]]] = {}
    for occ_id, post_id, platform in connection.execute(
        """SELECT mo.media_occurrence_id, mo.post_id, p.platform_key
             FROM media_occurrences mo
             JOIN posts po ON po.post_id = mo.post_id
             JOIN platforms p ON p.platform_id = po.platform_id"""
    ):
        occ_by_post.setdefault(int(post_id), []).append((int(occ_id), str(platform)))

    # Post → confirmed identities through the two authorship channels (the
    # harvest-scope definition: authorship roles plus attribution entities).
    post_identity: dict[int, set[int]] = {}
    role_marks = ", ".join("?" for _ in _AUTHORSHIP_ROLES)
    for post_id, identity_id in connection.execute(
        f"""SELECT DISTINCT pp.post_id, i.identity_id
              FROM post_participants pp
              JOIN identity_accounts i ON i.account_id = pp.account_id
             WHERE pp.role IN ({role_marks})""",
        _AUTHORSHIP_ROLES,
    ):
        post_identity.setdefault(int(post_id), set()).add(int(identity_id))
    for post_id, identity_id in connection.execute(
        """SELECT DISTINCT pt.post_id, i.identity_id
             FROM post_tags pt
             JOIN attribution_tag_links atl ON atl.tag_id = pt.tag_id
             JOIN identity_attribution_entities i
               ON i.attribution_entity_id = atl.attribution_entity_id"""
    ):
        post_identity.setdefault(int(post_id), set()).add(int(identity_id))

    byte_identical: list[dict[str, Any]] = []
    cross_platform: list[dict[str, Any]] = []
    versions: list[dict[str, Any]] = []
    multi_page: list[dict[str, Any]] = []
    identity_components: dict[int, set[int]] = {}

    for component in work_components(connection):
        # asset_id → (hash, platforms, posts) — one linear pass over the
        # component's posts; occurrences are already grouped by post.
        asset_info: dict[int, list[Any]] = {}
        for post_id in component.posts:
            for occ_id, platform in occ_by_post.get(post_id, ()):
                verified = occ_asset.get(occ_id)
                if verified is None:
                    continue
                asset_id, md5 = verified
                entry = asset_info.setdefault(asset_id, [md5, set(), set()])
                entry[1].add(platform)
                entry[2].add(post_id)
        if not asset_info:
            continue
        platforms = set().union(*(entry[1] for entry in asset_info.values()))
        hashes = sorted({entry[0] for entry in asset_info.values()})

        # Byte-identical copies, keyed by hash VALUE: one asset linked to
        # occurrences on two platforms (the download was reused) and two
        # distinct assets carrying the same hash (each side downloaded
        # separately) are both byte-identical cross-platform copies.
        hash_platforms: dict[str, set[str]] = {}
        hash_assets: dict[str, set[int]] = {}
        for asset_id, (md5, asset_platforms, _posts) in asset_info.items():
            hash_platforms.setdefault(md5, set()).update(asset_platforms)
            hash_assets.setdefault(md5, set()).add(asset_id)
        for md5, span in sorted(hash_platforms.items()):
            if len(span) >= 2:
                byte_identical.append(
                    {
                        "verified_md5": md5,
                        "asset_ids": sorted(hash_assets[md5]),
                        "platforms": sorted(span),
                        # A shared verified hash value IS byte identity —
                        # the one candidate class whose binding evidence is
                        # the bytes themselves.
                        "binding_evidence": "byte_identity",
                    }
                )
        if len(platforms) >= 2 and len(hashes) >= 2:
            per_platform: dict[str, list[int]] = {}
            for asset_id, (_md5, asset_platforms, _posts) in sorted(asset_info.items()):
                for platform in sorted(asset_platforms):
                    per_platform.setdefault(platform, []).append(asset_id)
            cross_platform.append(
                {
                    "component_key": component.key,
                    "platforms": sorted(platforms),
                    "assets_by_platform": dict(sorted(per_platform.items())),
                    # The component's binding kinds (operator label,
                    # relationship, shared hash) — named, never asserted as
                    # an equivalence verdict.
                    "binding_evidence": sorted(component.bindings),
                }
            )
        if len(hashes) >= 2:
            versions.append(
                {
                    "component_key": component.key,
                    "distinct_hashes": len(hashes),
                    "assets_by_hash": {
                        md5: sorted(asset_ids) for md5, asset_ids in sorted(hash_assets.items())
                    },
                    # Distinct hashes within one component are version
                    # CANDIDATES — the binding evidence names what grouped
                    # them; corroboration stays a review act.
                    "binding_evidence": sorted(component.bindings),
                }
            )
        per_post_assets: dict[int, set[int]] = {}
        for asset_id, entry in asset_info.items():
            for post_id in entry[2]:
                per_post_assets.setdefault(post_id, set()).add(asset_id)
        for post_id, assets in sorted(per_post_assets.items()):
            if len(assets) >= 2:
                multi_page.append({"post_id": post_id, "verified_asset_ids": sorted(assets)})
        for post_id in component.posts:
            for identity_id in post_identity.get(post_id, ()):
                identity_components.setdefault(identity_id, set()).add(component.key)

    byte_identical.sort(key=lambda entry: (entry["verified_md5"], entry["asset_ids"]))
    cross_platform.sort(key=lambda entry: entry["component_key"])
    versions.sort(key=lambda entry: entry["component_key"])
    multi_page.sort(key=lambda entry: entry["post_id"])
    pools: list[dict[str, Any]] = []
    pair_total = 0
    for identity_id, keys in sorted(identity_components.items()):
        count = len(keys)
        if count < 2:
            continue
        pairs = count * (count - 1) // 2
        pair_total += pairs
        pools.append({"identity_id": identity_id, "verified_components": count, "pairs": pairs})
    return {
        "byte_identical_cross_platform_copies": _bounded(byte_identical, list_limit),
        "cross_platform_components": _bounded(cross_platform, list_limit),
        "version_components": _bounded(versions, list_limit),
        "multi_page_works": _bounded(multi_page, list_limit),
        "identity_negative_candidate_pools": {
            **_bounded(pools, list_limit),
            "pairs_total": pair_total,
        },
    }
