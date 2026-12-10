"""Pixiv profile acquisition for stable-id accounts (bead ``data-processing-ryw``).

The reciprocal completion for X profile-lookup misses: the x-identity
claims channel resolves claimed handles through FxTwitter, but that
endpoint misses some live profiles (the operator's M_tomoyohi case — probe
not-found while the profile is active). The same artist's PIXIV stable-id
claim pins the account identity exactly; fetching that profile yields the
provider-declared links (webpage, twitter, and other social destinations)
that metadata sync attaches through ``account_external_links`` — the
discovery scanner turns them into account-source link observations, so the
profile's own x link becomes evidence for the artist's x claim without any
manual discovery.

Bounded and operator-gated like every acquisition pass: one standard sync
run per not-yet-held profile (the full remote-run ledger, raw retention,
and page persistence come from ``MetadataSyncService``), a distinct-target
budget, first-claim order, prior-run skipping so repeated batches advance,
and an explicit refresh path. Nothing here binds a platform reference,
confirms a candidate, or manufactures evidence — the profile lands as an
ordinary today-observed account snapshot and its declared links; identity
stays reviewed.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from typing import Any

from media_catalog.adapters import AdapterOperation
from media_catalog.database import CatalogDatabase
from media_catalog.remote_sync.service import MetadataSyncService, SyncLimits

DEFAULT_MAX_ACCOUNTS = 100


def claimed_profile_targets(
    connection: sqlite3.Connection, *, include_held: bool = False
) -> list[dict[str, Any]]:
    """Pixiv stable-id account references whose profile the catalog does
    not hold yet, one row per distinct native id, first-reference order.
    (References dedupe per native identifier; several artist records
    citing the same account share one row.  ``include_held`` — the
    explicit refresh path — also returns accounts that already hold a
    snapshot, because refresh re-observes them deliberately.)"""
    held_clause = (
        ""
        if include_held
        else (
            """ AND (a.account_id IS NULL OR NOT EXISTS (
                       SELECT 1 FROM account_snapshots s
                        WHERE s.account_id = a.account_id))"""
        )
    )
    rows = connection.execute(
        f"""SELECT pr.native_identifier, MIN(pr.platform_reference_id) AS first_reference
             FROM platform_references pr
             LEFT JOIN accounts a
               ON a.platform_id = pr.platform_id
              AND a.native_account_id = pr.native_identifier
            WHERE pr.platform_id = (SELECT platform_id FROM platforms
                                    WHERE platform_key = 'pixiv')
              AND pr.object_kind = 'account'
              AND pr.identifier_kind = 'stable_id'{held_clause}
            GROUP BY pr.native_identifier
            ORDER BY first_reference"""
    ).fetchall()
    return [
        {
            "native_id": str(row["native_identifier"]),
            "first_reference": int(row["first_reference"]),
        }
        for row in rows
    ]


def _recently_probed(connection: sqlite3.Connection, native_id: str, adapter_version: str) -> bool:
    """Did a prior standard sync with THIS adapter dialect already fetch
    this profile to completion?  Each dialect (the authenticated app API,
    the anonymous web AJAX API) keeps an independent probe ledger — a
    completed app probe never satisfies the web channel and vice versa.
    Ordinary acquisition never re-fetches what a completed probe holds —
    explicit refresh is the only re-observation path.  A FAILED probe is
    not a skip: transport failures stay in the population for the next
    batch to retry honestly."""
    row = connection.execute(
        """SELECT 1
             FROM remote_runs rr
             JOIN platforms p ON p.platform_id = rr.platform_id
            WHERE p.platform_key = 'pixiv'
              AND rr.operation = 'fetch_account'
              AND rr.status = 'complete'
              AND rr.adapter_version = ?
              AND rr.target = ?
            LIMIT 1""",
        (adapter_version, native_id),
    ).fetchone()
    return row is not None


def sweep_pixiv_profiles(
    database: CatalogDatabase,
    adapter: Any,
    *,
    max_accounts: int = DEFAULT_MAX_ACCOUNTS,
    minimum_interval_seconds: float = 0.0,
    refresh: bool = False,
    observe_held: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Fetch the pixiv profiles of claimed stable-id accounts under a budget.

    One ``fetch_account`` sync run per target under a budget, through
    whichever adapter dialect the caller supplies: the authenticated app
    API (materializes profiles the catalog does not hold) or the anonymous
    web AJAX API (``observe_held=True``: re-observes held profiles to
    extract the external links the app dialect does not serve).  Batches
    are bounded, first-claim order, prior-completion skipping is keyed on
    the adapter's own version so the two dialects keep independent probe
    ledgers and repeated batches ADVANCE through the population, and one
    dead target never stops the batch.  ``refresh`` re-observes profiles
    a completed probe already holds, deliberately.
    """
    connection = database.connection
    adapter_version = str(getattr(adapter, "adapter_version", "") or "")
    population = claimed_profile_targets(connection, include_held=observe_held or refresh)
    eligible = [
        target
        for target in population
        if refresh or not _recently_probed(connection, target["native_id"], adapter_version)
    ]
    # Prior-probe skips, counted BEFORE this batch probes anything (a
    # completed probe that materialized its snapshot removes the target
    # from the population entirely — the advancing behavior — so this
    # counts the rare completed probe without a retained snapshot).
    probed_skipped = len(population) - len(eligible)
    bounded = max(0, max_accounts)
    planned = eligible[:bounded]
    service = MetadataSyncService(
        database, adapter, minimum_interval_seconds=minimum_interval_seconds
    )
    results: list[dict[str, Any]] = []
    outcomes: dict[str, int] = {"complete": 0, "failed": 0}
    requests_used = 0
    stopped: str | None = None
    for target in planned:
        if results and minimum_interval_seconds > 0:
            sleep(minimum_interval_seconds)
        native_id = target["native_id"]
        try:
            result = service.synchronize(
                AdapterOperation.FETCH_ACCOUNT,
                native_id,
                limits=SyncLimits(1, 1, 1, 60),
            )
        except Exception as error:  # per-target containment, batch continues
            outcomes["failed"] += 1
            requests_used += 1
            results.append(
                {
                    "native_id": native_id,
                    "outcome": "failed",
                    "error": f"{type(error).__name__}: {error}"[:200],
                }
            )
            continue
        payload: dict[str, Any] = dict(result.as_dict())
        outcome = str(payload.get("status", "complete"))
        requests = int(payload.get("request_count", 1))
        outcomes["complete" if outcome == "complete" else "failed"] += 1
        requests_used += requests
        results.append(
            {
                "native_id": native_id,
                "outcome": outcome,
                "requests": requests,
                "records": int(payload.get("record_count", 0)),
            }
        )
    if stopped is None and len(eligible) > bounded:
        stopped = "account limit reached"
    return {
        "channel": "pixiv-profiles",
        "dialect": adapter_version,
        "claimed_native_ids": len(population),
        "eligible_targets": len(eligible),
        "planned_targets": len(planned),
        "recently_probed_skipped": probed_skipped,
        "outcomes": outcomes,
        "results": results,
        "requests_used": requests_used,
        "remaining_targets": max(0, len(eligible) - len(planned)),
        "stopped_reason": stopped,
        "refresh": refresh,
    }
