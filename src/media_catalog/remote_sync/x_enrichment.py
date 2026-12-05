"""Operator-gated X identity acquisition through FxTwitter (bead
data-processing-57g).

Two bounded passes, both explicit network authorization, both recording
their runs, requests, and raws through the existing remote-sync ledger —
every fetch commits its run row BEFORE the network call and commits the
request, raw, observation, and finish together AFTER, so a crash mid-pass
never erases the ledger of completed fetches (the repo's run contract):

- **Post re-enrichment** (``enrich_x_accounts``): the catalog's X accounts
  carry stable snowflake ids but — the xarchive export dropped author
  fields — no handle observations at all.  One FxTwitter ``/2/status``
  fetch per unhandled author (most recent post first, bounded fallback on
  tombstones) returns the live author, whose stable id is VERIFIED against
  the account before anything is retained; the current profile then writes
  as an ordinary today-observed account snapshot.  The pass binds nothing
  by handle — handles arrive only as snapshot fields on accounts already
  identified by stable id.

- **Profile-claim resolution** (``resolve_x_profile_claims``): the retained
  artist URLs claiming an X handle (route paths excluded) resolve through
  ``/2/profile/{handle}``.  A 404 keeps the claim unilateral — a renamed,
  deleted, or suspended account resolves to nothing TODAY, which never
  means the account is gone.  A resolution materializes the claimed
  account (stable id) with a today-observed snapshot and extracts the
  profile's reciprocal links (website + description URL facets) as
  cross-platform discovery evidence.

Every response with a payload — live, tombstone, or malformed — retains its
raw; transport failures without one record the run and request honestly.
Temporal semantics hold structurally: every write is a snapshot observed
now, bound by stable id, never by handle; current handle ownership never
claims historical ownership (``account_snapshot_digest`` excludes the
observation time, so an unchanged profile re-observes as a no-op and a
changed handle accumulates a new state row).  Nothing here binds a
platform reference, confirms a candidate, or touches availability on a
tombstone — those stay reviewed decisions.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.support import digest, now
from media_catalog.persistence.catalog import account_snapshot_digest
from media_catalog.persistence.support import caller_connection
from media_catalog.records.catalog import AccountRecord, RawRecord
from media_catalog.records.remote import RemoteRequestRecord, RemoteRunRecord
from media_catalog.writer import CatalogWriter
from x_likes.provider import AccountMetadata, PostMetadata, ProviderError, ProviderUnavailable

ORIGIN_KIND = "x_enrichment"
ADAPTER_VERSION = "fxtwitter-client-v1"
SCHEMA_VERSION = "fxtwitter-v2"

_DEFAULT_MAX_REQUESTS = 100
_DEFAULT_MAX_CLAIMS = 100
_DEFAULT_PER_AUTHOR_ATTEMPTS = 3
_DEFAULT_MINIMUM_INTERVAL = 1.0

#: x.com path segments that name routes, never handles — a superset of the
#: link recognizer's reserved paths, so a retained route URL can never
#: reach the profile endpoint.
_ROUTE_SEGMENTS = frozenset(
    {"i", "intent", "search", "home", "hashtag", "share", "settings", "explore", "has"}
)

_HANDLE_URL = re.compile(
    r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/@?([A-Za-z0-9_]{1,20})/?$"
)


class FxClient(Protocol):
    """The transport surface the enrichment passes need: the FxTwitter
    client's own shape, so tests stub it without inheriting it."""

    last_request_attempts: int

    def fetch(self, post_id: str) -> PostMetadata: ...

    def fetch_profile(self, handle: str) -> AccountMetadata: ...


def _transport_overhead(client: FxClient) -> int:
    """Extra HTTP attempts beyond the first that the last fetch consumed
    (transport retries) — a request budget must count real traffic, not
    pass-level fetch units."""
    return max(0, int(getattr(client, "last_request_attempts", 1) or 1) - 1)


def _cooldown_cutoff(days: int) -> str:
    """The exclusive lower bound for 'recent' tombstones: a probe that
    failed after this moment keeps its target excluded; older failures
    become eligible again (posts get un-protected, handles return)."""
    moment = datetime.now(UTC) - timedelta(days=days)
    return moment.isoformat().replace("+00:00", "Z")


def _recently_tombstoned(
    connection: sqlite3.Connection, operation: str, target: str, cutoff: str
) -> bool:
    """Did this target recently end a probe as user-not-found?  Handles are
    compared case-insensitively: a re-claimed spelling of the same dead
    handle is still the same handle."""
    row = connection.execute(
        """SELECT 1
             FROM remote_runs
            WHERE operation = ?
              AND origin_kind = 'x_enrichment'
              AND status = 'failed'
              AND termination_outcome = 'unavailable'
              AND target = ? COLLATE NOCASE
              AND finished_at > ?
            LIMIT 1""",
        (operation, target, cutoff),
    ).fetchone()
    return row is not None


def enrich_x_accounts(
    database: CatalogDatabase,
    client: FxClient,
    *,
    max_requests: int = _DEFAULT_MAX_REQUESTS,
    per_author_attempts: int = _DEFAULT_PER_AUTHOR_ATTEMPTS,
    minimum_interval_seconds: float = _DEFAULT_MINIMUM_INTERVAL,
    tombstone_cooldown_days: int = 7,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Bind current handles to existing X accounts through their own posts.

    Plans offline — author accounts without any handle-carrying snapshot,
    most-connected first — then fetches one post per author (most recent
    first, snowflake-ordered), verifying the live author's stable id
    against the account before retaining the snapshot.  Bounded by a
    request budget; tombstones fall back within the per-author cap;
    unchanged re-observations write no duplicate state.
    """
    connection = caller_connection(database)
    writer = CatalogWriter(database)
    plan = connection.execute(
        """SELECT a.account_id, a.native_account_id,
                  COUNT(DISTINCT pp.post_id) AS post_count
             FROM accounts a
             JOIN platforms p ON p.platform_id = a.platform_id
             JOIN post_participants pp
               ON pp.account_id = a.account_id AND pp.role = 'author'
             JOIN posts post ON post.post_id = pp.post_id
                          AND post.platform_id = p.platform_id
            WHERE p.platform_key = 'x'
              AND NOT EXISTS (SELECT 1 FROM account_snapshots s
                               WHERE s.account_id = a.account_id
                                 AND s.handle IS NOT NULL)
            GROUP BY a.account_id, a.native_account_id
            ORDER BY post_count DESC, a.account_id"""
    ).fetchall()

    outcomes = {
        "enriched": 0,
        "already_satisfied": 0,
        "verified_no_handle": 0,
        "stable_id_mismatch": 0,
        "tombstone_exhausted": 0,
        "no_live_candidates": 0,
        "errors_exhausted": 0,
        "errors": 0,
    }
    requests_used = 0
    fallback_requests = 0
    stopped: str | None = None
    examples: list[dict[str, Any]] = []
    cutoff = _cooldown_cutoff(tombstone_cooldown_days)
    for row in plan:
        if requests_used >= max_requests:
            stopped = "request budget reached"
            break
        account_id = int(row["account_id"])
        native_account_id = str(row["native_account_id"])
        attempts = 0
        author_errored = False
        account_done = False
        for post_row in connection.execute(
            """SELECT post.native_post_id
                 FROM post_participants pp
                 JOIN posts post ON post.post_id = pp.post_id
                WHERE pp.account_id = ? AND pp.role = 'author'
                  AND NOT EXISTS (
                        SELECT 1 FROM remote_runs r
                         WHERE r.operation = 'fetch_post'
                           AND r.origin_kind = 'x_enrichment'
                           AND r.status = 'failed'
                           AND r.termination_outcome IN ('deleted', 'unavailable')
                           AND r.target = post.native_post_id
                           AND r.finished_at > ?
                      )
                ORDER BY CAST(post.native_post_id AS INTEGER) DESC
                LIMIT ?""",
            (account_id, cutoff, per_author_attempts),
        ):
            # Recently-tombstoned posts stay excluded across batches (dead
            # posts stay dead); transient failures record no such marker,
            # so they stay eligible for the next batch.
            if requests_used >= max_requests:
                stopped = "request budget reached"
                break
            if attempts >= per_author_attempts:
                break
            attempts += 1
            if attempts > 1:
                fallback_requests += 1
            native_post_id = str(post_row["native_post_id"])
            requests_used += 1
            sleep(minimum_interval_seconds)
            # The run row commits BEFORE the fetch: a crash mid-pass never
            # erases the ledger of completed network calls.
            run_id = _begin_run(writer, "fetch_post", native_post_id, account_id=account_id)
            connection.commit()
            started = now()
            try:
                meta = client.fetch(native_post_id)
            except ProviderUnavailable as error:
                requests_used += _transport_overhead(client)
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    native_post_id,
                    _tombstone_outcome(error.reason),
                    started,
                    error.raw,
                    post_id=native_post_id,
                    status="failed",
                )
                connection.commit()
                continue
            except ProviderError as error:
                requests_used += _transport_overhead(client)
                author_errored = True
                outcomes["errors"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    native_post_id,
                    "transient_provider",
                    started,
                    getattr(error, "raw", None),
                    post_id=native_post_id,
                    status="failed",
                )
                connection.commit()
                continue
            # Transport finished (success or terminal): count any retries
            # the fetch consumed before the outcome branches run.
            requests_used += _transport_overhead(client)
            author = meta.account
            if author is None or not author.account_id:
                author_errored = True
                outcomes["errors"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    native_post_id,
                    "malformed_response",
                    started,
                    meta.raw,
                    post_id=native_post_id,
                    status="failed",
                )
                connection.commit()
                continue
            if str(author.account_id) != native_account_id:
                # The live author is not the account the participant row
                # names: nothing is retained against the account.  The raw
                # stays as the evidence of the anomaly.
                outcomes["stable_id_mismatch"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    native_post_id,
                    "success",
                    started,
                    meta.raw,
                    post_id=native_post_id,
                    status="complete",
                )
                account_done = True
                break
            record = _account_record(author, observed_at=now())
            if _profile_state_known(connection, record):
                outcomes["already_satisfied"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    native_post_id,
                    "success",
                    started,
                    meta.raw,
                    post_id=native_post_id,
                    status="complete",
                )
                account_done = True
                break
            raw_id = _ledger_fetch(
                writer,
                run_id,
                "fetch_post",
                native_post_id,
                "success",
                started,
                meta.raw,
                post_id=native_post_id,
                status="complete",
                record_count=1,
            )
            writer.upsert_account(record, raw_observation_id=raw_id)
            if author.handle is None:
                # Verified, but the profile carries no handle today: the
                # observation is retained, the account stays in the plan
                # (a handle may appear later), and no duplicate state rows
                # accumulate.
                outcomes["verified_no_handle"] += 1
            else:
                outcomes["enriched"] += 1
                if len(examples) < 5:
                    examples.append(
                        {
                            "account_id": account_id,
                            "native_account_id": native_account_id,
                            "handle": author.handle,
                            "display_name": author.display_name,
                        }
                    )
            account_done = True
            break
        if not account_done and stopped is None:
            # The author's candidate posts either ran out or were all
            # recently-tombstoned: exhausted for this batch.  Pure
            # tombstone exhaustion is terminal dead posts; transient
            # faults are counted separately and the account stays in the
            # residual plan (it re-appears in the next explicit run);
            # an author with no eligible candidates cost zero requests.
            if author_errored:
                outcomes["errors_exhausted"] += 1
            elif attempts == 0:
                outcomes["no_live_candidates"] += 1
            else:
                outcomes["tombstone_exhausted"] += 1
        if stopped is not None:
            break
        connection.commit()
    connection.commit()
    return {
        "channel": "posts",
        "planned_accounts": len(plan),
        "outcomes": outcomes,
        "unique_accounts_enriched": outcomes["enriched"] + outcomes["already_satisfied"],
        "requests_used": requests_used,
        "fallback_requests": fallback_requests,
        "request_budget": max_requests,
        "remaining_accounts": max(0, len(plan) - _handled_accounts(outcomes)),
        "examples": examples,
        "stopped_reason": stopped,
    }


def resolve_x_profile_claims(
    database: CatalogDatabase,
    client: FxClient,
    *,
    max_claims: int = _DEFAULT_MAX_CLAIMS,
    minimum_interval_seconds: float = _DEFAULT_MINIMUM_INTERVAL,
    tombstone_cooldown_days: int = 7,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Resolve retained artist-URL handle claims through profile lookup.

    Route paths never reach the network; claims dedupe case-insensitively.
    A resolved profile materializes the claimed account (stable id) with a
    today-observed snapshot and extracts its reciprocal links (website +
    description URL facets) as cross-platform discovery evidence.  A 404
    keeps the claim unilateral — nothing is bound, availability is not
    touched.  No claim resolution binds a platform reference: binding
    stays a reviewed handle-bind decision.
    """
    connection = caller_connection(database)
    writer = CatalogWriter(database)
    claims: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in connection.execute(
        """SELECT u.attribution_url_id, u.attribution_entity_id, u.url
             FROM attribution_urls u
            WHERE u.url LIKE '%x.com/%' OR u.url LIKE '%twitter.com/%'
            ORDER BY u.attribution_url_id"""
    ):
        match = _HANDLE_URL.match(str(row["url"]).strip())
        if match is None:
            continue
        handle = match.group(1)
        if handle.lower() in _ROUTE_SEGMENTS:
            continue
        key = handle.casefold()
        entry = claims.setdefault(
            key,
            {"handle": handle, "claiming_entities": set()},
        )
        entry["claiming_entities"].add(int(row["attribution_entity_id"]))
        if key not in order:
            order.append(key)

    bounded = max(0, max_claims)
    planned = [claims[key] for key in order[:bounded]]
    outcomes = {
        "resolved": 0,
        "reobserved_unchanged": 0,
        "tombstone_404": 0,
        "skipped_recent_tombstones": 0,
        "errors": 0,
    }
    requests_used = 0
    stopped: str | None = None
    extracted: list[dict[str, Any]] = []
    cutoff = _cooldown_cutoff(tombstone_cooldown_days)
    for claim in planned:
        handle = str(claim["handle"])
        if _recently_tombstoned(connection, "fetch_account", handle, cutoff):
            # A recent user-not-found stays unprobed across batches: the
            # handle is dead TODAY, and hammering it changes nothing.
            outcomes["skipped_recent_tombstones"] += 1
            continue
        requests_used += 1
        sleep(minimum_interval_seconds)
        run_id = _begin_run(writer, "fetch_account", handle, account_id=None)
        connection.commit()
        started = now()
        try:
            profile = client.fetch_profile(handle)
        except ProviderUnavailable as error:
            requests_used += _transport_overhead(client)
            outcomes["tombstone_404"] += 1
            _ledger_fetch(
                writer,
                run_id,
                "fetch_account",
                handle,
                "unavailable",
                started,
                error.raw,
                status="failed",
            )
            connection.commit()
            continue
        except ProviderError as error:
            requests_used += _transport_overhead(client)
            outcomes["errors"] += 1
            _ledger_fetch(
                writer,
                run_id,
                "fetch_account",
                handle,
                "transient_provider",
                started,
                getattr(error, "raw", None),
                status="failed",
            )
            connection.commit()
            continue
        requests_used += _transport_overhead(client)
        record = _account_record(profile, observed_at=now())
        raw_id = _ledger_fetch(
            writer,
            run_id,
            "fetch_account",
            handle,
            "success",
            started,
            profile.raw,
            status="complete",
            record_count=1,
        )
        outcomes["resolved"] += 1
        if _profile_state_known(connection, record):
            # The snapshot writer records one row per (profile state, raw
            # observation): a re-fetch of an unchanged state would insert a
            # duplicate state row under a new raw.  The pass pre-checks the
            # digest instead — the fetch is fully recorded (run, request,
            # raw) while the profile state row is written once per state.
            outcomes["reobserved_unchanged"] += 1
        else:
            writer.upsert_account(record, raw_observation_id=raw_id)
        links = _profile_links(profile)
        if links:
            extracted.append(
                {
                    "handle": handle,
                    "native_account_id": profile.account_id,
                    "links": links,
                    "claiming_entities": sorted(claim["claiming_entities"]),
                }
            )
        connection.commit()
    if len(order) > bounded:
        stopped = "claim limit reached"
    connection.commit()
    return {
        "channel": "claims",
        "claims_total": len(order),
        "planned_claims": len(planned),
        "outcomes": outcomes,
        "extracted_links": extracted,
        "requests_used": requests_used,
        "remaining_claims": max(0, len(order) - len(planned)),
        "stopped_reason": stopped,
    }


# ── shared ledger helpers ─────────────────────────────────────────────


def _begin_run(
    writer: CatalogWriter, operation: str, target: str, *, account_id: int | None
) -> int:
    origin_reference = (
        digest("x-enrichment", account_id)
        if account_id is not None
        else digest("x-enrichment-claim", target.casefold())
    )
    return writer.begin_remote_run(
        RemoteRunRecord(
            platform="x",
            operation=operation,
            target=target,
            adapter_version=ADAPTER_VERSION,
            schema_version=SCHEMA_VERSION,
            request_budget=1,
            page_budget=1,
            record_budget=1,
            time_budget_seconds=60,
            started_at=now(),
            origin_kind=ORIGIN_KIND,
            origin_reference=origin_reference,
        )
    )


def _ledger_fetch(
    writer: CatalogWriter,
    run_id: int,
    operation: str,
    target: str,
    outcome: str,
    started: str,
    payload: dict | None,
    *,
    post_id: str | None = None,
    status: str,
    record_count: int = 0,
) -> int | None:
    """Record one completed fetch — request, the response's raw when the
    client held one, and the run's finish — in the caller's commit.  A
    persistent provider fault fails the run, matching the remote-sync
    vocabulary; the payload's raw observation is returned for the caller's
    account write."""
    finished = now()
    request_id = writer.record_remote_request(
        RemoteRequestRecord(
            remote_run_id=run_id,
            attempt_number=1,
            request_identity=f"x:{operation}:{target}",
            operation=operation,
            target=target,
            outcome=outcome,
            request_started_at=started,
            response_observed_at=finished,
            request_finished_at=finished,
        )
    )
    raw_id: int | None = None
    if payload:
        raw_id = _store_raw(
            writer,
            run_id,
            "post" if post_id is not None else "account",
            post_id,
            payload,
            request_id=request_id,
        )
    writer.finish_remote_run(
        run_id,
        status=status,
        outcome=outcome,
        request_count=1,
        page_count=1,
        record_count=record_count,
        finished_at=finished,
    )
    return raw_id


def _tombstone_outcome(reason: str | None) -> str:
    if reason and "deleted" in reason:
        return "deleted"
    return "unavailable"


def _store_raw(
    writer: CatalogWriter,
    run_id: int,
    object_kind: str,
    native_id: str | None,
    payload: dict,
    *,
    request_id: int | None = None,
) -> int:
    return writer.store_raw(
        RawRecord(
            payload=json.dumps(payload, ensure_ascii=False).encode(),
            media_type="application/json",
            object_kind=object_kind,
            native_id=native_id,
            observed_at=now(),
            source_schema=SCHEMA_VERSION,
            platform="x",
            adapter_version=ADAPTER_VERSION,
            schema_version=SCHEMA_VERSION,
        ),
        remote_run_id=run_id,
        remote_request_id=request_id,
    )


def _account_record(profile: Any, *, observed_at: str) -> AccountRecord:
    return AccountRecord(
        platform="x",
        native_id=str(profile.account_id),
        observed_at=observed_at,
        canonical_url=profile.profile_url
        or (f"https://x.com/{profile.handle}" if profile.handle else None),
        handle=profile.handle,
        display_name=profile.display_name,
        bio=profile.bio,
        location=profile.location,
        website_url=profile.website_url,
        profile_url=profile.profile_url,
        avatar_url=profile.avatar_url,
        banner_url=profile.banner_url,
        followers=profile.followers,
        following=profile.following,
        verified=profile.verified,
        verification_type=profile.verification_type,
    )


def _profile_links(profile: Any) -> list[str]:
    """The profile's reciprocal links: its website plus the URL facets of
    its description (the raw retains the full user object; the facets
    carry the real destinations behind t.co wrappers)."""
    links: list[str] = []
    if profile.website_url:
        links.append(str(profile.website_url))
    raw = profile.raw if isinstance(profile.raw, dict) else {}
    description = raw.get("raw_description")
    if isinstance(description, dict):
        facets = description.get("facets")
        if isinstance(facets, list):
            for facet in facets:
                if not isinstance(facet, dict) or facet.get("type") != "url":
                    continue
                for key in ("replacement", "original", "url"):
                    value = facet.get(key)
                    if isinstance(value, str) and value.startswith(("http://", "https://")):
                        links.append(value)
                        break
    seen: set[str] = set()
    unique = []
    for link in links:
        if link not in seen:
            seen.add(link)
            unique.append(link)
    return unique


def _profile_state_known(connection: sqlite3.Connection, record: AccountRecord) -> bool:
    """Whether this exact profile state is already retained for the
    account (the snapshot writer keys rows per (state, raw observation),
    so the PASS dedupes unchanged re-observations before writing)."""
    row = connection.execute(
        """SELECT 1 FROM account_snapshots s
             JOIN accounts a ON a.account_id = s.account_id
            WHERE a.platform_id = (SELECT platform_id FROM platforms
                                    WHERE platform_key = 'x')
              AND a.native_account_id = ?
              AND s.snapshot_digest = ?
            LIMIT 1""",
        (record.native_id, account_snapshot_digest(record)),
    ).fetchone()
    return row is not None


def _handled_accounts(outcomes: dict[str, int]) -> int:
    # Errors-exhausted authors learned nothing: they stay in the residual
    # plan for the next explicit run, so they are NOT handled.
    return (
        outcomes["enriched"]
        + outcomes["already_satisfied"]
        + outcomes["verified_no_handle"]
        + outcomes["stable_id_mismatch"]
        + outcomes["tombstone_exhausted"]
        + outcomes["no_live_candidates"]
    )
