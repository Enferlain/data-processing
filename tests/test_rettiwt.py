"""Rettiwt guest-mode second source (bead data-processing-53v, operator
findings A2): silent guest failures are NEVER tombstones; a resolved user
materializes through the claims machinery under the rettiwt transport
identity; and the recently-tombstoned population (one source's miss) is
exactly what the second source is allowed to probe."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_x_enrichment import _catalog, _no_sleep, _seed_claim

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.support import digest
from media_catalog.remote_sync.rettiwt import (
    RETTIWT_ADAPTER_VERSION,
    RETTIWT_SCHEMA_VERSION,
    RettiwtGuestClient,
)
from media_catalog.remote_sync.x_enrichment import resolve_x_profile_claims
from x_likes.provider import ProviderError

M_TOMOYOHI = {
    "createdAt": "2009-12-14T13:22:25.000Z",
    "description": "フリーイラストレーターです",
    "followersCount": 73811,
    "followingsCount": 654,
    "fullName": "トモヨヒ",
    "id": "96759835",
    "isVerified": False,
    "location": "somewhere",
    "profileBanner": "https://pbs.twimg.com/profile_banners/96759835/1",
    "profileImage": "https://pbs.twimg.com/profile_images/1/x_normal.jpg",
    "statusesCount": 25456,
    "userName": "M_tomoyohi",
}


def _days_ago(days: float) -> str:
    """An ISO timestamp inside the claims cooldown window (the passes
    compute 'recent' against the real clock)."""
    moment = datetime.now(UTC) - timedelta(days=days)
    return moment.isoformat().replace("+00:00", "Z")


def test_rettiwt_success_normalizes_the_measured_shape() -> None:
    client = RettiwtGuestClient(runner=lambda command: json.dumps(M_TOMOYOHI))
    profile = client.fetch_profile("M_tomoyohi")

    assert profile.account_id == "96759835"
    assert profile.handle == "M_tomoyohi"
    assert profile.display_name == "トモヨヒ"
    assert profile.followers == 73811
    assert profile.verified is False
    assert profile.raw == M_TOMOYOHI
    # One subprocess attempt, honestly reported to the ledger.
    assert client.last_request_attempts == 1
    assert client.last_status_codes == [200]


def test_rettiwt_silent_undefined_is_retryable_never_a_tombstone() -> None:
    """The benchmark's failure shape: the CLI prints ``undefined`` for
    some LIVE handles.  A silent failure shares nothing with a not-found
    verdict — it must raise the retryable error class, never
    ProviderUnavailable, or the pass would tombstone a live handle."""
    client = RettiwtGuestClient(runner=lambda command: "undefined")
    with pytest.raises(ProviderError) as raised:
        client.fetch_profile("some_live_handle")
    assert type(raised.value) is ProviderError

    # A non-JSON failure and a missing-id payload are equally retryable.
    with pytest.raises(ProviderError):
        RettiwtGuestClient(runner=lambda command: "").fetch_profile("x")
    with pytest.raises(ProviderError):
        RettiwtGuestClient(runner=lambda command: json.dumps({"userName": "noid"})).fetch_profile(
            "x"
        )


def test_rettiwt_subprocess_failure_maps_to_retryable() -> None:
    def failing_runner(command: list[str]) -> str:
        raise subprocess.CalledProcessError(1, command, stderr="guest refused")

    with pytest.raises(ProviderError):
        RettiwtGuestClient(runner=failing_runner).fetch_profile("x")


def test_rettiwt_claims_probe_the_tombstoned_population_with_own_identity(
    tmp_path: Path,
) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/missed_by_fxtwitter", entity_id=1)
        connection.commit()
        # The FxTwitter profile probe recently tombstoned this handle —
        # the exact live_lookup_miss shape the second source exists for.
        connection.execute(
            """INSERT INTO remote_runs (
                   platform_id, operation, target, adapter_version, schema_version,
                   origin_kind, origin_reference, status, termination_outcome, request_budget,
                   page_budget, record_budget, time_budget_seconds,
                   started_at, finished_at
               ) VALUES (
                   (SELECT platform_id FROM platforms WHERE platform_key = 'x'),
                   'fetch_account', 'missed_by_fxtwitter', 'fxtwitter-client-v1',
                   'fxtwitter-v2', 'x_enrichment', ?, 'failed', 'unavailable',
                   1, 1, 1, 60,
                   ?, ?
               )""",
            (
                digest("x-enrichment-claim", "missed_by_fxtwitter"),
                _days_ago(1),
                _days_ago(1),
            ),
        )
        connection.commit()

        client = RettiwtGuestClient(
            runner=lambda command: json.dumps(
                {**M_TOMOYOHI, "id": "123", "userName": "missed_by_fxtwitter"}
            )
        )
        report = resolve_x_profile_claims(
            database,
            client,
            max_claims=10,
            skip_recent_tombstones=False,
            adapter_version=RETTIWT_ADAPTER_VERSION,
            schema_version=RETTIWT_SCHEMA_VERSION,
            sleep=_no_sleep,
        )

        # The recently-tombstoned handle was eligible for the second source.
        assert report["outcomes"]["resolved"] == 1
        assert report["outcomes"]["skipped_recent_tombstones"] == 0
        # The account materialized under the recovered stable id.
        row = connection.execute(
            "SELECT a.native_account_id FROM accounts a"
            " JOIN platforms p ON p.platform_id = a.platform_id"
            " WHERE p.platform_key = 'x'"
        ).fetchone()
        assert row["native_account_id"] == "123"
        # Run, request, and raw rows all carry the rettiwt transport
        # identity — provenance distinguishes the second source from the
        # FxTwitter probes it supplements.
        run = connection.execute(
            "SELECT adapter_version, schema_version FROM remote_runs WHERE status = 'complete'"
        ).fetchone()
        assert (run["adapter_version"], run["schema_version"]) == (
            RETTIWT_ADAPTER_VERSION,
            RETTIWT_SCHEMA_VERSION,
        )
        raw = connection.execute(
            "SELECT adapter_version, schema_version FROM raw_observations"
        ).fetchone()
        assert (raw["adapter_version"], raw["schema_version"]) == (
            RETTIWT_ADAPTER_VERSION,
            RETTIWT_SCHEMA_VERSION,
        )
        # Nothing bound.
        assert connection.execute("SELECT COUNT(*) FROM platform_references").fetchone()[0] == 0

        # Ordinary claims (first source) still skip the tombstoned handle:
        # the disabled skip is the second source's explicit contract.
        first_source = resolve_x_profile_claims(
            database,
            client,
            max_claims=10,
            sleep=_no_sleep,
        )
        assert first_source["outcomes"]["skipped_recent_tombstones"] == 1


def test_rettiwt_cli_dispatch(monkeypatch, tmp_path: Path, capsys) -> None:
    """`catalog x-enrich claims --source rettiwt` wires the transport,
    its identity, and the tombstoned-population mandate."""
    import media_catalog.remote_sync.x_enrichment as service_module
    from media_catalog.cli import main

    calls: list[dict[str, Any]] = []

    def fake_claims(_database, _client, **kwargs):
        calls.append(kwargs)
        return {"channel": "claims"}

    monkeypatch.setattr(service_module, "resolve_x_profile_claims", fake_claims)
    catalog = _catalog(tmp_path)
    main(
        [
            "x-enrich",
            "claims",
            str(catalog),
            "--source",
            "rettiwt",
            "--max-claims",
            "10",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["channel"] == "claims"
    assert calls == [
        {
            "max_claims": 10,
            "refresh": False,
            "adapter_version": RETTIWT_ADAPTER_VERSION,
            "schema_version": RETTIWT_SCHEMA_VERSION,
            "skip_recent_tombstones": False,
        }
    ]
    # The default source is the FxTwitter client (no silent fallback).
    main(["x-enrich", "claims", str(catalog), "--max-claims", "5", "--json"])
    default_call = calls[-1]
    assert "adapter_version" not in default_call
    assert default_call["max_claims"] == 5
