"""Sankaku capi adapter: bearer-token metadata fetches under the run contract.

The provider's API lives at one HTTPS host (live-verified 2026-10-29:
``sankakuapi.com``; the historical ``capi-v2`` host refuses this client).
Credentials are exchanged once per process for a bearer token that exists
only in HTTP headers; the login/password pair itself travels only to the
token endpoint, and neither secrets nor tokens ever reach durable identities,
observations, logs, or diagnostics.  Response contracts are blessed only by
the captured fixture suite (Bead data-processing-4ly).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

from media_catalog.adapters.contracts import (
    AdapterFailure,
    AdapterOperation,
    AdapterOutcome,
    AdapterRequest,
    Continuation,
    LookupCapabilities,
    LookupContinuation,
    LookupRequest,
    NormalizedItem,
    NormalizedLookupPage,
    NormalizedLookupResult,
    NormalizedPage,
    ResponseEnvelope,
)
from media_catalog.adapters.sankaku.config import (
    ADAPTER_VERSION,
    API_SCHEMA_VERSION,
    CONTINUATION_VERSION,
    SANKAKU,
    TAG_CATEGORY_BY_TYPE,
    TRANSPORT_KEY,
    SankakuInstance,
)
from media_catalog.adapters.sankaku.credentials import SankakuCredentials

_POST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_INVALID_TOKEN_SUFFIXES = ("unauthorized", "invalid-token", "invalid_token")

# Artist-record scans ride one bounded posts-keyset listing; 20 posts give
# the typed-tag scan room to cross posts (a post embeds only a handful of
# typed tag objects) while the response stays far under the byte cap.
_ARTIST_SCAN_POSTS = 20


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _scrub(text: str, secrets: tuple[str, ...]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    return text


def _unix_to_iso(value: str) -> str | None:
    try:
        seconds = int(value.strip())
        return datetime.fromtimestamp(seconds, tz=UTC).isoformat().replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


class SankakuAdapter:
    """Metadata-only Sankaku client speaking the provider's API v2 shapes."""

    provider_key = "sankaku"
    adapter_version = ADAPTER_VERSION
    schema_version = API_SCHEMA_VERSION

    def __init__(
        self,
        instance: SankakuInstance = SANKAKU,
        *,
        client: httpx.Client,
        credentials: SankakuCredentials | None,
        clock: Callable[[], str] = _utc_now,
    ) -> None:
        self.instance = instance
        self.instance_key = instance.platform_key
        self._client = client
        self._credentials = credentials
        self._clock = clock
        self._token: str | None = None

    @property
    def transport_key(self) -> str:
        return TRANSPORT_KEY

    @property
    def transport_version(self) -> str:
        return API_SCHEMA_VERSION

    @property
    def minimum_interval_seconds(self) -> float:
        return self.instance.minimum_interval_seconds

    # ── Token boundary ──────────────────────────────────────────────────

    def _exchange_token(self) -> str:
        """Exchange the external credentials for a process-ephemeral token."""
        if self._credentials is None:
            raise AdapterFailure(
                AdapterOutcome.AUTHENTICATION_REQUIRED,
                f"configure both {self.instance.login_env} and {self.instance.password_env}",
            )
        secrets = self._credentials.secret_values()
        try:
            response = self._client.post(
                f"{self.instance.base_url}/auth/token",
                json={"login": self._credentials.login, "password": self._credentials.password},
                headers={"user-agent": self.instance.user_agent},
            )
        except httpx.HTTPError as error:
            raise AdapterFailure(
                AdapterOutcome.TRANSIENT_PROVIDER,
                f"Sankaku token transport error: {_scrub(str(error), secrets)}",
            ) from None
        if response.status_code >= 400:
            raise AdapterFailure(
                AdapterOutcome.AUTHENTICATION_REQUIRED,
                "Sankaku token exchange was refused",
                status_code=response.status_code,
            )
        try:
            document = response.json()
        except ValueError:
            raise AdapterFailure(
                AdapterOutcome.AUTHENTICATION_REQUIRED,
                "Sankaku token exchange returned a non-JSON body",
                status_code=response.status_code,
            ) from None
        token = document.get("access_token") if isinstance(document, dict) else None
        if not isinstance(document, dict) or not document.get("success") or not token:
            raise AdapterFailure(
                AdapterOutcome.AUTHENTICATION_REQUIRED,
                "Sankaku token exchange failed",
                status_code=response.status_code,
            )
        self._token = token
        return token

    def _authorized_get(self, endpoint: str, params: dict[str, str]) -> httpx.Response:
        """GET with the bearer token; one re-exchange on an invalid-token signal."""

        response: httpx.Response | None = None
        for attempt in (0, 1):
            if self._token is None:
                self._exchange_token()
            assert self._token is not None
            try:
                response = self._client.get(
                    endpoint,
                    params=params,
                    headers={
                        "user-agent": self.instance.user_agent,
                        "Accept": "application/json",
                        "Authorization": f"Bearer {self._token}",
                    },
                )
            except httpx.HTTPError as error:
                secrets = (
                    (*self._credentials.secret_values(), self._token)
                    if self._credentials is not None
                    else (self._token,)
                    if self._token
                    else ()
                )
                raise AdapterFailure(
                    AdapterOutcome.TRANSIENT_PROVIDER,
                    f"Sankaku transport error: {_scrub(str(error), secrets)}",
                ) from None
            if attempt == 0 and self._token_invalid(response):
                self._token = None
                continue
            return response
        assert response is not None
        return response

    def _token_invalid(self, response: httpx.Response) -> bool:
        if response.status_code == 401:
            return True
        if response.status_code != 200:
            return False
        try:
            document = json.loads(response.content)
        except ValueError:
            return False
        if not isinstance(document, dict) or document.get("success") is not False:
            return False
        code = document.get("code")
        return isinstance(code, str) and code.endswith(_INVALID_TOKEN_SUFFIXES)

    # ── Request rendering ───────────────────────────────────────────────

    def fetch(self, request: AdapterRequest) -> ResponseEnvelope:
        """Render one API request and return the provider response as an envelope."""
        if request.operation is AdapterOperation.FETCH_POST:
            endpoint, params, identity, request_target = self._post_request(request.target)
        elif request.operation is AdapterOperation.LIST_ACCOUNT_POSTS:
            endpoint, params, identity, request_target = self._listing_request(
                request.target, request.continuation
            )
        elif request.operation is AdapterOperation.FETCH_ATTRIBUTION:
            endpoint, params, identity, request_target = self._attribution_request(request.target)
        else:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                f"unsupported Sankaku operation: {request.operation.value}",
            )

        response = self._authorized_get(endpoint, params)
        if len(response.content) > self.instance.max_response_bytes:
            raise AdapterFailure(
                AdapterOutcome.RESPONSE_TOO_LARGE,
                "Sankaku response exceeded the transport byte limit",
                status_code=response.status_code,
            )
        return ResponseEnvelope(
            provider=self.provider_key,
            instance=self.instance_key,
            operation=request.operation,
            request_identity=identity,
            status_code=response.status_code,
            headers=dict(response.headers),
            payload=response.content or b"{}",
            observed_at=self._clock(),
            adapter_version=self.adapter_version,
            schema_version=self.schema_version,
            transport_key=self.transport_key,
            transport_version=self.transport_version,
            request_target=request_target,
        )

    def _post_request(self, target: str) -> tuple[str, dict[str, str], str, str]:
        post_id = self._opaque_post_id(target)
        params = {"lang": "en", "limit": "1", "tags": f"id_range:{post_id}"}
        identity = f"{self.instance_key}:api_v2:post:{post_id}"
        return f"{self.instance.base_url}/v2/posts", params, identity, f"post:{post_id}"

    def _listing_request(
        self, target: str, continuation: Continuation | None
    ) -> tuple[str, dict[str, str], str, str]:
        query = self._listing_target_text(target)
        cursor = self._listing_cursor(continuation, query)
        params: dict[str, str] = {
            "lang": "en",
            "limit": str(self.instance.page_size),
            "tags": query,
        }
        if cursor:
            params["next"] = cursor
        identity = f"{self.instance_key}:api_v2:listing:{query}:{cursor or 'start'}"
        request_target = f"listing:{query}:{cursor or 'start'}"
        return f"{self.instance.base_url}/v2/posts/keyset", params, identity, request_target

    @staticmethod
    def _opaque_post_id(target: str) -> str:
        value = target.strip()
        if not _POST_ID_PATTERN.fullmatch(value):
            raise ValueError("Sankaku post id must be an opaque [A-Za-z0-9_-] identifier")
        return value

    @staticmethod
    def _listing_target_text(target: str) -> str:
        value = target.strip()
        if not value or len(value) > 200 or any(ord(character) < 32 for character in value):
            raise ValueError("Sankaku listing target must be 1-200 printable characters")
        return value

    def _listing_cursor(self, continuation: Continuation | None, query: str) -> str | None:
        if continuation is None:
            return None
        if (
            continuation.adapter != self.instance_key
            or continuation.version != CONTINUATION_VERSION
        ):
            raise ValueError("malformed Sankaku continuation")
        value = continuation.value
        if not isinstance(value, Mapping) or set(value) != {"query", "next"}:
            raise ValueError("malformed Sankaku continuation")
        if value["query"] != query:
            raise ValueError("Sankaku continuation belongs to a different listing query")
        next_cursor = value["next"]
        if not isinstance(next_cursor, str) or not 0 < len(next_cursor) <= 256:
            raise ValueError("malformed Sankaku continuation")
        return next_cursor

    def _attribution_request(self, target: str) -> tuple[str, dict[str, str], str, str]:
        """Render one artist-record lookup: the artist IS the provider's
        artist tag, addressed by its exact name.  The tag-search endpoint
        cannot serve this (its index knows only display spellings,
        case-sensitively: ``butterchalk`` misses a tag displayed as
        ``Butterchalk``, and displays like ``Kgt (Pixiv12957613)`` are
        underivable from the tagName) -- so the fetch rides the provider's
        own case-insensitive tag resolution: one bounded posts-keyset
        listing under the name, whose posts embed the full typed artist
        tag records.  Normalize scans those for the exact casefolded
        tagName; the listing is the transport, not the record.
        """

        name = self._listing_target_text(target)
        params = {"lang": "en", "limit": str(_ARTIST_SCAN_POSTS), "tags": name}
        identity = f"{self.instance_key}:api_v2:artist_tag:{name}"
        return f"{self.instance.base_url}/v2/posts/keyset", params, identity, f"artist:{name}"

    # ── Normalization ───────────────────────────────────────────────────

    def normalize(self, response: ResponseEnvelope) -> NormalizedPage:
        """Turn an API response envelope into a page of provider-neutral items."""
        self._validate_envelope(response)
        self._raise_for_outcome(response)
        try:
            body = json.loads(response.payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "provider returned invalid JSON",
            ) from error
        if (
            isinstance(body, dict)
            and body.get("success") is False
            and isinstance(body.get("code"), str)
            and body["code"].endswith(_INVALID_TOKEN_SUFFIXES)
        ):
            # A repeated invalid-token body after the fetch-time re-exchange.
            raise AdapterFailure(
                AdapterOutcome.AUTHENTICATION_REQUIRED,
                "Sankaku authentication failed",
                status_code=response.status_code,
            )

        if response.operation is AdapterOperation.FETCH_POST:
            if not isinstance(body, list):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku post response is not an array",
                )
            if len(body) > 1:
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku post query returned more than one post",
                )
            items: list[NormalizedItem] = []
            if body:
                items = self._post_items(body[0])
            return NormalizedPage(tuple(items))

        if response.operation is AdapterOperation.LIST_ACCOUNT_POSTS:
            if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku keyset response is not a data/meta object",
                )
            meta = body.get("meta")
            if not isinstance(meta, dict):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku keyset response has no meta object",
                )
            items = []
            for post in body["data"]:
                items.extend(self._post_items(post))
            next_cursor = meta.get("next")
            if next_cursor is not None and (not isinstance(next_cursor, str) or not next_cursor):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku keyset meta has a malformed next cursor",
                )
            if isinstance(next_cursor, str) and len(next_cursor) > 256:
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku keyset next cursor is unreasonably long",
                )
            continuation = None
            if next_cursor:
                continuation = Continuation(
                    self.instance_key,
                    CONTINUATION_VERSION,
                    {"query": self._query_of(response), "next": next_cursor},
                )
            return NormalizedPage(tuple(items), continuation)

        if response.operation is AdapterOperation.FETCH_ATTRIBUTION:
            return NormalizedPage((self._attribution_item(body, response),))

        raise AdapterFailure(
            AdapterOutcome.MALFORMED_RESPONSE,
            f"unsupported Sankaku operation: {response.operation.value}",
        )

    # ── Bounded reverse lookup (md5) ────────────────────────────────────

    @property
    def lookup_capabilities(self) -> LookupCapabilities:
        return self.instance.lookup_capabilities

    def fetch_lookup(self, request: LookupRequest) -> ResponseEnvelope:
        """Fetch one bounded md5 lookup page on the authorized keyset path."""

        if not self.lookup_capabilities.supports(request.strategy):
            raise ValueError(
                f"{self.instance_key} does not support lookup strategy {request.strategy.value}"
            )
        material = request.material
        cursor = request.continuation
        if cursor is not None and (
            cursor.adapter != self.provider_key
            or cursor.strategy is not request.strategy
            or cursor.query_digest != material.digest
        ):
            raise ValueError("incompatible Sankaku lookup continuation")
        query = f"md5:{material.values[0]}"
        listing_continuation = None
        if cursor is not None and cursor.page is not None:
            listing_continuation = Continuation(
                self.instance_key,
                CONTINUATION_VERSION,
                {"query": query, "next": cursor.page},
            )
        endpoint, params, identity, request_target = self._listing_request(
            query, listing_continuation
        )
        response = self._authorized_get(endpoint, params)
        if len(response.content) > self.instance.max_response_bytes:
            raise AdapterFailure(
                AdapterOutcome.RESPONSE_TOO_LARGE,
                "Sankaku response exceeded the transport byte limit",
                status_code=response.status_code,
            )
        return ResponseEnvelope(
            provider=self.provider_key,
            instance=self.instance_key,
            operation=request.operation,
            request_identity=identity,
            status_code=response.status_code,
            headers=dict(response.headers),
            payload=response.content or b"{}",
            observed_at=self._clock(),
            adapter_version=self.adapter_version,
            schema_version=self.schema_version,
            transport_key=self.transport_key,
            transport_version=self.transport_version,
            request_target=request_target,
            lookup_strategy=request.strategy,
            lookup_query_digest=material.digest,
            lookup_continuation=cursor,
            lookup_material=material,
        )

    def normalize_lookup(
        self, response: ResponseEnvelope, request: LookupRequest | None = None
    ) -> NormalizedLookupPage:
        """Normalize one md5 lookup page into ranked, evidenced post results."""

        self._validate_envelope(response)
        self._raise_for_outcome(response)
        try:
            body = json.loads(response.payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "provider returned invalid JSON",
            ) from error
        if (
            isinstance(body, dict)
            and body.get("success") is False
            and isinstance(body.get("code"), str)
            and body["code"].endswith(_INVALID_TOKEN_SUFFIXES)
        ):
            # A repeated invalid-token body after the fetch-time re-exchange.
            raise AdapterFailure(
                AdapterOutcome.AUTHENTICATION_REQUIRED,
                "Sankaku authentication failed",
                status_code=response.status_code,
            )
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "Sankaku keyset response is not a data/meta object",
            )
        meta = body.get("meta")
        if not isinstance(meta, dict):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "Sankaku keyset response has no meta object",
            )
        results: list[NormalizedLookupResult] = []
        for rank, post in enumerate(body["data"]):
            results.append(self._lookup_post_result(post, response, rank))
        next_cursor = meta.get("next")
        if next_cursor is not None and (not isinstance(next_cursor, str) or not next_cursor):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "Sankaku keyset meta has a malformed next cursor",
            )
        if isinstance(next_cursor, str) and len(next_cursor) > 256:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "Sankaku keyset next cursor is unreasonably long",
            )
        continuation = None
        if next_cursor and request is not None:
            continuation = LookupContinuation(
                self.provider_key,
                self.schema_version,
                request.strategy,
                request.material.digest,
                page=next_cursor,
            )
        return NormalizedLookupPage(tuple(results), continuation, len(results))

    def _lookup_post_result(
        self, post: object, response: ResponseEnvelope, rank: int
    ) -> NormalizedLookupResult:
        if not isinstance(post, dict):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record is not an object"
            )
        post_id = post.get("id")
        if not isinstance(post_id, str) or not _POST_ID_PATTERN.fullmatch(post_id):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has no opaque id"
            )
        items = tuple(self._post_items(post))
        source = post.get("source")
        query = self._query_of(response)
        data = {
            "platform": self.instance_key,
            "post_id": post_id,
            "canonical_url": f"https://sankaku.app/posts/{post_id}",
            "query_kind": response.lookup_strategy.value if response.lookup_strategy else None,
            "query": query.removeprefix("md5:") or None,
            "source": source if isinstance(source, str) and source else None,
            "declared_md5": _text_or_none(post.get("md5")),
        }
        return NormalizedLookupResult("post", post_id, data, rank, items)

    @staticmethod
    def _query_of(response: ResponseEnvelope) -> str:
        # The listing request target is "listing:<query>:<cursor or start>";
        # drop the kind prefix, then the final cursor segment.
        target = response.request_target or ""
        body = target.removeprefix("listing:")
        return body.rsplit(":", 1)[0] if ":" in body else body

    def _post_items(self, post: object) -> list[NormalizedItem]:
        """Produce normalized items from one API post record."""
        if not isinstance(post, dict):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record is not an object"
            )
        post_id = post.get("id")
        if not isinstance(post_id, str) or not _POST_ID_PATTERN.fullmatch(post_id):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has no opaque id"
            )

        created_at = post.get("created_at")
        created_iso: str | None = None
        if created_at is not None:
            seconds = created_at.get("s") if isinstance(created_at, dict) else None
            if isinstance(seconds, bool) or not isinstance(seconds, int):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku post record has a malformed created_at",
                )
            try:
                created_iso = (
                    datetime.fromtimestamp(seconds, tz=UTC).isoformat().replace("+00:00", "Z")
                )
            except (OverflowError, OSError):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE,
                    "Sankaku post record has a malformed created_at",
                ) from None

        status = post.get("status")
        if status is not None and not isinstance(status, str):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has a malformed status"
            )
        rating = post.get("rating")
        if rating is not None and not isinstance(rating, str):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has a malformed rating"
            )
        source = post.get("source")
        if source is not None and not isinstance(source, str):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has a malformed source"
            )
        # The provider reports removed sources as the sentinel "removed";
        # only URL-shaped sources are retained as external references.
        source_url = source if isinstance(source, str) and source.startswith("http") else None
        total_score = post.get("total_score")
        score = (
            {"total": total_score}
            if isinstance(total_score, int) and not isinstance(total_score, bool)
            else None
        )

        items: list[NormalizedItem] = [
            NormalizedItem(
                "post",
                post_id,
                {
                    "platform": self.instance_key,
                    "canonical_url": f"https://sankaku.app/posts/{post_id}",
                    "created_at": created_iso,
                    "rating": rating,
                    "availability": "deleted" if status == "deleted" else "available",
                    "status": status,
                    "title": None,
                    "source": source_url,
                    "score": score,
                },
            )
        ]

        parent_id = post.get("parent_id")
        if isinstance(parent_id, str) and parent_id:
            items.append(
                NormalizedItem(
                    "post_relation",
                    f"{parent_id}:parent_of:{post_id}",
                    {
                        "platform": self.instance_key,
                        "source_post_id": parent_id,
                        "target_post_id": post_id,
                        "relation_type": "parent_of",
                    },
                )
            )

        items.extend(self._tag_items(post_id, post))
        occurrence = self._occurrence_item(post_id, post)
        if occurrence is not None:
            items.append(occurrence)
        if source_url is not None:
            items.append(
                NormalizedItem(
                    "external_reference",
                    source_url,
                    {
                        "platform": self.instance_key,
                        "post_id": post_id,
                        "reference_kind": "source_url",
                        "value": source_url,
                        "evidence_only": True,
                    },
                )
            )
        return items

    def _tag_items(self, post_id: str, post: Mapping[str, Any]) -> list[NormalizedItem]:
        """All evidenced tags: typed objects plus the fuller name array.

        The API embeds only a handful of typed tag objects per post while
        ``tag_names`` carries the complete set; typed categories land typed
        (kernel categories only) and every remaining evidenced name lands as
        an unknown-category observation instead of being silently dropped.
        """

        typed = post.get("tags")
        names = post.get("tag_names")
        if typed is None and names is None:
            return []
        if typed is not None and not isinstance(typed, list):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has malformed tags"
            )
        if names is not None and not isinstance(names, list):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has malformed tag names"
            )
        items: list[NormalizedItem] = []
        seen: set[str] = set()
        position = 0
        if typed is not None:
            for entry in typed:
                if not isinstance(entry, dict):
                    raise AdapterFailure(
                        AdapterOutcome.MALFORMED_RESPONSE, "Sankaku tag entry is not an object"
                    )
                name = entry.get("tagName")
                tag_type = entry.get("type")
                if not isinstance(name, str) or not name.strip():
                    raise AdapterFailure(
                        AdapterOutcome.MALFORMED_RESPONSE, "Sankaku tag entry has no name"
                    )
                if isinstance(tag_type, bool) or not isinstance(tag_type, int):
                    raise AdapterFailure(
                        AdapterOutcome.MALFORMED_RESPONSE, "Sankaku tag entry has no type"
                    )
                items.append(
                    NormalizedItem(
                        "post_tag",
                        f"{post_id}:{TAG_CATEGORY_BY_TYPE.get(tag_type, 'unknown')}:{name}",
                        {
                            "platform": self.instance_key,
                            "post_id": post_id,
                            "category": TAG_CATEGORY_BY_TYPE.get(tag_type, "unknown"),
                            "normalized_name": name.lower(),
                            "spelling": name,
                            "position": position,
                        },
                    )
                )
                seen.add(name)
                position += 1
        if names is not None:
            for name in names:
                if not isinstance(name, str) or not name.strip():
                    raise AdapterFailure(
                        AdapterOutcome.MALFORMED_RESPONSE, "Sankaku tag name is not text"
                    )
                if name in seen:
                    continue
                items.append(
                    NormalizedItem(
                        "post_tag",
                        f"{post_id}:unknown:{name}",
                        {
                            "platform": self.instance_key,
                            "post_id": post_id,
                            "category": "unknown",
                            "normalized_name": name.lower(),
                            "spelling": name,
                            "position": position,
                        },
                    )
                )
                position += 1
        return items

    @staticmethod
    def _artist_name_of(response: ResponseEnvelope) -> str:
        # The attribution request target is "artist:<name>"; the name pins
        # the scan against the listed posts' typed tags.
        return (response.request_target or "").removeprefix("artist:")

    def _attribution_item(self, body: object, response: ResponseEnvelope) -> NormalizedItem:
        """The artist tag named by the request, recovered from the posts
        the provider lists under that name: the first listed post whose
        typed tags embed the artist-type tag with the exact casefolded
        tagName carries the record.  Posts commonly embed only a handful of
        typed tag objects, so the scan crosses posts; a name whose posts
        never embed the record fails unavailable -- honestly, not guessed.
        """

        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "Sankaku artist response is not a data/meta object",
            )
        name = self._artist_name_of(response)
        if not name:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "Sankaku artist response is not bound to a requested name",
            )
        wanted = name.casefold()
        for post in body["data"]:
            if not isinstance(post, dict):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record is not an object"
                )
            tags = post.get("tags")
            if tags is None:
                continue
            if not isinstance(tags, list):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE, "Sankaku post record has malformed tags"
                )
            for entry in tags:
                if not isinstance(entry, dict):
                    raise AdapterFailure(
                        AdapterOutcome.MALFORMED_RESPONSE, "Sankaku tag entry is not an object"
                    )
                spelling = entry.get("tagName")
                if not isinstance(spelling, str) or not spelling.strip():
                    raise AdapterFailure(
                        AdapterOutcome.MALFORMED_RESPONSE, "Sankaku tag entry has no name"
                    )
                tag_type = entry.get("type")
                if isinstance(tag_type, bool) or not isinstance(tag_type, int):
                    raise AdapterFailure(
                        AdapterOutcome.MALFORMED_RESPONSE, "Sankaku tag entry has no type"
                    )
                if tag_type == 1 and spelling.casefold() == wanted:
                    return self._artist_record_item(entry)
        raise AdapterFailure(
            AdapterOutcome.UNAVAILABLE,
            f"no Sankaku post listed under {name!r} embeds the artist tag record",
        )

    def _artist_record_item(self, record: Mapping[str, Any]) -> NormalizedItem:
        """One embedded artist tag record as an attribution item."""
        tag_id = record.get("id")
        if not isinstance(tag_id, str) or not _POST_ID_PATTERN.fullmatch(tag_id):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku artist tag has no opaque id"
            )
        primary = _text_or_none(record.get("tagName"))
        if primary is None:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku artist tag has no name"
            )
        other_names: list[str] = []
        seen = {primary.casefold()}
        japanese = _text_or_none(record.get("name_ja"))
        if japanese is not None and japanese.casefold() not in seen:
            other_names.append(japanese)
            seen.add(japanese.casefold())
        translations = record.get("translations")
        if translations is None:
            # The embedded tag records carry ``translations: null`` (the
            # standalone tag-search responses carry arrays); null is absent.
            translations = []
        if not isinstance(translations, list):
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE, "Sankaku artist translations are malformed"
            )
        for translation in translations:
            if not isinstance(translation, dict):
                raise AdapterFailure(
                    AdapterOutcome.MALFORMED_RESPONSE, "Sankaku artist translation is malformed"
                )
            text = _text_or_none(translation.get("translation"))
            if text is not None and text.casefold() not in seen:
                other_names.append(text)
                seen.add(text.casefold())
        return NormalizedItem(
            "attribution",
            tag_id,
            {
                "platform": self.instance_key,
                "name": primary,
                "other_names": other_names,
                # The tag record carries no artist URLs; the profile link
                # channel is the account-side portfolio, not this record.
                "urls": [],
                "deleted": False,
                "account": False,
            },
        )

    def _occurrence_item(self, post_id: str, post: Mapping[str, Any]) -> NormalizedItem | None:
        file_url = _text_or_none(post.get("file_url"))
        sample_url = _text_or_none(post.get("sample_url"))
        preview_url = _text_or_none(post.get("preview_url"))
        if file_url is None and sample_url is None and preview_url is None:
            return None
        file_type = post.get("file_type")
        mime_type = file_type if isinstance(file_type, str) and "/" in file_type else None
        variants: list[dict[str, object]] = []
        if file_url is not None:
            variants.append({"role": "original", "url": file_url})
        if sample_url is not None:
            variants.append(
                {
                    "role": "sample",
                    "url": sample_url,
                    "width": _int_or_none(post.get("sample_width")),
                    "height": _int_or_none(post.get("sample_height")),
                }
            )
        if preview_url is not None:
            variants.append(
                {
                    "role": "preview",
                    "url": preview_url,
                    "width": _int_or_none(post.get("preview_width")),
                    "height": _int_or_none(post.get("preview_height")),
                }
            )
        return NormalizedItem(
            "media_occurrence",
            post_id,
            {
                "platform": self.instance_key,
                "post_id": post_id,
                "source_key": "primary",
                "index": 0,
                "role": "primary",
                "remote_url": file_url,
                "preview_url": preview_url,
                "mime_type": mime_type,
                "width": _int_or_none(post.get("width")),
                "height": _int_or_none(post.get("height")),
                "declared_md5": _text_or_none(post.get("md5")),
                "variants": variants,
            },
        )

    # ── Outcome mapping ─────────────────────────────────────────────────

    def _raise_for_outcome(self, response: ResponseEnvelope) -> None:
        """Map HTTP status codes to typed AdapterFailure outcomes."""
        if response.status_code == 401:
            raise AdapterFailure(
                AdapterOutcome.AUTHENTICATION_REQUIRED,
                "Sankaku authentication failed",
                status_code=401,
            )
        if response.status_code == 403:
            raise AdapterFailure(
                AdapterOutcome.AUTHORIZATION_DENIED,
                "provider access was denied",
                status_code=403,
            )
        if response.status_code == 404:
            raise AdapterFailure(
                AdapterOutcome.UNAVAILABLE, "provider record is unavailable", status_code=404
            )
        if response.status_code == 429:
            retry_at = _unix_to_iso(response.headers.get("x-ratelimit-reset", ""))
            raise AdapterFailure(
                AdapterOutcome.RATE_LIMITED,
                "provider rate limit reached",
                status_code=429,
                retry_at=retry_at,
            )
        if response.status_code >= 500:
            raise AdapterFailure(
                AdapterOutcome.TRANSIENT_PROVIDER,
                "provider is temporarily unavailable",
                status_code=response.status_code,
            )
        if not 200 <= response.status_code < 300:
            raise AdapterFailure(
                AdapterOutcome.UNAVAILABLE,
                "provider request was unsuccessful",
                status_code=response.status_code,
            )

    def _validate_envelope(self, response: ResponseEnvelope) -> None:
        """Confirm the envelope belongs to this adapter instance."""
        if response.provider != self.provider_key or response.instance != self.instance_key:
            raise ValueError("response belongs to another provider instance")
        if response.schema_version != self.schema_version:
            raise AdapterFailure(
                AdapterOutcome.MALFORMED_RESPONSE,
                "incompatible provider schema version",
            )


def _text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
