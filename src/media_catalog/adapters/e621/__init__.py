"""Native e621 metadata adapter."""

from .adapter import E621Adapter
from .config import (
    ADAPTER_VERSION,
    CONTINUATION_VERSION,
    E621,
    E621_INSTANCES,
    E926,
    PROVIDER_KEY,
    SCHEMA_VERSION,
    E621Instance,
)
from .credentials import E621Credentials

__all__ = [
    "ADAPTER_VERSION",
    "CONTINUATION_VERSION",
    "E621",
    "E621_INSTANCES",
    "E926",
    "PROVIDER_KEY",
    "SCHEMA_VERSION",
    "E621Adapter",
    "E621Credentials",
    "E621Instance",
]
