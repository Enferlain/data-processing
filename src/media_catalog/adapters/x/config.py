"""Configuration for the X (FxTwitter) single-post metadata adapter."""

from __future__ import annotations

from dataclasses import dataclass, field

from media_catalog.adapters.contracts import LookupCapabilities

PROVIDER_KEY = "x"
ADAPTER_VERSION = "fxtwitter-client-v1"
SCHEMA_VERSION = "fxtwitter-v2"
FXTWITTER_BASE_URL = "https://api.fxtwitter.com"
FXTWITTER_USER_AGENT = "x-likes-archiver/0.1 (personal archive)"
MINIMUM_INTERVAL_SECONDS = 1.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class XInstance:
    """Single anonymous FxTwitter v2 endpoint backing X ``FETCH_POST``."""

    provider_key: str = PROVIDER_KEY
    base_url: str = FXTWITTER_BASE_URL
    user_agent: str = FXTWITTER_USER_AGENT
    minimum_interval_seconds: float = MINIMUM_INTERVAL_SECONDS
    max_response_bytes: int = MAX_RESPONSE_BYTES
    request_timeout_seconds: float = REQUEST_TIMEOUT_SECONDS
    lookup_capabilities: LookupCapabilities = field(default_factory=lambda: LookupCapabilities(()))


X = XInstance()
