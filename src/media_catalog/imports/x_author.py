"""X author objects: the shared field mapping over retained payload shapes.

Three retained payload shapes carry X author data (the audit's a24 finding:
the live snapshots dropped them, the raws kept them):

- x-likes-db account raws store the FxTwitter author object verbatim
  (``raw=author`` in the vendored provider's account normalization).
- x-likes-db post raws store the full FxTwitter response, with the author at
  ``status.author`` — or ``tweet.author`` for saved responses from the older
  API generation (``status`` was renamed from ``tweet``).
- xarchive bookmark raws store the bookmark verbatim, author at ``author``
  with ``user_id``/``screen_name`` keys.

The two author dialects disagree on ``url``: FxTwitter authors use it as the
profile URL (website nested as ``website``), xarchive authors use it as the
bio website (profile at ``profile_url``).  The mappings stay separate for
that reason; both are case-preserving and never fabricate values.
"""

from __future__ import annotations

import json
from typing import Any

PROFILE_KEYS = (
    "handle",
    "display_name",
    "bio",
    "location",
    "website_url",
    "profile_url",
    "avatar_url",
    "banner_url",
    "followers",
    "following",
    "verified",
    "verification_type",
)


def extract_x_author(
    payload: bytes, source_schema: str, object_kind: str
) -> tuple[str | None, dict[str, Any] | None]:
    """Extract (numeric author id, author fields) from one retained raw.

    Returns ``(None, None)`` when the payload is not the expected shape;
    callers skip and count those rather than fail the walk.
    """
    try:
        document = json.loads(payload)
    except (TypeError, ValueError):
        return None, None
    if not isinstance(document, dict):
        return None, None

    if source_schema == "xarchive":
        author = document.get("author")
        if not isinstance(author, dict):
            return None, None
        author_id = _text(author, "user_id", "id")
        if author_id is None:
            return None, None
        fields = xarchive_author_fields(author)
        # The exporter fabricates these placeholders when the real values
        # were unavailable; the import strips them, so recovery must too.
        if fields["handle"] == f"user_{author_id}":
            fields["handle"] = None
        if fields["display_name"] == f"User {author_id}":
            fields["display_name"] = None
        return author_id, fields

    if source_schema != "x-likes-db":
        return None, None
    author: object = document
    if object_kind != "account":
        # Post raws wrap the author in the full response: unwrap either
        # API generation, then the author object.
        status: object = document.get("status")
        if not isinstance(status, dict):
            status = document.get("tweet")
        author = status.get("author") if isinstance(status, dict) else None
    if not isinstance(author, dict):
        return None, None
    author_id = _text(author, "id", "user_id")
    if author_id is None:
        return None, None
    return author_id, fx_author_fields(author)


def xarchive_author_fields(author: dict[str, Any]) -> dict[str, Any]:
    """Bookmark-export author keys, exactly imports/xarchive.py's mapping.

    Key-for-key identical so a backfill re-derivation of an imported
    observation always matches the imported snapshot's content digest:
    shared keys, shared precedence, no extra fallbacks.
    """
    return {
        "handle": _text(author, "screen_name"),
        "display_name": _text(author, "name"),
        "bio": _text(author, "description"),
        "location": _text(author, "location"),
        "website_url": _text(author, "url"),
        "profile_url": _text(author, "profile_url"),
        "avatar_url": _text(author, "profile_image_url"),
        "banner_url": _text(author, "profile_banner_url"),
        "followers": _integer(author, "followers_count"),
        "following": _integer(author, "following_count"),
        "verified": _boolean(author.get("verified")),
        "verification_type": None,
    }


def fx_author_fields(author: dict[str, Any]) -> dict[str, Any]:
    """FxTwitter author keys (the vendored provider's own mapping)."""
    website = author.get("website")
    if isinstance(website, dict):
        website_url = _text(website, "expanded_url", "url")
    else:
        website_url = _text(author, "website")
    verification = author.get("verification")
    if isinstance(verification, dict):
        verified_value = verification.get("verified", author.get("verified"))
        verification_type = _text(verification, "type")
    else:
        verified_value = author.get("verified")
        verification_type = None
    return {
        "handle": _text(author, "screen_name", "handle", "username"),
        "display_name": _text(author, "name"),
        "bio": _text(author, "description", "bio"),
        "location": _text(author, "location"),
        "website_url": website_url,
        # FxTwitter authors carry the profile at ``url``.
        "profile_url": _text(author, "url"),
        "avatar_url": _text(author, "avatar_url", "profile_image_url_https"),
        "banner_url": _text(author, "banner_url", "profile_banner_url"),
        "followers": _integer(author, "followers", "followers_count"),
        "following": _integer(author, "following", "following_count"),
        "verified": _boolean(verified_value),
        "verification_type": verification_type,
    }


def _text(data: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = data.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _integer(data: dict[str, Any], *keys: str) -> int | None:
    value = _text(data, *keys)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _boolean(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    return None
