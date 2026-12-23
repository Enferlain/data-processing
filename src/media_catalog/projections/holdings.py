"""Catalog-wide holdings, coverage classes, staleness, and change-since-DATE report.

Read-only zero-copy projection over ``posts``, ``media_occurrences``, ``works``,
``assets``, ``occurrence_assets``, ``location_checks``, ``discovery_file_seeds``,
``account_snapshots``, ``observations``, ``decision_provenance``, ``relationships``,
and the revision/run ledgers.  Intentionally avoids scanning ``post_tags`` /
``post_tag_observations`` (~11-12M rows) and uses O(N + M) in-memory sets for
the small ``assets`` (1k), ``location_checks`` (47k), and ``discovery_file_seeds``
(24k) joins so live queries finish in ~1-3 s at ~75 MiB RSS without extra indexes.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from media_catalog.persistence.reads import DatabaseSource, read_connection
from media_catalog.projections.temporal import validate_cutoff

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_JD_COL = "julianday(replace({col}, 'Z', '+00:00'))"
_COVERAGE_CLASSES = (
    "file_verified",
    "local_pickup_present",
    "declared_md5_verified_elsewhere",
    "metadata_only",
    "listed_without_occurrence",
)


def _normalize_since(since: str | None) -> str | None:
    if since is None:
        return None
    text = since.strip()
    if _DATE_ONLY_RE.match(text):
        text = f"{text}T00:00:00Z"
    return validate_cutoff(text)


def _coverage_by_platform(
    connection: sqlite3.Connection, platform: str | None
) -> tuple[dict[str, int], dict[str, dict[str, int]], dict[str, int], dict[str, str | None]]:
    # Build small O(N) lookup sets once so filtered and unfiltered queries run
    # identically fast with zero correlated subqueries.
    verified_occ_ids: set[int] = {
        int(r[0])
        for r in connection.execute("SELECT DISTINCT media_occurrence_id FROM occurrence_assets")
    }
    verified_md5s: set[str] = {
        str(r[0]).lower()
        for r in connection.execute(
            "SELECT verified_md5 FROM assets WHERE verified_md5 IS NOT NULL"
        )
    }
    latest_pickup_by_key: dict[tuple[int, str], tuple[str, int, str]] = {}
    pickup_oldest: str | None = None
    pickup_newest: str | None = None
    for r in connection.execute(
        """SELECT location_check_id, media_occurrence_id, locator, status, checked_at
             FROM location_checks
            WHERE location_kind = 'local_pickup'"""
    ):
        checked_at = str(r["checked_at"])
        check_id = int(r["location_check_id"])
        key = (int(r["media_occurrence_id"]), str(r["locator"]))
        prev = latest_pickup_by_key.get(key)
        if prev is None or (checked_at, check_id) > (prev[0], prev[1]):
            latest_pickup_by_key[key] = (checked_at, check_id, str(r["status"]))
        if pickup_oldest is None or checked_at < pickup_oldest:
            pickup_oldest = checked_at
        if pickup_newest is None or checked_at > pickup_newest:
            pickup_newest = checked_at

    pickup_present_occ_ids: set[int] = set()
    pickup_status_counts: dict[str, int] = {}
    for (occ_id, _), (_, _, status) in latest_pickup_by_key.items():
        pickup_status_counts[status] = pickup_status_counts.get(status, 0) + 1
        if status == "present":
            pickup_present_occ_ids.add(occ_id)

    # Best coverage rank per post (higher beats lower).
    # 0=listed_without_occurrence, 1=metadata_only,
    # 2=declared_md5_verified_elsewhere, 3=local_pickup_present, 4=file_verified
    params: tuple[object, ...] = (platform,) if platform is not None else ()
    where = "WHERE pl.platform_key = ?" if platform is not None else ""
    post_rank: dict[int, tuple[str, int]] = {}
    for r in connection.execute(
        f"""SELECT p.post_id, pl.platform_key
              FROM posts p
              JOIN platforms pl ON pl.platform_id = p.platform_id
              {where}""",
        params,
    ):
        post_rank[int(r[0])] = (str(r[1]), 0)

    occ_where = "WHERE pl.platform_key = ?" if platform is not None else ""
    occ_sql = (
        f"""SELECT mo.media_occurrence_id, mo.post_id, mo.declared_md5
              FROM media_occurrences mo
              JOIN posts p ON p.post_id = mo.post_id
              JOIN platforms pl ON pl.platform_id = p.platform_id
              {occ_where}"""
        if platform is not None
        else "SELECT media_occurrence_id, post_id, declared_md5 FROM media_occurrences"
    )
    for r in connection.execute(occ_sql, params):
        pid = int(r[1])
        entry = post_rank.get(pid)
        if entry is None:
            continue
        oid = int(r[0])
        if oid in verified_occ_ids:
            rank = 4
        elif oid in pickup_present_occ_ids:
            rank = 3
        elif r[2] is not None and str(r[2]).lower() in verified_md5s:
            rank = 2
        else:
            rank = 1
        if rank > entry[1]:
            post_rank[pid] = (entry[0], rank)

    rank_to_class = (
        "listed_without_occurrence",
        "metadata_only",
        "declared_md5_verified_elsewhere",
        "local_pickup_present",
        "file_verified",
    )
    totals = dict.fromkeys(_COVERAGE_CLASSES, 0)
    by_platform: dict[str, dict[str, int]] = {}
    for plat, rank in post_rank.values():
        cov = rank_to_class[rank]
        totals[cov] += 1
        bucket = by_platform.setdefault(plat, dict.fromkeys(_COVERAGE_CLASSES, 0))
        bucket[cov] += 1

    return (
        totals,
        by_platform,
        pickup_status_counts,
        {"oldest": pickup_oldest, "newest": pickup_newest},
    )


def _staleness_section(
    connection: sqlite3.Connection,
    pickup_status: dict[str, int],
    pickup_bounds: dict[str, str | None],
) -> dict[str, Any]:
    unanchored = int(
        connection.execute(
            """SELECT COUNT(DISTINCT mo.post_id)
                 FROM media_occurrences mo
                WHERE NOT EXISTS (
                    SELECT 1 FROM works w WHERE w.origin_post_id = mo.post_id
                )"""
        ).fetchone()[0]
    )
    matched_pickups: set[tuple[str, str, str]] = {
        (str(r[0]), str(r[1]).lower(), str(r[2]).lower())
        for r in connection.execute(
            """SELECT locator, observed_md5, observed_sha256
                 FROM location_checks
                WHERE location_kind = 'local_pickup'
                  AND observed_md5 IS NOT NULL
                  AND observed_sha256 IS NOT NULL"""
        )
    }
    distinct_seeds: set[tuple[str, str, str]] = {
        (str(r[0]), str(r[1]).lower(), str(r[2]).lower())
        for r in connection.execute(
            "SELECT source_path, verified_md5, verified_sha256 FROM discovery_file_seeds"
        )
    }
    unmatched_seeds = sum(1 for key in distinct_seeds if key not in matched_pickups)
    running_runs = {
        table: int(
            connection.execute(f"SELECT COUNT(*) FROM {table} WHERE status = 'running'").fetchone()[
                0
            ]
        )
        for table in ("remote_runs", "candidate_lookup_runs", "media_acquisition_runs")
    }
    latest_snapshot = connection.execute(
        "SELECT MAX(observed_at) FROM account_snapshots"
    ).fetchone()[0]
    latest_remote_finish = connection.execute(
        "SELECT MAX(finished_at) FROM remote_runs"
    ).fetchone()[0]
    latest_asset_verified = connection.execute("SELECT MAX(verified_at) FROM assets").fetchone()[0]
    availability = {
        str(row[0]): int(row[1])
        for row in connection.execute(
            "SELECT availability, COUNT(*) FROM media_occurrences GROUP BY availability"
        )
    }
    return {
        "unanchored_posts_with_occurrences": unanchored,
        "unmatched_local_seed_sightings": unmatched_seeds,
        "local_pickup_latest_status": pickup_status,
        "local_pickup_oldest_check": pickup_bounds["oldest"],
        "local_pickup_newest_check": pickup_bounds["newest"],
        "running_runs": running_runs,
        "latest_account_snapshot_at": latest_snapshot,
        "latest_remote_run_finished_at": latest_remote_finish,
        "latest_asset_verified_at": latest_asset_verified,
        "occurrence_availability": availability,
    }


def _changes_since(connection: sqlite3.Connection, since_iso: str) -> dict[str, Any]:
    cutoff_expr = "julianday(replace(?, 'Z', '+00:00'))"

    def _count(table: str, column: str) -> int:
        return int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {_JD_COL.format(col=column)} > {cutoff_expr}",
                (since_iso,),
            ).fetchone()[0]
        )

    assets_row = connection.execute(
        f"""SELECT COUNT(*) AS cnt, COALESCE(SUM(byte_size), 0) AS bytes
              FROM assets
             WHERE verified_at IS NOT NULL
               AND {_JD_COL.format(col="verified_at")} > {cutoff_expr}""",
        (since_iso,),
    ).fetchone()
    loc_by_kind_status = [
        {"location_kind": str(r[0]), "status": str(r[1]), "count": int(r[2])}
        for r in connection.execute(
            f"""SELECT location_kind, status, COUNT(*)
                  FROM location_checks
                 WHERE {_JD_COL.format(col="checked_at")} > {cutoff_expr}
                 GROUP BY location_kind, status
                 ORDER BY location_kind, status""",
            (since_iso,),
        )
    ]
    obs_by_event = {
        str(r[0]): int(r[1])
        for r in connection.execute(
            f"""SELECT event_type, COUNT(*)
                  FROM observations
                 WHERE {_JD_COL.format(col="observed_at")} > {cutoff_expr}
                 GROUP BY event_type""",
            (since_iso,),
        )
    }
    decisions_by_ledger = [
        {"ledger": str(r[0]), "decision_author": str(r[1]), "count": int(r[2])}
        for r in connection.execute(
            f"""SELECT ledger, decision_author, COUNT(*)
                  FROM decision_provenance
                 WHERE {_JD_COL.format(col="recorded_at")} > {cutoff_expr}
                 GROUP BY ledger, decision_author
                 ORDER BY ledger, decision_author""",
            (since_iso,),
        )
    ]
    return {
        "since": since_iso,
        "posts_first_seen": _count("posts", "first_seen_at"),
        "posts_reseen": _count("posts", "last_seen_at"),
        "post_revision_observations": _count("post_revision_observations", "observed_at"),
        "media_occurrences_observed": _count("media_occurrences", "observed_at"),
        "media_occurrence_revision_observations": _count(
            "media_occurrence_revision_observations", "observed_at"
        ),
        "occurrence_source_revision_observations": _count(
            "occurrence_source_revision_observations", "recorded_at"
        ),
        "assets_verified": int(assets_row["cnt"] or 0),
        "assets_verified_bytes": int(assets_row["bytes"] or 0),
        "works_anchored": _count("works", "created_at"),
        "account_snapshots": _count("account_snapshots", "observed_at"),
        "location_checks": loc_by_kind_status,
        "observations_by_event": obs_by_event,
        "decision_provenance": decisions_by_ledger,
        "relationships_updated": _count("relationships", "updated_at"),
    }


def catalog_holdings_report(
    database: DatabaseSource,
    *,
    since: str | None = None,
    platform: str | None = None,
) -> dict[str, Any]:
    """Compute a zero-copy read-only holdings, coverage, and staleness summary."""
    since_iso = _normalize_since(since)
    with read_connection(database) as connection:
        totals, by_platform, pickup_status, pickup_bounds = _coverage_by_platform(
            connection, platform
        )
        asset_totals = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(byte_size), 0) FROM assets"
        ).fetchone()
        works_total = int(connection.execute("SELECT COUNT(*) FROM works").fetchone()[0])
        identities_total = int(connection.execute("SELECT COUNT(*) FROM identities").fetchone()[0])
        report: dict[str, Any] = {
            "scope": "platform" if platform is not None else "catalog",
            "platform_filter": platform,
            "summary": {
                "posts_total": sum(totals.values()),
                "catalog_works_total": works_total,
                "catalog_identities_total": identities_total,
                "catalog_verified_assets_total": int(asset_totals[0]),
                "catalog_verified_assets_bytes": int(asset_totals[1]),
            },
            "coverage_totals": totals,
            "coverage_by_platform": by_platform,
            "staleness": _staleness_section(connection, pickup_status, pickup_bounds),
        }
        if since_iso is not None:
            report["changes_since"] = _changes_since(connection, since_iso)
        return report
