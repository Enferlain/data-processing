"""Ephemeral external credentials for Danbooru-family DAPI requests."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from media_catalog.adapters.credentials import optional_env_pair
from media_catalog.adapters.danbooru.config import DanbooruInstance


@dataclass(frozen=True, slots=True)
class DanbooruCredentials:
    login: str = field(repr=False)
    api_key: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self.login or not self.api_key:
            raise ValueError("both Danbooru login and API key are required")

    @classmethod
    def from_environment(
        cls,
        instance: DanbooruInstance,
        environ: Mapping[str, str] | None = None,
    ) -> DanbooruCredentials | None:
        """Anonymous when the pair is absent; blank values refuse."""
        pair = optional_env_pair(environ, instance.login_env, instance.api_key_env)
        if pair is None:
            return None
        login, api_key = pair
        if not login or not api_key:
            raise ValueError(f"configure both {instance.login_env} and {instance.api_key_env}")
        return cls(login, api_key)
