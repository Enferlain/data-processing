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

from x_likes.provider import (
    AccountMetadata,
    ImageMetadata,
    PostMetadata,
    ProviderError,
    TimelinePage,
)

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

    #: Ledger identity for pages fetched through this client (guest-mode
    #: subprocess transport).
    timeline_adapter_version = RETTIWT_ADAPTER_VERSION
    timeline_schema_version = "rettiwt-user-timeline-v1"
    #: Timeline continuation state is namespaced by this provider key:
    #: cursors from another provider are incompatible and never resumed.
    timeline_provider = "rettiwt"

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

    def fetch_statuses(
        self,
        account: str,
        *,
        count: int = 20,
        cursor: str | None = None,
        since: int | None = None,
        expected_author_id: str | None = None,
        attempts: int | None = None,
    ) -> TimelinePage:
        """One timeline page through the pinned guest CLI
        (``user timeline <id> <count> [<cursor>]`` — measured live
        2026-12-19: full payloads on public accounts, cursor ``next``).

        ``account`` is the numeric rest id (no ``id:`` prefix — the CLI
        takes the bare id); ``since`` is accepted for client-surface
        compatibility and ignored (the CLI has no incremental mode — an
        exhausted timeline re-reads its top, and idempotent upserts
        contain the cost).  With ``expected_author_id``, rows naming a
        different author (retweets) are skipped and counted.  Measured
        limitation: guest credentials do not serve every account (an
        adult-content artist returned an empty list while a public account
        enumerated fully) — an honest empty page reads as
        end-of-timeline for THIS pass, never an absence-of-works verdict.
        Non-JSON or transport failure raises retryable ``ProviderError``,
        never a tombstone (the module's honesty rules)."""

        del attempts, since
        rest_id = account.removeprefix("id:").strip()
        if not rest_id:
            raise ValueError("timeline account must be a non-empty id")
        self.last_request_attempts = 1
        self.last_status_codes = []
        command = ["bunx", RETTIWT_PACKAGE, "user", "timeline", rest_id, str(max(1, count))]
        if cursor:
            command.append(cursor)
        try:
            stdout = self._runner(command)
        except (OSError, subprocess.SubprocessError) as error:
            self.last_status_codes = [None]
            raise ProviderError(f"rettiwt guest transport failed: {error}") from error
        self.last_status_codes = [200]
        try:
            payload = json.loads(stdout)
        except ValueError as error:
            raise ProviderError(
                f"rettiwt timeline did not return JSON: {str(stdout)[:120]}"
            ) from error
        if not isinstance(payload, dict) or not isinstance(payload.get("list"), list):
            raise ProviderError("rettiwt timeline returned no list object")
        return _normalize_rettiwt_timeline(payload, expected_author_id)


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


def _normalize_rettiwt_timeline(
    payload: dict[str, Any], expected_author_id: str | None
) -> TimelinePage:
    """Map the CLI's timeline JSON (``{"list": [tweet, ...], "next": ...}``
    — the measured output shape) to the shared timeline page: each row to
    a ``PostMetadata`` with its PHOTO media as images, foreign-author rows
    (retweets) skipped and counted."""

    posts: list[PostMetadata] = []
    foreign = 0
    for row in payload["list"]:
        if not isinstance(row, dict):
            raise ProviderError("rettiwt timeline row is not an object")
        author = row.get("tweetBy") if isinstance(row.get("tweetBy"), dict) else {}
        author_id = str(author.get("id") or "").strip()
        if expected_author_id is not None and author_id != expected_author_id:
            foreign += 1
            continue
        post_id = str(row.get("id") or "").strip()
        if not post_id:
            raise ProviderError("rettiwt timeline row has no id")
        images: list[ImageMetadata] = []
        for index, medium in enumerate(row.get("media") or [], start=1):
            if not isinstance(medium, dict):
                continue
            if str(medium.get("type", "")).upper() != "PHOTO":
                continue
            source_url = medium.get("url")
            if isinstance(source_url, str) and source_url:
                images.append(ImageMetadata(index=index, source_url=source_url))
        posts.append(
            PostMetadata(
                post_id=post_id,
                post_url=str(row.get("url") or f"https://x.com/i/web/status/{post_id}"),
                text=row.get("fullText") if isinstance(row.get("fullText"), str) else None,
                account=_normalize_rettiwt_user({**author, "id": author_id}) if author_id else None,
                created_at=str(row["createdAt"]) if isinstance(row.get("createdAt"), str) else None,
                images=tuple(images),
                raw=row,
            )
        )
    cursor_value = payload.get("next")
    bottom = cursor_value if isinstance(cursor_value, str) and cursor_value else None
    return TimelinePage(
        posts=tuple(posts),
        cursor_bottom=bottom,
        foreign_author_rows=foreign,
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
