"""Ephemeral external credentials for the e621 API."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from media_catalog.adapters.credentials import optional_env_pair
from media_catalog.adapters.e621.config import E621Instance


@dataclass(frozen=True, slots=True)
class E621Credentials:
    """Externally resolved e621 Basic-auth material; never persisted or logged."""

    username: str = field(repr=False)
    api_key: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self.username or not self.api_key:
            raise ValueError("both e621 username and API key are required")

    @classmethod
    def from_environment(
        cls,
        instance: E621Instance,
        environ: Mapping[str, str] | None = None,
    ) -> E621Credentials | None:
        """Anonymous when the pair is absent; blank values refuse."""
        pair = optional_env_pair(environ, instance.username_env, instance.api_key_env)
        if pair is None:
            return None
        username, api_key = pair
        if not username or not api_key:
            raise ValueError(f"configure both {instance.username_env} and {instance.api_key_env}")
        return cls(username, api_key)
