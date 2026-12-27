"""Pool evidence: bounded single-pool fetch (danbooru family) and offline
pool backfill from retained e621-family post raws.

One pool by native id through the provider's pool endpoint, under the
standard run contract: declared budgets, a recorded remote request, a
retained raw report, and a typed outcome.  The provider-declared member
order lands as one digest-deduplicated pool observation with ordered
member observations -- ordering-bearing work-grouping evidence only; no
work, relationship, or grouping conclusion is created here.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from media_catalog.adapters import AdapterOperation, AdapterRequest, ResponseEnvelope
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.metadata import post_pool_observation_digest
from media_catalog.persistence.support import platform_id
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    PoolObservationRecord,
    PostPoolObservationRecord,
    RawRecord,
    RemoteRequestRecord,
    RemoteRunRecord,
    validate_remote_outcome,
)
from media_catalog.remote_sync.service import _response_outcome

POOL_SCHEMA_VERSION = "danbooru-pools-v1"


def fetch_pool(
    database: CatalogDatabase,
    adapter: Any,
    pool_id: int,
    *,
    clock: Any,
    time_budget_seconds: int = 60,
) -> dict[str, Any]:
    """Fetch one pool by id and record its ordered membership observation.

    The run contract follows the metadata sync service shape: the run row
    commits before the fetch (the attempt is auditable even when the
    transport raises), the fetch happens outside any transaction, and the
    request, raw report, observation, and finish commit together -- no
    outside reader ever sees a half-finished pool run.
    """

    if pool_id <= 0:
        raise ValueError("pool id must be positive")
    now = str(clock())
    writer = CatalogWriter(database)
    with database.transaction():
        run_id = writer.begin_remote_run(
            RemoteRunRecord(
                platform=adapter.instance_key,
                operation=AdapterOperation.FETCH_POOL.value,
                target=str(pool_id),
                adapter_version=str(adapter.adapter_version),
                schema_version=POOL_SCHEMA_VERSION,
                request_budget=1,
                page_budget=1,
                record_budget=1,
                time_budget_seconds=time_budget_seconds,
                started_at=now,
            )
        )
    try:
        response: ResponseEnvelope = adapter.fetch(
            AdapterRequest(operation=AdapterOperation.FETCH_POOL, target=str(pool_id))
        )
    except BaseException:
        with database.transaction():
            writer.finish_remote_run(
                run_id,
                status="failed",
                outcome="local_persistence",
                request_count=0,
                page_count=0,
                record_count=0,
                finished_at=str(clock()),
                diagnostic="adapter fetch raised",
            )
        raise
    outcome = _response_outcome(response.status_code)
    record_count = 0
    pool_result: dict[str, Any] | None = None
    if outcome.value == "success":
        document = _parse_pool(response.payload, pool_id)
        outcome_name = "malformed_response" if document is None else "success"
    else:
        document = None
        outcome_name = outcome.value
    validate_remote_outcome(outcome_name)
    media_type = response.headers.get("content-type", "application/json").split(";", 1)[0]
    with database.transaction():
        request_id = writer.record_remote_request(
            RemoteRequestRecord(
                remote_run_id=run_id,
                attempt_number=1,
                request_identity=response.request_identity,
                operation=AdapterOperation.FETCH_POOL.value,
                target=str(pool_id),
                outcome=outcome_name,
                request_started_at=response.observed_at,
                status_code=response.status_code,
                response_adapter_version=response.adapter_version,
                response_schema_version=response.schema_version,
                object_kind="pool",
                native_id=str(pool_id),
                media_type=media_type,
                response_size=len(response.payload),
                response_observed_at=response.observed_at,
                request_finished_at=response.observed_at,
                transport_key=response.transport_key,
                transport_version=response.transport_version,
            )
        )
        # Every 2xx response retains its raw report, malformed or not; the
        # observation exists only when the document parses.
        raw_observation_id = writer.store_raw(
            RawRecord(
                payload=response.payload,
                media_type=media_type,
                object_kind="pool",
                native_id=str(pool_id),
                observed_at=response.observed_at,
                platform=adapter.instance_key,
                adapter_version=response.adapter_version,
                schema_version=POOL_SCHEMA_VERSION,
                transport_key=response.transport_key,
                transport_version=response.transport_version,
                status=str(response.status_code),
            ),
            remote_run_id=run_id,
            remote_request_id=request_id,
        )
        if document is not None:
            result = writer.record_pool_observation(
                PoolObservationRecord(
                    platform=adapter.instance_key,
                    pool_native_id=document["pool_native_id"],
                    post_native_ids=document["post_native_ids"],
                    observed_at=response.observed_at,
                ),
                raw_observation_id=raw_observation_id,
            )
            record_count = 1
            pool_result = {
                "pool_observation_id": result.id,
                "outcome_kind": result.outcome,
                "members": len(document["post_native_ids"]),
            }
        writer.finish_remote_run(
            run_id,
            status="complete" if outcome_name == "success" else "failed",
            outcome=outcome_name,
            request_count=1,
            page_count=1,
            record_count=record_count,
            finished_at=str(clock()),
        )
    return {
        "remote_run_id": run_id,
        "pool_id": pool_id,
        "outcome": outcome_name,
        "pool_observation": pool_result,
    }


def _parse_pool(payload: bytes, pool_id: int) -> dict[str, Any] | None:
    """Return the pool identity and ordered members, or None when malformed."""

    try:
        document = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(document, dict):
        return None
    native_id = document.get("id")
    post_ids = document.get("post_ids")
    if isinstance(native_id, bool) or not isinstance(native_id, int) or native_id <= 0:
        return None
    if not isinstance(post_ids, list):
        return None
    members: list[str] = []
    for member in post_ids:
        if isinstance(member, bool) or not isinstance(member, int) or member <= 0:
            return None
        members.append(str(member))
    if native_id != pool_id:
        return None
    return {"pool_native_id": str(native_id), "post_native_ids": tuple(members)}


# ---------------------------------------------------------------------------
# Offline pool backfill from retained e621-family post raws
# ---------------------------------------------------------------------------

_MAX_BACKFILL_BATCH = 10_000

# Retained post raws of the e621 family whose bytes mention ``pools``. The
# text filter is only a cheap prefilter; every payload is parsed and
# validated before anything is written.
_BACKFILL_SQL = """
    SELECT ro.raw_observation_id, ro.observed_at, rp.payload
      FROM raw_observations ro
      JOIN raw_payloads rp ON rp.raw_payload_id = ro.raw_payload_id
     WHERE ro.platform_id = ?
       AND ro.object_kind = 'post'
       AND instr(CAST(rp.payload AS TEXT), '"pools"') > 0
     ORDER BY ro.raw_observation_id
"""

_EXISTS_SQL = """SELECT 1 FROM post_pool_observations
                  WHERE post_id = ? AND pool_native_id = ? AND observation_digest = ?"""


def backfill_post_pools(
    database: CatalogDatabase, *, platform: str = "e621", limit: int = 100, dry_run: bool = False
) -> dict[str, int | bool]:
    """Mine ``pools`` from retained e621-family post raws into pool observations.

    Walks the platform's retained post raws in observation order and records
    one ``post_pool_observations`` row per pool id a payload declares, with
    the same provenance the page writer gives a live response: the raw
    observation's own ``observed_at`` and ``raw_observation_id``. Nothing is
    fetched and no run is recorded.

    Malformed payloads, ``pools`` values failing the adapter's shape rule,
    and posts no longer retained are skipped and counted, never raised. The
    walk is idempotent: an observation already present under the same
    post/pool/time digest is reported as existing, so a rerun inserts 0.

    ``limit`` bounds the number of raws that insert at least one row; raws
    that only skip or hit existing rows do not consume it. ``dry_run`` reads
    only and reports the same counts the write would produce, because both
    modes decide inserts by the stored digest rather than by write results.
    """
    if not 0 < limit <= _MAX_BACKFILL_BATCH:
        raise ValueError(f"pool backfill limit must be between 1 and {_MAX_BACKFILL_BATCH}")
    if dry_run:
        return _walk_post_pools(database, platform, limit, dry_run=True)
    with database.transaction():
        return _walk_post_pools(database, platform, limit, dry_run=False)


def _walk_post_pools(
    database: CatalogDatabase, platform: str, limit: int, *, dry_run: bool
) -> dict[str, int | bool]:
    connection = database.connection
    writer = None if dry_run else CatalogWriter(database)
    counts: dict[str, int | bool] = {
        "raws_scanned": 0,
        "raws_mined": 0,
        "observations_inserted": 0,
        "observations_existing": 0,
        "payloads_malformed": 0,
        "pools_malformed": 0,
        "pools_empty": 0,
        "posts_unretained": 0,
        "limit_reached": False,
        "dry_run": dry_run,
    }
    platform_row = platform_id(connection, platform)
    rows = connection.execute(_BACKFILL_SQL, (platform_row,))
    for row in rows:
        counts["raws_scanned"] = int(counts["raws_scanned"]) + 1
        inserted_here = _mine_post_pools(
            connection, writer, row, platform_row, counts, dry_run=dry_run
        )
        if inserted_here:
            counts["raws_mined"] = int(counts["raws_mined"]) + 1
            if counts["raws_mined"] == limit:
                counts["limit_reached"] = True
                break
    return counts


def _mine_post_pools(
    connection: Any,
    writer: CatalogWriter | None,
    row: sqlite3.Row,
    platform_row: int,
    counts: dict[str, int | bool],
    *,
    dry_run: bool,
) -> bool:
    try:
        body = json.loads(bytes(row["payload"]))
    except (UnicodeDecodeError, json.JSONDecodeError):
        counts["payloads_malformed"] = int(counts["payloads_malformed"]) + 1
        return False
    posts = _post_bodies(body)
    if posts is None:
        counts["payloads_malformed"] = int(counts["payloads_malformed"]) + 1
        return False
    raw_id = int(row["raw_observation_id"])
    observed_at = str(row["observed_at"])
    inserted = False
    for data in posts:
        pools = data.get("pools")
        if not isinstance(pools, list):
            continue
        if not pools:
            counts["pools_empty"] = int(counts["pools_empty"]) + 1
            continue
        if any(not isinstance(pool, int) or isinstance(pool, bool) or pool < 1 for pool in pools):
            counts["pools_malformed"] = int(counts["pools_malformed"]) + 1
            continue
        post_id = connection.execute(
            "SELECT post_id FROM posts WHERE platform_id = ? AND native_post_id = ?",
            (platform_row, str(data["id"])),
        ).fetchone()
        if post_id is None:
            counts["posts_unretained"] = int(counts["posts_unretained"]) + 1
            continue
        for pool_id in dict.fromkeys(pools):
            observation = PostPoolObservationRecord(str(pool_id), observed_at)
            # The writer's own observation identity decides both modes, so a
            # dry run reports exactly the rows the write would insert.
            digest = post_pool_observation_digest(observation)
            exists = (
                connection.execute(
                    _EXISTS_SQL, (post_id[0], observation.pool_native_id, digest)
                ).fetchone()
                is not None
            )
            if exists:
                counts["observations_existing"] = int(counts["observations_existing"]) + 1
                continue
            if writer is not None:
                writer.record_post_pool(int(post_id[0]), observation, raw_observation_id=raw_id)
            counts["observations_inserted"] = int(counts["observations_inserted"]) + 1
            inserted = True
    return inserted


def _post_bodies(body: object) -> list[dict[str, Any]] | None:
    """Post objects a retained e621-family post payload carries, or None."""
    if isinstance(body, dict):
        if set(body) == {"post"} and isinstance(body["post"], dict):
            body = [body["post"]]
        elif "id" in body:
            body = [body]
        else:
            return None
    if not isinstance(body, list) or not all(isinstance(entry, dict) for entry in body):
        return None
    for entry in body:
        identifier = entry.get("id")
        if not isinstance(identifier, int) or isinstance(identifier, bool) or identifier < 1:
            return None
    return body
