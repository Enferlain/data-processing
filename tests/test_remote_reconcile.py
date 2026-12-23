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
    assert payload["lookup_reconciled_count"] == 0
    assert calls == [{"stale_hours": 2.0}]
    # The default threshold is one hour: sync time budgets are minutes.
    assert DEFAULT_STALE_HOURS == 1.0


def test_stale_running_lookup_runs_flip_to_local_persistence(tmp_path: Path) -> None:
    from media_catalog.remote_sync.reconcile import reconcile_interrupted_lookup_runs

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        platform_id = int(
            connection.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
            ).fetchone()[0]
        )
        post_id = int(
            connection.execute(
                """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
                   VALUES (?, 'lookup-reconcile-1', ?, ?)""",
                (platform_id, OLD, OLD),
            ).lastrowid
        )
        stale_id = int(
            connection.execute(
                """INSERT INTO candidate_lookup_runs (
                       platform_id, strategy, strategy_version, adapter_version, schema_version,
                       seed_post_id, seed_revision, plan_digest, query_kind, material_digest,
                       private_query_json, status, request_limit, page_limit, result_limit,
                       time_limit_seconds, started_at
                   ) VALUES (
                       ?, 'verified_md5', 'lookup-v1', 'a', 's',
                       ?, 'rev', ?, 'verified_md5', ?, '{}', 'running', 3, 3, 100, 60, ?
                   )""",
                (platform_id, post_id, "a" * 64, "b" * 64, OLD),
            ).lastrowid
        )
        fresh_id = int(
            connection.execute(
                """INSERT INTO candidate_lookup_runs (
                       platform_id, strategy, strategy_version, adapter_version, schema_version,
                       seed_post_id, seed_revision, plan_digest, query_kind, material_digest,
                       private_query_json, status, request_limit, page_limit, result_limit,
                       time_limit_seconds, started_at
                   ) VALUES (
                       ?, 'verified_md5', 'lookup-v1', 'a', 's',
                       ?, 'rev', ?, 'verified_md5', ?, '{}', 'running', 3, 3, 100, 60, ?
                   )""",
                (platform_id, post_id, "c" * 64, "d" * 64, "2026-12-12T11:59:00Z"),
            ).lastrowid
        )
        connection.commit()

        report = reconcile_interrupted_lookup_runs(database, stale_hours=1.0, now_fn=lambda: NOW)
        assert report["lookup_reconciled_count"] == 1
        assert report["lookup_skipped_running_recent"] == 1
        assert report["lookup_reconciled"][0]["candidate_lookup_run_id"] == stale_id

        stale_row = connection.execute(
            """SELECT status, termination_outcome, diagnostic_summary, finished_at
                 FROM candidate_lookup_runs WHERE candidate_lookup_run_id = ?""",
            (stale_id,),
        ).fetchone()
        assert stale_row["status"] == "failed"
        assert stale_row["termination_outcome"] == "local_persistence"
        assert "interrupted locally" in stale_row["diagnostic_summary"]
        assert stale_row["finished_at"] == NOW

        fresh_row = connection.execute(
            "SELECT status FROM candidate_lookup_runs WHERE candidate_lookup_run_id = ?",
            (fresh_id,),
        ).fetchone()
        assert fresh_row["status"] == "running"

        again = reconcile_interrupted_lookup_runs(database, stale_hours=1.0, now_fn=lambda: NOW)
        assert again["lookup_reconciled_count"] == 0


def test_reconcile_rejects_non_positive_stale_hours_and_handles_utc_offset(
    tmp_path: Path,
) -> None:
    import pytest

    from media_catalog.remote_sync.reconcile import reconcile_interrupted_lookup_runs

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        with pytest.raises(ValueError, match="finite positive"):
            reconcile_interrupted_lookup_runs(database, stale_hours=-1.0, now_fn=lambda: NOW)
        with pytest.raises(ValueError, match="finite positive"):
            reconcile_interrupted_lookup_runs(database, stale_hours=0.0, now_fn=lambda: NOW)

        conn = database.connection
        pid = int(
            conn.execute(
                "SELECT platform_id FROM platforms WHERE platform_key = 'danbooru'"
            ).fetchone()[0]
        )
        post_id = int(
            conn.execute(
                """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
                   VALUES (?, 'lookup-offset', ?, ?)""",
                (pid, OLD, OLD),
            ).lastrowid
        )
        # Recent timestamp expressed with +00:00 (lexicographically < 'Z'!)
        recent_id = int(
            conn.execute(
                """INSERT INTO candidate_lookup_runs (
                       platform_id, strategy, strategy_version, adapter_version, schema_version,
                       seed_post_id, seed_revision, plan_digest, query_kind, material_digest,
                       private_query_json, status, request_limit, page_limit, result_limit,
                       time_limit_seconds, started_at
                   ) VALUES (
                       ?, 'verified_md5', 'lookup-v1', 'a', 's',
                       ?, 'rev', ?, 'verified_md5', ?, '{}', 'running', 3, 3, 100, 60,
                       '2026-12-12T11:55:00+00:00'
                   )""",
                (pid, post_id, "e" * 64, "f" * 64),
            ).lastrowid
        )
        conn.commit()
        report = reconcile_interrupted_lookup_runs(database, stale_hours=1.0, now_fn=lambda: NOW)
        assert report["lookup_reconciled_count"] == 0
        assert report["lookup_skipped_running_recent"] == 1
        assert (
            conn.execute(
                "SELECT status FROM candidate_lookup_runs WHERE candidate_lookup_run_id = ?",
                (recent_id,),
            ).fetchone()[0]
            == "running"
        )
