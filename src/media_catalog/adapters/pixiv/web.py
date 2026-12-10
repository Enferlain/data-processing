"""Pixiv web AJAX profile adapter (operator review of ``1a03654``).

The app API's ``/v1/user/detail`` returns empty external-link fields for
every profile measured (724/724 — webpage, twitter_url, social all blank),
but the WEB API — ``GET www.pixiv.net/ajax/user/{id}?full=1&lang=en``,
anonymous — exposes exactly what the reciprocal-evidence work needs:
``body.social`` destinations (twitter, bluesky, circlems, ...), the
``webpage`` field, and the HTML profile comment, all independently of the
app API (live-measured: 28/30 sampled profiles carry explicit external
links vs 0/724 from the app dialect).

This is the same provider-neutral adapter protocol over a second dialect:
``FETCH_ACCOUNT`` against the web endpoint, its own adapter and schema
versions so raws and runs keep separate provenance
(``pixiv-web-v1``/``pixiv-web-ajax-v1``), status classification shared
with the app transport, and the normalized account item carrying the
extracted ``external_links`` (with service-authentication URLs such as
Pawoo OAuth filtered out — they are not artist-declared destinations).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

from media_catalog.adapters import (
    AdapterFailure,
    AdapterOperation,
    AdapterOutcome,
    AdapterRequest,
    NormalizedItem,
    NormalizedPage,
)
from media_catalog.adapters.contracts import ResponseEnvelope
from media_catalog.adapters.pixiv.transport import (
    PIXIV_INSTANCE,
    PIXIV_PROVIDER,
    _status_failure,
)

PIXIV_WEB_ADAPTER_VERSION = "pixiv-web-v1"
PIXIV_WEB_SCHEMA_VERSION = "pixiv-web-ajax-v1"
PIXIV_WEB_BASE_URL = "https://www.pixiv.net"

#: Service-authentication URLs a profile can echo without declaring an
#: artist destination: Pawoo's OAuth handoff link is not a social profile
#: link, and treating it as one would pollute the evidence chain.
_OAUTH_URL = re.compile(r"/oauth(_authentications)?/", re.IGNORECASE)

_URL = re.compile(r"https?://[^\s\"'<>]+")

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def extract_web_links(body: Mapping[str, Any]) -> list[dict[str, str]]:
    """The profile's explicit external destinations, in provider order:
    the social destinations (``account.social``), the webpage field
    (``account.website``), and the URLs inside the HTML profile comment
    (``account.bio``).  Service-authentication URLs (Pawoo OAuth) are
    filtered out and the list is deduplicated."""
    links: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(url: str | None, context: str) -> None:
        if not isinstance(url, str) or not url:
            return
        cleaned = url.rstrip(".,;:!?")
        if cleaned in seen or _OAUTH_URL.search(cleaned):
            return
        seen.add(cleaned)
        links.append({"url": cleaned, "source_context": context})

    social = body.get("social")
    if isinstance(social, Mapping):
        for entry in social.values():
            if isinstance(entry, Mapping):
                add(entry.get("url"), "account.social")
    add(body.get("webpage"), "account.website")
    comment = body.get("commentHtml")
    if isinstance(comment, str):
        for url in _URL.findall(comment):
            add(url, "account.bio")
    return links


class PixivWebAdapter:
    """The pixiv web AJAX dialect as a provider-neutral adapter: anonymous
    browser-style GETs, its own provenance versions, one operation —
    ``FETCH_ACCOUNT`` over ``/ajax/user/{id}``."""

    provider_key = PIXIV_PROVIDER
    instance_key = PIXIV_INSTANCE
    adapter_version = PIXIV_WEB_ADAPTER_VERSION
    schema_version = PIXIV_WEB_SCHEMA_VERSION

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = PIXIV_WEB_BASE_URL,
        clock: Any = None,
    ) -> None:
        if client is not None and transport is not None:
            raise ValueError("provide either an httpx client or transport, not both")
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(
            transport=transport,
            base_url=self.base_url,
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        )
        self._owns_client = client is None
        self._clock = clock

    def __repr__(self) -> str:
        return f"PixivWebAdapter(base_url={self.base_url!r}, auth=none)"

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> PixivWebAdapter:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ── protocol surface ────────────────────────────────────────────────

    def fetch_account(self, stable_id: str | int) -> NormalizedPage:
        return self.normalize(
            self.fetch(AdapterRequest(AdapterOperation.FETCH_ACCOUNT, str(stable_id)))
        )

    def fetch(self, request: AdapterRequest) -> ResponseEnvelope:
        if request.operation is not AdapterOperation.FETCH_ACCOUNT:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Pixiv web adapter is account-only"
            )
        target = str(request.target)
        # Absolute URL: the client may carry a base_url or not (injected
        # test clients do not) — the request must be complete either way.
        try:
            response = self.client.get(
                f"{self.base_url}/ajax/user/{target}",
                params={"full": "1", "lang": "en"},
            )
        except httpx.RequestError:
            raise AdapterFailure(
                AdapterOutcome.TRANSIENT_PROVIDER, "Pixiv web transport failed"
            ) from None
        # The envelope contract requires a non-empty payload; a bodyless
        # error response (rare on the wire, common in tests) records its
        # status instead of the missing bytes.
        return ResponseEnvelope(
            provider=self.provider_key,
            instance=self.instance_key,
            operation=request.operation,
            request_identity=f"pixiv-web:fetch_account:{target}",
            status_code=response.status_code,
            headers={"content-type": response.headers.get("content-type", "")},
            payload=response.content or json.dumps({"status": response.status_code}).encode(),
            observed_at=_now(),
            adapter_version=self.adapter_version,
            schema_version=self.schema_version,
            request_target=target,
        )

    def normalize(self, response: ResponseEnvelope) -> NormalizedPage:
        if response.provider != self.provider_key or response.instance != self.instance_key:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "response envelope does not match the adapter"
            )
        failure = _status_failure(response)
        if failure is not None:
            raise failure
        target = response.request_target or ""
        try:
            payload = json.loads(response.payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Pixiv web response is not valid JSON"
            ) from error
        if not isinstance(payload, Mapping):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Pixiv web response is not an object"
            )
        body = payload.get("body")
        if payload.get("error") or not isinstance(body, Mapping) or not body.get("userId"):
            if response.status_code in {404, 410}:
                outcome = "deleted" if response.status_code == 410 else "unavailable"
                return NormalizedPage(
                    (
                        NormalizedItem(
                            "account",
                            target,
                            {
                                "outcome": outcome,
                                "availability": outcome,
                                "platform": self.provider_key,
                                "adapter_version": self.adapter_version,
                                "schema_version": self.schema_version,
                                "native_id": target,
                                "canonical_url": f"https://www.pixiv.net/users/{target}",
                                "observation_time": response.observed_at,
                                "external_links": [],
                            },
                        ),
                    )
                )
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Pixiv web profile has no user object"
            )
        native_id = str(body["userId"])
        if target and native_id != target:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "Pixiv web profile identifier does not match its request",
            )
        links = extract_web_links(body)
        return NormalizedPage(
            (
                NormalizedItem(
                    "account",
                    native_id,
                    {
                        "outcome": "success",
                        "availability": "available",
                        "platform": self.provider_key,
                        "adapter_version": self.adapter_version,
                        "schema_version": self.schema_version,
                        "native_id": native_id,
                        "canonical_url": f"https://www.pixiv.net/users/{native_id}",
                        "handle": body.get("pixivId"),
                        "display_name": body.get("name"),
                        "bio": body.get("comment"),
                        "avatar_url": body.get("image"),
                        "observation_time": response.observed_at,
                        "external_links": links,
                        "links": links,
                    },
                ),
            )
        )
