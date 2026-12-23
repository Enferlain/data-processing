"""Resolve supported-site URLs into adapter operations and targets.

Pure parsing, no network: every grammar below mirrors the canonical URL a
normalizer already produces for its platform, so a URL the catalog itself
would write is always a URL the catalog can read back.  The resolution maps
a pasted link to ``(platform, operation, target)`` for the existing metadata
sync surfaces; media bytes stay on the managed-asset pipeline that the
synced occurrences feed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import NoReturn
from urllib.parse import parse_qs, urlsplit

from media_catalog.adapters.contracts import AdapterOperation
from media_catalog.links import BOORU_INSTANCES

_DIGITS = re.compile(r"^[1-9][0-9]*$")
_SERVICE = re.compile(r"^[a-z][a-z0-9_-]*$")
_SANKAKU_ID = re.compile(r"^[A-Za-z0-9]{4,32}$")


class LinkResolutionError(ValueError):
    """A URL no supported platform claims, with an actionable message."""


@dataclass(frozen=True, slots=True)
class ResolvedLink:
    platform: str
    operation: AdapterOperation
    target: str
    canonical_url: str
    instance_note: str | None = None


def _fail(url: str, detail: str) -> NoReturn:
    raise LinkResolutionError(f"unsupported url ({detail}): {url}")


def _post_id(value: str) -> str:
    if not _DIGITS.match(value):
        raise LinkResolutionError(f"not a numeric post id: {value!r}")
    return value


def _split(url: str) -> tuple[str, list[str], dict[str, list[str]]]:
    try:
        parts = urlsplit(url.strip())
    except ValueError as error:
        raise LinkResolutionError(f"unparseable url: {url}") from error
    if parts.scheme != "https":
        _fail(url, "https url required")
    hostname = parts.hostname
    if not hostname:
        _fail(url, "https url required")
    host = hostname.lower().rstrip(".")
    path = [segment for segment in parts.path.split("/") if segment]
    return host, path, parse_qs(parts.query)


def _query_post_id(query: dict[str, list[str]], url: str) -> str:
    page = query.get("page", [""])[-1]
    view = query.get("s", [""])[-1]
    post_id = query.get("id", [""])[-1]
    if (page, view) != ("post", "view") or not post_id:
        _fail(url, "not a gelbooru-family post url")
    return _post_id(post_id)


# ── Per-platform resolvers ───────────────────────────────────────────────


# Host vocabulary has one owner: links.BOORU_INSTANCES.  Each resolver family
# derives its host table from it, so a host the URL recognizer learns is a
# host resolution accepts, with the family's URL grammar deciding behavior.
_DANBOORU_FAMILY_PLATFORMS = frozenset({"danbooru", "aibooru", "sharkgone"})
_DANBOORU_HOST_PLATFORMS = {
    host: platform
    for host, platform in BOORU_INSTANCES.items()
    if platform in _DANBOORU_FAMILY_PLATFORMS
}


def _danbooru_family(
    url: str, host: str, path: list[str], query: dict[str, list[str]]
) -> ResolvedLink:
    del query
    platform = _DANBOORU_HOST_PLATFORMS[host]
    segments = [segment for segment in path if segment not in {"en", "ja"}]
    # Legacy /post/show/<id> pages still resolve to the same post identity
    # as /posts/<id> (the link recognizer already accepts both).
    if segments[:2] == ["post", "show"] and len(segments) == 3:
        segments = ["posts", segments[2]]
    kind = segments[0] if segments else ""
    if kind != "posts" or len(segments) != 2:
        _fail(url, f"expected /posts/<id> on {host}")
    post_id = _post_id(segments[1].removesuffix(".json"))
    return ResolvedLink(
        platform=platform,
        operation=AdapterOperation.FETCH_POST,
        target=post_id,
        canonical_url=f"https://{host}/posts/{post_id}",
    )


_E621_HOST_PLATFORMS = {
    host: platform for host, platform in BOORU_INSTANCES.items() if platform in {"e621", "e926"}
}


def _e621_family(url: str, host: str, path: list[str], query: dict[str, list[str]]) -> ResolvedLink:
    del query
    platform = _E621_HOST_PLATFORMS[host]
    segments = [segment for segment in path if segment not in {"en"}]
    if segments[:2] == ["post", "show"] and len(segments) == 3:
        segments = ["posts", segments[2]]
    if len(segments) != 2 or segments[0] != "posts":
        _fail(url, f"expected /posts/<id> on {host}")
    post_id = _post_id(segments[1].removesuffix(".json"))
    return ResolvedLink(
        platform=platform,
        operation=AdapterOperation.FETCH_POST,
        target=post_id,
        canonical_url=f"https://{host}/posts/{post_id}",
    )


_GELBOORU_QUERY_PLATFORMS = frozenset({"gelbooru", "safebooru", "rule34"})
_GELBOORU_HOSTS = {
    host: platform
    for host, platform in BOORU_INSTANCES.items()
    if platform in _GELBOORU_QUERY_PLATFORMS
}


def _gelbooru_family(
    url: str, host: str, path: list[str], query: dict[str, list[str]]
) -> ResolvedLink:
    del path
    platform = _GELBOORU_HOSTS[host]
    post_id = _query_post_id(query, url)
    canonical_host = "rule34.xxx" if platform == "rule34" else host
    return ResolvedLink(
        platform=platform,
        operation=AdapterOperation.FETCH_POST,
        target=post_id,
        canonical_url=(f"https://{canonical_host}/index.php?page=post&s=view&id={post_id}"),
    )


def _pixiv(url: str, host: str, path: list[str], query: dict[str, list[str]]) -> ResolvedLink:
    del host
    segments = [segment for segment in path if segment != "en"]
    if len(segments) == 2 and segments[0] == "artworks":
        post_id = _post_id(segments[1])
    elif segments == ["member_illust.php"] and query.get("illust_id"):
        post_id = _post_id(query["illust_id"][-1])
    else:
        _fail(url, "expected /artworks/<id> (or member_illust.php?illust_id=)")
    return ResolvedLink(
        platform="pixiv",
        operation=AdapterOperation.FETCH_POST,
        target=post_id,
        canonical_url=f"https://www.pixiv.net/artworks/{post_id}",
    )


def _sankaku(url: str, host: str, path: list[str], query: dict[str, list[str]]) -> ResolvedLink:
    del query
    del host
    segments = [segment for segment in path if not re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", segment)]
    if len(segments) != 2 or segments[0] != "posts":
        _fail(url, "expected /posts/<id> on sankaku")
    post_id = segments[1].removesuffix(".json")
    if not _SANKAKU_ID.match(post_id):
        raise LinkResolutionError(f"not a sankaku post id: {post_id!r}")
    return ResolvedLink(
        platform="sankaku",
        operation=AdapterOperation.FETCH_POST,
        target=post_id,
        canonical_url=f"https://sankaku.app/posts/{post_id}",
    )


def _pawchive(url: str, host: str, path: list[str], query: dict[str, list[str]]) -> ResolvedLink:
    del query
    del host
    if len(path) != 5 or path[1] != "user" or path[3] != "post":
        _fail(url, "expected /<service>/user/<id>/post/<id> on pawchive")
    service, _, user_id, _, post_id = path
    if not _SERVICE.match(service) or not _DIGITS.match(user_id) or not _DIGITS.match(post_id):
        raise LinkResolutionError("pawchive url ids must be a service and numeric ids")
    target = f"{service}:{user_id}:{post_id}"
    return ResolvedLink(
        platform="pawchive",
        operation=AdapterOperation.FETCH_POST,
        target=target,
        canonical_url=f"https://pawchive.pw/{service}/user/{user_id}/post/{post_id}",
    )


_X_HOSTS = frozenset({"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"})


def _x(url: str, host: str, path: list[str], query: dict[str, list[str]]) -> ResolvedLink:
    del host, query
    if len(path) == 3 and path[1] == "status":
        post_id = _post_id(path[2])
        return ResolvedLink(
            platform="x",
            operation=AdapterOperation.FETCH_POST,
            target=post_id,
            canonical_url=f"https://x.com/i/status/{post_id}",
        )
    if len(path) == 4 and path[0] == "i" and path[1] == "web" and path[2] == "status":
        post_id = _post_id(path[3])
        return ResolvedLink(
            platform="x",
            operation=AdapterOperation.FETCH_POST,
            target=post_id,
            canonical_url=f"https://x.com/i/status/{post_id}",
        )
    _fail(url, "expected an x.com status URL (/<handle>/status/<id> or /i/status/<id>)")


def _platform_hosts(platform: str) -> tuple[str, ...]:
    """Every known host of one platform, from the recognizer's vocabulary."""
    return tuple(host for host, value in BOORU_INSTANCES.items() if value == platform)


_HOST_RESOLVERS = {
    **dict.fromkeys(_DANBOORU_HOST_PLATFORMS, _danbooru_family),
    **dict.fromkeys(_E621_HOST_PLATFORMS, _e621_family),
    **dict.fromkeys(_platform_hosts("sankaku"), _sankaku),
    **dict.fromkeys(_platform_hosts("pawchive"), _pawchive),
    **dict.fromkeys(_X_HOSTS, _x),
    "www.pixiv.net": _pixiv,
    "pixiv.net": _pixiv,
}


def resolve_link(url: str) -> ResolvedLink:
    """Resolve a supported-site URL to its platform, operation, and target."""

    host, path, query = _split(url)
    if host in _GELBOORU_HOSTS:
        return _gelbooru_family(url, host, path, query)
    resolver = _HOST_RESOLVERS.get(host)
    if resolver is None:
        _fail(url, f"no supported platform claims {host}")
    return resolver(url, host, path, query)


RESOLVED_PLATFORMS: frozenset[str] = frozenset(
    {
        "danbooru",
        "aibooru",
        "sharkgone",
        "e621",
        "e926",
        "gelbooru",
        "safebooru",
        "rule34",
        "pixiv",
        "sankaku",
        "pawchive",
        "x",
    }
)

#: Subset of ``RESOLVED_PLATFORMS`` backed by a MetadataAdapter ``FETCH_POST``
#: path.  ``x`` URLs resolve to canonical status identifiers but single-status
#: retrieval lives outside ``adapters/`` (FxTwitter in ``x_likes``) and must
#: not be scheduled into Wave B ``fetch_post`` steps.
FETCHABLE_PLATFORMS: frozenset[str] = RESOLVED_PLATFORMS - {"x"}
