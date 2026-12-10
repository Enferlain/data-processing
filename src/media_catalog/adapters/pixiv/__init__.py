"""Pixiv metadata-only adapter."""

from .transport import (
    CONTINUATION_VERSION,
    DEFAULT_BASE_URL,
    DEFAULT_OAUTH_URL,
    PIXIV_ADAPTER_VERSION,
    PIXIV_INSTANCE,
    PIXIV_PROVIDER,
    PIXIV_SCHEMA_VERSION,
    PixivAdapter,
    PixivAuthenticator,
    PixivAuthTransport,
    PixivClient,
    PixivMetadataAdapter,
    PixivTransport,
)
from .web import PIXIV_WEB_ADAPTER_VERSION, PIXIV_WEB_SCHEMA_VERSION, PixivWebAdapter

__all__ = [
    "CONTINUATION_VERSION",
    "DEFAULT_BASE_URL",
    "DEFAULT_OAUTH_URL",
    "PIXIV_ADAPTER_VERSION",
    "PIXIV_INSTANCE",
    "PIXIV_PROVIDER",
    "PIXIV_SCHEMA_VERSION",
    "PIXIV_WEB_ADAPTER_VERSION",
    "PIXIV_WEB_SCHEMA_VERSION",
    "PixivAdapter",
    "PixivAuthTransport",
    "PixivAuthenticator",
    "PixivClient",
    "PixivMetadataAdapter",
    "PixivTransport",
    "PixivWebAdapter",
]
