"""Append-only location check records and read-only location listing."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from media_catalog.persistence.reads import DatabaseSource, read_connection
from media_catalog.persistence.support import (
    _volatile_params_to_strip,
    stable_digest,
    strip_volatile_url_params,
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
_URL_IN_DIAGNOSTIC_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def classify_remote_location_kind(url: str) -> str:
    """Return ``remote_refresh_handle`` only when volatile signing params are present."""
    from urllib.parse import parse_qsl, urlsplit

    try:
        parts = urlsplit(url)
    except ValueError:
        return "remote_direct"
    if not parts.query or not parts.hostname:
        return "remote_direct"
    param_keys = {k.lower() for k, _ in parse_qsl(parts.query, keep_blank_values=True)}
    volatile = _volatile_params_to_strip(parts.hostname, param_keys, None)
    return "remote_refresh_handle" if (param_keys & volatile) else "remote_direct"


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
    clean_etag = etag[:1000] if etag is not None else None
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
            clean_etag,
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
            clean_etag,
            expires_at,
            discovery_file_seed_id,
            clean_diagnostic,
            checked_at,
            digest,
        ),
    )
    return cursor.rowcount == 1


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
