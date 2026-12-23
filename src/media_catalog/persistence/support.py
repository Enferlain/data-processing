from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from media_catalog.database import CatalogDatabase

#: The shared image predicate: provider image/* mime spellings plus the X
#: vocabulary (photo, animated_gif) — both are downloadable images under
#: the media policies.
IMAGE_MEDIA_SQL = "(mo.media_type LIKE 'image%' OR mo.media_type IN ('photo', 'animated_gif'))"

#: Provider-specific volatile signing query parameter sets. Parameters on
#: unknown hosts/providers are NEVER stripped so content-identifying params
#: cannot silently collide.
_SANKAKU_VOLATILE_PARAMS = frozenset({"e", "expires", "m", "token"})
_AWS_V4_PRESIGN_PARAMS = frozenset(
    {
        "x-amz-signature",
        "x-amz-security-token",
        "x-amz-credential",
        "x-amz-date",
        "x-amz-expires",
        "x-amz-signedheaders",
    }
)
_CLOUDFRONT_PRESIGN_PARAMS = frozenset({"policy", "signature", "key-pair-id", "expires"})


def _volatile_params_to_strip(
    host: str, param_keys_lower: set[str], platform: str | None
) -> frozenset[str]:
    del platform  # Strip strictly by verified host or explicit presign family.
    lower_host = host.lower().rstrip(".")
    if lower_host == "sankakucomplex.com" or lower_host.endswith(".sankakucomplex.com"):
        return _SANKAKU_VOLATILE_PARAMS
    if "x-amz-signature" in param_keys_lower:
        return _AWS_V4_PRESIGN_PARAMS
    if {"key-pair-id", "signature"}.issubset(param_keys_lower) and (
        "policy" in param_keys_lower or "expires" in param_keys_lower
    ):
        return _CLOUDFRONT_PRESIGN_PARAMS
    return frozenset()


def strip_volatile_url_params(url: str | None, *, platform: str | None = None) -> str | None:
    """Return ``url`` without userinfo, fragment, or host/family-specific signing params.

    Unknown hosts preserve their exact query string verbatim so content-identifying
    parameters cannot silently collide or be re-encoded.
    """
    if url is None or not url:
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        return "[redacted]"
    if not parts.scheme and not parts.netloc:
        return url
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        return "[redacted]"
    netloc = f"{host}:{port}" if port is not None else host
    if not parts.query:
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    drop = _volatile_params_to_strip(parts.hostname or "", {k.lower() for k, _ in pairs}, platform)
    if not drop:
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
    filtered_query = [(key, value) for key, value in pairs if key.lower() not in drop]
    return urlunsplit((parts.scheme, netloc, parts.path, urlencode(filtered_query), ""))


def strip_volatile_variants_json(
    variants_json: str | None, *, platform: str | None = None
) -> str | None:
    """Strip provider-specific signing query params from URLs inside ``variants_json``."""
    if variants_json is None or not variants_json:
        return variants_json
    try:
        parsed = json.loads(variants_json)
    except (TypeError, ValueError):
        return variants_json

    def _scrub(node: object) -> object:
        if isinstance(node, dict):
            return {
                key: (
                    strip_volatile_url_params(value, platform=platform)
                    if isinstance(value, str) and key.lower() in {"url", "preview_url", "src"}
                    else _scrub(value)
                )
                for key, value in node.items()
            }
        if isinstance(node, list):
            return [_scrub(item) for item in node]
        return node

    return json.dumps(_scrub(parsed), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def caller_connection(database: CatalogDatabase) -> sqlite3.Connection:
    return database.connection


def platform_id(connection: sqlite3.Connection, platform: str) -> int:
    row = connection.execute(
        "SELECT platform_id FROM platforms WHERE platform_key = ?", (platform,)
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown catalog platform: {platform}")
    return int(row[0])


def stable_digest(*parts: object) -> str:
    """A stable content digest over the given parts (JSON-encoded, sorted keys)."""
    encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def inserted_id(cursor: sqlite3.Cursor) -> int:
    if cursor.lastrowid is None:
        raise sqlite3.DatabaseError("insert did not produce a row identifier")
    return cursor.lastrowid


@dataclass(frozen=True, slots=True)
class WriteResult:
    id: int
    outcome: str
