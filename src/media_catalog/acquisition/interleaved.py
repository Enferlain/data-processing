"""Interleaved refresh-and-download for signed-URL channels.

Sankaku's media URLs are per-request signed, and the tokens die within
roughly 25-40 minutes of issuance regardless of their ``e=``/``expires=``
parameters (measured live; plan doc section 11).  Batched refresh-then-
download therefore fails wholesale, while interleaved per-item refresh ->
download verified 494/500 files in the content pilot.

This module is that working shape as a supported operation: for one
platform's posts with unverified image occurrences, refresh each post's
metadata through the standard sync service and IMMEDIATELY plan and execute
acquisition for one unverified occurrence of that post, before the next
post's refresh.  Posts already fully verified are skipped without spending a
refresh request (repeated invocations advance); one dead item never stops
the batch; item, byte, and time budgets stop the operation between items.
The summary reports distinct newly verified works (MD5 values newly
file-verified by this operation) alongside occurrence counts — mirrors hold
the same work, so the yield is works, not bytes.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from typing import Any, Protocol

from media_catalog.acquisition import AcquisitionSelection, plan_acquisition
from media_catalog.acquisition.service import AcquisitionService
from media_catalog.adapters import AdapterOperation
from media_catalog.records import AcquisitionLimits
from media_catalog.remote_sync import SyncLimits

#: One post's refresh: two requests, one page, forty records, thirty seconds
#: (the budgets the content pilot used per item).
REFRESH_LIMITS = SyncLimits(2, 1, 40, 30)

#: One item's download: the per-item ceiling, two attempts, ninety seconds,
#: four redirects, no quarantine bytes (a failed item is contained, not
#: retained for retry inside this operation).
_ITEM_MAX_BYTES = 128 * 1024 * 1024
_ITEM_SECONDS = 90
_ITEM_ATTEMPTS = 2
_ITEM_REDIRECTS = 4
_UNVERIFIED_OCCURRENCE = """SELECT mo.media_occurrence_id
  FROM media_occurrences mo
 WHERE mo.post_id = ?
   AND mo.remote_url IS NOT NULL
   AND mo.media_type LIKE 'image%'
   AND NOT EXISTS (SELECT 1 FROM occurrence_assets oa
                    JOIN assets a ON a.asset_id = oa.asset_id
                   WHERE oa.media_occurrence_id = mo.media_occurrence_id)
 ORDER BY mo.media_occurrence_id
 LIMIT 1"""


class MetadataRefresher(Protocol):
    """The refresh surface the operation needs: one bounded FETCH_POST run
    per post through the platform's standard sync service."""

    def synchronize(
        self,
        operation: AdapterOperation,
        target: str,
        *,
        limits: SyncLimits,
    ) -> Any: ...


def acquire_fresh(
    database: Any,
    sync: MetadataRefresher,
    downloader: AcquisitionService,
    platform: str,
    *,
    max_items: int,
    max_total_bytes: int,
    max_seconds: int,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Interleave per-post refresh with immediate download for one platform.

    ``sync`` and ``downloader`` are supplied by the caller (the CLI wires the
    platform's adapter factory through ``adapter_construction`` so pacing
    floors and credentials never drift from the metadata commands).
    """

    if max_items <= 0:
        raise ValueError("max items must be positive")
    if max_total_bytes <= 0:
        raise ValueError("max total bytes must be positive")
    if max_seconds <= 0:
        raise ValueError("max seconds must be positive")

    connection = database.connection
    results: dict[str, Any] = {
        "platform": platform,
        "attempted": 0,
        "downloaded": 0,
        "failed": 0,
        "skipped": 0,
        "received_bytes": 0,
        "stopped_reason": "items",
        "downloaded_occurrence_ids": [],
        "failure_examples": [],
    }
    known_md5s = _verified_md5s(connection)
    deadline = monotonic() + max_seconds
    bytes_remaining = max_total_bytes

    # Materialized, not a live cursor: the sync service and downloader
    # write through this connection inside the loop.
    posts = connection.execute(
        """SELECT p.post_id, p.native_post_id
             FROM posts p
             JOIN platforms pl ON pl.platform_id = p.platform_id
            WHERE pl.platform_key = ?
              AND EXISTS (SELECT 1 FROM media_occurrences mo
                            WHERE mo.post_id = p.post_id
                              AND mo.remote_url IS NOT NULL
                              AND mo.media_type LIKE 'image%'
                              AND NOT EXISTS (
                                    SELECT 1 FROM occurrence_assets oa
                                     JOIN assets a ON a.asset_id = oa.asset_id
                                    WHERE oa.media_occurrence_id = mo.media_occurrence_id))
            ORDER BY p.post_id""",
        (platform,),
    ).fetchall()
    for post_row in posts:
        if results["attempted"] >= max_items:
            break
        if results["received_bytes"] >= max_total_bytes:
            results["stopped_reason"] = "bytes"
            break
        if monotonic() >= deadline:
            results["stopped_reason"] = "time"
            break

        post_id = int(post_row["post_id"])
        # Prior-completion skip: a post completed between selection and
        # processing is skipped without spending a refresh request.
        if connection.execute(_UNVERIFIED_OCCURRENCE, (post_id,)).fetchone() is None:
            results["skipped"] += 1
            continue

        results["attempted"] += 1
        native_post_id = str(post_row["native_post_id"])
        try:
            refreshed = sync.synchronize(
                AdapterOperation.FETCH_POST, native_post_id, limits=REFRESH_LIMITS
            )
            if refreshed.status != "complete":
                results["failed"] += 1
                continue
            occurrence = connection.execute(_UNVERIFIED_OCCURRENCE, (post_id,)).fetchone()
            if occurrence is None:
                results["skipped"] += 1
                continue
            occurrence_id = int(occurrence["media_occurrence_id"])

            preview = plan_acquisition(database, [AcquisitionSelection(occurrence_id)], max_items=1)
            summary = downloader.execute(
                preview,
                AcquisitionLimits(
                    max_items=1,
                    max_item_bytes=_ITEM_MAX_BYTES,
                    max_total_bytes=bytes_remaining,
                    max_attempts_per_item=_ITEM_ATTEMPTS,
                    max_seconds=_ITEM_SECONDS,
                    max_redirects=_ITEM_REDIRECTS,
                    max_quarantine_bytes=0,
                ),
            )
            payload = summary.as_dict()
            received = min(int(payload.get("received_bytes") or 0), bytes_remaining)
            bytes_remaining -= received
            results["received_bytes"] += received
            if (payload.get("counts") or {}).get("downloaded"):
                results["downloaded"] += 1
                results["downloaded_occurrence_ids"].append(occurrence_id)
            else:
                results["failed"] += 1
        except Exception as error:  # one dead item never stops the batch
            # The item's own ledgers (remote run, acquisition run) already
            # record the failure where they can; the batch contract continues.
            results["failed"] += 1
            if len(results["failure_examples"]) < 8:
                results["failure_examples"].append(
                    {"native_post_id": native_post_id, "error": str(error)[:200]}
                )

    results["distinct_new_works"] = _distinct_new_works(
        connection, results["downloaded_occurrence_ids"], known_md5s
    )
    del results["downloaded_occurrence_ids"]
    return results


def _verified_md5s(connection: sqlite3.Connection) -> set[str]:
    """Every MD5 already file-verified through any occurrence link."""
    return {
        str(row[0])
        for row in connection.execute(
            """SELECT DISTINCT a.verified_md5
                 FROM assets a
                 JOIN occurrence_assets oa ON oa.asset_id = a.asset_id
                WHERE a.verified_md5 IS NOT NULL"""
        )
    }


def _distinct_new_works(
    connection: sqlite3.Connection, occurrence_ids: list[int], known_md5s: set[str]
) -> int:
    """Distinct MD5 values this operation newly file-verified.

    A mirror of an already-verified work does not inflate the count: the
    yield is works, not bytes or files.
    """

    if not occurrence_ids:
        return 0
    placeholders = ",".join("?" * len(occurrence_ids))
    verified = {
        str(row[0])
        for row in connection.execute(
            f"""SELECT DISTINCT a.verified_md5
                  FROM assets a
                  JOIN occurrence_assets oa ON oa.asset_id = a.asset_id
                 WHERE a.verified_md5 IS NOT NULL
                   AND oa.media_occurrence_id IN ({placeholders})""",
            occurrence_ids,
        )
    }
    return len(verified - known_md5s)
