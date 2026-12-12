"""Rettiwt guest-mode profile lookup — the measured second source for
FxTwitter profile-lookup misses (bead data-processing-53v, operator
findings A2).

The benchmark (2026-12-12) measured ``rettiwt-api`` 7.2.0 (npm) guest
mode resolving 5 of 9 sampled live-miss handles to stable numeric ids —
accounts the FxTwitter profile endpoint cannot find.  This module wraps
that CLI as a pinned subprocess transport implementing the enrichment
passes' client surface (``fetch_profile`` plus the transport-telemetry
attributes the ledger reads).

Honesty rules, from the same benchmark: guest-mode failures print
``undefined`` and share nothing with a not-found verdict — a silent
failure is NEVER a tombstone here.  Only a parsed user object with a
stable id resolves; anything else raises ``ProviderError`` so the pass
records a retryable ``transient_provider`` outcome and the handle stays
eligible.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

from x_likes.provider import AccountMetadata, ProviderError

RETTIWT_ADAPTER_VERSION = "rettiwt-guest-v1"
RETTIWT_SCHEMA_VERSION = "rettiwt-user-details-v1"
RETTIWT_PACKAGE = "rettiwt-api@7.2.0"
RETTIWT_TIMEOUT_SECONDS = 60.0


class RettiwtGuestClient:
    """``rettiwt-api`` guest-mode ``user details`` as an acquisition client.

    One subprocess per lookup (the CLI has no daemon mode); a ``runner``
    callable is injectable so tests stub the transport without a network.
    Implements the ``fetch_profile`` surface of the enrichment client
    protocol, including the per-attempt telemetry the ledger records —
    one logical lookup is one subprocess attempt (no transport retries:
    an honest failure stays visible and the pass's cooldown decides when
    to retry).
    """

    def __init__(self, *, runner: Any = None) -> None:
        #: subprocess runner: (command list) -> stdout string.  Production
        #: uses _run_subprocess; tests inject a stub.
        self._runner = runner or _run_subprocess
        self.last_request_attempts = 0
        self.last_status_codes: list[int | None] = []

    def fetch_profile(self, handle: str, *, attempts: int | None = None) -> AccountMetadata:
        """Resolve one handle through the pinned guest CLI.

        ``attempts`` is accepted for client-surface compatibility and
        ignored: the subprocess either answers or it does not, and an
        honest failure is recorded rather than silently retried.
        """
        del attempts
        handle = handle.strip()
        if not handle:
            raise ValueError("profile handle must be a non-empty handle string")
        self.last_request_attempts = 1
        self.last_status_codes = []
        try:
            stdout = self._runner(["bunx", RETTIWT_PACKAGE, "user", "details", handle])
        except (OSError, subprocess.SubprocessError) as error:
            # The transport failed to run (missing executable, guest
            # refusal, crash): retryable, never a tombstone, and the
            # telemetry records no completed wire attempt.
            self.last_status_codes = [None]
            raise ProviderError(f"rettiwt guest transport failed: {error}") from error
        self.last_status_codes = [200]
        payload: Any
        try:
            payload = json.loads(stdout)
        except ValueError as error:
            # The CLI prints failures (guest-credential refusals, silent
            # "undefined") as non-JSON text: never a tombstone, always
            # retryable.
            raise ProviderError(
                f"rettiwt guest lookup did not return JSON: {str(stdout)[:120]}"
            ) from error
        if not isinstance(payload, dict):
            raise ProviderError(
                f"rettiwt guest lookup returned {type(payload).__name__}, not a user object"
            )
        return _normalize_rettiwt_user(payload)


def _normalize_rettiwt_user(payload: dict[str, Any]) -> AccountMetadata:
    """Map the CLI's user-details JSON (a flat user object — the measured
    output shape) to the shared account shape, retaining the complete
    original response as raw."""
    account_id = str(payload.get("id") or "").strip()
    if not account_id:
        raise ProviderError("rettiwt guest user object has no stable id")
    handle = str(payload.get("userName") or "").strip() or None
    return AccountMetadata(
        account_id=account_id,
        handle=handle,
        display_name=str(payload.get("fullName") or "").strip() or None,
        bio=str(payload.get("description") or "").strip() or None,
        profile_url=f"https://x.com/{handle}" if handle else None,
        avatar_url=str(payload.get("profileImage") or "").strip() or None,
        banner_url=str(payload.get("profileBanner") or "").strip() or None,
        location=str(payload.get("location") or "").strip() or None,
        website_url=None,
        followers=_int_or_none(payload.get("followersCount")),
        following=_int_or_none(payload.get("followingsCount")),
        verified=bool(payload.get("isVerified")) if payload.get("isVerified") is not None else None,
        verification_type=None,
        raw=payload,
    )


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _run_subprocess(command: list[str]) -> str:
    """Run the pinned CLI once and return its stdout (any failure raises —
    the caller maps it to a retryable provider error, never a tombstone)."""
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=RETTIWT_TIMEOUT_SECONDS,
        check=False,
    )
    if completed.returncode != 0 or not completed.stdout.strip():
        raise ProviderError(
            f"rettiwt guest CLI failed (exit {completed.returncode}):"
            f" {(completed.stderr.strip() or completed.stdout.strip())[:160]}"
        )
    return completed.stdout
