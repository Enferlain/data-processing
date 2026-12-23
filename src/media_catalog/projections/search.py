"""Read-only catalog search across posts, author snapshots, attribution names, and tags.

Uses populated FTS5 virtual tables (``post_search``, ``attribution_search``,
``tag_search``) directly with zero writes and never triggers a full rebuild.
A lane uses FTS5 only when ``search_index_state`` marks it complete (set on
empty catalog init or after a full ``rebuild_search_index()``); otherwise it
falls back cleanly to escaped ``LIKE`` queries so upgraded catalogs never
silently hide pre-upgrade rows.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from media_catalog.persistence.reads import DatabaseSource, read_connection

DEFAULT_SEARCH_LIMIT = 50
MAX_SEARCH_LIMIT = 200
_MAX_LINKED_TAGS = 500


def _escape_like(query: str) -> str:
    return "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _fts_phrase(query: str) -> str:
    return '"' + query.replace('"', '""') + '"'


def _fts_table_ready(connection: sqlite3.Connection, table: str) -> bool:
    has_state = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'search_index_state'"
    ).fetchone()
    if has_state is None:
        return False
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    if exists is None:
        return False
    return (
        connection.execute(
            "SELECT 1 FROM search_index_state WHERE index_name = ?",
            (table,),
        ).fetchone()
        is not None
    )


def _matching_attributions(
    connection: sqlite3.Connection,
    query: str,
    *,
    use_fts: bool,
    limit: int,
) -> list[dict[str, Any]]:
    if use_fts:
        rows = connection.execute(
            """SELECT ae.attribution_entity_id, pl.platform_key AS platform,
                      ae.provider_attribution_id, ae.availability,
                      an.name AS matched_name, an.name_kind AS matched_name_kind,
                      iae.identity_id
                 FROM (
                     SELECT an_inner.attribution_entity_id,
                            MIN(an_inner.attribution_name_id) AS first_name_id
                       FROM attribution_search s
                       JOIN attribution_names an_inner ON an_inner.attribution_name_id = s.rowid
                      WHERE attribution_search MATCH ?
                      GROUP BY an_inner.attribution_entity_id
                      ORDER BY an_inner.attribution_entity_id
                      LIMIT ?
                 ) matched
                 JOIN attribution_names an ON an.attribution_name_id = matched.first_name_id
                 JOIN attribution_entities ae
                   ON ae.attribution_entity_id = matched.attribution_entity_id
                 JOIN platforms pl ON pl.platform_id = ae.platform_id
            LEFT JOIN identity_attribution_entities iae
                   ON iae.attribution_entity_id = ae.attribution_entity_id
                ORDER BY ae.attribution_entity_id""",
            (_fts_phrase(query), limit),
        ).fetchall()
    else:
        rows = connection.execute(
            """SELECT ae.attribution_entity_id, pl.platform_key AS platform,
                      ae.provider_attribution_id, ae.availability,
                      an.name AS matched_name, an.name_kind AS matched_name_kind,
                      iae.identity_id
                 FROM (
                     SELECT an_inner.attribution_entity_id,
                            MIN(an_inner.attribution_name_id) AS first_name_id
                       FROM attribution_names an_inner
                      WHERE an_inner.name LIKE ? ESCAPE '\\'
                      GROUP BY an_inner.attribution_entity_id
                      ORDER BY an_inner.attribution_entity_id
                      LIMIT ?
                 ) matched
                 JOIN attribution_names an ON an.attribution_name_id = matched.first_name_id
                 JOIN attribution_entities ae
                   ON ae.attribution_entity_id = matched.attribution_entity_id
                 JOIN platforms pl ON pl.platform_id = ae.platform_id
            LEFT JOIN identity_attribution_entities iae
                   ON iae.attribution_entity_id = ae.attribution_entity_id
                ORDER BY ae.attribution_entity_id""",
            (_escape_like(query), limit),
        ).fetchall()

    return [
        {
            "attribution_entity_id": int(row["attribution_entity_id"]),
            "platform": str(row["platform"]),
            "provider_attribution_id": str(row["provider_attribution_id"]),
            "availability": str(row["availability"]),
            "matched_name": str(row["matched_name"]),
            "matched_name_kind": str(row["matched_name_kind"]),
            "identity_id": int(row["identity_id"]) if row["identity_id"] is not None else None,
        }
        for row in rows
    ]


def _matching_tags(
    connection: sqlite3.Connection,
    query: str,
    *,
    use_fts: bool,
    limit: int,
) -> list[dict[str, Any]]:
    if use_fts:
        rows = connection.execute(
            """SELECT t.tag_id, pl.platform_key AS platform, t.category, t.name,
                      t.post_count,
                      (SELECT atl.attribution_entity_id FROM attribution_tag_links atl
                        WHERE atl.tag_id = t.tag_id
                        ORDER BY atl.attribution_entity_id LIMIT 1) AS attribution_entity_id
                 FROM tag_search s
                 JOIN tags t ON t.tag_id = s.rowid
                 JOIN platforms pl ON pl.platform_id = t.platform_id
                WHERE tag_search MATCH ?
                ORDER BY COALESCE(t.post_count, 0) DESC, t.tag_id
                LIMIT ?""",
            (_fts_phrase(query), limit),
        ).fetchall()
    else:
        rows = connection.execute(
            """SELECT t.tag_id, pl.platform_key AS platform, t.category, t.name,
                      t.post_count,
                      (SELECT atl.attribution_entity_id FROM attribution_tag_links atl
                        WHERE atl.tag_id = t.tag_id
                        ORDER BY atl.attribution_entity_id LIMIT 1) AS attribution_entity_id
                 FROM tags t
                 JOIN platforms pl ON pl.platform_id = t.platform_id
                WHERE t.name LIKE ? ESCAPE '\\'
                ORDER BY COALESCE(t.post_count, 0) DESC, t.tag_id
                LIMIT ?""",
            (_escape_like(query), limit),
        ).fetchall()

    return [
        {
            "tag_id": int(row["tag_id"]),
            "platform": str(row["platform"]),
            "category": str(row["category"]),
            "name": str(row["name"]),
            "post_count": int(row["post_count"]) if row["post_count"] is not None else None,
            "attribution_entity_id": (
                int(row["attribution_entity_id"])
                if row["attribution_entity_id"] is not None
                else None
            ),
        }
        for row in rows
    ]


def _matching_posts(
    connection: sqlite3.Connection,
    query: str,
    *,
    event_type: str | None,
    use_fts: bool,
    tag_ids: list[int],
    attribution_ids: list[int],
    limit: int,
) -> tuple[list[dict[str, Any]], bool]:
    event_clause = ""
    event_params: list[object] = []
    if event_type is not None:
        event_clause = (
            " AND EXISTS (SELECT 1 FROM observations o "
            "WHERE o.subject_kind = 'post' AND o.subject_id = p.post_id "
            "AND o.event_type = ?)"
        )
        event_params.append(event_type)

    posts_by_id: dict[int, dict[str, Any]] = {}
    tags_truncated = False

    if use_fts:
        rows = connection.execute(
            "SELECT p.post_id, pl.platform_key, p.native_post_id, p.text_content, p.availability "
            "FROM post_search s "
            "JOIN posts p ON p.post_id = s.post_id "
            "JOIN platforms pl ON pl.platform_id = p.platform_id "
            "WHERE post_search MATCH ?" + event_clause + " ORDER BY p.post_id LIMIT ?",
            [_fts_phrase(query), *event_params, limit],
        ).fetchall()
    else:
        pattern = _escape_like(query)
        rows = connection.execute(
            "SELECT p.post_id, pl.platform_key, p.native_post_id, p.text_content, p.availability "
            "FROM posts p "
            "JOIN platforms pl ON pl.platform_id = p.platform_id "
            "WHERE (COALESCE(p.text_content, '') LIKE ? ESCAPE '\\' "
            "OR EXISTS (SELECT 1 FROM post_participants pp "
            "JOIN account_snapshots s ON s.account_id = pp.account_id "
            "WHERE pp.post_id = p.post_id AND pp.role = 'author' "
            "AND (COALESCE(s.handle, '') LIKE ? ESCAPE '\\' "
            "OR COALESCE(s.display_name, '') LIKE ? ESCAPE '\\' "
            "OR COALESCE(s.bio, '') LIKE ? ESCAPE '\\')))"
            + event_clause
            + " ORDER BY p.post_id LIMIT ?",
            [pattern, pattern, pattern, pattern, *event_params, limit],
        ).fetchall()

    for row in rows:
        pid = int(row["post_id"])
        posts_by_id[pid] = {
            "post": f"{row['platform_key']}:{row['native_post_id']}",
            "text": row["text_content"],
            "availability": str(row["availability"]),
        }

    # Include posts linked via matching tags or attribution-entity tag links.
    if len(posts_by_id) < limit and (tag_ids or attribution_ids):
        remaining = limit - len(posts_by_id)
        linked_tag_ids = set(tag_ids)
        if attribution_ids:
            placeholders = ",".join("?" for _ in attribution_ids)
            attr_tag_rows = connection.execute(
                f"SELECT DISTINCT tag_id FROM attribution_tag_links "
                f"WHERE attribution_entity_id IN ({placeholders}) LIMIT ?",
                [*attribution_ids, _MAX_LINKED_TAGS + 1],
            ).fetchall()
            if len(attr_tag_rows) > _MAX_LINKED_TAGS:
                tags_truncated = True
            for tag_row in attr_tag_rows[:_MAX_LINKED_TAGS]:
                linked_tag_ids.add(int(tag_row[0]))
        if linked_tag_ids:
            if len(linked_tag_ids) > _MAX_LINKED_TAGS:
                tags_truncated = True
            t_list = sorted(linked_tag_ids)[:_MAX_LINKED_TAGS]
            placeholders = ",".join("?" for _ in t_list)
            extra = connection.execute(
                "SELECT DISTINCT p.post_id, pl.platform_key, p.native_post_id, "
                "p.text_content, p.availability "
                "FROM post_tags pt "
                "JOIN posts p ON p.post_id = pt.post_id "
                "JOIN platforms pl ON pl.platform_id = p.platform_id "
                f"WHERE pt.tag_id IN ({placeholders})"
                + event_clause
                + " ORDER BY p.post_id LIMIT ?",
                [*t_list, *event_params, remaining + len(posts_by_id)],
            ).fetchall()
            for row in extra:
                pid = int(row["post_id"])
                if pid not in posts_by_id:
                    posts_by_id[pid] = {
                        "post": f"{row['platform_key']}:{row['native_post_id']}",
                        "text": row["text_content"],
                        "availability": str(row["availability"]),
                    }
                    if len(posts_by_id) >= limit:
                        break

    return [posts_by_id[pid] for pid in sorted(posts_by_id)], tags_truncated


def search_catalog(
    database: DatabaseSource,
    query: str,
    *,
    event_type: str | None = None,
    limit: int = DEFAULT_SEARCH_LIMIT,
    backend: str | None = None,
) -> dict[str, Any]:
    """Search posts, author snapshots, attribution names/aliases, and tags read-only."""
    if not query or not query.strip():
        raise ValueError("search query must not be empty")
    if "\x00" in query:
        raise ValueError("search query must not contain NUL bytes")
    if limit <= 0 or limit > MAX_SEARCH_LIMIT:
        raise ValueError(f"search limit must be between 1 and {MAX_SEARCH_LIMIT}")
    if backend is not None and backend not in {"fts5", "like"}:
        raise ValueError(f"unsupported search backend: {backend}")

    with read_connection(database) as connection:
        post_fts = backend != "like" and _fts_table_ready(connection, "post_search")
        attr_fts = backend != "like" and _fts_table_ready(connection, "attribution_search")
        tag_fts = backend != "like" and _fts_table_ready(connection, "tag_search")

        attributions = _matching_attributions(connection, query, use_fts=attr_fts, limit=limit)
        tags = _matching_tags(connection, query, use_fts=tag_fts, limit=limit)
        posts, tags_truncated = _matching_posts(
            connection,
            query,
            event_type=event_type,
            use_fts=post_fts,
            tag_ids=[item["tag_id"] for item in tags],
            attribution_ids=[item["attribution_entity_id"] for item in attributions],
            limit=limit,
        )

    effective_backend = (
        "fts5"
        if (post_fts and attr_fts and tag_fts)
        else ("mixed" if (post_fts or attr_fts or tag_fts) else "like")
    )
    return {
        "search_backend": effective_backend,
        "backends": {
            "posts": "fts5" if post_fts else "like",
            "attributions": "fts5" if attr_fts else "like",
            "tags": "fts5" if tag_fts else "like",
        },
        "tags_truncated": tags_truncated,
        "results": posts,
        "attributions": attributions,
        "tags": tags,
    }
