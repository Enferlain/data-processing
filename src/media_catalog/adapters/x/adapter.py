"""X (FxTwitter) single-post metadata adapter.

Wraps ``x_likes.provider.FxTwitterClient`` behind the standard ``Adapter``
contract:

- single unretried HTTP GET per ``fetch()`` call via
  ``FxTwitterClient.fetch_status_response()`` so ``RequestGate`` owns pacing,
  retries, request accounting, and raw-envelope retention (including 404/401
  tombstones);
- delegates payload parsing and tombstone classification to
  ``x_likes.provider.normalize_fxtwitter()``;
- normalizes RFC-2822 and ISO-8601 Twitter timestamps to UTC ISO-8601 ``Z``.
"""

from __future__ import annotations

import datetime as _datetime
import json
from collections.abc import Callable, Mapping
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from media_catalog.adapters.contracts import (
    AdapterFailure,
    AdapterOperation,
    AdapterOutcome,
    AdapterRequest,
    NormalizedItem,
    NormalizedPage,
    ResponseEnvelope,
    stable_id,
    status_failure,
)
from media_catalog.adapters.x.config import (
    ADAPTER_VERSION,
    MAX_RESPONSE_BYTES,
    MINIMUM_INTERVAL_SECONDS,
    PROVIDER_KEY,
    SCHEMA_VERSION,
    X,
    XInstance,
)
from x_likes.provider import (
    FxTwitterClient,
    ProviderError,
    ProviderUnavailable,
    normalize_fxtwitter,
)

__all__ = [
    "ADAPTER_VERSION",
    "MAX_RESPONSE_BYTES",
    "MINIMUM_INTERVAL_SECONDS",
    "PROVIDER_KEY",
    "SCHEMA_VERSION",
    "X",
    "XAdapter",
    "XInstance",
]

_ALLOWED_HEADERS = frozenset({"content-type", "retry-after", "x-rate-limit"})


def _public_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items() if key.lower() in _ALLOWED_HEADERS}


def _utc_now() -> str:
    return (
        _datetime.datetime.now(_datetime.UTC)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _normalize_twitter_timestamp(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = _datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_datetime.UTC)
    return parsed.astimezone(_datetime.UTC).isoformat().replace("+00:00", "Z")


def _extract_profile_links(account: Any) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    website = getattr(account, "website_url", None)
    if isinstance(website, str) and website.strip():
        url = website.strip()
        seen.add(("account.website", url))
        links.append({"url": url, "source_context": "account.website"})
    raw = getattr(account, "raw", None)
    raw_desc = raw.get("raw_description") if isinstance(raw, dict) else None
    facets = raw_desc.get("facets") if isinstance(raw_desc, dict) else None
    if isinstance(facets, list):
        for facet in facets:
            if not isinstance(facet, dict) or facet.get("type") != "url":
                continue
            replacement = facet.get("replacement") or facet.get("original")
            if isinstance(replacement, str) and replacement.startswith(("http://", "https://")):
                url = replacement.strip()
                key = ("account.bio", url)
                if key not in seen:
                    seen.add(key)
                    links.append({"url": url, "source_context": "account.bio"})
    return links


class XAdapter:
    """Anonymous FxTwitter v2 single-post adapter implementing ``Adapter``."""

    provider_key = PROVIDER_KEY
    instance_key = PROVIDER_KEY
    adapter_version = ADAPTER_VERSION
    schema_version = SCHEMA_VERSION

    def __init__(
        self,
        instance: XInstance = X,
        *,
        client: httpx.Client,
        clock: Callable[[], str] | None = None,
    ) -> None:
        self.instance = instance
        self._fx = FxTwitterClient(
            base_url=instance.base_url,
            user_agent=instance.user_agent,
            timeout=instance.request_timeout_seconds,
            attempts=1,
            client=client,
        )
        self._clock = clock or _utc_now

    @property
    def minimum_interval_seconds(self) -> float:
        return self.instance.minimum_interval_seconds

    def fetch(self, request: AdapterRequest) -> ResponseEnvelope:
        if request.operation is not AdapterOperation.FETCH_POST:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                f"x adapter supports only fetch_post, got {request.operation.value}",
            )
        post_id = stable_id(request.target, "x post id")
        try:
            response = self._fx.fetch_status_response(post_id)
        except httpx.TimeoutException as error:
            raise AdapterFailure(
                AdapterOutcome.TRANSIENT_PROVIDER,
                f"fxtwitter request timed out: {error}",
            ) from error
        except httpx.RequestError as error:
            raise AdapterFailure(
                AdapterOutcome.TRANSIENT_PROVIDER,
                f"fxtwitter transport error: {error}",
            ) from error
        if len(response.content) > self.instance.max_response_bytes:
            raise AdapterFailure(
                AdapterOutcome.RESPONSE_TOO_LARGE,
                "fxtwitter response exceeded max_response_bytes",
                status_code=response.status_code,
            )
        return ResponseEnvelope(
            provider=PROVIDER_KEY,
            instance=self.instance_key,
            operation=AdapterOperation.FETCH_POST,
            request_identity=f"x:fetch_post:{post_id}",
            status_code=response.status_code,
            headers=_public_headers(response.headers),
            payload=response.content or b"{}",
            observed_at=self._clock(),
            adapter_version=self.adapter_version,
            schema_version=self.schema_version,
            request_target=f"post:{post_id}",
        )

    def normalize(self, response: ResponseEnvelope) -> NormalizedPage:
        if response.provider != PROVIDER_KEY:
            raise ValueError(f"unexpected provider {response.provider!r} for XAdapter")
        if response.instance != self.instance_key:
            raise ValueError(f"unexpected instance {response.instance!r} for XAdapter")
        if response.schema_version != self.schema_version:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                f"unsupported x schema_version {response.schema_version!r}",
                status_code=response.status_code,
            )
        if response.operation is not AdapterOperation.FETCH_POST:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                f"x adapter supports only fetch_post, got {response.operation.value}",
                status_code=response.status_code,
            )
        if response.status_code in {403, 429} or response.status_code >= 500:
            failure = status_failure(response.status_code)
            if failure is not None:
                raise failure
        try:
            body = json.loads(response.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            failure = status_failure(response.status_code)
            if failure is not None:
                raise failure from error
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "fxtwitter returned invalid JSON",
                status_code=response.status_code,
            ) from error
        if not isinstance(body, dict):
            failure = status_failure(response.status_code)
            if failure is not None:
                raise failure
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "fxtwitter payload must be a JSON object",
                status_code=response.status_code,
            )

        expected_from_target: str | None = None
        if response.request_target and response.request_target.startswith("post:"):
            candidate = response.request_target.removeprefix("post:").strip()
            if candidate.isdigit():
                expected_from_target = candidate
        if expected_from_target is not None:
            expected_post_id = expected_from_target
        else:
            raw_obj = body.get("status") or body.get("tweet")
            raw_id = raw_obj.get("id") if isinstance(raw_obj, dict) else None
            expected_post_id = str(raw_id) if raw_id is not None else "0"

        try:
            meta = normalize_fxtwitter(body, expected_post_id=expected_post_id)
        except ProviderUnavailable as error:
            reason = getattr(error, "reason", "") or ""
            outcome = AdapterOutcome.DELETED if "deleted" in reason else AdapterOutcome.UNAVAILABLE
            raise AdapterFailure(outcome, str(error), status_code=response.status_code) from error
        except ProviderError as error:
            if response.status_code < 200 or response.status_code >= 300:
                failure = status_failure(response.status_code)
                if failure is not None:
                    raise failure from error
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                str(error),
                status_code=response.status_code,
            ) from error

        if expected_from_target is not None and meta.post_id != expected_from_target:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "fxtwitter returned a different post id than requested",
                status_code=response.status_code,
            )

        items: list[NormalizedItem] = [
            NormalizedItem(
                object_kind="post",
                native_id=meta.post_id,
                data={
                    "platform": PROVIDER_KEY,
                    "canonical_url": meta.post_url,
                    "text": meta.text,
                    "created_at": _normalize_twitter_timestamp(meta.created_at),
                    "availability": "available",
                },
            )
        ]
        account = meta.account
        if account is not None:
            profile_url = account.profile_url or (
                f"https://x.com/{account.handle}" if account.handle else None
            )
            acct_data: dict[str, Any] = {
                "platform": PROVIDER_KEY,
                "canonical_url": profile_url,
                "handle": account.handle,
                "display_name": account.display_name,
                "bio": account.bio,
                "avatar_url": account.avatar_url,
                "banner_url": account.banner_url,
                "followers": account.followers,
                "following": account.following,
                "availability": "available",
            }
            ext_links = _extract_profile_links(account)
            if ext_links:
                acct_data["external_links"] = ext_links
            items.append(
                NormalizedItem(
                    object_kind="account",
                    native_id=account.account_id,
                    data=acct_data,
                )
            )
            items.append(
                NormalizedItem(
                    object_kind="post_participant",
                    native_id=f"{meta.post_id}:author:{account.account_id}",
                    data={
                        "platform": PROVIDER_KEY,
                        "post_id": meta.post_id,
                        "account_id": account.account_id,
                        "role": "author",
                    },
                )
            )
        for image in meta.images:
            source_key = f"fxtwitter:{image.index}"
            items.append(
                NormalizedItem(
                    object_kind="media_occurrence",
                    native_id=f"{meta.post_id}:{source_key}",
                    data={
                        "platform": PROVIDER_KEY,
                        "post_id": meta.post_id,
                        "source_key": source_key,
                        "index": image.index - 1,
                        "media_type": "photo",
                        "role": "primary" if image.index == 1 else "attachment",
                        "remote_url": image.source_url,
                        "width": image.width,
                        "height": image.height,
                        "alt_text": image.alt_text,
                        "availability": "available",
                    },
                )
            )
        return NormalizedPage(
            items=tuple(items),
            continuation=None,
        )
