"""The ``attribution-disagreements`` projection: a review worklist, not a verdict.

One row per retained post-level relationship whose ends both carry artist
attribution and no cross-pair of attribution identities is joined by a
confirmed identity membership.  Attribution comes from account participants
(artist/author roles) and from provider attribution entities implied by the
post's tags.  The name-equality hint is weak evidence — it sorts nothing and
concludes nothing.  The projection is report-only: it never writes a review
decision, candidate, or relationship.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from media_catalog.projections.spec import ProjectionResult, enforce_allowlist

KIND = "attribution-disagreements"

ALLOWLIST = (
    "relationship_id",
    "relation_kind",
    "epistemic_status",
    "subject",
    "target",
    "name_match",
)

ENDPOINT_FIELDS = ("post_id", "platform", "native_post_id", "attribution")

PARTICIPANT_FIELDS = (
    "identity_kind",
    "platform",
    "native_id",
    "primary_name",
    "review_state",
    "source_post_id",
    "link_basis",
)

ARTIST_ROLES = ("artist", "author")

POST_LEVEL_KINDS = ("reposted_from", "same_work")

POLICIES = {
    "selection": "linked_post_pairs_with_attributed_ends",
    "ordering": "relationship_id ascending",
    "dedup": "one_row_per_relationship",
    "preferred_representation": "not_applicable",
    "field_source": "participants_and_tag_implied_attribution_with_name_hint",
    "url_handling": "no_urls_emitted",
}

IDENTIFIERS = {
    "row_identifier": "relationship_id",
    "platform_identity": "subject and target post platform/native ids",
    "evidence": (
        "relationship_id references relationships; attribution entries reference "
        "post_participants/accounts and attribution_entities"
    ),
}


def build(
    connection: sqlite3.Connection, *, limit: int, platform: str | None = None
) -> ProjectionResult:
    if platform is not None:
        raise ValueError("the attribution-disagreements projection does not support filters")
    scanned = connection.execute(
        """SELECT r.relationship_id, r.relation_kind, r.epistemic_status, r.review_state,
                  r.subject_kind, r.subject_id, r.target_kind, r.target_id
             FROM relationships r
            WHERE r.relation_kind IN ('reposted_from', 'same_work')
         ORDER BY r.relationship_id"""
    ).fetchall()
    exclusions: dict[str, int] = {}
    candidates: list[dict[str, Any]] = []
    for row in scanned:
        if row["review_state"] == "rejected":
            exclusions["rejected_relationship"] = exclusions.get("rejected_relationship", 0) + 1
            continue
        subject = _relationship_endpoint(
            connection, str(row["subject_kind"]), int(row["subject_id"]), exclusions
        )
        target = _relationship_endpoint(
            connection, str(row["target_kind"]), int(row["target_id"]), exclusions
        )
        if subject is None or target is None:
            continue
        if not subject["attribution"] or not target["attribution"]:
            exclusions["attribution_missing_on_end"] = (
                exclusions.get("attribution_missing_on_end", 0) + 1
            )
            continue
        if _confirmed_join(connection, subject, target):
            exclusions["confirmed_identity_join"] = exclusions.get("confirmed_identity_join", 0) + 1
            continue
        candidates.append(
            enforce_allowlist(
                {
                    "relationship_id": int(row["relationship_id"]),
                    "relation_kind": str(row["relation_kind"]),
                    "epistemic_status": str(row["epistemic_status"]),
                    "subject": subject,
                    "target": target,
                    "name_match": _name_match(subject, target),
                },
                ALLOWLIST,
            )
        )
    excluded_by_limit = max(0, len(candidates) - limit)
    rows = candidates[:limit]
    if excluded_by_limit:
        exclusions["excluded_by_limit"] = excluded_by_limit
    selection_keys = [str(row["relationship_id"]) for row in rows]
    return ProjectionResult(
        rows,
        selection_keys,
        len(rows),
        [{"reason": reason, "count": count} for reason, count in sorted(exclusions.items())],
    )


def _relationship_endpoint(
    connection: sqlite3.Connection,
    kind: str,
    object_id: int,
    exclusions: dict[str, int],
) -> dict[str, Any] | None:
    """Resolve one relationship end to its post-level attribution evidence.

    Materialized candidates produce WORK-level relationships; the work's
    member posts carry the evidence.  Post-level ends behave as before;
    unsupported kinds are counted, never silent (bead data-processing-r8b).
    """

    if kind == "post":
        return _endpoint(connection, object_id)
    if kind == "work":
        post_ids = _work_member_post_ids(connection, object_id)
        if not post_ids:
            exclusions["work_without_posts"] = exclusions.get("work_without_posts", 0) + 1
            return None
        return _aggregated_endpoint(connection, post_ids)
    exclusions["unsupported_endpoint_kind"] = exclusions.get("unsupported_endpoint_kind", 0) + 1
    return None


def _work_member_post_ids(connection: sqlite3.Connection, work_id: int) -> list[int]:
    rows = connection.execute(
        """SELECT w.origin_post_id FROM works w WHERE w.work_id = ?
           UNION
           SELECT mo.post_id FROM work_representations wr
             JOIN media_occurrences mo ON mo.media_occurrence_id = wr.media_occurrence_id
            WHERE wr.work_id = ?""",
        (work_id, work_id),
    ).fetchall()
    return sorted({int(row[0]) for row in rows})


def _aggregated_endpoint(connection: sqlite3.Connection, post_ids: list[int]) -> dict[str, Any]:
    """One endpoint over a work's member posts: anchor identity, merged evidence."""

    endpoints = [_endpoint(connection, post_id) for post_id in post_ids]
    anchor = endpoints[0]
    attribution: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str | None, int]] = set()
    for endpoint in endpoints:
        for entry in endpoint["attribution"]:
            # Provenance participates in the dedup key: the same artist
            # tagged on two member posts stays two evidence rows (never
            # presented as the anchor post's own evidence).
            key = (
                str(entry["identity_kind"]),
                str(entry["platform"]),
                str(entry["native_id"]),
                entry["primary_name"],
                int(entry["source_post_id"]),
            )
            if key in seen:
                continue
            seen.add(key)
            attribution.append(entry)
    return enforce_allowlist(
        {
            "post_id": anchor["post_id"],
            "platform": anchor["platform"],
            "native_post_id": anchor["native_post_id"],
            "attribution": attribution,
        },
        ENDPOINT_FIELDS,
    )


def _endpoint(connection: sqlite3.Connection, post_id: int) -> dict[str, Any]:
    post = connection.execute(
        """SELECT p.post_id, pl.platform_key, p.native_post_id
             FROM posts p JOIN platforms pl ON pl.platform_id = p.platform_id
            WHERE p.post_id = ?""",
        (post_id,),
    ).fetchone()
    return enforce_allowlist(
        {
            "post_id": int(post["post_id"]),
            "platform": str(post["platform_key"]),
            "native_post_id": str(post["native_post_id"]),
            "attribution": [
                *_participants(connection, post_id),
                *_tag_implied(connection, post_id),
            ],
        },
        ENDPOINT_FIELDS,
    )


def _participants(connection: sqlite3.Connection, post_id: int) -> list[dict[str, Any]]:
    return [
        enforce_allowlist(
            {
                "identity_kind": "participant",
                "platform": str(row["platform_key"]),
                "native_id": str(row["native_account_id"]),
                "primary_name": (
                    str(row["primary_name"]) if row["primary_name"] is not None else None
                ),
                "review_state": str(row["review_state"]),
                "source_post_id": post_id,
            },
            PARTICIPANT_FIELDS,
        )
        for row in connection.execute(
            """SELECT pl.platform_key, a.native_account_id, pp.review_state,
                      (SELECT COALESCE(s.display_name, s.handle)
                         FROM account_snapshots s
                        WHERE s.account_id = a.account_id
                     ORDER BY s.account_snapshot_id DESC LIMIT 1) AS primary_name
                 FROM post_participants pp
                 JOIN accounts a ON a.account_id = pp.account_id
                 JOIN platforms pl ON pl.platform_id = a.platform_id
                WHERE pp.post_id = ? AND pp.role IN ('artist', 'author')
             ORDER BY a.native_account_id""",
            (post_id,),
        )
    ]


def _tag_implied(connection: sqlite3.Connection, post_id: int) -> list[dict[str, Any]]:
    return [
        enforce_allowlist(
            {
                "identity_kind": "attribution_entity",
                "platform": str(row["platform_key"]),
                "native_id": str(row["provider_attribution_id"]),
                "primary_name": (
                    str(row["primary_name"]) if row["primary_name"] is not None else None
                ),
                "review_state": "observed",
                "source_post_id": post_id,
                "link_basis": str(row["link_basis"]),
            },
            PARTICIPANT_FIELDS,
        )
        for row in connection.execute(
            """SELECT pl.platform_key, ae.provider_attribution_id,
                      -- strongest currently supported basis per pair
                      -- ('provider_declared' sorts above 'name_inferred')
                      MAX(atl.link_basis) AS link_basis,
                      (SELECT n.name FROM attribution_names n
                        WHERE n.attribution_entity_id = ae.attribution_entity_id
                          AND n.name_kind = 'primary'
                     ORDER BY n.attribution_name_id DESC LIMIT 1) AS primary_name
                 FROM post_tags pt
                 JOIN tags t ON t.tag_id = pt.tag_id
                 JOIN attribution_tag_links atl ON atl.tag_id = t.tag_id
                 JOIN attribution_entities ae
                   ON ae.attribution_entity_id = atl.attribution_entity_id
                 JOIN platforms pl ON pl.platform_id = ae.platform_id
                WHERE pt.post_id = ?
                GROUP BY ae.attribution_entity_id, t.tag_id
             ORDER BY ae.provider_attribution_id""",
            (post_id,),
        )
    ]


def _confirmed_join(
    connection: sqlite3.Connection, subject: dict[str, Any], target: dict[str, Any]
) -> bool:
    """True when a confirmed identity membership joins any attribution pair
    across the ends: accounts with accounts, attribution entities with
    attribution entities, or either mixed — identity membership spans both
    member types, so a tag-implied entity joins a participant account the
    same way two accounts join (bead data-processing-3ig)."""

    subject_accounts, subject_entities = _identity_members(subject)
    target_accounts, target_entities = _identity_members(target)
    if not (subject_accounts or subject_entities):
        return False
    if not (target_accounts or target_entities):
        return False
    for query, values in _confirmed_join_queries(
        subject_accounts, subject_entities, target_accounts, target_entities
    ):
        if connection.execute(query, values).fetchone() is not None:
            return True
    return False


def _identity_members(
    endpoint: dict[str, Any],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """The endpoint's attribution as identity-member keys, platform-qualified:
    participant entries are account members, tag-implied entries are
    attribution-entity members."""
    accounts: list[tuple[str, str]] = []
    entities: list[tuple[str, str]] = []
    for entry in endpoint["attribution"]:
        key = (str(entry["platform"]), str(entry["native_id"]))
        if entry["identity_kind"] == "participant":
            accounts.append(key)
        else:
            entities.append(key)
    return accounts, entities


def _confirmed_join_queries(
    subject_accounts: list[tuple[str, str]],
    subject_entities: list[tuple[str, str]],
    target_accounts: list[tuple[str, str]],
    target_entities: list[tuple[str, str]],
) -> list[tuple[str, list[str]]]:
    """Same-identity membership queries for every member-type combination."""
    queries: list[tuple[str, list[str]]] = []
    if subject_accounts and target_accounts:
        queries.append(
            (
                f"""
                SELECT 1
                  FROM identity_accounts ia
                  JOIN identity_accounts ib ON ib.identity_id = ia.identity_id
                  JOIN accounts sa ON sa.account_id = ia.account_id
                  JOIN platforms sp ON sp.platform_id = sa.platform_id
                  JOIN accounts tb ON tb.account_id = ib.account_id
                  JOIN platforms tp ON tp.platform_id = tb.platform_id
                 WHERE (sp.platform_key, sa.native_account_id) IN {_marks(subject_accounts)}
                   AND (tp.platform_key, tb.native_account_id) IN {_marks(target_accounts)}
                   AND sa.account_id <> tb.account_id
                 LIMIT 1
                """,
                [*_values(subject_accounts), *_values(target_accounts)],
            )
        )
    if subject_entities and target_entities:
        queries.append(
            (
                f"""
                SELECT 1
                  FROM identity_attribution_entities ea
                  JOIN identity_attribution_entities eb ON eb.identity_id = ea.identity_id
                  JOIN attribution_entities se
                    ON se.attribution_entity_id = ea.attribution_entity_id
                  JOIN platforms sp ON sp.platform_id = se.platform_id
                  JOIN attribution_entities te
                    ON te.attribution_entity_id = eb.attribution_entity_id
                  JOIN platforms tp ON tp.platform_id = te.platform_id
                 WHERE (sp.platform_key, se.provider_attribution_id) IN {_marks(subject_entities)}
                   AND (tp.platform_key, te.provider_attribution_id) IN {_marks(target_entities)}
                   AND se.attribution_entity_id <> te.attribution_entity_id
                 LIMIT 1
                """,
                [*_values(subject_entities), *_values(target_entities)],
            )
        )
    for subject_side, target_side, account_first in (
        (subject_accounts, target_entities, True),
        (subject_entities, target_accounts, False),
    ):
        if subject_side and target_side:
            account_members = subject_side if account_first else target_side
            entity_members = target_side if account_first else subject_side
            queries.append(
                (
                    f"""
                    SELECT 1
                      FROM identity_accounts ia
                      JOIN identity_attribution_entities ie
                        ON ie.identity_id = ia.identity_id
                      JOIN accounts a ON a.account_id = ia.account_id
                      JOIN platforms pa ON pa.platform_id = a.platform_id
                      JOIN attribution_entities e
                        ON e.attribution_entity_id = ie.attribution_entity_id
                      JOIN platforms pe ON pe.platform_id = e.platform_id
                     WHERE (pa.platform_key, a.native_account_id) IN {_marks(account_members)}
                       AND (pe.platform_key, e.provider_attribution_id) IN {_marks(entity_members)}
                     LIMIT 1
                    """,
                    [*_values(account_members), *_values(entity_members)],
                )
            )
    return queries


def _marks(members: list[tuple[str, str]]) -> str:
    return "(" + ",".join("(?, ?)" for _ in members) + ")"


def _values(members: list[tuple[str, str]]) -> list[str]:
    return [value for member in members for value in member]


def _name_match(subject: dict[str, Any], target: dict[str, Any]) -> bool:
    """Exact casefolded primary-name equality across the ends — a hint only."""

    subject_names = {
        entry["primary_name"].casefold()
        for entry in subject["attribution"]
        if entry["primary_name"]
    }
    target_names = {
        entry["primary_name"].casefold() for entry in target["attribution"] if entry["primary_name"]
    }
    return bool(subject_names & target_names)
