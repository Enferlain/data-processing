"""Ephemeral external credentials for the Sankaku API."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from media_catalog.adapters.credentials import env_pair, optional_env_pair
from media_catalog.adapters.sankaku.config import SankakuInstance


@dataclass(frozen=True, slots=True)
class SankakuCredentials:
    """A login/password pair whose values are never represented publicly."""

    login: str = field(repr=False)
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self.login.strip() or not self.password.strip():
            raise ValueError("both Sankaku login and password are required")
        if any(ord(character) < 32 for value in (self.login, self.password) for character in value):
            raise ValueError("Sankaku credentials must not contain control characters")

    @classmethod
    def from_environment(
        cls,
        instance: SankakuInstance,
        environ: Mapping[str, str] | None = None,
    ) -> SankakuCredentials:
        login, password = env_pair(environ, instance.login_env, instance.password_env)
        return cls(login, password)

    @classmethod
    def optional_from_environment(
        cls,
        instance: SankakuInstance,
        environ: Mapping[str, str] | None = None,
    ) -> SankakuCredentials | None:
        """Resolve credentials for lookup lanes: absent is None, partial refuses.

        Crosscheck lanes construct adapters before any item runs; a fully
        absent pair defers the typed authentication failure to the first
        bounded request, while exactly one set value is a misconfiguration
        and refuses rather than half-authenticating.
        """

        pair = optional_env_pair(environ, instance.login_env, instance.password_env)
        if pair is None:
            return None
        return cls(*pair)

    def secret_values(self) -> tuple[str, str]:
        """Credential values for sanitization passes; never rendered directly."""
        return (self.login, self.password)
