"""Interrupted-run reconciliation (operator findings D): stale ``running``
remote runs flip to ``failed``/``interrupted`` with a diagnostic that names
the local interruption; fresh runs are left alone; terminal states are never
revisited; evidence rows (requests, raws) stay exactly as recorded."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.remote_sync.reconcile import (
    DEFAULT_STALE_HOURS,
    reconcile_interrupted_runs,
)

NOW = "2026-12-12T12:00:00Z"
OLD = "2026-12-11T00:00:00Z"


def _catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def _begin_run(connection: sqlite3.Connection, target: str, *, status: str, started_at: str) -> int:
    cursor = connection.execute(
        """INSERT INTO remote_runs (
               platform_id, operation, target, adapter_version, schema_version,
               status, request_budget, page_budget, record_budget,
               time_budget_seconds, request_count, page_count, record_count,
               started_at
           ) VALUES (
               (SELECT platform_id FROM platforms WHERE platform_key = 'x'),
               'list_account_posts', ?, 'a', 's', ?, 2, 2, 200, 300,
               1, 1, 50, ?
           )""",
        (target, status, started_at),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def test_stale_running_runs_flip_to_interrupted(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        stale_id = _begin_run(connection, "killed_batch", status="running", started_at=OLD)
        # Evidence of the interrupted network call stays untouched.
        connection.execute(
            """INSERT INTO remote_requests (
                   remote_run_id, attempt_number, request_identity, operation,
                   target, outcome, request_started_at, status_code
               ) VALUES (?, 1, 'x:list_account_posts:killed_batch:first',
                         'list_account_posts', 'killed_batch', 'success',
                         ?, 200)""",
            (stale_id, OLD),
        )
        connection.commit()

        report = reconcile_interrupted_runs(database, stale_hours=1.0, now_fn=lambda: NOW)

        assert report["reconciled_count"] == 1
        assert report["skipped_running_recent"] == 0
        assert report["reconciled"][0]["remote_run_id"] == stale_id
        row = connection.execute(
            """SELECT status, termination_outcome, diagnostic_summary
                 FROM remote_runs WHERE remote_run_id = ?""",
            (stale_id,),
        ).fetchone()
        assert row["status"] == "failed"
        assert row["termination_outcome"] == "interrupted"
        assert "interrupted locally" in row["diagnostic_summary"]
        # The request row is evidence: unchanged.
        request = connection.execute(
            "SELECT outcome, status_code FROM remote_requests WHERE remote_run_id = ?",
            (stale_id,),
        ).fetchone()
        assert (request["outcome"], request["status_code"]) == ("success", 200)

        # Idempotent: nothing left to reconcile on a second pass.
        again = reconcile_interrupted_runs(database, stale_hours=1.0, now_fn=lambda: NOW)
        assert again["reconciled_count"] == 0


def test_fresh_running_runs_are_left_alone(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        fresh_id = _begin_run(
            connection, "live_process", status="running", started_at="2026-12-12T11:59:00Z"
        )
        connection.commit()

        report = reconcile_interrupted_runs(database, stale_hours=1.0, now_fn=lambda: NOW)

        assert report["reconciled_count"] == 0
        assert report["skipped_running_recent"] == 1
        row = connection.execute(
            "SELECT status FROM remote_runs WHERE remote_run_id = ?", (fresh_id,)
        ).fetchone()
        assert row["status"] == "running"


def test_terminal_runs_are_never_revisited(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _begin_run(connection, "done_batch", status="complete", started_at=OLD)
        _begin_run(connection, "paused_batch", status="paused", started_at=OLD)
        _begin_run(connection, "failed_batch", status="failed", started_at=OLD)
        connection.commit()

        report = reconcile_interrupted_runs(database, stale_hours=1.0, now_fn=lambda: NOW)

        assert report["reconciled_count"] == 0
        assert report["skipped_running_recent"] == 0
        statuses = {
            str(row["target"]): str(row["status"])
            for row in connection.execute(
                "SELECT target, status FROM remote_runs WHERE status != 'running'"
            )
        }
        assert statuses == {
            "done_batch": "complete",
            "paused_batch": "paused",
            "failed_batch": "failed",
        }


def test_reconcile_cli_dispatch(tmp_path: Path, capsys, monkeypatch) -> None:
    """`catalog remote-reconcile` wires the staleness threshold to the pass."""
    import media_catalog.remote_sync.reconcile as reconcile_module
    from media_catalog.cli import main

    calls: list[dict[str, Any]] = []

    def fake_reconcile(_database: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"reconciled_count": 0}

    monkeypatch.setattr(reconcile_module, "reconcile_interrupted_runs", fake_reconcile)
    catalog = _catalog(tmp_path)
    main(["remote-reconcile", str(catalog), "--stale-hours", "2", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["reconciled_count"] == 0
    assert calls == [{"stale_hours": 2.0}]
    # The default threshold is one hour: sync time budgets are minutes.
    assert DEFAULT_STALE_HOURS == 1.0
