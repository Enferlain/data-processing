from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx


class ProviderError(RuntimeError):
    """Raised when post metadata cannot be retrieved from a provider."""

    def __init__(self, message: str, *, raw: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.raw = raw


class ProviderUnavailable(ProviderError):
    """Raised for a terminal tombstone such as deleted, private, or blocked."""

    def __init__(self, message: str, *, reason: str, raw: dict[str, Any]) -> None:
        super().__init__(message, raw=raw)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class ImageMetadata:
    index: int
    source_url: str
    width: int | None = None
    height: int | None = None
    alt_text: str | None = None


@dataclass(frozen=True, slots=True)
class AccountMetadata:
    account_id: str
    handle: str | None
    display_name: str | None
    bio: str | None
    profile_url: str | None
    avatar_url: str | None
    banner_url: str | None
    location: str | None
    website_url: str | None
    followers: int | None
    following: int | None
    verified: bool | None
    verification_type: str | None
    raw: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PostMetadata:
    post_id: str
    post_url: str
    text: str | None
    account: AccountMetadata | None
    created_at: str | None
    images: tuple[ImageMetadata, ...]
    raw: dict[str, Any]

    @property
    def author_id(self) -> str | None:
        return self.account.account_id if self.account else None

    @property
    def author_handle(self) -> str | None:
        return self.account.handle if self.account else None

    @property
    def author_name(self) -> str | None:
        return self.account.display_name if self.account else None


@dataclass(frozen=True, slots=True)
class TimelinePage:
    """One cursor page of an account's timeline (``/2/profile/<account>/statuses``).

    ``posts`` are the page's own-author status rows, normalized through the
    standard status shape; rows naming other authors (reposts) are skipped
    by the client and counted in ``foreign_author_rows``.  ``cursor_bottom``
    is None at the end of the timeline."""

    posts: tuple[PostMetadata, ...]
    cursor_bottom: str | None
    foreign_author_rows: int
    raw: dict[str, Any]


class FxTwitterClient:
    #: Ledger identity for timeline pages fetched through this client,
    #: matching the versions the x-enrichment ledger records for its runs.
    timeline_adapter_version = "fxtwitter-client-v1"
    timeline_schema_version = "fxtwitter-v2"
    #: Timeline continuation state is namespaced by this provider key:
    #: cursors from another provider are incompatible and never resumed.
    timeline_provider = "fxtwitter"

    def __init__(
        self,
        *,
        base_url: str = "https://api.fxtwitter.com",
        user_agent: str = "x-likes-archiver/0.1 (personal archive)",
        timeout: float = 30.0,
        attempts: int = 4,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._user_agent = user_agent
        self._attempts = attempts
        self._owns_client = client is None
        #: HTTP attempts consumed by the most recent fetch, transport
        #: retries included — a caller with a request budget reads this
        #: to count real network traffic, not pass-level fetch units.
        self.last_request_attempts = 0
        #: Per-attempt HTTP status codes for the most recent fetch, one
        #: entry per attempt (``None`` for transport errors) — the honest
        #: per-attempt ledger a caller needs to record what actually
        #: happened on the wire.
        self.last_status_codes: list[int | None] = []
        self._client = client or httpx.Client(
            base_url=base_url,
            follow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
        )

    def __enter__(self) -> FxTwitterClient:
        return self

    def __exit__(self, *_: object) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_status_response(self, post_id: str) -> httpx.Response:
        """Issue one unretried GET for ``/2/status/{post_id}`` and return the raw response.

        Works even when an injected ``httpx.Client`` has no ``base_url`` configured,
        leaving retries, pacing, and raw-envelope retention to the caller.
        """
        pid = post_id.strip()
        if not pid.isdigit():
            raise ValueError(f"x post id must be numeric digits, got {post_id!r}")
        return self._client.get(
            f"{self._base_url}/2/status/{pid}",
            headers={"User-Agent": self._user_agent, "Accept": "application/json"},
        )

    def fetch(self, post_id: str, *, attempts: int | None = None) -> PostMetadata:
        payload = self._get_json(f"/2/status/{post_id}", attempts=attempts)
        return normalize_fxtwitter(payload, expected_post_id=post_id)

    def fetch_profile(self, handle: str, *, attempts: int | None = None) -> AccountMetadata:
        """Resolve one handle to its live profile (FxTwitter v2
        ``/2/profile/{handle}``, bead data-processing-57g).

        The profile's numeric ``id`` is the stable account anchor; the
        handle is only today's spelling of it.  A 404 is a terminal
        tombstone (renamed, deleted, or suspended): the handle resolves to
        nothing TODAY, which never means the account is gone.
        """
        handle = handle.strip()
        if not handle:
            raise ValueError("profile handle must be a non-empty handle string")
        payload = self._get_json(f"/2/profile/{handle}", attempts=attempts)
        code = payload.get("code")
        if code == 404:
            message = payload.get("message") or "User not found"
            raise ProviderUnavailable(message, reason="user_not_found", raw=payload)
        if code != 200:
            message = payload.get("message") or "unexpected profile response"
            raise ProviderError(f"FxTwitter profile error: {message}", raw=payload)
        user = payload.get("user")
        if not isinstance(user, dict):
            raise ProviderError("FxTwitter profile response has no user object", raw=payload)
        account = _normalize_account(user)
        if account is None:
            raise ProviderError("FxTwitter profile has no stable account id", raw=payload)
        return account

    def fetch_statuses(
        self,
        account: str,
        *,
        count: int = 20,
        cursor: str | None = None,
        since: int | None = None,
        expected_author_id: str | None = None,
        attempts: int | None = None,
    ) -> TimelinePage:
        """One bounded timeline page for an account (FxTwitter v2
        ``/2/profile/{account}/statuses``).

        ``account`` is a handle or ``id:<rest_id>`` — the stable id form
        never drifts with renames.  ``since`` (Unix seconds) resumes from
        previously ingested territory: the endpoint answers 204 when
        nothing is newer, which reads as an empty page.  With
        ``expected_author_id`` every row's author is verified against that
        stable id before inclusion; foreign rows (reposts) are skipped and
        counted, and a page whose rows name a different author entirely
        raises the tombstone the caller records honestly.  A 404 is the
        measured profile-backend blind spot (live accounts miss), so it
        classifies as a tombstone for THIS pass — never as an
        absence-of-works verdict; 5xx and transport errors stay retryable
        through the shared policy."""

        account_ref = account.strip()
        if not account_ref:
            raise ValueError("timeline account must be a non-empty string")
        page_size = max(1, min(100, count))
        params: dict[str, Any] = {"count": page_size}
        if cursor:
            params["cursor"] = cursor
        if since is not None:
            params["since"] = int(since)
        payload = self._get_json(
            f"/2/profile/{account_ref}/statuses",
            attempts=attempts,
            params=params,
        )
        code = payload.get("code")
        if code == 204:
            return TimelinePage(posts=(), cursor_bottom=None, foreign_author_rows=0, raw=payload)
        if code == 404:
            message = payload.get("message") or "Timeline unavailable"
            raise ProviderUnavailable(message, reason="timeline_not_found", raw=payload)
        if code != 200:
            message = payload.get("message") or "unexpected timeline response"
            raise ProviderError(f"FxTwitter timeline error: {message}", raw=payload)
        rows = payload.get("results")
        if not isinstance(rows, list):
            raise ProviderError("FxTwitter timeline response has no results", raw=payload)
        raw_cursor = payload.get("cursor")
        bottom = None
        if isinstance(raw_cursor, dict):
            value = raw_cursor.get("bottom")
            if isinstance(value, str) and value.strip():
                bottom = value.strip()
        posts: list[PostMetadata] = []
        foreign = 0
        for row in rows:
            if not isinstance(row, dict):
                raise ProviderError("FxTwitter timeline row is not an object", raw=payload)
            row_id = _string(row, "id")
            if row_id is None:
                raise ProviderError("FxTwitter timeline row has no id", raw=payload)
            author = row.get("author") if isinstance(row.get("author"), dict) else {}
            row_author_id = _string(author, "id")
            if expected_author_id is not None and row_author_id != expected_author_id:
                foreign += 1
                continue
            posts.append(normalize_fxtwitter({"code": 200, "status": row}, expected_post_id=row_id))
        return TimelinePage(
            posts=tuple(posts),
            cursor_bottom=bottom,
            foreign_author_rows=foreign,
            raw=payload,
        )

    def _get_json(
        self,
        path: str,
        *,
        attempts: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """GET one JSON payload under the shared retry/backoff policy.

        ``attempts`` bounds this fetch's total HTTP attempts from above —
        a caller with a remaining request budget passes it so a retrying
        fetch can never spend more than the budget allows (the budget is
        enforced inside this loop, not after it).  The attempt count and
        per-attempt status codes are left on ``last_request_attempts`` /
        ``last_status_codes`` for the caller's per-attempt ledger.
        """
        attempt_cap = self._attempts if attempts is None else max(1, min(self._attempts, attempts))
        response: httpx.Response | None = None
        self.last_request_attempts = 0
        self.last_status_codes = []
        for attempt in range(attempt_cap):
            self.last_request_attempts += 1
            try:
                response = self._client.get(path, params=params)
            except httpx.RequestError as error:
                self.last_status_codes.append(None)
                if attempt + 1 == attempt_cap:
                    raise ProviderError(f"FxTwitter request failed: {error}") from error
                time.sleep(2**attempt)
                continue

            self.last_status_codes.append(response.status_code)
            if response.status_code not in {429, 500, 502, 503, 504}:
                break
            if attempt + 1 < attempt_cap:
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
                time.sleep(delay)

        if response is None:
            raise ProviderError("FxTwitter returned no response")
        try:
            payload = response.json()
        except ValueError as error:
            raise ProviderError(
                f"FxTwitter returned HTTP {response.status_code}: {response.text[:200]}"
            ) from error
        if not isinstance(payload, dict):
            raise ProviderError("FxTwitter returned an unexpected response body")
        return payload


def normalize_fxtwitter(payload: dict[str, Any], *, expected_post_id: str) -> PostMetadata:
    """Normalize FxTwitter v2 while retaining the complete original response."""
    # FxTwitter renamed this object from ``tweet`` to ``status``. Accept both
    # because saved responses from either API generation remain useful input.
    status = payload.get("status")
    if not isinstance(status, dict):
        status = payload.get("tweet")
    if not isinstance(status, dict):
        # FxTwitter answers an unresolvable post with HTTP 404 and a
        # null-status ``{"code": 404}`` payload, and a protected post
        # with HTTP 401 in the same shape — both are terminal lookup
        # results (we never authenticate), never retryable errors.  The
        # profile path classifies the 404 shape explicitly; missing the
        # post-path classification made the posts channel re-fetch dead
        # posts until each account's budget burned out (bead
        # data-processing-4wg).
        application_code = payload.get("code")
        if application_code == 404:
            not_found = payload.get("message") or "Post not found"
            raise ProviderUnavailable(not_found, reason="post_not_found", raw=payload)
        if application_code == 401:
            protected = payload.get("message") or "Post requires authentication"
            raise ProviderUnavailable(protected, reason="post_protected", raw=payload)
        message = payload.get("message") or payload.get("error") or "missing tweet data"
        raise ProviderError(f"FxTwitter could not resolve the post: {message}", raw=payload)

    status_type = _string(status, "type")
    if status_type == "tombstone":
        reason = _string(status, "reason") or "unavailable"
        message = _string(status, "message") or f"Post is {reason}"
        raise ProviderUnavailable(message, reason=reason, raw=payload)
    if payload.get("code") != 200 or status_type not in {None, "status"}:
        message = payload.get("message") or f"unexpected status type: {status_type}"
        raise ProviderError(f"FxTwitter could not resolve the post: {message}", raw=payload)

    author = status.get("author") if isinstance(status.get("author"), dict) else {}
    account = _normalize_account(author)
    media = status.get("media") if isinstance(status.get("media"), dict) else {}
    photos_value = media.get("photos")
    photos = photos_value if isinstance(photos_value, list) else []
    images: list[ImageMetadata] = []
    for index, photo in enumerate(photos, start=1):
        if not isinstance(photo, dict):
            continue
        source_url = _string(photo, "url", "media_url_https", "media_url")
        if not source_url:
            continue
        images.append(
            ImageMetadata(
                index=index,
                source_url=source_url,
                width=_integer(photo, "width"),
                height=_integer(photo, "height"),
                alt_text=_string(photo, "altText", "alt_text"),
            )
        )

    post_id = _string(status, "id") or expected_post_id
    return PostMetadata(
        post_id=post_id,
        post_url=_string(status, "url") or f"https://x.com/i/web/status/{post_id}",
        text=_string(status, "text"),
        account=account,
        created_at=_string(status, "created_at", "createdAt"),
        images=tuple(images),
        raw=payload,
    )


def _normalize_account(author: dict[str, Any]) -> AccountMetadata | None:
    account_id = _string(author, "id")
    if account_id is None:
        return None

    website = author.get("website")
    if isinstance(website, dict):
        website_url = _string(website, "url", "expanded_url")
    else:
        website_url = str(website).strip() if website is not None else None

    verification = author.get("verification")
    verification_data = verification if isinstance(verification, dict) else {}
    verified_value = verification_data.get("verified", author.get("verified"))

    return AccountMetadata(
        account_id=account_id,
        handle=_string(author, "screen_name", "handle", "username"),
        display_name=_text(author, "name"),
        bio=_text(author, "description", "bio"),
        profile_url=_string(author, "url"),
        avatar_url=_string(author, "avatar_url", "profile_image_url_https"),
        banner_url=_string(author, "banner_url", "profile_banner_url"),
        location=_text(author, "location"),
        website_url=website_url,
        followers=_integer(author, "followers"),
        following=_integer(author, "following"),
        verified=_boolean(verified_value),
        verification_type=_string(verification_data, "type"),
        raw=author,
    )


def _string(data: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = data.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _text(data: dict[str, Any], *keys: str) -> str | None:
    """Return text while preserving the meaningful present-but-empty distinction."""
    for key in keys:
        if key in data and data[key] is not None:
            return str(data[key]).strip()
    return None


def _boolean(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1"}:
            return True
        if normalized in {"false", "0"}:
            return False
    return None


def _integer(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
