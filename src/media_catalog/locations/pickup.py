"""Transient local pickup seed linking and O_NOFOLLOW verification."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.locations.checks import HASH_MODES, record_location_check
from media_catalog.persistence.support import now

_HASH_CHUNK_BYTES = 1024 * 1024


def link_discovery_file_seeds(
    database: CatalogDatabase,
    *,
    apply: bool = False,
    limit: int | None = None,
    session_id: int | None = None,
    clock: Callable[[], str] = now,
) -> dict[str, Any]:
    """Match ``discovery_file_seeds`` to ``media_occurrences`` via declared MD5/SHA-256.

    When ``session_id`` is provided, only seeds from that ``discovery_session_id``
    are matched (so single-file intake never re-scans the entire seed history).
    Records transient ``local_pickup`` sightings in ``location_checks`` without
    registering any ``managed_roots`` row and without copying any bytes.
    Note: ``ambiguous_sightings`` is the subset of ``matched_sightings`` that
    match more than one ``media_occurrence`` via shared declared hash.
    """
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")
    if session_id is not None and session_id <= 0:
        raise ValueError("session_id must be positive")
    connection = database.connection

    total_seeds = 0
    sightings_count = 0
    matched_sightings = 0
    historical_only_sightings = 0
    ambiguous_sightings = 0
    unmatched_sightings = 0
    unmatched_seed_ids: list[int] = []
    matched_occurrences: set[int] = set()
    already_in_assets_sightings = 0
    already_in_assets_distinct: set[int] = set()
    conflicting_seed_md5_groups = 0
    checks_to_insert = 0
    checks_inserted = 0

    def _run() -> None:
        nonlocal total_seeds, sightings_count
        nonlocal matched_sightings, historical_only_sightings
        nonlocal ambiguous_sightings, unmatched_sightings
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
        where_sql = " WHERE discovery_session_id = ?" if session_id is not None else ""
        where_params: tuple[object, ...] = (session_id,) if session_id is not None else ()
        sql = f"""WITH latest AS (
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
                       FROM discovery_file_seeds{where_sql}
                 )
                 SELECT discovery_file_seed_id, source_path, verified_md5,
                        verified_sha256, byte_size, observed_at
                   FROM latest
                  WHERE rn = 1
                  ORDER BY discovery_file_seed_id"""
        params: tuple[object, ...] = where_params
        if limit is not None:
            sql += " LIMIT ?"
            params = (*where_params, limit)
        sightings = connection.execute(sql, params).fetchall()
        sightings_count = len(sightings)

        for row in sightings:
            locator = str(row["source_path"])
            if not locator or len(locator) > 2000:
                raise ValueError(f"seed source_path length out of bounds (seed_id={row[0]})")

        current_md5_to_occs: dict[str, set[int]] = {}
        current_sha_to_occs: dict[str, set[int]] = {}
        for occ_row in connection.execute(
            """SELECT media_occurrence_id, declared_md5, declared_sha256
                 FROM media_occurrences
                WHERE (declared_md5 IS NOT NULL AND declared_md5 != '')
                   OR (declared_sha256 IS NOT NULL AND declared_sha256 != '')
                ORDER BY media_occurrence_id"""
        ):
            oid = int(occ_row[0])
            if occ_row[1]:
                current_md5_to_occs.setdefault(str(occ_row[1]).lower(), set()).add(oid)
            if occ_row[2]:
                current_sha_to_occs.setdefault(str(occ_row[2]).lower(), set()).add(oid)
        hist_md5_to_occs: dict[str, set[int]] = {}
        hist_sha_to_occs: dict[str, set[int]] = {}
        for rev_row in connection.execute(
            """SELECT DISTINCT media_occurrence_id, declared_md5, declared_sha256
                 FROM media_occurrence_revisions
                WHERE (declared_md5 IS NOT NULL AND declared_md5 != '')
                   OR (declared_sha256 IS NOT NULL AND declared_sha256 != '')"""
        ):
            oid = int(rev_row[0])
            if rev_row[1]:
                hist_md5_to_occs.setdefault(str(rev_row[1]).lower(), set()).add(oid)
            if rev_row[2]:
                hist_sha_to_occs.setdefault(str(rev_row[2]).lower(), set()).add(oid)
        sha_to_asset: dict[str, int] = {
            str(asset_row[1]).lower(): int(asset_row[0])
            for asset_row in connection.execute("SELECT asset_id, verified_sha256 FROM assets")
        }

        for row in sightings:
            md5 = str(row["verified_md5"])
            sha256 = str(row["verified_sha256"])
            current_ids = current_md5_to_occs.get(md5, set()) | current_sha_to_occs.get(
                sha256, set()
            )
            hist_ids = hist_md5_to_occs.get(md5, set()) | hist_sha_to_occs.get(sha256, set())
            occ_ids = sorted(current_ids | hist_ids)
            if not occ_ids:
                unmatched_sightings += 1
                unmatched_seed_ids.append(int(row["discovery_file_seed_id"]))
                continue
            matched_sightings += 1
            if not current_ids and hist_ids:
                historical_only_sightings += 1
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
        "historical_only_sightings": historical_only_sightings,
        "ambiguous_sightings": ambiguous_sightings,
        "unmatched_sightings": unmatched_sightings,
        "unmatched_seed_ids": unmatched_seed_ids,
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
