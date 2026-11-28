"""Operator-gated promotion of artist leads into retained entities (yaa).

``discovery_artist_leads`` records identifier-index hits as session-scoped
leads — "for operator inspection, later artist search" — and nothing ever
read them.  Promotion is that later step: for each un-promoted lead of one
provider, one bounded FETCH_ATTRIBUTION run (the ``catalog metadata
<provider>-artist`` path) persists the artist record as an ordinary
attribution entity.  The provenance chain is explicit end to end —
promotion row -> lead (session, matched URL, index snapshot revision) and ->
remote run (requests, adapter identity, budgets) -> raw observation ->
entity snapshot — and promotion is never planned by discovery; only an
operator invokes it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from media_catalog.adapters.contracts import AdapterOperation
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.support import caller_connection, inserted_id, platform_id
from media_catalog.remote_sync.service import MetadataSyncService, RemoteSyncOrigin

ORIGIN_KIND = "artist_lead_promotion"

_DEFAULT_MAX_REQUESTS = 10


def promote_artist_leads(
    database: CatalogDatabase,
    adapter: Any,
    *,
    provider: str,
    limits: Any,
    max_requests: int = _DEFAULT_MAX_REQUESTS,
    max_leads: int | None = None,
    minimum_interval_seconds: float = 1.0,
    clock: Callable[[], str] | None = None,
) -> dict[str, object]:
    """Promote one provider's recorded artist leads into retained entities.

    Bounded by a command-level request budget checked at lead boundaries;
    idempotent per lead (the association's UNIQUE) and per (provider, artist
    id) pair (skips name the prior promotion); failed promotions retry.
    """
    connection = caller_connection(database)
    if clock is None:
        service = MetadataSyncService(
            database, adapter, minimum_interval_seconds=minimum_interval_seconds
        )
    else:
        service = MetadataSyncService(
            database,
            adapter,
            minimum_interval_seconds=minimum_interval_seconds,
            clock=clock,
        )
    platform = platform_id(connection, adapter.instance_key)

    pending = connection.execute(
        """SELECT l.* FROM discovery_artist_leads l
            WHERE l.provider = ?
              AND NOT EXISTS (SELECT 1 FROM discovery_lead_promotions p
                               WHERE p.discovery_artist_lead_id =
                                     l.discovery_artist_lead_id
                                 AND p.status = 'promoted')
            ORDER BY l.discovery_artist_lead_id""",
        (provider,),
    ).fetchall()
    other_provider_pending = connection.execute(
        """SELECT COUNT(*) FROM discovery_artist_leads l
            WHERE l.provider != ?
              AND NOT EXISTS (SELECT 1 FROM discovery_lead_promotions p
                               WHERE p.discovery_artist_lead_id =
                                     l.discovery_artist_lead_id
                                 AND p.status = 'promoted')""",
        (provider,),
    ).fetchone()[0]

    results: list[dict[str, object]] = []
    counts = {"promoted": 0, "skipped": 0, "failed": 0}
    requests_used = 0
    stopped_reason: str | None = None
    promoted_pairs: dict[tuple[str, str], dict[str, object]] = _promoted_pairs(connection, provider)

    for lead in pending:
        if requests_used + 1 > max_requests:
            stopped_reason = "request budget reached"
            break
        if max_leads is not None and counts["promoted"] + counts["failed"] >= max_leads:
            stopped_reason = "lead limit reached"
            break
        pair = (str(lead["provider"]), str(lead["artist_native_id"]))
        if pair in promoted_pairs:
            results.append(
                {
                    "lead_id": int(lead["discovery_artist_lead_id"]),
                    "provider": str(lead["provider"]),
                    "artist_native_id": str(lead["artist_native_id"]),
                    "artist_name": str(lead["artist_name"]),
                    "status": "skipped",
                    "reason": "artist-already-promoted",
                    "prior_promotion": promoted_pairs[pair]["promotion_id"],
                    "attribution_entity_id": promoted_pairs[pair]["entity_id"],
                    "remote_run_id": None,
                    "requests": 0,
                }
            )
            counts["skipped"] += 1
            continue

        lead_id = int(lead["discovery_artist_lead_id"])
        outcome = _promote_one(
            service,
            connection,
            adapter,
            platform=platform,
            lead=lead,
            limits=limits,
        )
        requests_used += int(outcome["requests"])
        results.append(
            {
                "lead_id": lead_id,
                "provider": str(lead["provider"]),
                "artist_native_id": str(lead["artist_native_id"]),
                "artist_name": str(lead["artist_name"]),
                **outcome,
            }
        )
        if outcome["status"] == "promoted":
            counts["promoted"] += 1
            promoted_pairs[pair] = {
                "promotion_id": outcome["promotion_id"],
                "entity_id": outcome["attribution_entity_id"],
            }
        else:
            counts["failed"] += 1
        if outcome.get("budget_boundary") is not None:
            stopped_reason = f"request budget reached ({outcome['budget_boundary']})"
            break

    return {
        "provider": provider,
        "counts": {**counts, "pending_remaining": max(0, len(pending) - len(results))},
        "other_provider_pending": int(other_provider_pending),
        "requests_used": requests_used,
        "stopped_reason": stopped_reason,
        "results": results,
    }


def _promote_one(
    service: MetadataSyncService,
    connection: Any,
    adapter: Any,
    *,
    platform: int,
    lead: Any,
    limits: Any,
) -> dict[str, Any]:
    """One lead's promotion: a bounded FETCH_ATTRIBUTION run bound to the
    lead, then the association row updated with the outcome."""
    lead_id = int(lead["discovery_artist_lead_id"])
    reference = _origin_reference(lead)
    promotion_ids: list[int] = []

    def bind_run(writer: Any, remote_run_id: int, created_at: str) -> object:
        cursor = writer.connection.execute(
            """INSERT INTO discovery_lead_promotions
                   (discovery_artist_lead_id, remote_run_id, status, reason, promoted_at)
               VALUES (?, ?, 'failed', 'run-incomplete', ?)
               ON CONFLICT(discovery_artist_lead_id) DO UPDATE SET
                    remote_run_id = excluded.remote_run_id,
                    attribution_entity_id = NULL,
                    status = 'failed',
                    reason = 'run-incomplete',
                    promoted_at = excluded.promoted_at""",
            (lead_id, remote_run_id, created_at),
        )
        promotion_ids.append(inserted_id(cursor))
        return promotion_ids[0]

    def record_page(writer: Any, binding: object, retained_page: Any, write_result: Any) -> None:
        # The page writer persists the entity, snapshot, names, URLs, and
        # tag link; the association needs no per-page work.
        return None

    sync = service.synchronize(
        AdapterOperation.FETCH_ATTRIBUTION,
        str(lead["artist_native_id"]),
        limits=limits,
        origin=RemoteSyncOrigin(ORIGIN_KIND, reference, bind_run, record_page),
    )
    promotion_id = promotion_ids[0]
    run_id = int(sync.remote_run_id)
    if sync.status != "complete":
        return {
            "status": "failed",
            "reason": sync.diagnostic or f"run {sync.status}",
            "promotion_id": promotion_id,
            "remote_run_id": run_id,
            "attribution_entity_id": None,
            "requests": sync.request_count,
            "budget_boundary": sync.budget_boundary,
        }
    entity = connection.execute(
        """SELECT attribution_entity_id FROM attribution_entities
            WHERE platform_id = ? AND instance_host = '' AND provider_attribution_id = ?""",
        (platform, str(lead["artist_native_id"])),
    ).fetchone()
    if entity is None:
        return {
            "status": "failed",
            "reason": "fetch completed without a retained entity",
            "promotion_id": promotion_id,
            "remote_run_id": run_id,
            "attribution_entity_id": None,
            "requests": sync.request_count,
            "budget_boundary": None,
        }
    entity_id = int(entity[0])
    with service.database.transaction():
        connection.execute(
            """UPDATE discovery_lead_promotions
                  SET attribution_entity_id = ?, status = 'promoted', reason = NULL
                WHERE discovery_lead_promotion_id = ?""",
            (entity_id, promotion_id),
        )
    return {
        "status": "promoted",
        "reason": None,
        "promotion_id": promotion_id,
        "remote_run_id": run_id,
        "attribution_entity_id": entity_id,
        "requests": sync.request_count,
        "budget_boundary": None,
    }


def _promoted_pairs(connection: Any, provider: str) -> dict[tuple[str, str], dict[str, object]]:
    """(provider, artist id) pairs already holding a promoted entity."""
    pairs: dict[tuple[str, str], dict[str, object]] = {}
    for row in connection.execute(
        """SELECT l.provider, l.artist_native_id,
                  p.discovery_lead_promotion_id, p.attribution_entity_id
             FROM discovery_lead_promotions p
             JOIN discovery_artist_leads l USING (discovery_artist_lead_id)
            WHERE p.status = 'promoted' AND l.provider = ?""",
        (provider,),
    ):
        pairs[(str(row["provider"]), str(row["artist_native_id"]))] = {
            "promotion_id": int(row["discovery_lead_promotion_id"]),
            "entity_id": row["attribution_entity_id"],
        }
    return pairs


def _origin_reference(lead: Any) -> str:
    """The promotion run's 64-hex origin reference: a digest over the lead's
    identity tuple (lead id, provider, artist id, index snapshot revision)."""
    encoded = json.dumps(
        [
            int(lead["discovery_artist_lead_id"]),
            str(lead["provider"]),
            str(lead["artist_native_id"]),
            str(lead["snapshot_revision"]),
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
