"""Reconcile interrupted remote runs (operator findings D).

A remote run whose process died without recording a finish — a killed
sweep batch, a lock-collision crash — stays stuck in ``running`` forever:
no honest terminal state, and every status query miscounts it.  This is
ledger maintenance, not data repair: the reconciliation marks such runs
``failed`` with the outcome ``interrupted`` (a LOCAL interruption, never a
provider fault) and a diagnostic naming what happened.  Requests,
checkpoints, and raw observations are evidence of completed network calls
and stay exactly as recorded; nothing is deleted.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.support import caller_connection, now
from media_catalog.persistence.writer import CatalogWriter

#: Every sync run carries a time budget of at most a few minutes (the
#: x-enrichment passes use 60s, the metadata syncs 300s), so a run still
#: ``running`` after this many hours cannot be alive — only a process
#: crash or kill leaves that shape.
DEFAULT_STALE_HOURS = 1.0

_DIAGNOSTIC = (
    "reconciled: no finish was recorded — the process was interrupted"
    " locally (state older than {hours:g}h)"
)

_LOOKUP_DIAGNOSTIC = (
    "reconciled: no finish was recorded — the lookup process was interrupted"
    " locally (state older than {hours:g}h; requests={requests}, results={results})"
)


def _parse_utc(timestamp: str) -> datetime:
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _cutoff(now_iso: str, stale_hours: float) -> str:
    """The exclusive lower bound for 'recent': runs started after this
    moment may belong to a live process and are left untouched."""
    if not math.isfinite(stale_hours) or stale_hours <= 0:
        raise ValueError("stale_hours must be a finite positive number")
    moment = _parse_utc(now_iso) - timedelta(hours=stale_hours)
    return moment.isoformat().replace("+00:00", "Z")


def reconcile_interrupted_runs(
    database: CatalogDatabase,
    *,
    stale_hours: float = DEFAULT_STALE_HOURS,
    now_fn: Any = None,
) -> dict[str, Any]:
    """Mark stale ``running`` remote runs as ``failed``/``interrupted``.

    A run is stale when its ``started_at`` is older than ``stale_hours``
    (default 1h — every sync run's time budget is at most five minutes).
    Runs younger than the threshold are left untouched: they may belong
    to a live process.  Rows in any terminal state are never revisited.

    The diagnostic distinguishes reconciliation from provider faults so a
    status query never mistakes a local crash for a provider error.  The
    reconciliation is one atomic transaction: all stale rows flip, or
    none do.
    """
    finished_at = (now_fn or now)()
    cutoff = _cutoff(finished_at, stale_hours)
    connection = caller_connection(database)
    writer = CatalogWriter(database)
    stale: list[dict[str, Any]] = []
    fresh = 0
    for row in connection.execute(
        """SELECT remote_run_id, operation, target, started_at
             FROM remote_runs
            WHERE status = 'running'
            ORDER BY remote_run_id"""
    ):
        if str(row["started_at"]) >= cutoff:
            fresh += 1
            continue
        stale.append(
            {
                "remote_run_id": int(row["remote_run_id"]),
                "operation": str(row["operation"]),
                "target": str(row["target"]),
                "started_at": str(row["started_at"]),
            }
        )
    with database.transaction():
        for run in stale:
            current = connection.execute(
                """SELECT request_count, page_count, record_count
                     FROM remote_runs WHERE remote_run_id = ?""",
                (run["remote_run_id"],),
            ).fetchone()
            writer.finish_remote_run(
                run["remote_run_id"],
                status="failed",
                outcome="interrupted",
                request_count=int(current["request_count"]),
                page_count=int(current["page_count"]),
                record_count=int(current["record_count"]),
                finished_at=finished_at,
                diagnostic=_DIAGNOSTIC.format(hours=stale_hours),
            )
    return {
        "reconciled": stale,
        "reconciled_count": len(stale),
        "skipped_running_recent": fresh,
        "stale_hours": stale_hours,
        "cutoff": cutoff,
    }


def reconcile_interrupted_lookup_runs(
    database: CatalogDatabase,
    *,
    stale_hours: float = DEFAULT_STALE_HOURS,
    now_fn: Any = None,
) -> dict[str, Any]:
    """Mark stale ``running`` candidate lookup runs as ``failed``/``local_persistence``.

    The ``candidate_lookup_runs`` CHECK constraint admits ``local_persistence``
    (not ``interrupted``) for local non-provider failures; the diagnostic names
    the local interruption explicitly so operators never mistake it for a
    storage fault or provider error.  Recorded requests and results stay
    untouched.
    """
    finished_at = (now_fn or now)()
    cutoff = _cutoff(finished_at, stale_hours)
    cutoff_dt = _parse_utc(cutoff)
    connection = caller_connection(database)
    candidates: list[dict[str, Any]] = []
    fresh = 0
    for row in connection.execute(
        """SELECT candidate_lookup_run_id, strategy, started_at,
                  request_count, result_count
             FROM candidate_lookup_runs
            WHERE status = 'running'
            ORDER BY candidate_lookup_run_id"""
    ):
        if _parse_utc(str(row["started_at"])) >= cutoff_dt:
            fresh += 1
            continue
        candidates.append(
            {
                "candidate_lookup_run_id": int(row["candidate_lookup_run_id"]),
                "strategy": str(row["strategy"]),
                "started_at": str(row["started_at"]),
                "request_count": int(row["request_count"]),
                "result_count": int(row["result_count"]),
            }
        )
    reconciled: list[dict[str, Any]] = []
    with database.transaction():
        for run in candidates:
            diagnostic = _LOOKUP_DIAGNOSTIC.format(
                hours=stale_hours,
                requests=run["request_count"],
                results=run["result_count"],
            )
            cursor = connection.execute(
                """UPDATE candidate_lookup_runs
                      SET status = 'failed',
                          termination_outcome = 'local_persistence',
                          diagnostic_summary = ?,
                          finished_at = ?
                    WHERE candidate_lookup_run_id = ?
                      AND status = 'running'""",
                (diagnostic[:1000], finished_at, run["candidate_lookup_run_id"]),
            )
            if cursor.rowcount == 1:
                reconciled.append(run)
    return {
        "lookup_reconciled": reconciled,
        "lookup_reconciled_count": len(reconciled),
        "lookup_skipped_running_recent": fresh,
        "stale_hours": stale_hours,
        "cutoff": cutoff,
    }
