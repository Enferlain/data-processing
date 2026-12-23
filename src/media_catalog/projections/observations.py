"""Read-only browsing of retained collection events (likes, bookmarks, imports)."""

from __future__ import annotations

from typing import Any

from media_catalog.persistence.reads import DatabaseSource, read_connection
from media_catalog.projections.spec import strip_url_query

MAX_OBSERVATION_PAGE = 200


def list_observations(
    database: DatabaseSource,
    *,
    event_type: str | None = None,
    platform: str | None = None,
    source_kind: str | None = None,
    limit: int = 50,
    after: int | None = None,
) -> dict[str, Any]:
    """List collection observations with post identity and provenance."""
    if limit <= 0 or limit > MAX_OBSERVATION_PAGE:
        raise ValueError(f"limit must be between 1 and {MAX_OBSERVATION_PAGE}")
    if after is not None and after < 0:
        raise ValueError("after must not be negative")

    clauses = ["o.observation_id > ?"]
    params: list[object] = [after or 0]
    if event_type is not None:
        clauses.append("o.event_type = ?")
        params.append(event_type)
    if platform is not None:
        clauses.append("pl.platform_key = ?")
        params.append(platform)
    if source_kind is not None:
        clauses.append("o.source_kind = ?")
        params.append(source_kind)
    params.append(limit + 1)

    with read_connection(database) as connection:
        rows = connection.execute(
            f"""SELECT o.observation_id, o.event_type, o.subject_kind, o.subject_id AS post_id,
                       o.source_kind, o.source_event_key, o.observed_at,
                       o.import_run_id, o.raw_observation_id,
                       pl.platform_key AS platform, p.native_post_id,
                       p.canonical_url, p.availability,
                       (SELECT COUNT(*) FROM media_occurrences mo
                         WHERE mo.post_id = p.post_id) AS occurrence_count,
                       (SELECT COUNT(*) FROM observation_revisions r
                         WHERE r.observation_id = o.observation_id) AS revision_count
                  FROM observations o
                  JOIN posts p ON p.post_id = o.subject_id
                  JOIN platforms pl ON pl.platform_id = p.platform_id
                 WHERE {" AND ".join(clauses)}
                 ORDER BY o.observation_id
                 LIMIT ?""",
            params,
        ).fetchall()

    has_more = len(rows) > limit
    visible = rows[:limit]
    results = [
        {
            "observation_id": int(row["observation_id"]),
            "event_type": str(row["event_type"]),
            "post": f"{row['platform']}:{row['native_post_id']}",
            "post_id": int(row["post_id"]),
            "platform": str(row["platform"]),
            "canonical_url": strip_url_query(row["canonical_url"]),
            "availability": str(row["availability"]),
            "observed_at": str(row["observed_at"]),
            "source_kind": str(row["source_kind"]),
            "source_event_key": str(row["source_event_key"]),
            "import_run_id": (
                int(row["import_run_id"]) if row["import_run_id"] is not None else None
            ),
            "raw_observation_id": (
                int(row["raw_observation_id"]) if row["raw_observation_id"] is not None else None
            ),
            "occurrence_count": int(row["occurrence_count"]),
            "revision_count": int(row["revision_count"]),
        }
        for row in visible
    ]
    return {
        "filters": {
            "event_type": event_type,
            "platform": platform,
            "source_kind": source_kind,
        },
        "limit": limit,
        "after": after,
        "continuation": int(visible[-1]["observation_id"]) if has_more and visible else None,
        "has_more": has_more,
        "count": len(results),
        "results": results,
    }
