"""Offline identity portfolio holdings: members' works vs verified coverage.

A confirmed identity is only useful for harvesting once the operator can
see its portfolio as WORKS, not posts: which works the members hold, which
of those works have file-verified bytes anywhere in the catalog, and which
occurrence to download to cover the next gap.  This module answers that
question offline from three retained facts — identity memberships, derived
work components (the same read-time machinery the resolution policy counts
through), and verified coverage (occurrence-to-asset links).  It issues no
provider request and writes no catalog state.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from media_catalog.persistence.support import IMAGE_MEDIA_SQL as _IMAGE_MEDIA_SQL
from media_catalog.work_graph import WorkComponent, work_components

COVERAGE_VERIFIED = "file_verified"
COVERAGE_METADATA = "metadata_only"
COVERAGE_LISTED = "listed_without_occurrence"

#: Cap per component so a productive identity's report stays bounded; the
#: remaining candidates are counted, never silently dropped.
MAX_CANDIDATES_PER_COMPONENT = 4


@dataclass(frozen=True, slots=True)
class PortfolioComponent:
    """One work component of an identity's portfolio."""

    key: int
    coverage: str
    member_sides: tuple[str, ...]
    member_post_count: int
    acquisition_candidates: tuple[str, ...]


def identity_portfolio(connection: sqlite3.Connection, identity_ids: list[int]) -> dict[str, Any]:
    """The portfolio holdings report for the named confirmed identities."""

    if not identity_ids:
        raise ValueError("at least one identity is required")
    placeholders = ",".join("?" * len(identity_ids))
    existing = {
        int(row[0])
        for row in connection.execute(
            f"SELECT identity_id FROM identities WHERE identity_id IN ({placeholders})",
            identity_ids,
        )
    }
    unknown = sorted(set(identity_ids) - existing)
    if unknown:
        raise ValueError(f"unknown identity ids: {unknown}")

    reports: list[dict[str, Any]] = []
    components_by_post = _components_by_post(connection)
    for identity_id in identity_ids:
        members = _members(connection, identity_id)
        post_sides = _member_posts(connection, members)
        posts_by_component = _group_posts(post_sides, components_by_post)
        facts = _coverage_facts(connection)
        component_rows: list[PortfolioComponent] = []
        for component in sorted(posts_by_component, key=lambda item: item.key):
            member_posts = tuple(sorted(posts_by_component[component]))
            sides = sorted({side for post in member_posts for side in post_sides[post]})
            coverage = _component_coverage(component, facts)
            candidates = (
                _acquisition_candidates(component, facts, member_posts)
                if coverage != COVERAGE_VERIFIED
                else ()
            )
            component_rows.append(
                PortfolioComponent(
                    key=component.key,
                    coverage=coverage,
                    member_sides=tuple(sides),
                    member_post_count=len(member_posts),
                    acquisition_candidates=tuple(candidates),
                )
            )
        reports.append(_identity_report(identity_id, members, component_rows))
    return {"identities": reports}


def _components_by_post(
    connection: sqlite3.Connection,
) -> dict[int, WorkComponent]:
    return {
        post: component for component in work_components(connection) for post in component.posts
    }


def _members(connection: sqlite3.Connection, identity_id: int) -> dict[str, list[Any]]:
    entities = connection.execute(
        """SELECT ae.attribution_entity_id, ae.provider_attribution_id,
                  p.platform_key
             FROM identity_attribution_entities i
             JOIN attribution_entities ae USING(attribution_entity_id)
             JOIN platforms p USING(platform_id)
            WHERE i.identity_id = ?
            ORDER BY ae.attribution_entity_id""",
        (identity_id,),
    ).fetchall()
    accounts = connection.execute(
        """SELECT a.account_id, a.native_account_id, p.platform_key
             FROM identity_accounts i
             JOIN accounts a USING(account_id)
             JOIN platforms p USING(platform_id)
            WHERE i.identity_id = ?
            ORDER BY a.account_id""",
        (identity_id,),
    ).fetchall()
    return {"entities": entities, "accounts": accounts}


def _member_posts(
    connection: sqlite3.Connection, members: dict[str, list[Any]]
) -> dict[int, set[str]]:
    """Member post ids → the member sides holding each post.  Entity sides
    resolve through retained tag links (the resolution policy's own shape);
    account sides through participation."""

    post_sides: dict[int, set[str]] = {}
    for entity in members["entities"]:
        side = f"entity:{entity['platform_key']}:{entity['provider_attribution_id']}"
        for post_id in connection.execute(
            """SELECT DISTINCT pt.post_id
                 FROM post_tags pt
                 JOIN attribution_tag_links atl ON atl.tag_id = pt.tag_id
                WHERE atl.attribution_entity_id = ?""",
            (int(entity["attribution_entity_id"]),),
        ):
            post_sides.setdefault(int(post_id[0]), set()).add(side)
    for account in members["accounts"]:
        side = f"account:{account['platform_key']}:{account['native_account_id']}"
        for post_id in connection.execute(
            """SELECT DISTINCT pp.post_id
                 FROM post_participants pp
                WHERE pp.account_id = ?
                  AND pp.role IN ('author', 'creator')""",
            (int(account["account_id"]),),
        ):
            post_sides.setdefault(int(post_id[0]), set()).add(side)
    return post_sides


def _group_posts(
    post_sides: dict[int, set[str]], components_by_post: dict[int, WorkComponent]
) -> dict[WorkComponent, list[int]]:
    posts_by_component: dict[WorkComponent, list[int]] = {}
    for post_id in sorted(post_sides):
        component = components_by_post.get(post_id)
        if component is not None:
            posts_by_component.setdefault(component, []).append(post_id)
    return posts_by_component


def _coverage_facts(connection: sqlite3.Connection) -> dict[str, Any]:
    """Catalog-wide coverage facts, one pass: which posts hold a
    file-verified occurrence, which hold any occurrence, and each post's
    occurrences with remote URLs (with unsigned mirrors preferred before
    expiring Sankaku URLs)."""

    verified_posts: set[int] = set()
    url_occurrences: dict[int, list[tuple[int, int]]] = {}
    occurring_posts: set[int] = set()
    for row in connection.execute(
        f"""SELECT mo.post_id,
                  mo.media_occurrence_id,
                  CASE WHEN mo.remote_url IS NULL OR mo.remote_url = ''
                             OR NOT {_IMAGE_MEDIA_SQL} THEN 0 ELSE 1 END,
                  EXISTS (SELECT 1 FROM occurrence_assets oa
                            JOIN assets a ON a.asset_id = oa.asset_id
                           WHERE oa.media_occurrence_id = mo.media_occurrence_id
                             AND a.verified_md5 IS NOT NULL),
                  CASE WHEN LOWER(COALESCE(mo.remote_url, '')) LIKE '%sankakucomplex.com%'
                       THEN 1 ELSE 0 END
             FROM media_occurrences mo
            ORDER BY mo.post_id, mo.media_occurrence_id"""
    ):
        post_id = int(row[0])
        occurring_posts.add(post_id)
        if int(row[2]):
            url_occurrences.setdefault(post_id, []).append((int(row[4]), int(row[1])))
        if int(row[3]):
            verified_posts.add(post_id)
    return {
        "verified": verified_posts,
        "occurring": occurring_posts,
        "url_occurrences": url_occurrences,
    }


def _component_coverage(component: WorkComponent, facts: dict[str, Any]) -> str:
    if any(post in facts["verified"] for post in component.posts):
        return COVERAGE_VERIFIED
    if any(post in facts["occurring"] for post in component.posts):
        return COVERAGE_METADATA
    return COVERAGE_LISTED


def _acquisition_candidates(
    component: WorkComponent, facts: dict[str, Any], member_posts: tuple[int, ...]
) -> list[str]:
    """Stable OCCURRENCE selection references for an uncovered component:
    unsigned mirrors (rank 0) before expiring signed Sankaku URLs (rank 1),
    then member posts' occurrences before external mirrors, capped per
    component with the overflow counted."""

    member_set = set(member_posts)
    ranked: list[tuple[int, int, int]] = []
    for post in component.posts:
        is_member = 0 if post in member_set else 1
        for url_rank, occurrence_id in facts["url_occurrences"].get(post, ()):
            ranked.append((url_rank, is_member, occurrence_id))
    ranked.sort()
    candidates = [str(occurrence_id) for _, _, occurrence_id in ranked]
    overflow = max(0, len(candidates) - MAX_CANDIDATES_PER_COMPONENT)
    return candidates[:MAX_CANDIDATES_PER_COMPONENT] + ([f"+{overflow} more"] if overflow else [])


def _identity_report(
    identity_id: int, members: dict[str, list[Any]], rows: list[PortfolioComponent]
) -> dict[str, Any]:
    totals = {
        COVERAGE_VERIFIED: 0,
        COVERAGE_METADATA: 0,
        COVERAGE_LISTED: 0,
    }
    for row in rows:
        totals[row.coverage] += 1
    return {
        "identity_id": identity_id,
        "members": {
            "entities": [
                f"{entity['platform_key']}:{entity['provider_attribution_id']}"
                for entity in members["entities"]
            ],
            "accounts": [
                f"{account['platform_key']}:{account['native_account_id']}"
                for account in members["accounts"]
            ],
        },
        "totals": {"components": len(rows), **totals},
        "components": [
            {
                "key": row.key,
                "coverage": row.coverage,
                "member_sides": list(row.member_sides),
                "member_post_count": row.member_post_count,
                "acquisition_candidates": list(row.acquisition_candidates),
            }
            for row in rows
        ],
    }
