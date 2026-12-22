"""Native Sankaku metadata adapter policy, credentials, and client."""

from media_catalog.adapters.sankaku.adapter import SankakuAdapter
from media_catalog.adapters.sankaku.config import (
    ADAPTER_VERSION,
    API_SCHEMA_VERSION,
    CONTINUATION_VERSION,
    SANKAKU,
    SANKAKU_INSTANCES,
    SankakuInstance,
)
from media_catalog.adapters.sankaku.credentials import SankakuCredentials

__all__ = [
    "ADAPTER_VERSION",
    "API_SCHEMA_VERSION",
    "CONTINUATION_VERSION",
    "SANKAKU",
    "SANKAKU_INSTANCES",
    "SankakuAdapter",
    "SankakuCredentials",
    "SankakuInstance",
]
