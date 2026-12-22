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

- **Existence checks** (``check_x_handle_existence``): the second source
  for profile-lookup misses (bead data-processing-fjf).  X's own
  first-party anonymous oEmbed endpoint renders a timeline widget iff the
  handle's account exists — measured live, 20 of 30 sampled
  FxTwitter-"not-found" handles were actually live — so every handle
  whose latest profile probe ended unavailable gets one bounded
  existence probe in the same ledger (operation ``check_existence``):
  200 records a live lookup miss (kept open for reciprocal evidence),
  404 from both sources is a much stronger dead-today verdict.  The
  oracle carries no ids, bio, or links — an existence answer only, never
  a metadata source, and nothing here binds or confirms.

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
from media_catalog.discovery.support import digest
from media_catalog.persistence.catalog import account_snapshot_digest
from media_catalog.persistence.support import caller_connection, now
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records.catalog import AccountRecord, RawRecord
from media_catalog.records.remote import RemoteRequestRecord, RemoteRunRecord
from x_likes.provider import AccountMetadata, PostMetadata, ProviderError, ProviderUnavailable

ORIGIN_KIND = "x_enrichment"
ADAPTER_VERSION = "fxtwitter-client-v1"
SCHEMA_VERSION = "fxtwitter-v2"
EXISTENCE_ADAPTER_VERSION = "x-oembed-v1"
EXISTENCE_SCHEMA_VERSION = "x-oembed-v1"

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


class ProfileLookupClient(Protocol):
    """The profile-lookup surface the claims passes need — the FxTwitter
    client and the rettiwt guest client both implement it, so the claims
    machinery runs over either transport unchanged."""

    last_request_attempts: int
    last_status_codes: list[int | None]

    def fetch_profile(self, handle: str, *, attempts: int | None = None) -> AccountMetadata: ...


class FxClient(ProfileLookupClient, Protocol):
    """The full transport surface the post-fetching passes need: profile
    lookups plus post fetches (the FxTwitter client's own shape, so tests
    stub it without inheriting it)."""

    def fetch(self, post_id: str, *, attempts: int | None = None) -> PostMetadata: ...


def _handle_claims(
    connection: sqlite3.Connection,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Retained artist-URL handle claims, deduped case-insensitively.

    Route paths never reach the network (the segment vocabulary is a
    superset of the link recognizer's reserved paths).  Returns the claim
    map keyed by casefolded handle plus the first-seen claim order.
    """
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
    return claims, order


def _transport_report(client: ProfileLookupClient) -> tuple[int, list[int | None]]:
    """What the last fetch actually did on the wire: its total HTTP
    attempt count (transport retries included) and one status code per
    attempt (None for transport errors).  A request budget counts real
    traffic, and the ledger records every attempt, not one logical
    fetch."""
    attempts = max(1, int(getattr(client, "last_request_attempts", 1) or 1))
    codes = list(getattr(client, "last_status_codes", None) or [])
    return attempts, codes


def _transport_retry_outcome(status_code: int | None) -> str:
    """The honest ledger outcome for a non-final retried attempt."""
    if status_code == 429:
        return "rate_limited"
    return "transient_provider"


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


def _recently_resolved(
    connection: sqlite3.Connection, operation: str, target: str, cutoff: str
) -> bool:
    """Did this target recently complete a probe successfully?  Ordinary
    acquisition skips it — a bounded batch must ADVANCE through the
    population instead of re-fetching yesterday's answers; explicit
    refresh is the only path that re-observes a live target."""
    row = connection.execute(
        """SELECT 1
             FROM remote_runs
            WHERE operation = ?
              AND origin_kind = 'x_enrichment'
              AND status = 'complete'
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
            # The budget is enforced inside the retry loop, not after it:
            # the fetch may spend at most the remaining attempts, so a
            # retrying fetch can never overshoot the budget.
            remaining = max_requests - requests_used
            requests_used += 1
            sleep(minimum_interval_seconds)
            # The run row commits BEFORE the fetch: a crash mid-pass never
            # erases the ledger of completed network calls.
            run_id = _begin_run(
                writer,
                "fetch_post",
                native_post_id,
                account_id=account_id,
                request_budget=max(1, remaining),
            )
            connection.commit()
            started = now()
            try:
                meta = client.fetch(native_post_id, attempts=remaining)
            except ProviderUnavailable as error:
                fetch_attempts, status_codes = _transport_report(client)
                requests_used += fetch_attempts - 1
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
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
                connection.commit()
                continue
            except ProviderError as error:
                fetch_attempts, status_codes = _transport_report(client)
                requests_used += fetch_attempts - 1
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
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
                connection.commit()
                continue
            # Transport finished (success or terminal): the ledger records
            # what actually happened on the wire, retries included.
            fetch_attempts, status_codes = _transport_report(client)
            requests_used += fetch_attempts - 1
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
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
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
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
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
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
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
                attempts=fetch_attempts,
                attempt_status_codes=status_codes,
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
    client: ProfileLookupClient,
    *,
    max_claims: int = _DEFAULT_MAX_CLAIMS,
    minimum_interval_seconds: float = _DEFAULT_MINIMUM_INTERVAL,
    tombstone_cooldown_days: int = 7,
    refresh: bool = False,
    adapter_version: str = ADAPTER_VERSION,
    schema_version: str = SCHEMA_VERSION,
    skip_recent_tombstones: bool = True,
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

    Resumability: eligibility (tombstone cooldown, and in ordinary
    acquisition the skip of recently-resolved handles whose current
    spelling is already known) is computed over the WHOLE population
    before the claim bound slices it, so repeated bounded batches advance
    through the population instead of stalling on the same prefix.
    ``refresh`` re-observes live handles deliberately — the explicit
    re-acquisition path — and is never required to advance.
    """
    connection = caller_connection(database)
    writer = CatalogWriter(database)
    claims, order = _handle_claims(connection)

    outcomes = {
        "resolved": 0,
        "reobserved_unchanged": 0,
        "tombstone_404": 0,
        "skipped_recent_tombstones": 0,
        "skipped_recent_resolutions": 0,
        "errors": 0,
    }
    requests_used = 0
    stopped: str | None = None
    extracted: list[dict[str, Any]] = []
    cutoff = _cooldown_cutoff(tombstone_cooldown_days)
    live_handle_set = {
        str(row["handle"]).casefold()
        for row in connection.execute(
            """SELECT DISTINCT s.handle FROM account_snapshots s
                 JOIN accounts a USING(account_id)
                 JOIN platforms p USING(platform_id)
                WHERE p.platform_key = 'x' AND s.handle IS NOT NULL"""
        )
    }

    # Eligibility runs over the whole population BEFORE the bound slices
    # it, so a later batch starts where this one ended (the resumability
    # contract: bounded batches advance, never stall on a prefix).
    eligible: list[str] = []
    excluded_tombstones = 0
    excluded_fresh = 0
    for key in order:
        handle = str(claims[key]["handle"])
        if skip_recent_tombstones and _recently_tombstoned(
            connection, "fetch_account", handle, cutoff
        ):
            # A recent user-not-found stays unprobed: the handle is dead
            # TODAY, and hammering it changes nothing.  A second-source
            # pass disables this — the recently tombstoned handles ARE
            # its population (one source's miss is the other's mandate).
            excluded_tombstones += 1
            continue
        if not refresh and _recently_resolved(connection, "fetch_account", handle, cutoff):
            # Ordinary acquisition never re-fetches what a recent probe
            # already answered; only the explicit refresh mode does.
            excluded_fresh += 1
            continue
        eligible.append(key)
    outcomes["skipped_recent_tombstones"] = excluded_tombstones
    outcomes["skipped_recent_resolutions"] = excluded_fresh

    bounded = max(0, max_claims)
    planned = [claims[key] for key in eligible[:bounded]]
    for claim in planned:
        handle = str(claim["handle"])
        if not refresh and handle.casefold() in live_handle_set:
            # Belt-and-braces: the claim's handle is a live account's
            # current spelling — nothing to acquire that the catalog does
            # not already hold under its stable id.
            continue
        remaining = max_claims - requests_used
        if remaining <= 0:
            stopped = "claim request budget reached"
            break
        requests_used += 1
        sleep(minimum_interval_seconds)
        run_id = _begin_run(
            writer,
            "fetch_account",
            handle,
            account_id=None,
            request_budget=max(1, remaining),
            adapter_version=adapter_version,
            schema_version=schema_version,
        )
        connection.commit()
        started = now()
        try:
            profile = client.fetch_profile(handle, attempts=remaining)
        except ProviderUnavailable as error:
            fetch_attempts, status_codes = _transport_report(client)
            requests_used += fetch_attempts - 1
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
                attempts=fetch_attempts,
                attempt_status_codes=status_codes,
                raw_adapter_version=adapter_version,
                raw_schema_version=schema_version,
            )
            connection.commit()
            continue
        except ProviderError as error:
            fetch_attempts, status_codes = _transport_report(client)
            requests_used += fetch_attempts - 1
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
                attempts=fetch_attempts,
                attempt_status_codes=status_codes,
                raw_adapter_version=adapter_version,
                raw_schema_version=schema_version,
            )
            connection.commit()
            continue
        fetch_attempts, status_codes = _transport_report(client)
        requests_used += fetch_attempts - 1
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
            attempts=fetch_attempts,
            attempt_status_codes=status_codes,
            raw_adapter_version=adapter_version,
            raw_schema_version=schema_version,
        )
        outcomes["resolved"] += 1
        if _profile_state_known(connection, record):
            # The snapshot writer records one row per (profile state, raw
            # observation): a re-fetch of an unchanged state would insert a
            # duplicate state row under a new raw.  The pass pre-checks the
            # digest instead — the fetch is fully recorded (run, requests,
            # raw) while the profile state row is written once per state.
            outcomes["reobserved_unchanged"] += 1
        else:
            writer.upsert_account(record, raw_observation_id=raw_id)
        links = _profile_links(profile)
        if links:
            extracted.append(
                {
                    "handle": handle,
                    "native_account_id": record.native_id,
                    "links": links,
                    "claiming_entities": sorted(claim["claiming_entities"]),
                }
            )
        connection.commit()
    if stopped is None and len(eligible) > bounded:
        stopped = "claim limit reached"
    connection.commit()
    return {
        "channel": "claims",
        "claims_total": len(order),
        "eligible_claims": len(eligible),
        "planned_claims": len(planned),
        "outcomes": outcomes,
        "extracted_links": extracted,
        "requests_used": requests_used,
        "remaining_claims": max(0, len(eligible) - bounded),
        "stopped_reason": stopped,
        "refresh": refresh,
    }


_STATUS_URL = re.compile(
    r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,20})/status/(\d+)/?$"
)


def _retained_status_posts(connection: sqlite3.Connection) -> dict[str, list[str]]:
    """Post ids retained as external-link status URLs, per casefolded
    handle, most recent first (snowflake-ordered).  Both spellings of
    one status (x.com and twitter.com) dedupe to one post id; route
    segments never name a claimable handle."""
    retained: dict[str, dict[str, None]] = {}
    for row in connection.execute(
        "SELECT canonical_url FROM external_links WHERE canonical_url LIKE '%/status/%'"
    ):
        match = _STATUS_URL.match(str(row["canonical_url"]).strip())
        if match is None:
            continue
        handle = match.group(1)
        if handle.lower() in _ROUTE_SEGMENTS:
            continue
        retained.setdefault(handle.casefold(), {})[match.group(2)] = None
    return {key: sorted(ids, key=int, reverse=True) for key, ids in retained.items()}


def _recently_retained_author(connection: sqlite3.Connection, post_id: str, cutoff: str) -> bool:
    """Did a recent fetch_post of this target RETAIN an author state?  A
    complete run with records (any channel — posts enrichment or an
    earlier post-first recovery) means the author's stable id and
    today-snapshot are already retained; a completed run that retained
    nothing (e.g. a stable-id mismatch the posts channel honestly
    recorded) does NOT exclude the post — recovery has no expected
    account, so the author it wants was not recorded."""
    row = connection.execute(
        """SELECT 1
             FROM remote_runs
            WHERE operation = 'fetch_post'
              AND origin_kind = 'x_enrichment'
              AND status = 'complete'
              AND record_count > 0
              AND target = ? COLLATE NOCASE
              AND finished_at > ?
            LIMIT 1""",
        (post_id, cutoff),
    ).fetchone()
    return row is not None


def recover_x_handle_posts(
    database: CatalogDatabase,
    client: FxClient,
    *,
    max_handles: int = 100,
    posts_per_handle: int = 2,
    max_requests: int = 100,
    minimum_interval_seconds: float = _DEFAULT_MINIMUM_INTERVAL,
    tombstone_cooldown_days: int = 7,
    refresh: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Recover claimed handles' stable account ids through their own posts
    (operator findings A2, the post-first recovery path).

    The FxTwitter post endpoint resolves posts the profile endpoint
    cannot (the measured population: 195 live handles the profile
    lookup missed), and the artist's own cited status URLs are retained
    in the catalog — so for each claimed handle with retained status
    URLs, one bounded post fetch yields the live author, whose stable id
    materializes the account with a today-observed snapshot and
    reciprocal links.

    Honesty rules: the URL's textual handle is the ARTIST's citation,
    never proof of ownership.  A recovered author currently holding the
    claimed handle is counted ``recovered_current_handle``; anything
    else is ``recovered_renamed_handle`` evidence — and nothing is bound
    either way: materializing an account moves no platform reference;
    binding stays a reviewed handle-bind decision.  The returned post id
    is validated against the request, and the live author must carry a
    stable id before anything is retained.

    Resumability: eligibility (posts with a recent terminal tombstone
    stay excluded; posts whose author a recent fetch already retained
    stay excluded unless ``refresh``) is computed over the WHOLE
    population before the bounds slice it, so repeated bounded batches
    advance through the population instead of stalling on a prefix.
    """
    connection = caller_connection(database)
    writer = CatalogWriter(database)
    claims, order = _handle_claims(connection)
    retained = _retained_status_posts(connection)
    cutoff = _cooldown_cutoff(tombstone_cooldown_days)
    live_handle_set = {
        str(row["handle"]).casefold()
        for row in connection.execute(
            """SELECT DISTINCT s.handle FROM account_snapshots s
                 JOIN accounts a USING(account_id)
                 JOIN platforms p USING(platform_id)
                WHERE p.platform_key = 'x' AND s.handle IS NOT NULL"""
        )
    }

    joined = [key for key in order if key in retained]
    skipped_live = sum(1 for key in joined if key in live_handle_set)
    eligible: list[tuple[str, list[str]]] = []
    exhausted_no_candidates = 0
    for key in joined:
        if not refresh and key in live_handle_set:
            # The claimed handle is already a live account's current
            # spelling: nothing to recover that the catalog does not
            # already hold under its stable id.
            continue
        posts = [
            post_id
            for post_id in retained[key]
            if not _recently_tombstoned(connection, "fetch_post", post_id, cutoff)
            and (refresh or not _recently_retained_author(connection, post_id, cutoff))
        ]
        if posts:
            eligible.append((key, posts))
        else:
            exhausted_no_candidates += 1

    outcomes = {
        "recovered_current_handle": 0,
        "recovered_renamed_handle": 0,
        "recovered_without_handle": 0,
        "already_satisfied": 0,
        "post_id_mismatch": 0,
        "tombstone_exhausted": 0,
        "no_live_candidates": 0,
        "errors_exhausted": 0,
        "errors": 0,
    }
    requests_used = 0
    stopped: str | None = None
    extracted: list[dict[str, Any]] = []
    examples: list[dict[str, Any]] = []
    bounded_handles = max(0, max_handles)
    planned = eligible[:bounded_handles]
    for key, posts in planned:
        claim = claims[key]
        handle = str(claim["handle"])
        attempts = 0
        errored = False
        handle_done = False
        for post_id in posts[: max(1, posts_per_handle)]:
            if requests_used >= max_requests:
                stopped = "request budget reached"
                break
            attempts += 1
            remaining = max_requests - requests_used
            requests_used += 1
            sleep(minimum_interval_seconds)
            # The run row commits BEFORE the fetch: a crash mid-pass never
            # erases the ledger of completed network calls.  Runs group
            # per claimed handle (origin seed), so the ledger answers
            # "what was tried for this handle" directly.
            run_id = _begin_run(
                writer,
                "fetch_post",
                post_id,
                account_id=None,
                request_budget=max(1, remaining),
                origin_label="x-enrichment-postfirst",
                origin_seed=handle,
            )
            connection.commit()
            started = now()
            try:
                meta = client.fetch(post_id, attempts=remaining)
            except ProviderUnavailable as error:
                fetch_attempts, status_codes = _transport_report(client)
                requests_used += fetch_attempts - 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    post_id,
                    _tombstone_outcome(error.reason),
                    started,
                    error.raw,
                    post_id=post_id,
                    status="failed",
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
                connection.commit()
                continue
            except ProviderError as error:
                fetch_attempts, status_codes = _transport_report(client)
                requests_used += fetch_attempts - 1
                errored = True
                outcomes["errors"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    post_id,
                    "transient_provider",
                    started,
                    getattr(error, "raw", None),
                    post_id=post_id,
                    status="failed",
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
                connection.commit()
                continue
            fetch_attempts, status_codes = _transport_report(client)
            requests_used += fetch_attempts - 1
            if str(meta.post_id) != post_id:
                # The provider answered a different post than requested —
                # an anomaly, never an author recovery.
                errored = True
                outcomes["post_id_mismatch"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    post_id,
                    "malformed_response",
                    started,
                    meta.raw,
                    post_id=post_id,
                    status="failed",
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
                connection.commit()
                continue
            author = meta.account
            if author is None or not author.account_id:
                errored = True
                outcomes["errors"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    post_id,
                    "malformed_response",
                    started,
                    meta.raw,
                    post_id=post_id,
                    status="failed",
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
                connection.commit()
                continue
            record = _account_record(author, observed_at=now())
            if _profile_state_known(connection, record):
                outcomes["already_satisfied"] += 1
                _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    post_id,
                    "success",
                    started,
                    meta.raw,
                    post_id=post_id,
                    status="complete",
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
            else:
                raw_id = _ledger_fetch(
                    writer,
                    run_id,
                    "fetch_post",
                    post_id,
                    "success",
                    started,
                    meta.raw,
                    post_id=post_id,
                    status="complete",
                    record_count=1,
                    attempts=fetch_attempts,
                    attempt_status_codes=status_codes,
                )
                writer.upsert_account(record, raw_observation_id=raw_id)
                links = _profile_links(author)
                if links:
                    extracted.append(
                        {
                            "handle": handle,
                            "native_account_id": record.native_id,
                            "links": links,
                            "claiming_entities": sorted(claim["claiming_entities"]),
                        }
                    )
                if author.handle is None:
                    outcomes["recovered_without_handle"] += 1
                elif author.handle.casefold() == key:
                    outcomes["recovered_current_handle"] += 1
                else:
                    outcomes["recovered_renamed_handle"] += 1
            if len(examples) < 5:
                examples.append(
                    {
                        "claimed_handle": handle,
                        "author_handle": author.handle,
                        "native_account_id": record.native_id,
                    }
                )
            handle_done = True
            connection.commit()
            break
        if stopped is not None:
            break
        if not handle_done:
            if errored:
                outcomes["errors_exhausted"] += 1
            elif attempts == 0:
                outcomes["no_live_candidates"] += 1
            else:
                outcomes["tombstone_exhausted"] += 1
        connection.commit()
    if stopped is None and len(eligible) > bounded_handles:
        stopped = "handle bound reached"
    connection.commit()
    return {
        "channel": "post-first",
        "handles_total": len(joined),
        "eligible_handles": len(eligible),
        "planned_handles": len(planned),
        "skipped_live_handles": skipped_live,
        "exhausted_no_candidates": exhausted_no_candidates,
        "outcomes": outcomes,
        "extracted_links": extracted,
        "examples": examples,
        "requests_used": requests_used,
        "request_budget": max_requests,
        "remaining_handles": max(0, len(eligible) - bounded_handles),
        "stopped_reason": stopped,
        "refresh": refresh,
    }


def check_x_handle_existence(
    database: CatalogDatabase,
    probe: Callable[[str], tuple[int, dict[str, Any] | None]] | None = None,
    *,
    max_checks: int = 100,
    minimum_interval_seconds: float = 1.0,
    tombstone_cooldown_days: int = 7,
    refresh: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Second-source account-EXISTENCE checks for FxTwitter lookup misses
    (bead data-processing-fjf).

    The benchmark measured that the FxTwitter profile endpoint misses live
    profiles: 20 of 30 sampled "not-found" verdicts were live accounts.
    X's own first-party anonymous oEmbed endpoint
    (``publish.twitter.com/oembed?url=https://twitter.com/{handle}``)
    renders a timeline widget iff the handle's account exists — 404
    otherwise — so it is an honest existence oracle (it carries no ids,
    bio, or links: never a metadata source, and nothing here binds a
    reference or confirms a candidate).

    The population is ledger-derived: every distinct handle whose LATEST
    ``fetch_account`` probe ended unavailable — the standing tombstones,
    not just this session's — ordered deterministically.  A completed
    existence check is a durable answer, so recent checks are skipped
    (``refresh`` re-checks deliberately).  Each probe is one remote run
    under the ``x_enrichment`` origin with operation ``check_existence``:
    200 records ``success`` (live — a lookup miss, kept open for
    reciprocal evidence), 404 records ``unavailable`` (dead today — with
    the profile lookup's own not-found, a much stronger verdict), and a
    transport failure records ``transient_provider`` for an honest retry.
    """
    connection = caller_connection(database)
    writer = CatalogWriter(database)
    client: Any = None
    if probe is None:
        import httpx

        client = httpx.Client(
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                    " (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json",
            },
            follow_redirects=True,
        )

        def _probe(handle: str) -> tuple[int, dict[str, Any] | None]:
            try:
                response = client.get(
                    "https://publish.twitter.com/oembed",
                    params={"url": f"https://twitter.com/{handle}"},
                )
            except httpx.RequestError:
                return 0, None
            if response.status_code == 200:
                try:
                    return 200, response.json()
                except ValueError:
                    return 200, None
            return response.status_code, None

        probe = _probe

    population = [
        str(row["target"])
        for row in connection.execute(
            """SELECT rr.target
                 FROM remote_runs rr
                WHERE rr.operation = 'fetch_account'
                  AND rr.origin_kind = 'x_enrichment'
                  AND rr.status = 'failed'
                  AND rr.termination_outcome = 'unavailable'
                  AND rr.remote_run_id = (
                      SELECT MAX(rr2.remote_run_id) FROM remote_runs rr2
                       WHERE rr2.operation = 'fetch_account'
                         AND rr2.origin_kind = 'x_enrichment'
                         AND rr2.target COLLATE NOCASE = rr.target)
                ORDER BY rr.target COLLATE NOCASE"""
        )
    ]
    cutoff = _cooldown_cutoff(tombstone_cooldown_days)

    def _recently_checked(handle: str) -> bool:
        row = connection.execute(
            """SELECT 1
                 FROM remote_runs
                WHERE operation = 'check_existence'
                  AND origin_kind = 'x_enrichment'
                  AND status = 'complete'
                  AND target = ? COLLATE NOCASE
                  AND finished_at > ?
                LIMIT 1""",
            (handle, cutoff),
        ).fetchone()
        return row is not None

    eligible = [handle for handle in population if refresh or not _recently_checked(handle)]
    recently_checked = len(population) - len(eligible)
    bounded = max(0, max_checks)
    planned = eligible[:bounded]
    outcomes: dict[str, int] = {"live": 0, "not_found": 0, "transient": 0}
    results: list[dict[str, Any]] = []
    requests_used = 0
    stopped: str | None = None
    try:
        for handle in planned:
            if results and minimum_interval_seconds > 0:
                sleep(minimum_interval_seconds)
            run_id = _begin_run(
                writer,
                "check_existence",
                handle,
                account_id=None,
                request_budget=1,
                adapter_version=EXISTENCE_ADAPTER_VERSION,
                schema_version=EXISTENCE_SCHEMA_VERSION,
            )
            connection.commit()
            started = now()
            status_code, payload = probe(handle)
            requests_used += 1
            if status_code == 200:
                verdict, outcome, run_status = "live", "success", "complete"
            elif status_code == 404:
                verdict, outcome, run_status = "not_found", "unavailable", "complete"
            else:
                verdict, outcome, run_status = "transient", "transient_provider", "failed"
            _ledger_fetch(
                writer,
                run_id,
                "check_existence",
                handle,
                outcome,
                started,
                payload,
                status=run_status,
                attempts=1,
                attempt_status_codes=[status_code if status_code else None],
            )
            outcomes[verdict] += 1
            results.append({"handle": handle, "verdict": verdict, "http": status_code or None})
            connection.commit()
    finally:
        if client is not None:
            client.close()
    if stopped is None and len(eligible) > bounded:
        stopped = "check limit reached"
    connection.commit()
    return {
        "channel": "existence",
        "population": len(population),
        "eligible_targets": len(eligible),
        "planned_targets": len(planned),
        "recently_checked_skipped": recently_checked,
        "outcomes": outcomes,
        "results": results,
        "requests_used": requests_used,
        "remaining_targets": max(0, len(eligible) - len(planned)),
        "stopped_reason": stopped,
        "refresh": refresh,
    }


# ── shared ledger helpers ─────────────────────────────────────────────


def _begin_run(
    writer: CatalogWriter,
    operation: str,
    target: str,
    *,
    account_id: int | None,
    request_budget: int = 1,
    adapter_version: str = ADAPTER_VERSION,
    schema_version: str = SCHEMA_VERSION,
    origin_label: str = "x-enrichment",
    origin_seed: str | None = None,
) -> int:
    if account_id is not None:
        origin_reference = digest(origin_label, account_id)
    elif origin_seed is not None:
        # A pass whose unit is not the target (post-first runs target a
        # post id but group per claimed handle) seeds the origin digest
        # with its own grouping key.
        origin_reference = digest(origin_label, origin_seed.casefold())
    else:
        origin_reference = digest("x-enrichment-claim", target.casefold())
    return writer.begin_remote_run(
        RemoteRunRecord(
            platform="x",
            operation=operation,
            target=target,
            adapter_version=adapter_version,
            schema_version=schema_version,
            request_budget=max(1, request_budget),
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
    attempts: int = 1,
    attempt_status_codes: list[int | None] | None = None,
    raw_adapter_version: str = ADAPTER_VERSION,
    raw_schema_version: str = SCHEMA_VERSION,
) -> int | None:
    """Record one completed fetch — every HTTP attempt it consumed, the
    response's raw when the client held one, and the run's finish — in
    the caller's commit.

    The persistent ledger reflects the wire, not the logical fetch: a
    transport-retried fetch records one remote_requests row per attempt
    (earlier attempts carry their retry outcome — rate_limited or
    transient_provider — and only the final attempt links the raw
    payload), and the run's request_count is the real attempt count.
    Stubs without transport telemetry keep the single-row shape.  The
    payload's raw observation is returned for the caller's account
    write."""
    finished = now()
    codes = list(attempt_status_codes or [])
    attempt_total = max(1, attempts)
    if len(codes) < attempt_total:
        codes += [None] * (attempt_total - len(codes))
    request_id: int | None = None
    for number in range(1, attempt_total + 1):
        is_final = number == attempt_total
        request_id = writer.record_remote_request(
            RemoteRequestRecord(
                remote_run_id=run_id,
                attempt_number=number,
                request_identity=f"x:{operation}:{target}",
                operation=operation,
                target=target,
                outcome=outcome if is_final else _transport_retry_outcome(codes[number - 1]),
                status_code=codes[number - 1],
                request_started_at=started,
                response_observed_at=finished if is_final else None,
                request_finished_at=finished if is_final else None,
            )
        )
    final_request_id = request_id
    raw_id: int | None = None
    if payload:
        raw_id = _store_raw(
            writer,
            run_id,
            "post" if post_id is not None else "account",
            post_id,
            payload,
            request_id=final_request_id,
            adapter_version=raw_adapter_version,
            schema_version=raw_schema_version,
        )
    writer.finish_remote_run(
        run_id,
        status=status,
        outcome=outcome,
        request_count=attempt_total,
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
    adapter_version: str = ADAPTER_VERSION,
    schema_version: str = SCHEMA_VERSION,
) -> int:
    return writer.store_raw(
        RawRecord(
            payload=json.dumps(payload, ensure_ascii=False).encode(),
            media_type="application/json",
            object_kind=object_kind,
            native_id=native_id,
            observed_at=now(),
            source_schema=schema_version,
            platform="x",
            adapter_version=adapter_version,
            schema_version=schema_version,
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
