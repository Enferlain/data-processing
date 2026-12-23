"""Append-only location tracking and source revision queries.

Design constraints:
- Ephemeral local pickup folders (e.g. ``/mnt/e/grabber``) are NEVER registered
  in ``managed_roots``; they are recorded only as ``local_pickup`` sightings in
  ``location_checks``.
- Remote locators strip host/family-specific signed-link query parameters before
  storage without modifying query strings on unknown hosts.
- Re-checking a file or URL appends a new observation row instead of mutating
  or deleting prior history.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import sqlite3
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.reads import DatabaseSource, read_connection
from media_catalog.persistence.support import (
    now,
    stable_digest,
    strip_volatile_url_params,
    strip_volatile_variants_json,
)

LOCATION_KINDS = ("managed_cas", "local_pickup", "remote_direct", "remote_refresh_handle")
CHECK_METHODS = (
    "seed_match",
    "stat",
    "hash_md5",
    "hash_sha256",
    "http_head",
    "api_refresh",
    "download",
    "cas_verify",
)
LOCATION_STATUSES = (
    "present",
    "missing",
    "hash_mismatch",
    "expired",
    "deleted",
    "unreachable",
    "available",
    "unknown",
)
HASH_MODES = ("stat", "md5", "sha256")
_HASH_CHUNK_BYTES = 1024 * 1024
_BACKFILL_BATCH_SIZE = 5000
_URL_IN_DIAGNOSTIC_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def _scrub_diagnostic(diagnostic: str | None) -> str | None:
    if diagnostic is None:
        return None
    scrubbed = _URL_IN_DIAGNOSTIC_RE.sub(
        lambda m: strip_volatile_url_params(m.group(0)) or "[redacted]",
        diagnostic,
    )
    return scrubbed[:1000]


def record_location_check(
    connection: sqlite3.Connection,
    *,
    media_occurrence_id: int,
    location_kind: str,
    locator: str,
    check_method: str,
    status: str,
    checked_at: str,
    asset_id: int | None = None,
    managed_root_id: int | None = None,
    observed_size: int | None = None,
    observed_sha256: str | None = None,
    observed_md5: str | None = None,
    http_status: int | None = None,
    etag: str | None = None,
    expires_at: str | None = None,
    discovery_file_seed_id: int | None = None,
    diagnostic: str | None = None,
) -> bool:
    """Append one immutable ``location_checks`` row; returns True if inserted."""
    if location_kind not in LOCATION_KINDS:
        raise ValueError(f"unsupported location_kind: {location_kind}")
    if check_method not in CHECK_METHODS:
        raise ValueError(f"unsupported check_method: {check_method}")
    if status not in LOCATION_STATUSES:
        raise ValueError(f"unsupported location status: {status}")
    if managed_root_id is not None and location_kind != "managed_cas":
        raise ValueError("managed_root_id is only allowed for location_kind='managed_cas'")
    clean_locator = (
        strip_volatile_url_params(locator) if location_kind.startswith("remote_") else locator
    )
    if not clean_locator or len(clean_locator) > 2000:
        raise ValueError("locator must be between 1 and 2000 characters")
    clean_diagnostic = _scrub_diagnostic(diagnostic)
    norm_sha256 = observed_sha256.lower() if observed_sha256 is not None else None
    norm_md5 = observed_md5.lower() if observed_md5 is not None else None
    if check_method == "seed_match":
        # Omit discovery_file_seed_id so re-importing the exact same file
        # sighting later remains idempotent rather than duplicating rows.
        digest = stable_digest(
            "location_check",
            location_kind,
            clean_locator,
            check_method,
            status,
            observed_size,
            norm_sha256,
            norm_md5,
        )
    else:
        digest = stable_digest(
            "location_check",
            location_kind,
            clean_locator,
            check_method,
            status,
            checked_at,
            asset_id,
            managed_root_id,
            observed_size,
            norm_sha256,
            norm_md5,
            http_status,
            etag,
            expires_at,
            discovery_file_seed_id,
            clean_diagnostic,
        )
    cursor = connection.execute(
        """INSERT INTO location_checks (
               media_occurrence_id, asset_id, managed_root_id, location_kind, locator,
               check_method, status, observed_size, observed_sha256, observed_md5,
               http_status, etag, expires_at, discovery_file_seed_id, diagnostic,
               checked_at, check_digest
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(media_occurrence_id, check_digest) DO NOTHING""",
        (
            media_occurrence_id,
            asset_id,
            managed_root_id,
            location_kind,
            clean_locator,
            check_method,
            status,
            observed_size,
            norm_sha256,
            norm_md5,
            http_status,
            etag,
            expires_at,
            discovery_file_seed_id,
            clean_diagnostic,
            checked_at,
            digest,
        ),
    )
    return cursor.rowcount == 1


def link_discovery_file_seeds(
    database: CatalogDatabase,
    *,
    apply: bool = False,
    limit: int | None = None,
    clock: Callable[[], str] = now,
) -> dict[str, Any]:
    """Match ``discovery_file_seeds`` to ``media_occurrences`` via declared MD5.

    Records transient ``local_pickup`` sightings in ``location_checks`` without
    registering any ``managed_roots`` row and without copying any bytes.
    Note: ``ambiguous_sightings`` is the subset of ``matched_sightings`` that
    match more than one ``media_occurrence`` via shared declared MD5.
    """
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")
    connection = database.connection

    total_seeds = 0
    sightings_count = 0
    matched_sightings = 0
    ambiguous_sightings = 0
    unmatched_sightings = 0
    matched_occurrences: set[int] = set()
    already_in_assets_sightings = 0
    already_in_assets_distinct: set[int] = set()
    conflicting_seed_md5_groups = 0
    checks_to_insert = 0
    checks_inserted = 0

    def _run() -> None:
        nonlocal total_seeds, sightings_count
        nonlocal matched_sightings, ambiguous_sightings, unmatched_sightings
        nonlocal already_in_assets_sightings, conflicting_seed_md5_groups
        nonlocal checks_to_insert, checks_inserted

        timestamp = clock()
        total_seeds = int(
            connection.execute("SELECT COUNT(*) FROM discovery_file_seeds").fetchone()[0]
        )
        # Compute seed MD5->SHA-256 conflicts over the FULL table regardless of --limit.
        conflicting_seed_md5_groups = int(
            connection.execute(
                """SELECT COUNT(*) FROM (
                       SELECT LOWER(verified_md5) AS md5
                         FROM discovery_file_seeds
                        GROUP BY LOWER(verified_md5)
                       HAVING COUNT(DISTINCT LOWER(verified_sha256)) > 1
                   )"""
            ).fetchone()[0]
        )
        # Pick the full row for the latest discovery_file_seed_id per sighting
        # so byte_size and observed_at always come from the same row.
        sql = """WITH latest AS (
                     SELECT discovery_file_seed_id,
                            source_path,
                            LOWER(verified_md5) AS verified_md5,
                            LOWER(verified_sha256) AS verified_sha256,
                            byte_size,
                            observed_at,
                            ROW_NUMBER() OVER (
                                PARTITION BY source_path, LOWER(verified_md5),
                                             LOWER(verified_sha256)
                                ORDER BY discovery_file_seed_id DESC
                            ) AS rn
                       FROM discovery_file_seeds
                 )
                 SELECT discovery_file_seed_id, source_path, verified_md5,
                        verified_sha256, byte_size, observed_at
                   FROM latest
                  WHERE rn = 1
                  ORDER BY discovery_file_seed_id"""
        params: tuple[object, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        sightings = connection.execute(sql, params).fetchall()
        sightings_count = len(sightings)

        for row in sightings:
            locator = str(row["source_path"])
            if not locator or len(locator) > 2000:
                raise ValueError(f"seed source_path length out of bounds (seed_id={row[0]})")

        md5_to_occs: dict[str, list[int]] = {}
        for occ_row in connection.execute(
            """SELECT media_occurrence_id, declared_md5 FROM media_occurrences
                WHERE declared_md5 IS NOT NULL AND declared_md5 != ''
                ORDER BY media_occurrence_id"""
        ):
            md5_to_occs.setdefault(str(occ_row[1]).lower(), []).append(int(occ_row[0]))
        sha_to_asset: dict[str, int] = {
            str(asset_row[1]).lower(): int(asset_row[0])
            for asset_row in connection.execute("SELECT asset_id, verified_sha256 FROM assets")
        }

        for row in sightings:
            md5 = str(row["verified_md5"])
            sha256 = str(row["verified_sha256"])
            occ_ids = md5_to_occs.get(md5)
            if not occ_ids:
                unmatched_sightings += 1
                continue
            matched_sightings += 1
            if len(occ_ids) > 1:
                ambiguous_sightings += 1
            asset_id = sha_to_asset.get(sha256)
            if asset_id is not None:
                already_in_assets_sightings += 1
                already_in_assets_distinct.add(asset_id)
            for occ_id in occ_ids:
                matched_occurrences.add(occ_id)
                checks_to_insert += 1
                if apply:
                    inserted = record_location_check(
                        connection,
                        media_occurrence_id=occ_id,
                        asset_id=asset_id,
                        location_kind="local_pickup",
                        locator=str(row["source_path"]),
                        check_method="seed_match",
                        status="present",
                        checked_at=str(row["observed_at"] or timestamp),
                        observed_size=int(row["byte_size"]),
                        observed_sha256=sha256,
                        observed_md5=md5,
                        discovery_file_seed_id=int(row["discovery_file_seed_id"]),
                    )
                    if inserted:
                        checks_inserted += 1

    if apply:
        with database.transaction():
            _run()
    else:
        _run()

    return {
        "applied": apply,
        "total_seed_rows": total_seeds,
        "distinct_file_sightings": sightings_count,
        "matched_sightings": matched_sightings,
        "ambiguous_sightings": ambiguous_sightings,
        "unmatched_sightings": unmatched_sightings,
        "conflicting_seed_md5_groups": conflicting_seed_md5_groups,
        "missing_files": None,
        "changed_files": None,
        "matched_occurrences": len(matched_occurrences),
        "already_in_assets": already_in_assets_sightings,
        "already_in_assets_distinct": len(already_in_assets_distinct),
        "candidate_checks": checks_to_insert,
        "checks_inserted": checks_inserted,
        "registered_source_roots": 0,
        "bytes_copied": 0,
    }


def _file_fingerprint(st: os.stat_result) -> tuple[int, int, int, int, int]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _open_and_hash_regular_file(
    path: Path, algorithm: str, expected_size: int | None
) -> tuple[str, int, str | None, str]:
    """Open ``path`` with ``O_NOFOLLOW``, verify regular file + stability, and hash.

    Returns ``(status, size, digest_or_None, diagnostic_or_empty)``.
    """
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            return ("missing", 0, None, "not_regular_file")
        if expected_size is not None and int(before.st_size) != int(expected_size):
            return (
                "hash_mismatch",
                int(before.st_size),
                None,
                f"size_changed:{expected_size}->{int(before.st_size)}",
            )
        hasher = hashlib.new(algorithm)
        with os.fdopen(fd, "rb", closefd=False) as handle:
            while chunk := handle.read(_HASH_CHUNK_BYTES):
                hasher.update(chunk)
        after = os.fstat(fd)
        if _file_fingerprint(before) != _file_fingerprint(after):
            return ("unreachable", int(after.st_size), None, "file_changed_during_read")
        return ("hashed", int(after.st_size), hasher.hexdigest(), "")
    finally:
        os.close(fd)


def verify_local_locations(
    database: CatalogDatabase,
    *,
    hash_mode: str = "stat",
    limit: int = 200,
    apply: bool = False,
    clock: Callable[[], str] = now,
) -> dict[str, Any]:
    """Re-check ``local_pickup`` sightings against their verified baseline.

    The expected baseline (size, MD5, SHA-256) is resolved independently from
    the latest ``present``/``seed_match`` row with non-NULL values — never from
    a prior ``stat``, ``missing``, or ``hash_mismatch`` row.
    """
    if hash_mode not in HASH_MODES:
        raise ValueError(f"unsupported hash_mode: {hash_mode}")
    if limit <= 0:
        raise ValueError("limit must be positive")
    connection = database.connection
    targets = connection.execute(
        """WITH ranked AS (
               SELECT location_check_id, media_occurrence_id, asset_id, locator,
                      ROW_NUMBER() OVER (
                          PARTITION BY media_occurrence_id, locator
                          ORDER BY checked_at DESC, location_check_id DESC
                      ) AS rn
                 FROM location_checks
                WHERE location_kind = 'local_pickup'
           )
           SELECT r.media_occurrence_id,
                  r.asset_id,
                  r.locator,
                  (SELECT lc.observed_size FROM location_checks lc
                    WHERE lc.media_occurrence_id = r.media_occurrence_id
                      AND lc.locator = r.locator
                      AND lc.location_kind = 'local_pickup'
                      AND lc.status = 'present'
                      AND lc.observed_size IS NOT NULL
                    ORDER BY CASE WHEN lc.check_method = 'seed_match' THEN 0 ELSE 1 END,
                             lc.checked_at DESC, lc.location_check_id DESC
                    LIMIT 1) AS expected_size,
                  (SELECT lc.observed_sha256 FROM location_checks lc
                    WHERE lc.media_occurrence_id = r.media_occurrence_id
                      AND lc.locator = r.locator
                      AND lc.location_kind = 'local_pickup'
                      AND lc.status = 'present'
                      AND lc.observed_sha256 IS NOT NULL
                    ORDER BY CASE WHEN lc.check_method = 'seed_match' THEN 0 ELSE 1 END,
                             lc.checked_at DESC, lc.location_check_id DESC
                    LIMIT 1) AS expected_sha256,
                  (SELECT lc.observed_md5 FROM location_checks lc
                    WHERE lc.media_occurrence_id = r.media_occurrence_id
                      AND lc.locator = r.locator
                      AND lc.location_kind = 'local_pickup'
                      AND lc.status = 'present'
                      AND lc.observed_md5 IS NOT NULL
                    ORDER BY CASE WHEN lc.check_method = 'seed_match' THEN 0 ELSE 1 END,
                             lc.checked_at DESC, lc.location_check_id DESC
                    LIMIT 1) AS expected_md5
             FROM ranked r
            WHERE r.rn = 1
            ORDER BY r.location_check_id
            LIMIT ?""",
        (limit,),
    ).fetchall()

    counts = {"present": 0, "missing": 0, "hash_mismatch": 0, "unreachable": 0}
    checks_inserted = 0
    check_method = {"stat": "stat", "md5": "hash_md5", "sha256": "hash_sha256"}[hash_mode]

    def _run() -> None:
        nonlocal checks_inserted
        timestamp = clock()
        for row in targets:
            locator = str(row["locator"])
            path = Path(locator)
            obs_size: int | None = None
            obs_sha256: str | None = None
            obs_md5: str | None = None
            diagnostic: str | None = None
            expected_size = int(row["expected_size"]) if row["expected_size"] is not None else None
            try:
                if hash_mode == "stat":
                    st = os.lstat(path)
                    if not stat.S_ISREG(st.st_mode):
                        status = "missing"
                        diagnostic = "not_regular_file"
                    else:
                        obs_size = int(st.st_size)
                        if expected_size is not None and obs_size != expected_size:
                            status = "hash_mismatch"
                            diagnostic = f"size_changed:{expected_size}->{obs_size}"
                        else:
                            status = "present"
                else:
                    outcome, size_seen, digest, diag = _open_and_hash_regular_file(
                        path, hash_mode, expected_size
                    )
                    if outcome != "hashed":
                        status = outcome
                        obs_size = size_seen if outcome != "missing" else None
                        diagnostic = diag or None
                    else:
                        obs_size = size_seen
                        if hash_mode == "md5":
                            obs_md5 = digest
                            expected_md5 = row["expected_md5"]
                            if (
                                expected_md5
                                and obs_md5
                                and obs_md5.lower() != str(expected_md5).lower()
                            ):
                                status = "hash_mismatch"
                                diagnostic = "md5_mismatch"
                            else:
                                status = "present"
                        else:
                            obs_sha256 = digest
                            expected_sha256 = row["expected_sha256"]
                            if (
                                expected_sha256
                                and obs_sha256
                                and obs_sha256.lower() != str(expected_sha256).lower()
                            ):
                                status = "hash_mismatch"
                                diagnostic = "sha256_mismatch"
                            else:
                                status = "present"
            except FileNotFoundError:
                status = "missing"
            except OSError as error:
                if error.errno == errno.ELOOP:
                    status = "missing"
                    diagnostic = "not_regular_file"
                else:
                    status = "unreachable"
                    diagnostic = type(error).__name__
            counts[status] += 1
            if apply:
                inserted = record_location_check(
                    connection,
                    media_occurrence_id=int(row["media_occurrence_id"]),
                    asset_id=int(row["asset_id"]) if row["asset_id"] is not None else None,
                    location_kind="local_pickup",
                    locator=locator,
                    check_method=check_method,
                    status=status,
                    checked_at=timestamp,
                    observed_size=obs_size,
                    observed_sha256=obs_sha256,
                    observed_md5=obs_md5,
                    diagnostic=diagnostic,
                )
                if inserted:
                    checks_inserted += 1

    if apply:
        with database.transaction():
            _run()
    else:
        _run()

    return {
        "applied": apply,
        "hash_mode": hash_mode,
        "checked": len(targets),
        "status_counts": counts,
        "checks_inserted": checks_inserted,
    }


def list_locations(
    database: DatabaseSource,
    *,
    occurrence_id: int | None = None,
    asset_id: int | None = None,
    location_kind: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Read-only query of append-only ``location_checks``."""
    if limit <= 0:
        raise ValueError("limit must be positive")
    if location_kind is not None and location_kind not in LOCATION_KINDS:
        raise ValueError(f"unsupported location_kind: {location_kind}")
    if status is not None and status not in LOCATION_STATUSES:
        raise ValueError(f"unsupported location status: {status}")
    clauses: list[str] = []
    params: list[object] = []
    if occurrence_id is not None:
        clauses.append("media_occurrence_id = ?")
        params.append(occurrence_id)
    if asset_id is not None:
        clauses.append("asset_id = ?")
        params.append(asset_id)
    if location_kind is not None:
        clauses.append("location_kind = ?")
        params.append(location_kind)
    if status is not None:
        clauses.append("status = ?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with read_connection(database) as connection:
        return [
            dict(row)
            for row in connection.execute(
                f"""SELECT location_check_id, media_occurrence_id, asset_id, managed_root_id,
                           location_kind, locator, check_method, status, observed_size,
                           observed_sha256, observed_md5, http_status, etag, expires_at,
                           discovery_file_seed_id, diagnostic, checked_at
                      FROM location_checks
                      {where}
                     ORDER BY checked_at DESC, location_check_id DESC
                     LIMIT ?""",
                tuple(params),
            )
        ]


def list_source_revisions(
    database: DatabaseSource,
    *,
    kind: str,
    subject_id: int,
    limit: int = 100,
) -> dict[str, Any]:
    """Read-only query returning aligned chronological observations and revisions.

    For ``kind='occurrence'``, ``declared_hash_changed`` and
    ``asset_hash_conflict`` are computed in SQL over ALL retained revisions for
    the occurrence (never just the truncated ``limit`` window).
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    with read_connection(database) as connection:
        if kind == "post":
            # Newest ``limit`` observations, returned chronologically ASC, with
            # the exact set of revisions they reference.
            obs_desc = [
                dict(row)
                for row in connection.execute(
                    """SELECT o.post_revision_observation_id, o.post_revision_id,
                              o.observed_at, o.raw_observation_id, r.revision_digest
                         FROM post_revision_observations o
                         JOIN post_revisions r ON r.post_revision_id = o.post_revision_id
                        WHERE o.post_id = ?
                        ORDER BY o.observed_at DESC, o.post_revision_observation_id DESC
                        LIMIT ?""",
                    (subject_id, limit),
                )
            ]
            obs = list(reversed(obs_desc))
            rev_ids = sorted({int(o["post_revision_id"]) for o in obs})
            if rev_ids:
                marks = ",".join("?" for _ in rev_ids)
                revs = [
                    dict(row)
                    for row in connection.execute(
                        f"""SELECT * FROM post_revisions
                             WHERE post_id = ? AND post_revision_id IN ({marks})
                             ORDER BY observed_at DESC, post_revision_id DESC""",
                        (subject_id, *rev_ids),
                    )
                ]
            else:
                revs = [
                    dict(row)
                    for row in connection.execute(
                        """SELECT * FROM post_revisions
                            WHERE post_id = ?
                            ORDER BY observed_at DESC, post_revision_id DESC
                            LIMIT ?""",
                        (subject_id, limit),
                    )
                ]
            return {"revisions": revs, "observations": obs}
        if kind == "occurrence":
            obs_desc = [
                dict(row)
                for row in connection.execute(
                    """SELECT o.media_occurrence_revision_observation_id,
                              o.media_occurrence_revision_id,
                              o.observed_at, o.raw_observation_id, r.revision_digest
                         FROM media_occurrence_revision_observations o
                         JOIN media_occurrence_revisions r
                           ON r.media_occurrence_revision_id = o.media_occurrence_revision_id
                        WHERE o.media_occurrence_id = ?
                        ORDER BY o.observed_at DESC,
                                 o.media_occurrence_revision_observation_id DESC
                        LIMIT ?""",
                    (subject_id, limit),
                )
            ]
            obs = list(reversed(obs_desc))
            rev_ids = sorted({int(o["media_occurrence_revision_id"]) for o in obs})
            if rev_ids:
                marks = ",".join("?" for _ in rev_ids)
                revs = [
                    dict(row)
                    for row in connection.execute(
                        f"""SELECT * FROM media_occurrence_revisions
                             WHERE media_occurrence_id = ?
                               AND media_occurrence_revision_id IN ({marks})
                             ORDER BY observed_at DESC, media_occurrence_revision_id DESC""",
                        (subject_id, *rev_ids),
                    )
                ]
            else:
                revs = [
                    dict(row)
                    for row in connection.execute(
                        """SELECT * FROM media_occurrence_revisions
                            WHERE media_occurrence_id = ?
                            ORDER BY observed_at DESC, media_occurrence_revision_id DESC
                            LIMIT ?""",
                        (subject_id, limit),
                    )
                ]
            declared_md5s = {
                str(r[0])
                for r in connection.execute(
                    """SELECT DISTINCT LOWER(declared_md5) FROM media_occurrence_revisions
                        WHERE media_occurrence_id = ? AND declared_md5 IS NOT NULL""",
                    (subject_id,),
                )
            }
            declared_shas = {
                str(r[0])
                for r in connection.execute(
                    """SELECT DISTINCT LOWER(declared_sha256) FROM media_occurrence_revisions
                        WHERE media_occurrence_id = ? AND declared_sha256 IS NOT NULL""",
                    (subject_id,),
                )
            }
            linked_assets = connection.execute(
                """SELECT LOWER(a.verified_md5) AS verified_md5,
                          LOWER(a.verified_sha256) AS verified_sha256
                     FROM occurrence_assets oa
                     JOIN assets a ON a.asset_id = oa.asset_id
                    WHERE oa.media_occurrence_id = ?""",
                (subject_id,),
            ).fetchall()
            asset_hash_conflict = any(
                (
                    a["verified_md5"]
                    and declared_md5s
                    and str(a["verified_md5"]) not in declared_md5s
                )
                or (
                    a["verified_sha256"]
                    and declared_shas
                    and str(a["verified_sha256"]) not in declared_shas
                )
                for a in linked_assets
            )
            return {
                "revisions": revs,
                "observations": obs,
                "declared_hash_changed": len(declared_md5s) > 1 or len(declared_shas) > 1,
                "asset_hash_conflict": asset_hash_conflict,
            }
        if kind == "source":
            obs_desc = [
                dict(row)
                for row in connection.execute(
                    """SELECT o.occurrence_source_revision_observation_id,
                              o.occurrence_source_revision_id,
                              o.recorded_at, r.revision_digest
                         FROM occurrence_source_revision_observations o
                         JOIN occurrence_source_revisions r
                           ON r.occurrence_source_revision_id = o.occurrence_source_revision_id
                        WHERE o.occurrence_source_id = ?
                        ORDER BY o.recorded_at DESC,
                                 o.occurrence_source_revision_observation_id DESC
                        LIMIT ?""",
                    (subject_id, limit),
                )
            ]
            obs = list(reversed(obs_desc))
            rev_ids = sorted({int(o["occurrence_source_revision_id"]) for o in obs})
            if rev_ids:
                marks = ",".join("?" for _ in rev_ids)
                revs = [
                    dict(row)
                    for row in connection.execute(
                        f"""SELECT * FROM occurrence_source_revisions
                             WHERE occurrence_source_id = ?
                               AND occurrence_source_revision_id IN ({marks})
                             ORDER BY recorded_at DESC, occurrence_source_revision_id DESC""",
                        (subject_id, *rev_ids),
                    )
                ]
            else:
                revs = [
                    dict(row)
                    for row in connection.execute(
                        """SELECT * FROM occurrence_source_revisions
                            WHERE occurrence_source_id = ?
                            ORDER BY recorded_at DESC, occurrence_source_revision_id DESC
                            LIMIT ?""",
                        (subject_id, limit),
                    )
                ]
            return {"revisions": revs, "observations": obs}
    raise ValueError(f"unsupported revision kind: {kind}")


def backfill_source_revisions(
    database: CatalogDatabase,
    *,
    limit: int | None = None,
    batch_size: int = _BACKFILL_BATCH_SIZE,
) -> dict[str, int]:
    """Snapshot current ``posts``, ``media_occurrences``, and ``occurrence_sources`` rows.

    Commits in bounded PK-cursor batches and uses ``lastrowid`` on insert to
    avoid redundant lookups.  Idempotent on re-run.
    """
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    connection = database.connection
    posts_inserted = 0
    post_obs_inserted = 0
    occurrences_inserted = 0
    occ_obs_inserted = 0
    sources_inserted = 0
    source_obs_inserted = 0

    def _chunk_limit(done: int) -> int:
        if limit is None:
            return batch_size
        return min(batch_size, max(0, limit - done))

    # posts
    cursor_id = 0
    done = 0
    while True:
        take = _chunk_limit(done)
        if take == 0:
            break
        batch = connection.execute(
            """SELECT post_id, canonical_url, text_content, language, created_at, updated_at,
                      rating, availability, status, title, provider_post_type,
                      last_seen_at, raw_observation_id
                 FROM posts
                WHERE post_id > ?
                ORDER BY post_id
                LIMIT ?""",
            (cursor_id, take),
        ).fetchall()
        if not batch:
            break
        with database.transaction():
            for row in batch:
                pid = int(row["post_id"])
                cursor_id = pid
                done += 1
                norm_url = strip_volatile_url_params(row["canonical_url"])
                digest = stable_digest(
                    "post",
                    norm_url,
                    row["text_content"],
                    row["language"],
                    row["created_at"],
                    row["updated_at"],
                    row["rating"],
                    row["availability"],
                    row["status"],
                    row["title"],
                    row["provider_post_type"],
                )
                cur = connection.execute(
                    """INSERT INTO post_revisions (
                           post_id, canonical_url, text_content, language, created_at, updated_at,
                           rating, availability, status, title, provider_post_type,
                           observed_at, raw_observation_id, revision_digest
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(post_id, revision_digest) DO NOTHING""",
                    (
                        pid,
                        norm_url,
                        row["text_content"],
                        row["language"],
                        row["created_at"],
                        row["updated_at"],
                        row["rating"],
                        row["availability"],
                        row["status"],
                        row["title"],
                        row["provider_post_type"],
                        row["last_seen_at"],
                        row["raw_observation_id"],
                        digest,
                    ),
                )
                if cur.rowcount == 1 and cur.lastrowid is not None:
                    posts_inserted += 1
                    rev_id = int(cur.lastrowid)
                else:
                    rev_id = int(
                        connection.execute(
                            """SELECT post_revision_id FROM post_revisions
                                WHERE post_id = ? AND revision_digest = ?""",
                            (pid, digest),
                        ).fetchone()[0]
                    )
                obs_digest = stable_digest(
                    "post_obs", rev_id, row["last_seen_at"], row["raw_observation_id"]
                )
                obs_cur = connection.execute(
                    """INSERT INTO post_revision_observations (
                           post_id, post_revision_id, observed_at, raw_observation_id, event_digest
                       ) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(post_id, event_digest) DO NOTHING""",
                    (pid, rev_id, row["last_seen_at"], row["raw_observation_id"], obs_digest),
                )
                post_obs_inserted += obs_cur.rowcount

    # media_occurrences
    cursor_id = 0
    done = 0
    while True:
        take = _chunk_limit(done)
        if take == 0:
            break
        batch = connection.execute(
            """SELECT media_occurrence_id, media_index, media_type, role, remote_url,
                      preview_url, mime_type, width, height, duration_ms, variants_json,
                      alt_text, availability, declared_md5, declared_sha256,
                      declared_file_size, observed_at, raw_observation_id
                 FROM media_occurrences
                WHERE media_occurrence_id > ?
                ORDER BY media_occurrence_id
                LIMIT ?""",
            (cursor_id, take),
        ).fetchall()
        if not batch:
            break
        with database.transaction():
            for row in batch:
                oid = int(row["media_occurrence_id"])
                cursor_id = oid
                done += 1
                norm_remote = strip_volatile_url_params(row["remote_url"])
                norm_preview = strip_volatile_url_params(row["preview_url"])
                norm_variants = strip_volatile_variants_json(row["variants_json"])
                norm_md5 = (
                    str(row["declared_md5"]).lower() if row["declared_md5"] is not None else None
                )
                norm_sha = (
                    str(row["declared_sha256"]).lower()
                    if row["declared_sha256"] is not None
                    else None
                )
                digest = stable_digest(
                    "media_occurrence",
                    row["media_index"],
                    row["media_type"],
                    row["role"],
                    norm_remote,
                    norm_preview,
                    row["mime_type"],
                    row["width"],
                    row["height"],
                    row["duration_ms"],
                    norm_variants,
                    row["alt_text"],
                    row["availability"],
                    norm_md5,
                    norm_sha,
                    row["declared_file_size"],
                )
                cur = connection.execute(
                    """INSERT INTO media_occurrence_revisions (
                           media_occurrence_id, media_index, media_type, role, remote_url,
                           preview_url, mime_type, width, height, duration_ms, variants_json,
                           alt_text, availability, declared_md5, declared_sha256,
                           declared_file_size, observed_at, raw_observation_id, revision_digest
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(media_occurrence_id, revision_digest) DO NOTHING""",
                    (
                        oid,
                        row["media_index"],
                        row["media_type"],
                        row["role"],
                        norm_remote,
                        norm_preview,
                        row["mime_type"],
                        row["width"],
                        row["height"],
                        row["duration_ms"],
                        norm_variants,
                        row["alt_text"],
                        row["availability"],
                        norm_md5,
                        norm_sha,
                        row["declared_file_size"],
                        row["observed_at"],
                        row["raw_observation_id"],
                        digest,
                    ),
                )
                if cur.rowcount == 1 and cur.lastrowid is not None:
                    occurrences_inserted += 1
                    rev_id = int(cur.lastrowid)
                else:
                    rev_id = int(
                        connection.execute(
                            """SELECT media_occurrence_revision_id
                                 FROM media_occurrence_revisions
                                WHERE media_occurrence_id = ? AND revision_digest = ?""",
                            (oid, digest),
                        ).fetchone()[0]
                    )
                obs_digest = stable_digest(
                    "media_obs", rev_id, row["observed_at"], row["raw_observation_id"]
                )
                obs_cur = connection.execute(
                    """INSERT INTO media_occurrence_revision_observations (
                           media_occurrence_id, media_occurrence_revision_id,
                           observed_at, raw_observation_id, event_digest
                       ) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(media_occurrence_id, event_digest) DO NOTHING""",
                    (oid, rev_id, row["observed_at"], row["raw_observation_id"], obs_digest),
                )
                occ_obs_inserted += obs_cur.rowcount

    # occurrence_sources
    cursor_id = 0
    done = 0
    while True:
        take = _chunk_limit(done)
        if take == 0:
            break
        batch = connection.execute(
            """SELECT occurrence_source_id, source_identity, recorded_at
                 FROM occurrence_sources
                WHERE occurrence_source_id > ?
                ORDER BY occurrence_source_id
                LIMIT ?""",
            (cursor_id, take),
        ).fetchall()
        if not batch:
            break
        with database.transaction():
            for row in batch:
                sid = int(row["occurrence_source_id"])
                cursor_id = sid
                done += 1
                digest = stable_digest("occurrence_source", row["source_identity"])
                cur = connection.execute(
                    """INSERT INTO occurrence_source_revisions (
                           occurrence_source_id, source_identity, recorded_at, revision_digest
                       ) VALUES (?, ?, ?, ?)
                       ON CONFLICT(occurrence_source_id, revision_digest) DO NOTHING""",
                    (sid, row["source_identity"], row["recorded_at"], digest),
                )
                if cur.rowcount == 1 and cur.lastrowid is not None:
                    sources_inserted += 1
                    rev_id = int(cur.lastrowid)
                else:
                    rev_id = int(
                        connection.execute(
                            """SELECT occurrence_source_revision_id
                                 FROM occurrence_source_revisions
                                WHERE occurrence_source_id = ? AND revision_digest = ?""",
                            (sid, digest),
                        ).fetchone()[0]
                    )
                obs_digest = stable_digest("source_obs", rev_id, row["recorded_at"])
                obs_cur = connection.execute(
                    """INSERT INTO occurrence_source_revision_observations (
                           occurrence_source_id, occurrence_source_revision_id,
                           recorded_at, event_digest
                       ) VALUES (?, ?, ?, ?)
                       ON CONFLICT(occurrence_source_id, event_digest) DO NOTHING""",
                    (sid, rev_id, row["recorded_at"], obs_digest),
                )
                source_obs_inserted += obs_cur.rowcount

    return {
        "post_revisions_inserted": posts_inserted,
        "post_revision_observations_inserted": post_obs_inserted,
        "media_occurrence_revisions_inserted": occurrences_inserted,
        "media_occurrence_revision_observations_inserted": occ_obs_inserted,
        "occurrence_source_revisions_inserted": sources_inserted,
        "occurrence_source_revision_observations_inserted": source_obs_inserted,
    }
