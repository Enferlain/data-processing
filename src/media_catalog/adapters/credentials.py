"""Shared environment-pair resolution for adapter credential pairs.

Every adapter that authenticates with a two-value pair (login/password,
user id/API key, username/API key) resolves its references through these
helpers so the refusal policy lives in exactly one place: a fully absent
pair is anonymous (where the provider allows it), and exactly one set
value is a misconfiguration that refuses rather than half-authenticating.
"""

from __future__ import annotations

import os
from collections.abc import Mapping


def env_pair(
    environ: Mapping[str, str] | None,
    first_env: str,
    second_env: str,
) -> tuple[str, str]:
    """Both references must be present and non-empty.

    Empty-string values count as missing: a blank credential can never
    authenticate.
    """
    values = os.environ if environ is None else environ
    first = values.get(first_env)
    second = values.get(second_env)
    if not first or not second:
        raise ValueError(f"configure both {first_env} and {second_env}")
    return first, second


def optional_env_pair(
    environ: Mapping[str, str] | None,
    first_env: str,
    second_env: str,
) -> tuple[str, str] | None:
    """Both absent is anonymous (None); exactly one set refuses.

    Crosscheck-style callers construct adapters before any item runs; a
    fully absent pair defers the typed authentication failure to the
    first bounded request, while exactly one set value is a
    misconfiguration and refuses rather than half-authenticating.
    Empty-string values count as set; the caller's credential type
    validates them.
    """
    values = os.environ if environ is None else environ
    first = values.get(first_env)
    second = values.get(second_env)
    if first is None and second is None:
        return None
    if first is None or second is None:
        raise ValueError(f"configure both {first_env} and {second_env}")
    return first, second
