"""The artist dossier: one composed, read-only artist view (bead k9i).

A projection over existing tables — no independent source of truth, no
writes.  One entry (an account, an artist tag, a provider attribution
entity, a resolved identity, a known work, or a free-text name) resolves
through confirmed identity membership into artist clusters; one cluster
composes the dossier, several return the labeled CHOICE list, and none
reports not found.  Every section names the tables it derives from.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from media_catalog.lexical import RUNGS, rung_key

#: Display bound per list-valued section; totals stay exact.
DEFAULT_SECTION_LIMIT = 50

ARTIST_ROLES = ("artist", "author")

_ClusterKey = tuple[Any, ...]

_IDENTITY_SOURCES = [
    "identities",
    "identity_accounts",
    "identity_attribution_entities",
]
_NAME_SOURCES = ["attribution_names", "account_snapshots", "tags"]
_PRESENCE_SOURCES = [
    "attribution_urls",
    "platform_references",
    "accounts",
    "platforms",
]
_WORK_SOURCES = [
    "post_tags",
    "attribution_tag_links",
    "post_participants",
    "posts",
    "works",
    "work_representations",
    "media_occurrences",
]
_RELATED_SOURCES = [
    "pair_labels",
    "post_relations",
    "relationships",
    "post_pool_observations",
]
_CANDIDATE_SOURCES = [
    "attribution_match_candidates",
    "account_match_candidates",
    "match_evidence",
    "relationships",
]
_COVERAGE_SOURCES = [
    "discovery_artist_leads",
    "discovery_lead_promotions",
    "discovery_search_attempts",
    "location_checks",
    "post_revisions",
    "media_occurrence_revisions",
]


def build_artist_dossier(
    database: Any, entry: str, *, limit_per_section: int = DEFAULT_SECTION_LIMIT
) -> dict[str, Any]:
    """Resolve one artist from ``entry`` and compose its dossier.

    Returns ``{"entry", "status", ...}``: ``resolved`` with the composed
    sections, ``ambiguous`` with the labeled choice list, or ``not_found``.
    Read-only: this function issues no INSERT, UPDATE, or DELETE.
    """
    connection = _connection_of(database)
    kind, value = _parse_entry(entry)
    anchors = _entry_anchors(connection, kind, value)
    clusters = _clusters(connection, anchors)
    if not clusters:
        return {"entry": entry, "status": "not_found"}
    if len(clusters) > 1:
        return {
            "entry": entry,
            "status": "ambiguous",
            "choice_count": len(clusters),
            "choices": [_choice(connection, cluster) for cluster in clusters],
        }
    dossier = _compose(database, connection, clusters[0], limit_per_section)
    return {"entry": entry, "status": "resolved", **dossier}


# -- entry parsing and anchor resolution --------------------------------


def _connection_of(database: Any) -> sqlite3.Connection:
    connection = getattr(database, "connection", database)
    if not isinstance(connection, sqlite3.Connection):
        raise TypeError("dossier requires a CatalogDatabase or sqlite3.Connection")
    return connection


def _parse_entry(entry: str) -> tuple[str, str]:
    kind, separator, raw = entry.strip().partition(":")
    if separator and kind in {"account", "attribution", "identity", "tag", "work"}:
        if not raw.isdecimal():
            raise ValueError(f"{kind} entry requires a numeric id: {entry}")
        return kind, raw
    if separator and kind == "name":
        return "name", raw
    if separator:
        raise ValueError(
            "entry must be account:ID, attribution:ID, identity:ID, tag:ID,"
            " work:ID, name:TEXT, or a bare name"
        )
    return "name", entry.strip()


def _entry_anchors(connection: sqlite3.Connection, kind: str, value: str) -> set[tuple[str, int]]:
    if kind == "account":
        return _single_anchor(connection, "accounts", "account_id", int(value), "account")
    if kind == "attribution":
        return _single_anchor(
            connection,
            "attribution_entities",
            "attribution_entity_id",
            int(value),
            "entity",
        )
    if kind == "tag":
        tag_id = int(value)
        if not _exists(connection, "tags", "tag_id", tag_id):
            return set()
        anchors = {
            ("entity", int(row[0]))
            for row in connection.execute(
                "SELECT attribution_entity_id FROM attribution_tag_links WHERE tag_id = ?",
                (tag_id,),
            )
        }
        # An unretained artist still has a dossier: the tag anchors it.
        anchors.add(("tag", tag_id))
        return anchors
    if kind == "identity":
        identity_id = int(value)
        if not _exists(connection, "identities", "identity_id", identity_id):
            return set()
        anchors = {
            ("account", int(row[0]))
            for row in connection.execute(
                "SELECT account_id FROM identity_accounts WHERE identity_id = ?",
                (identity_id,),
            )
        }
        anchors |= {
            ("entity", int(row[0]))
            for row in connection.execute(
                """SELECT attribution_entity_id FROM identity_attribution_entities
                    WHERE identity_id = ?""",
                (identity_id,),
            )
        }
        return anchors
    if kind == "work":
        return _work_anchors(connection, int(value))
    return _name_anchors(connection, value)


def _single_anchor(
    connection: sqlite3.Connection,
    table: str,
    column: str,
    value: int,
    anchor_kind: str,
) -> set[tuple[str, int]]:
    if _exists(connection, table, column, value):
        return {(anchor_kind, value)}
    return set()


def _work_anchors(connection: sqlite3.Connection, work_id: int) -> set[tuple[str, int]]:
    posts = _work_member_posts(connection, work_id)
    if not posts:
        return set()
    marks = ", ".join("?" for _ in posts)
    anchors = {
        ("entity", int(row[0]))
        for row in connection.execute(
            f"""SELECT DISTINCT l.attribution_entity_id
                  FROM post_tags pt
                  JOIN attribution_tag_links l ON l.tag_id = pt.tag_id
                 WHERE pt.post_id IN ({marks})""",
            tuple(posts),
        )
    }
    anchors |= {
        ("account", int(row[0]))
        for row in connection.execute(
            f"""SELECT DISTINCT pp.account_id FROM post_participants pp
                 WHERE pp.post_id IN ({marks}) AND pp.role IN (?, ?)""",
            (*posts, *ARTIST_ROLES),
        )
    }
    # An unretained artist still anchors through its raw artist tags.
    anchors |= {
        ("tag", int(row[0]))
        for row in connection.execute(
            f"""SELECT DISTINCT pt.tag_id
                  FROM post_tags pt JOIN tags t ON t.tag_id = pt.tag_id
                 WHERE pt.post_id IN ({marks}) AND t.category = 'artist'""",
            tuple(posts),
        )
    }
    return anchors


def _work_member_posts(connection: sqlite3.Connection, work_id: int) -> list[int]:
    posts = [
        int(row[0])
        for row in connection.execute(
            "SELECT origin_post_id FROM works WHERE work_id = ?", (work_id,)
        )
    ]
    posts.extend(
        int(row[0])
        for row in connection.execute(
            """SELECT mo.post_id
                 FROM work_representations wr
                 JOIN media_occurrences mo ON mo.media_occurrence_id = wr.media_occurrence_id
                WHERE wr.work_id = ?""",
            (work_id,),
        )
    )
    return sorted(set(posts))


def _name_anchors(connection: sqlite3.Connection, name: str) -> set[tuple[str, int]]:
    """Anchors whose names agree with ``name`` at the strongest rung with
    hits — the measured ladder; weaker rungs never dilute stronger hits, and
    a multi-cluster hit set is the caller's choices response."""
    spellings: list[tuple[tuple[str, int], str]] = [
        (("entity", int(row[0])), str(row[1]))
        for row in connection.execute("SELECT attribution_entity_id, name FROM attribution_names")
    ]
    spellings.extend(
        (("account", int(row[0])), str(row[1] or row[2] or ""))
        for row in connection.execute(
            """SELECT a.account_id, s.handle, s.display_name
                 FROM accounts a JOIN account_snapshots s USING(account_id)"""
        )
    )
    for rung in RUNGS:
        key = rung_key(name, rung)
        hits = {
            anchor for anchor, spelling in spellings if spelling and rung_key(spelling, rung) == key
        }
        if hits:
            return hits
    return set()


def _exists(connection: sqlite3.Connection, table: str, column: str, value: int) -> bool:
    return (
        connection.execute(f"SELECT 1 FROM {table} WHERE {column} = ?", (value,)).fetchone()
        is not None
    )


# -- clustering ----------------------------------------------------------


def _clusters(
    connection: sqlite3.Connection, anchors: set[tuple[str, int]]
) -> list[dict[str, Any]]:
    """Expand anchors through confirmed identity membership into clusters.

    One identity is one cluster (membership is single-parent by schema);
    anchors without identity never merge with each other — no confirmed
    join means no cluster.  Tag anchors attach to the clusters of their
    linked entities, and stand alone when they link to nothing retained.
    """
    identity_by_account = {
        int(row[0]): int(row[1])
        for row in connection.execute("SELECT account_id, identity_id FROM identity_accounts")
    }
    identity_by_entity = {
        int(row[0]): int(row[1])
        for row in connection.execute(
            "SELECT attribution_entity_id, identity_id FROM identity_attribution_entities"
        )
    }
    clusters: dict[_ClusterKey, dict[str, Any]] = {}

    def cluster_for(key: _ClusterKey) -> dict[str, Any]:
        return clusters.setdefault(
            key, {"identity_id": None, "accounts": set(), "entities": set(), "tags": set()}
        )

    for anchor_kind, anchor_id in sorted(anchors):
        if anchor_kind == "tag":
            continue
        if anchor_kind == "account":
            identity = identity_by_account.get(anchor_id)
            key: _ClusterKey = (
                ("identity", identity) if identity else ("solo", "account", anchor_id)
            )
            cluster = cluster_for(key)
            cluster["accounts"].add(anchor_id)
        else:
            identity = identity_by_entity.get(anchor_id)
            key = ("identity", identity) if identity else ("solo", "entity", anchor_id)
            cluster = cluster_for(key)
            cluster["entities"].add(anchor_id)
        if key[0] == "identity":
            # The cluster is the identity's full member set, not just the
            # anchors that reached it.
            identity = int(key[1])
            cluster["accounts"] |= {
                int(row[0])
                for row in connection.execute(
                    "SELECT account_id FROM identity_accounts WHERE identity_id = ?",
                    (identity,),
                )
            }
            cluster["entities"] |= {
                int(row[0])
                for row in connection.execute(
                    """SELECT attribution_entity_id FROM identity_attribution_entities
                        WHERE identity_id = ?""",
                    (identity,),
                )
            }
            cluster["identity_id"] = identity
    for anchor_kind, tag_id in sorted(anchors):
        if anchor_kind != "tag":
            continue
        linked = {
            int(row[0])
            for row in connection.execute(
                "SELECT attribution_entity_id FROM attribution_tag_links WHERE tag_id = ?",
                (tag_id,),
            )
        }
        attached = False
        for cluster in clusters.values():
            if cluster["entities"] & linked:
                cluster["tags"].add(tag_id)
                attached = True
        if not attached:
            cluster_for(("solo", "tag", tag_id))["tags"].add(tag_id)
    return [
        {
            "identity_id": cluster["identity_id"],
            "accounts": cluster["accounts"],
            "entities": cluster["entities"],
            "tags": cluster["tags"],
        }
        for cluster in clusters.values()
    ]


# -- choices -------------------------------------------------------------


def _choice(connection: sqlite3.Connection, cluster: dict[str, Any]) -> dict[str, Any]:
    labels: list[str] = []
    select_with: list[str] = []
    for entity_id in sorted(cluster["entities"]):
        row = connection.execute(
            """SELECT p.platform_key, e.provider_attribution_id,
                      (SELECT n.name FROM attribution_names n
                        WHERE n.attribution_entity_id = e.attribution_entity_id
                          AND n.name_kind = 'primary'
                        ORDER BY n.observed_at DESC, n.attribution_name_id DESC LIMIT 1)
                      AS primary_name
                 FROM attribution_entities e JOIN platforms p USING(platform_id)
                WHERE e.attribution_entity_id = ?""",
            (entity_id,),
        ).fetchone()
        if row is not None:
            labels.append(
                f"{row['primary_name'] or row['provider_attribution_id']}"
                f" ({row['platform_key']} {row['provider_attribution_id']})"
            )
        select_with.append(f"attribution:{entity_id}")
    for account_id in sorted(cluster["accounts"]):
        row = connection.execute(
            """SELECT p.platform_key, a.native_account_id,
                      (SELECT s.handle FROM account_snapshots s
                        WHERE s.account_id = a.account_id
                        ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1)
                      AS handle
                 FROM accounts a JOIN platforms p USING(platform_id)
                WHERE a.account_id = ?""",
            (account_id,),
        ).fetchone()
        if row is not None:
            labels.append(
                f"{row['handle'] or row['native_account_id']}"
                f" ({row['platform_key']} account {row['native_account_id']})"
            )
        select_with.append(f"account:{account_id}")
    for tag_id in sorted(cluster["tags"]):
        row = connection.execute("SELECT name FROM tags WHERE tag_id = ?", (tag_id,)).fetchone()
        if row is not None:
            labels.append(f"tag {row['name']}")
        select_with.append(f"tag:{tag_id}")
    if cluster["identity_id"] is not None:
        select_with.insert(0, f"identity:{cluster['identity_id']}")
    return {
        "label": "; ".join(labels) or "unnamed artist",
        "identity_id": cluster["identity_id"],
        "account_ids": sorted(cluster["accounts"]),
        "attribution_entity_ids": sorted(cluster["entities"]),
        "tag_ids": sorted(cluster["tags"]),
        "select_with": select_with,
    }


# -- composition ---------------------------------------------------------


def _compose(
    database: Any,
    connection: sqlite3.Connection,
    cluster: dict[str, Any],
    limit: int,
) -> dict[str, Any]:
    """Assemble every section for one resolved cluster.  Scratch data lives
    in the connection's TEMP space; no catalog row is ever written."""
    entity_ids = sorted(cluster["entities"])
    account_ids = sorted(cluster["accounts"])
    tag_ids = sorted(cluster["tags"])
    _load_scratch(connection, entity_ids, account_ids, tag_ids)
    return {
        "identity": _identity_section(connection, cluster),
        "names": _names_section(connection, entity_ids, account_ids, tag_ids, limit),
        "entities": _entities_section(connection, entity_ids, limit),
        "accounts": _accounts_section(connection, account_ids, limit),
        "presences": _presences_section(connection, entity_ids, account_ids, limit),
        "works": _works_section(connection, limit),
        "related_works": _related_works_section(connection, limit),
        "candidates": _candidates_section(connection, entity_ids, account_ids, limit),
        "expansion": _expansion_section(database, cluster, limit),
        "coverage": _coverage_section(connection, entity_ids, account_ids, tag_ids, limit),
    }


def _load_scratch(
    connection: sqlite3.Connection,
    entity_ids: list[int],
    account_ids: list[int],
    tag_ids: list[int],
) -> None:
    """TEMP scratch tables for the artist's posts and works (connection-local;
    never catalog rows), so downstream sections stay single bounded queries.

    The scratch writes open an implicit sqlite3 transaction; it is committed
    here unless the caller owns one — otherwise a scratch load would leak an
    open transaction onto the shared connection and the NEXT reviewed
    decision would fail the nested-transaction guard (live bug from the
    operator's review pass: every confirm after visiting the dossier)."""
    caller_owned = connection.in_transaction
    connection.execute(
        "CREATE TEMP TABLE IF NOT EXISTS _dossier_posts (post_id INTEGER PRIMARY KEY)"
    )
    connection.execute("DELETE FROM _dossier_posts")
    if entity_ids:
        connection.execute(
            f"""INSERT OR IGNORE INTO _dossier_posts
                SELECT DISTINCT pt.post_id
                  FROM post_tags pt
                  JOIN attribution_tag_links l ON l.tag_id = pt.tag_id
                 WHERE l.attribution_entity_id IN ({_marks(entity_ids)})""",
            tuple(entity_ids),
        )
    if tag_ids:
        connection.execute(
            f"""INSERT OR IGNORE INTO _dossier_posts
                SELECT DISTINCT pt.post_id FROM post_tags pt
                 WHERE pt.tag_id IN ({_marks(tag_ids)})""",
            tuple(tag_ids),
        )
    if account_ids:
        connection.execute(
            f"""INSERT OR IGNORE INTO _dossier_posts
                SELECT DISTINCT pp.post_id FROM post_participants pp
                WHERE pp.account_id IN ({_marks(account_ids)})
                  AND pp.role IN ('artist', 'author')""",
            tuple(account_ids),
        )
    connection.execute(
        "CREATE TEMP TABLE IF NOT EXISTS _dossier_works (work_id INTEGER PRIMARY KEY)"
    )
    connection.execute("DELETE FROM _dossier_works")
    connection.execute(
        """INSERT OR IGNORE INTO _dossier_works
           SELECT w.work_id FROM works w JOIN _dossier_posts p ON p.post_id = w.origin_post_id"""
    )
    connection.execute(
        """INSERT OR IGNORE INTO _dossier_works
           SELECT wr.work_id
             FROM work_representations wr
             JOIN media_occurrences mo ON mo.media_occurrence_id = wr.media_occurrence_id
             JOIN _dossier_posts p ON p.post_id = mo.post_id"""
    )
    if not caller_owned:
        connection.commit()


def _marks(ids: list[int]) -> str:
    return ", ".join("?" for _ in ids) or "NULL"


def _bounded(rows: list[Any], limit: int) -> dict[str, Any]:
    return {"total": len(rows), "shown": rows[:limit]}


def _identity_section(connection: sqlite3.Connection, cluster: dict[str, Any]) -> dict:
    identity_id = cluster["identity_id"]
    section: dict[str, Any] = {"identity_id": identity_id, "sources": _IDENTITY_SOURCES}
    if identity_id is None:
        section["accounts"] = []
        section["attribution_entities"] = []
        return section
    created = connection.execute(
        "SELECT created_at FROM identities WHERE identity_id = ?", (identity_id,)
    ).fetchone()
    section["created_at"] = str(created[0]) if created else None
    section["accounts"] = [
        {
            "account_id": int(row["account_id"]),
            "platform": str(row["platform_key"]),
            "native_account_id": str(row["native_account_id"]),
            "joined_by_candidate": int(row["account_candidate_id"])
            if row["account_candidate_id"] is not None
            else None,
            "joined_by_decision": int(row["decision_id"])
            if row["decision_id"] is not None
            else None,
            "added_at": str(row["added_at"]),
        }
        for row in connection.execute(
            """SELECT ia.account_id, p.platform_key, a.native_account_id,
                      ia.account_candidate_id, ia.decision_id, ia.added_at
                 FROM identity_accounts ia
                 JOIN accounts a USING(account_id)
                 JOIN platforms p USING(platform_id)
                WHERE ia.identity_id = ? ORDER BY ia.account_id""",
            (identity_id,),
        )
    ]
    section["attribution_entities"] = [
        {
            "attribution_entity_id": int(row["attribution_entity_id"]),
            "platform": str(row["platform_key"]),
            "provider_attribution_id": str(row["provider_attribution_id"]),
            "joined_by_candidate": int(row["attribution_candidate_id"])
            if row["attribution_candidate_id"] is not None
            else None,
            "joined_by_decision": int(row["decision_id"])
            if row["decision_id"] is not None
            else None,
            "added_at": str(row["added_at"]),
        }
        for row in connection.execute(
            """SELECT ie.attribution_entity_id, p.platform_key,
                      e.provider_attribution_id, ie.attribution_candidate_id,
                      ie.decision_id, ie.added_at
                 FROM identity_attribution_entities ie
                 JOIN attribution_entities e USING(attribution_entity_id)
                 JOIN platforms p USING(platform_id)
                WHERE ie.identity_id = ? ORDER BY ie.attribution_entity_id""",
            (identity_id,),
        )
    ]
    return section


def _names_section(
    connection: sqlite3.Connection,
    entity_ids: list[int],
    account_ids: list[int],
    tag_ids: list[int],
    limit: int,
) -> dict:
    entity_names = (
        [
            {
                "name": str(row["name"]),
                "kind": str(row["name_kind"]),
                "observed_at": str(row["observed_at"]),
                "attribution_entity_id": int(row["attribution_entity_id"]),
            }
            for row in connection.execute(
                f"""SELECT n.name, n.name_kind, n.observed_at, n.attribution_entity_id
                  FROM attribution_names n
                 WHERE n.attribution_entity_id IN ({_marks(entity_ids)})
                 ORDER BY n.attribution_name_id""",
                tuple(entity_ids),
            )
        ]
        if entity_ids
        else []
    )
    account_names = (
        [
            {
                "handle": str(row["handle"]) if row["handle"] is not None else None,
                "display_name": str(row["display_name"])
                if row["display_name"] is not None
                else None,
                "observed_at": str(row["observed_at"]),
                "account_id": int(row["account_id"]),
            }
            for row in connection.execute(
                f"""SELECT s.handle, s.display_name, s.observed_at, s.account_id
                  FROM account_snapshots s
                 WHERE s.account_id IN ({_marks(account_ids)})
                 ORDER BY s.account_id, s.observed_at""",
                tuple(account_ids),
            )
        ]
        if account_ids
        else []
    )
    tag_names = (
        [
            {
                "name": str(row["name"]),
                "tag_id": int(row["tag_id"]),
            }
            for row in connection.execute(
                f"SELECT name, tag_id FROM tags WHERE tag_id IN ({_marks(tag_ids)})",
                tuple(tag_ids),
            )
        ]
        if tag_ids
        else []
    )
    return {
        "entity_names": _bounded(entity_names, limit),
        "account_names": _bounded(account_names, limit),
        "tag_names": _bounded(tag_names, limit),
        "sources": _NAME_SOURCES,
    }


def _entities_section(connection: sqlite3.Connection, entity_ids: list[int], limit: int) -> dict:
    rows = (
        [
            {
                "attribution_entity_id": int(row["attribution_entity_id"]),
                "platform": str(row["platform_key"]),
                "provider_attribution_id": str(row["provider_attribution_id"]),
                "availability": str(row["availability"]),
                "first_seen_at": str(row["first_seen_at"]),
                "last_seen_at": str(row["last_seen_at"]),
            }
            for row in connection.execute(
                f"""SELECT e.attribution_entity_id, p.platform_key,
                       e.provider_attribution_id, e.availability,
                       e.first_seen_at, e.last_seen_at
                  FROM attribution_entities e JOIN platforms p USING(platform_id)
                 WHERE e.attribution_entity_id IN ({_marks(entity_ids)})
                 ORDER BY e.attribution_entity_id""",
                tuple(entity_ids),
            )
        ]
        if entity_ids
        else []
    )
    return {**_bounded(rows, limit), "sources": ["attribution_entities", "platforms"]}


def _accounts_section(connection: sqlite3.Connection, account_ids: list[int], limit: int) -> dict:
    rows = (
        [
            {
                "account_id": int(row["account_id"]),
                "platform": str(row["platform_key"]),
                "native_account_id": str(row["native_account_id"]),
                "availability": str(row["availability"]),
            }
            for row in connection.execute(
                f"""SELECT a.account_id, p.platform_key, a.native_account_id,
                       a.availability
                  FROM accounts a JOIN platforms p USING(platform_id)
                 WHERE a.account_id IN ({_marks(account_ids)})
                 ORDER BY a.account_id""",
                tuple(account_ids),
            )
        ]
        if account_ids
        else []
    )
    return {"accounts": _bounded(rows, limit), "sources": ["accounts", "platforms"]}


def _presences_section(
    connection: sqlite3.Connection,
    entity_ids: list[int],
    account_ids: list[int],
    limit: int,
) -> dict:
    urls = (
        [
            {
                "url": str(row["url"]),
                "url_kind": str(row["url_kind"]) if row["url_kind"] is not None else None,
                "observed_at": str(row["observed_at"]),
                "attribution_entity_id": int(row["attribution_entity_id"]),
            }
            for row in connection.execute(
                f"""SELECT u.url, u.url_kind, u.observed_at, u.attribution_entity_id
                  FROM attribution_urls u
                 WHERE u.attribution_entity_id IN ({_marks(entity_ids)})
                 ORDER BY u.attribution_url_id""",
                tuple(entity_ids),
            )
        ]
        if entity_ids
        else []
    )
    references = (
        [
            {
                "canonical_target_url": str(row["canonical_target_url"]),
                "identifier_kind": str(row["identifier_kind"]),
                "recognizer": str(row["recognizer_name"]),
                "platform": str(row["platform_key"]),
                "attribution_entity_id": int(row["attribution_entity_id"]),
            }
            for row in connection.execute(
                f"""SELECT r.canonical_target_url, r.identifier_kind, r.recognizer_name,
                       p.platform_key, e.attribution_entity_id
                  FROM attribution_entities e
                  JOIN platforms p ON p.platform_id = e.platform_id
                  JOIN platform_references r
                    ON r.platform_id = e.platform_id
                   AND r.native_identifier = e.provider_attribution_id
                 WHERE e.attribution_entity_id IN ({_marks(entity_ids)})
                   AND r.object_kind = 'artist'
                 ORDER BY e.attribution_entity_id, r.platform_reference_id""",
                tuple(entity_ids),
            )
        ]
        if entity_ids
        else []
    )
    accounts = (
        [
            {
                "account_id": int(row["account_id"]),
                "platform": str(row["platform_key"]),
                "native_account_id": str(row["native_account_id"]),
            }
            for row in connection.execute(
                f"""SELECT a.account_id, p.platform_key, a.native_account_id
                  FROM accounts a JOIN platforms p USING(platform_id)
                 WHERE a.account_id IN ({_marks(account_ids)})
                 ORDER BY a.account_id""",
                tuple(account_ids),
            )
        ]
        if account_ids
        else []
    )
    return {
        "artist_record_urls": _bounded(urls, limit),
        "provider_references": _bounded(references, limit),
        "account_presences": _bounded(accounts, limit),
        "sources": _PRESENCE_SOURCES,
    }


def _works_section(connection: sqlite3.Connection, limit: int) -> dict:
    posts = [
        {
            "post_id": int(row["post_id"]),
            "platform": str(row["platform_key"]),
            "native_post_id": str(row["native_post_id"]),
            "availability": str(row["availability"]),
        }
        for row in connection.execute(
            """SELECT p.post_id, x.platform_key, p.native_post_id, p.availability
                 FROM _dossier_posts d JOIN posts p USING(post_id)
                 JOIN platforms x ON x.platform_id = p.platform_id
                ORDER BY p.post_id"""
        )
    ]
    works = [
        {
            "work_id": int(row["work_id"]),
            "work_kind": str(row["work_kind"]),
        }
        for row in connection.execute(
            """SELECT w.work_id, w.work_kind
                 FROM _dossier_works d JOIN works w USING(work_id)
                ORDER BY w.work_id"""
        )
    ]
    return {
        "attributed_posts": _bounded(posts, limit),
        "works": _bounded(works, limit),
        "sources": _WORK_SOURCES,
    }


def _related_works_section(connection: sqlite3.Connection, limit: int) -> dict:
    labeled_pairs = [
        {
            "post_a_id": int(row["post_a_id"]),
            "post_b_id": int(row["post_b_id"]),
            "queue_signal": str(row["queue_signal"]),
            "verdict": str(row["verdict"]),
        }
        for row in connection.execute(
            """SELECT pl.post_a_id, pl.post_b_id, pl.queue_signal, pl.verdict
                 FROM pair_labels pl
                 JOIN _dossier_posts d
                   ON d.post_id IN (pl.post_a_id, pl.post_b_id)
                ORDER BY pl.pair_label_id"""
        )
    ]
    labeled_pairs = _dedupe_pairs(labeled_pairs)
    parent_relations = [
        {
            "source_post_id": int(row["source_post_id"]),
            "target_post_id": int(row["target_post_id"]),
            "relation_type": str(row["relation_type"]),
        }
        for row in connection.execute(
            """SELECT pr.source_post_id, pr.target_post_id, pr.relation_type
                 FROM post_relations pr
                WHERE EXISTS (
                    SELECT 1 FROM _dossier_posts d
                     WHERE d.post_id IN (pr.source_post_id, pr.target_post_id)
                )
                ORDER BY pr.relation_type, pr.source_post_id, pr.target_post_id"""
        )
    ]
    occurrence_ids = [
        int(r[0])
        for r in connection.execute(
            """SELECT mo.media_occurrence_id
                 FROM media_occurrences mo
                 JOIN _dossier_posts d ON d.post_id = mo.post_id"""
        )
    ]
    caller_owned = connection.in_transaction
    connection.execute("DROP TABLE IF EXISTS _dossier_occurrences")
    connection.execute(
        "CREATE TEMP TABLE _dossier_occurrences (media_occurrence_id INTEGER PRIMARY KEY)"
    )
    if occurrence_ids:
        connection.executemany(
            "INSERT OR IGNORE INTO _dossier_occurrences (media_occurrence_id) VALUES (?)",
            [(oid,) for oid in occurrence_ids],
        )
    if not caller_owned and connection.in_transaction:
        connection.commit()
    work_relationships = [
        {
            "relationship_id": int(row["relationship_id"]),
            "relation_kind": str(row["relation_kind"]),
            "epistemic_status": str(row["epistemic_status"]),
            "review_state": str(row["review_state"]),
            "subject_kind": str(row["subject_kind"]),
            "subject_id": int(row["subject_id"]),
            "target_kind": str(row["target_kind"]),
            "target_id": int(row["target_id"]),
        }
        for row in connection.execute(
            """SELECT r.relationship_id, r.relation_kind, r.epistemic_status,
                      r.review_state, r.subject_kind, r.subject_id,
                      r.target_kind, r.target_id
                 FROM relationships r
                WHERE r.relation_kind IN (
                          'same_work', 'variant_of', 'same_bytes',
                          'derived_from', 'reposted_from', 'parent_of',
                          'thumbnail_of', 'page_of'
                      )
                  AND (
                      (r.subject_kind = 'work'
                       AND r.subject_id IN (SELECT work_id FROM _dossier_works))
                   OR (r.target_kind = 'work'
                       AND r.target_id IN (SELECT work_id FROM _dossier_works))
                   OR (r.subject_kind = 'post'
                       AND r.subject_id IN (SELECT post_id FROM _dossier_posts))
                   OR (r.target_kind = 'post'
                       AND r.target_id IN (SELECT post_id FROM _dossier_posts))
                   OR (r.subject_kind = 'media_occurrence'
                       AND r.subject_id IN (
                           SELECT media_occurrence_id FROM _dossier_occurrences
                       ))
                   OR (r.target_kind = 'media_occurrence'
                       AND r.target_id IN (
                           SELECT media_occurrence_id FROM _dossier_occurrences
                       )))
                ORDER BY r.relationship_id"""
        )
    ]
    pools = [
        {
            "pool_native_id": str(row["pool_native_id"]),
            "post_id": int(row["post_id"]),
            "platform": str(row["platform"]),
            "observed_at": str(row["observed_at"]),
            "raw_observation_id": (
                int(row["raw_observation_id"]) if row["raw_observation_id"] is not None else None
            ),
            "member_count": int(row["member_count"]) if row["member_count"] is not None else None,
            "position": int(row["position"]) if row["position"] is not None else None,
        }
        for row in connection.execute(
            """SELECT o.pool_native_id, o.post_id, pl.platform_key AS platform,
                      o.observed_at, o.raw_observation_id,
                      CASE WHEN po.pool_observation_id IS NULL THEN NULL
                           ELSE (SELECT COUNT(*) FROM pool_member_observations m
                                  WHERE m.pool_observation_id = po.pool_observation_id)
                      END AS member_count,
                      pmo.position
                 FROM post_pool_observations o
                 JOIN _dossier_posts d ON d.post_id = o.post_id
                 JOIN posts p ON p.post_id = o.post_id
                 JOIN platforms pl ON pl.platform_id = p.platform_id
            LEFT JOIN pool_observations po
                   ON po.pool_observation_id = (
                       SELECT MAX(po2.pool_observation_id) FROM pool_observations po2
                        WHERE po2.platform_id = p.platform_id
                          AND po2.pool_native_id = o.pool_native_id
                   )
            LEFT JOIN pool_member_observations pmo
                   ON pmo.pool_observation_id = po.pool_observation_id
                  AND pmo.post_native_id = p.native_post_id
                ORDER BY o.pool_native_id, o.post_id"""
        )
    ]
    return {
        "labeled_pairs": _bounded(labeled_pairs, limit),
        "parent_relations": _bounded(parent_relations, limit),
        "work_relationships": _bounded(work_relationships, limit),
        "pools": _bounded(pools, limit),
        "sources": _RELATED_SOURCES,
    }


def _dedupe_pairs(pairs: list[dict]) -> list[dict]:
    seen: set[tuple[int, int, str]] = set()
    unique: list[dict] = []
    for pair in pairs:
        key = (
            min(pair["post_a_id"], pair["post_b_id"]),
            max(pair["post_a_id"], pair["post_b_id"]),
            pair["queue_signal"],
        )
        if key not in seen:
            seen.add(key)
            unique.append(pair)
    return unique


def _candidates_section(
    connection: sqlite3.Connection,
    entity_ids: list[int],
    account_ids: list[int],
    limit: int,
) -> dict:
    attribution = (
        [
            {
                "match_ref": f"attribution:{int(row['attribution_candidate_id'])}",
                "relation_kind": str(row["relation_kind"]),
                "state": str(row["current_state"]),
                "score": int(row["score"]),
                "subject_attribution_id": int(row["subject_attribution_id"]),
                "target_attribution_id": int(row["target_attribution_id"])
                if row["target_attribution_id"] is not None
                else None,
                "target_account_id": int(row["target_account_id"])
                if row["target_account_id"] is not None
                else None,
                "evidence_kinds": sorted(
                    kind
                    for kind in (row["evidence_kinds"].split(",") if row["evidence_kinds"] else [])
                    if kind
                ),
            }
            for row in connection.execute(
                f"""SELECT c.attribution_candidate_id, c.relation_kind, c.current_state,
                       c.score, c.subject_attribution_id, c.target_attribution_id,
                       c.target_account_id,
                       (SELECT GROUP_CONCAT(DISTINCT e.evidence_kind)
                          FROM attribution_candidate_evidence ce
                          JOIN match_evidence e USING(evidence_id)
                         WHERE ce.attribution_candidate_id = c.attribution_candidate_id)
                      AS evidence_kinds
                  FROM attribution_match_candidates c
                 WHERE c.subject_attribution_id IN ({_marks(entity_ids)})
                    OR c.target_attribution_id IN ({_marks(entity_ids)})
                    OR c.target_account_id IN ({_marks(account_ids)})
                 ORDER BY c.attribution_candidate_id""",
                (*entity_ids, *entity_ids, *account_ids),
            )
        ]
        if entity_ids or account_ids
        else []
    )
    account = (
        [
            {
                "match_ref": f"account:{int(row['account_candidate_id'])}",
                "relation_kind": str(row["relation_kind"]),
                "state": str(row["current_state"]),
                "score": int(row["score"]),
            }
            for row in connection.execute(
                f"""SELECT c.account_candidate_id, c.relation_kind, c.current_state, c.score
                  FROM account_match_candidates c
                 WHERE c.subject_account_id IN ({_marks(account_ids)})
                    OR c.target_account_id IN ({_marks(account_ids)})
                 ORDER BY c.account_candidate_id""",
                (*account_ids, *account_ids),
            )
        ]
        if account_ids
        else []
    )
    disagreements = _disagreements(connection, entity_ids, limit)
    return {
        "attribution_candidates": _bounded(attribution, limit),
        "account_candidates": _bounded(account, limit),
        "disagreements": disagreements,
        "sources": _CANDIDATE_SOURCES,
    }


def _disagreements(
    connection: sqlite3.Connection, entity_ids: list[int], limit: int
) -> dict[str, Any]:
    """Retained reposted_from/same_work relationships among the artist's
    attributed posts whose other end CARRIES attribution outside the
    artist's confirmed set (the attribution-disagreements rule, scoped to
    this artist; a far end without attribution is a gap, not a
    disagreement)."""
    artist_posts = {int(row[0]) for row in connection.execute("SELECT post_id FROM _dossier_posts")}
    cluster = set(entity_ids)
    rows: list[dict[str, Any]] = []
    for row in connection.execute(
        """SELECT r.relationship_id, r.relation_kind, r.epistemic_status,
                  r.review_state,
                  CASE WHEN r.subject_kind = 'work' THEN sw.origin_post_id
                       ELSE r.subject_id END AS subject_post_id,
                  CASE WHEN r.target_kind = 'work' THEN tw.origin_post_id
                       ELSE r.target_id END AS target_post_id
             FROM relationships r
        LEFT JOIN works sw ON r.subject_kind = 'work' AND sw.work_id = r.subject_id
        LEFT JOIN works tw ON r.target_kind = 'work' AND tw.work_id = r.target_id
            WHERE r.review_state != 'rejected'
              AND (
                  (r.relation_kind = 'reposted_from'
                   AND r.subject_kind = 'post' AND r.target_kind = 'post'
                   AND (r.subject_id IN (SELECT post_id FROM _dossier_posts)
                     OR r.target_id IN (SELECT post_id FROM _dossier_posts)))
               OR (r.relation_kind = 'same_work'
                   AND r.subject_kind = 'work' AND r.target_kind = 'work'
                   AND (r.subject_id IN (SELECT work_id FROM _dossier_works)
                     OR r.target_id IN (SELECT work_id FROM _dossier_works)))
              )
            ORDER BY r.relationship_id"""
    ):
        if row["subject_post_id"] is None or row["target_post_id"] is None:
            continue
        subject_id, target_id = int(row["subject_post_id"]), int(row["target_post_id"])
        directions = (
            [(subject_id, target_id), (target_id, subject_id)]
            if subject_id in artist_posts and target_id in artist_posts
            else [
                (subject_id, target_id) if subject_id in artist_posts else (target_id, subject_id)
            ]
        )
        for this_post, other_post in directions:
            other_entities = {
                int(link[0])
                for link in connection.execute(
                    """SELECT DISTINCT l.attribution_entity_id
                         FROM post_tags pt
                         JOIN attribution_tag_links l ON l.tag_id = pt.tag_id
                        WHERE pt.post_id = ?""",
                    (other_post,),
                )
            }
            if other_entities and not (other_entities & cluster):
                rows.append(
                    {
                        "relationship_id": int(row["relationship_id"]),
                        "relation_kind": str(row["relation_kind"]),
                        "epistemic_status": str(row["epistemic_status"]),
                        "review_state": str(row["review_state"]),
                        "this_end_post_id": this_post,
                        "other_end_post_id": other_post,
                        "other_end_attribution": sorted(other_entities),
                    }
                )
    return {
        **_bounded(rows, limit),
        "sources": ["relationships", "post_tags", "attribution_tag_links"],
    }


def _expansion_section(database: Any, cluster: dict[str, Any], limit: int) -> dict:
    """Expansion eligibility per member anchor through the existing offline
    planner (network_requested stays false).  Planning snapshots the
    catalog, so a raw connection reports the limitation per seed."""
    from pathlib import Path

    from media_catalog.database import CatalogDatabase
    from media_catalog.library.planning import plan_library_expansion

    plans: list[dict[str, Any]] = []
    seeds = [f"attribution:{eid}" for eid in sorted(cluster["entities"])]
    seeds += [f"account:{aid}" for aid in sorted(cluster["accounts"])]
    for seed in seeds:
        if not isinstance(database, CatalogDatabase | Path | str):
            plans.append({"seed": seed, "error": "expansion planning requires a CatalogDatabase"})
            continue
        try:
            plan = plan_library_expansion(database, seed).as_dict()
        except (ValueError, sqlite3.Error, MemoryError) as error:
            plans.append({"seed": seed, "error": str(error)})
            continue
        plans.append(
            {
                "seed": seed,
                "choice_count": plan["choice_count"],
                "selected": plan["selected"],
                "executable": plan["executable"],
                "estimate": plan["estimate"],
            }
        )
    return {
        "plans": _bounded(plans, limit),
        "sources": ["library expansion plans (offline, network_requested=false)"],
    }


def _coverage_section(
    connection: sqlite3.Connection,
    entity_ids: list[int],
    account_ids: list[int],
    tag_ids: list[int],
    limit: int,
) -> dict:
    """Coverage: index leads matching the artist's names (entity names and
    raw tag spellings alike — an unretained artist's leads are precisely its
    remaining gaps), per-member search attempts, and the unprobed lists."""
    names = (
        {
            str(row[0]).casefold()
            for row in connection.execute(
                "SELECT name FROM attribution_names"
                f" WHERE attribution_entity_id IN ({_marks(entity_ids)})",
                tuple(entity_ids),
            )
        }
        if entity_ids
        else set()
    )
    names |= (
        {
            str(row[0]).casefold()
            for row in connection.execute(
                f"SELECT name FROM tags WHERE tag_id IN ({_marks(tag_ids)})",
                tuple(tag_ids),
            )
        }
        if tag_ids
        else set()
    )
    leads = (
        [
            {
                "provider": str(row["provider"]),
                "artist_native_id": str(row["artist_native_id"]),
                "artist_name": str(row["artist_name"]),
                "matched_url": str(row["matched_url"]),
                "snapshot_revision": str(row["snapshot_revision"]),
                "promotion_status": str(row["status"]) if row["status"] else None,
            }
            for row in connection.execute(
                """SELECT l.provider, l.artist_native_id, l.artist_name,
                      l.matched_url, l.snapshot_revision, p.status
                 FROM discovery_artist_leads l
                 LEFT JOIN discovery_lead_promotions p
                   ON p.discovery_artist_lead_id = l.discovery_artist_lead_id
                ORDER BY l.discovery_artist_lead_id"""
            )
            if str(row["artist_name"]).casefold() in names
        ]
        if names
        else []
    )
    attempts = (
        [
            {
                "account_id": int(row["subject_account_id"]),
                "source": str(row["source"]),
                "method": str(row["method"]),
                "status": str(row["status"]),
                "outcome": str(row["outcome"]) if row["outcome"] is not None else None,
                "finished_at": str(row["finished_at"]) if row["finished_at"] is not None else None,
            }
            for row in connection.execute(
                f"""SELECT a.subject_account_id, a.source, a.method, a.status,
                           a.outcome, a.finished_at
                      FROM discovery_search_attempts a
                     WHERE a.subject_account_id IN ({_marks(account_ids)})
                       AND a.discovery_search_attempt_id IN (
                           SELECT MAX(latest.discovery_search_attempt_id)
                             FROM discovery_search_attempts latest
                            WHERE latest.subject_account_id = a.subject_account_id
                              AND latest.source = a.source
                              AND latest.method = a.method)
                     ORDER BY a.subject_account_id, a.source, a.method""",
                tuple(account_ids),
            )
        ]
        if account_ids
        else []
    )
    attempted_accounts = {attempt["account_id"] for attempt in attempts}
    promoted_entities = {
        int(row[0])
        for row in connection.execute(
            "SELECT DISTINCT attribution_entity_id FROM discovery_lead_promotions"
            " WHERE status = 'promoted'"
        )
    }
    unprobed_accounts = [aid for aid in account_ids if aid not in attempted_accounts]
    unretained_entities = [eid for eid in entity_ids if eid not in promoted_entities]
    # Drive from the small TEMP tables with CROSS JOIN so SQLite uses indexes
    # instead of scanning location_checks / *_revisions at live catalog scale.
    total_loc_checks = int(
        connection.execute(
            """SELECT COUNT(*) FROM _dossier_occurrences do
               CROSS JOIN location_checks lc ON lc.media_occurrence_id = do.media_occurrence_id"""
        ).fetchone()[0]
    )
    latest_pickup = connection.execute(
        """WITH ranked AS (
               SELECT lc.status,
                      ROW_NUMBER() OVER (
                          PARTITION BY lc.media_occurrence_id, lc.locator
                          ORDER BY lc.checked_at DESC, lc.location_check_id DESC
                      ) AS rn
                 FROM _dossier_occurrences do
                 CROSS JOIN location_checks lc
                   ON lc.media_occurrence_id = do.media_occurrence_id
                WHERE lc.location_kind = 'local_pickup'
           )
           SELECT SUM(CASE WHEN status = 'present' THEN 1 ELSE 0 END) AS local_present,
                  SUM(CASE WHEN status = 'missing' THEN 1 ELSE 0 END) AS local_missing,
                  SUM(CASE WHEN status = 'hash_mismatch' THEN 1 ELSE 0 END) AS local_mismatch
             FROM ranked
            WHERE rn = 1"""
    ).fetchone()
    post_rev_count = int(
        connection.execute(
            """SELECT COUNT(*) FROM _dossier_posts dp
               CROSS JOIN post_revisions pr ON pr.post_id = dp.post_id"""
        ).fetchone()[0]
    )
    occ_rev_count = int(
        connection.execute(
            """SELECT COUNT(*) FROM _dossier_occurrences do
               CROSS JOIN media_occurrence_revisions mor
                 ON mor.media_occurrence_id = do.media_occurrence_id"""
        ).fetchone()[0]
    )
    hash_changed_occs = int(
        connection.execute(
            """SELECT COUNT(*) FROM (
                   SELECT mor.media_occurrence_id
                     FROM _dossier_occurrences do
                     CROSS JOIN media_occurrence_revisions mor
                       ON mor.media_occurrence_id = do.media_occurrence_id
                    WHERE mor.declared_md5 IS NOT NULL OR mor.declared_sha256 IS NOT NULL
                    GROUP BY mor.media_occurrence_id
                   HAVING COUNT(DISTINCT CASE WHEN mor.declared_md5 IS NOT NULL
                                              THEN LOWER(mor.declared_md5) END) > 1
                       OR COUNT(DISTINCT CASE WHEN mor.declared_sha256 IS NOT NULL
                                              THEN LOWER(mor.declared_sha256) END) > 1
               )"""
        ).fetchone()[0]
    )
    return {
        "artist_leads": _bounded(leads, limit),
        "search_attempts": _bounded(attempts, limit),
        "unprobed_accounts": _bounded(unprobed_accounts, limit),
        "unretained_entities": _bounded(unretained_entities, limit),
        "locations_and_revisions": {
            "location_checks": total_loc_checks,
            "local_pickup_present": int(latest_pickup["local_present"] or 0),
            "local_pickup_missing": int(latest_pickup["local_missing"] or 0),
            "local_pickup_hash_mismatch": int(latest_pickup["local_mismatch"] or 0),
            "post_revisions": post_rev_count,
            "media_occurrence_revisions": occ_rev_count,
            "declared_hash_changed_occurrences": hash_changed_occs,
        },
        "sources": _COVERAGE_SOURCES,
    }
