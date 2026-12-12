"""X identity acquisition tests (bead data-processing-57g): bounded
re-enrichment through the account's own posts, and profile-claim
resolution with reciprocal-link extraction.

Invariants under test: the live author's stable id is VERIFIED before
anything is retained; tombstones fall back within the per-author cap and
never touch availability; budgets gate requests while the plan is fully
counted; re-runs are no-ops (digest idempotence); a changed handle adds
exactly one new snapshot row; route-path claims never reach the network;
resolved claims never bind a platform reference; and a claim 404 keeps the
claim unilateral.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.support import digest, now
from media_catalog.persistence.support import inserted_id
from media_catalog.remote_sync.x_enrichment import (
    check_x_handle_existence,
    enrich_x_accounts,
    recover_x_handle_posts,
    resolve_x_profile_claims,
)
from x_likes.provider import (
    AccountMetadata,
    PostMetadata,
    ProviderError,
    ProviderUnavailable,
)

NOW = "2026-01-01T00:00:00Z"


class _StubClient:
    """Duck-typed FxTwitter client: canned statuses and profiles."""

    def __init__(
        self,
        statuses: dict[str, PostMetadata | ProviderUnavailable | ProviderError],
        profiles: dict[str, AccountMetadata | ProviderUnavailable | ProviderError],
    ) -> None:
        self._statuses = statuses
        self._profiles = profiles
        self.fetched_statuses: list[str] = []
        self.fetched_profiles: list[str] = []

    def fetch(self, post_id: str, *, attempts: int | None = None) -> PostMetadata:
        self.fetched_statuses.append(post_id)
        result = self._statuses[post_id]
        if isinstance(result, Exception):
            raise result
        return result

    def fetch_profile(self, handle: str, *, attempts: int | None = None) -> AccountMetadata:
        self.fetched_profiles.append(handle)
        result = self._profiles[handle.casefold()]
        if isinstance(result, Exception):
            raise result
        return result


def _author(account_id: str, handle: str | None, **overrides: Any) -> AccountMetadata:
    fields: dict[str, Any] = {
        "account_id": account_id,
        "handle": handle,
        "display_name": "Some Name",
        "bio": "bio",
        "profile_url": f"https://x.com/{handle}" if handle else None,
        "avatar_url": None,
        "banner_url": None,
        "location": None,
        "website_url": None,
        "followers": 10,
        "following": 5,
        "verified": None,
        "verification_type": None,
        "raw": {"id": account_id, "screen_name": handle},
    }
    fields.update(overrides)
    return AccountMetadata(**fields)


def _status(post_id: str, author: AccountMetadata) -> PostMetadata:
    return PostMetadata(
        post_id=post_id,
        post_url=f"https://x.com/i/status/{post_id}",
        text=None,
        account=author,
        created_at=None,
        images=(),
        raw={"status": {"id": post_id}},
    )


def _platform_id(connection: sqlite3.Connection) -> int:
    return int(
        connection.execute("SELECT platform_id FROM platforms WHERE platform_key = 'x'").fetchone()[
            0
        ]
    )


def _seed_account(connection: sqlite3.Connection, native_id: str) -> int:
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at,
                                  last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection), native_id, NOW, NOW),
    )
    return inserted_id(cursor)


def _seed_post(connection: sqlite3.Connection, native_id: str, account_id: int) -> int:
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection), native_id, NOW, NOW),
    )
    post_id = inserted_id(cursor)
    connection.execute(
        "INSERT INTO post_participants (post_id, account_id, role, review_state)"
        " VALUES (?, ?, 'author', 'observed')",
        (post_id, account_id),
    )
    return post_id


def _seed_claim(connection: sqlite3.Connection, url: str, entity_id: int = 1) -> None:
    connection.execute(
        """INSERT OR IGNORE INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                availability, first_seen_at, last_seen_at)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                   ?, 'adapter-v1', 'available', ?, ?)""",
        (f"e:{entity_id}", NOW, NOW),
    )
    # The URL references the catalog entity id (a fresh catalog assigns 1..N
    # in insertion order, so the requested ids are the real ones).
    connection.execute(
        "INSERT INTO attribution_urls (attribution_entity_id, url, observed_at) VALUES (?, ?, ?)",
        (entity_id, url, NOW),
    )


def _catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def _snapshots(connection: sqlite3.Connection, account_id: int) -> list[sqlite3.Row]:
    return connection.execute(
        "SELECT handle, observed_at FROM account_snapshots WHERE account_id = ?"
        " ORDER BY account_snapshot_id",
        (account_id,),
    ).fetchall()


def _no_sleep(_seconds: float) -> None:
    return None


def test_enrichment_binds_current_handle_by_verified_stable_id(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        client = _StubClient(
            statuses={"500": _status("500", _author("1001", "current_handle"))},
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert report["planned_accounts"] == 1
        assert report["outcomes"]["enriched"] == 1
        assert report["unique_accounts_enriched"] == 1
        assert report["requests_used"] == 1
        assert report["stopped_reason"] is None
        rows = _snapshots(connection, account_id)
        assert len(rows) == 1
        assert rows[0]["handle"] == "current_handle"
        # The run + request + raw ledgers recorded the fetch.
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM remote_runs WHERE origin_kind = 'x_enrichment'"
            ).fetchone()[0]
            == 1
        )
        assert connection.execute("SELECT COUNT(*) FROM remote_requests").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM raw_observations").fetchone()[0] == 1


def test_stable_id_mismatch_retains_nothing_against_the_account(
    tmp_path: Path,
) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        client = _StubClient(
            # The live author is a DIFFERENT account: never written here.
            statuses={"500": _status("500", _author("9999", "someone_else"))},
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert report["outcomes"]["stable_id_mismatch"] == 1
        assert _snapshots(connection, account_id) == []
        # The anomaly raw is retained as evidence, nothing else.
        assert connection.execute("SELECT COUNT(*) FROM raw_observations").fetchone()[0] == 1


def test_tombstone_falls_back_within_the_per_author_cap(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        # Snowflake DESC order: the newer post is fetched first.
        _seed_post(connection, "600", account_id)
        _seed_post(connection, "500", account_id)
        _seed_post(connection, "400", account_id)
        connection.commit()

        client = _StubClient(
            statuses={
                "600": ProviderUnavailable("Post is deleted", reason="deleted", raw={}),
                "500": _status("500", _author("1001", "current_handle")),
            },
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert client.fetched_statuses == ["600", "500"]
        assert report["outcomes"]["enriched"] == 1
        assert report["fallback_requests"] == 1
        assert _snapshots(connection, account_id)[0]["handle"] == "current_handle"


def test_tombstone_exhaustion_is_counted_and_availability_untouched(
    tmp_path: Path,
) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        client = _StubClient(
            statuses={"500": ProviderUnavailable("Post is deleted", reason="deleted", raw={})},
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert report["outcomes"]["tombstone_exhausted"] == 1
        assert _snapshots(connection, account_id) == []
        availability = str(
            connection.execute(
                "SELECT availability FROM accounts WHERE account_id = ?", (account_id,)
            ).fetchone()[0]
        )
        assert availability == "available"  # tombstones never touch it


def test_request_budget_stops_with_the_plan_fully_counted(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        for index in range(5):
            account_id = _seed_account(connection, str(1000 + index))
            _seed_post(connection, str(500 + index), account_id)
        connection.commit()

        client = _StubClient(
            statuses={
                str(500 + index): _status(str(500 + index), _author(str(1000 + index), f"h{index}"))
                for index in range(5)
            },
            profiles={},
        )
        report = enrich_x_accounts(database, client, max_requests=2, sleep=_no_sleep)

        assert report["planned_accounts"] == 5  # the FULL plan is measured
        assert report["requests_used"] == 2
        assert report["stopped_reason"] == "request budget reached"
        assert report["remaining_accounts"] == 3
        assert report["outcomes"]["enriched"] == 2


def test_rerun_is_a_no_op_for_unchanged_profiles(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        client = _StubClient(
            statuses={"500": _status("500", _author("1001", "current_handle"))},
            profiles={},
        )
        first = enrich_x_accounts(database, client, sleep=_no_sleep)
        second = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert first["outcomes"]["enriched"] == 1
        # The handled author leaves the plan entirely: no redundant request.
        assert second["planned_accounts"] == 0
        assert second["requests_used"] == 0
        assert len(_snapshots(connection, account_id)) == 1


def test_claim_resolution_materializes_and_extracts_reciprocal_links(
    tmp_path: Path,
) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/d_rex_too", entity_id=1)
        # Route paths never reach the network; a second claim of the same
        # handle dedupes case-insensitively.
        _seed_claim(connection, "https://x.com/i/user/123", entity_id=1)
        _seed_claim(connection, "https://twitter.com/D_REX_TOO", entity_id=1)
        connection.commit()

        profile = _author(
            "1385825855339962369",
            "d_rex_too",
            website_url="https://bsky.app/profile/d-rex.bsky.social",
            raw={
                "id": "1385825855339962369",
                "screen_name": "d_rex_too",
                "raw_description": {
                    "text": "https://t.co/xyz",
                    "facets": [
                        {
                            "type": "url",
                            "original": "https://t.co/xyz",
                            "replacement": "https://drex.example.com",
                        }
                    ],
                },
            },
        )
        client = _StubClient(statuses={}, profiles={"d_rex_too": profile})
        report = resolve_x_profile_claims(database, client, sleep=_no_sleep)

        assert client.fetched_profiles == ["d_rex_too"]  # deduped once
        assert report["claims_total"] == 1
        assert report["outcomes"]["resolved"] == 1
        # The account materialized under its stable id with today's handle.
        row = connection.execute(
            "SELECT a.account_id, s.handle FROM accounts a"
            " JOIN account_snapshots s USING(account_id)"
            " JOIN platforms p ON p.platform_id = a.platform_id"
            " WHERE p.platform_key = 'x' AND a.native_account_id = ?",
            ("1385825855339962369",),
        ).fetchone()
        assert row is not None
        assert row["handle"] == "d_rex_too"
        # Both reciprocal links extracted with the claiming entity named.
        assert report["extracted_links"][0]["links"] == [
            "https://bsky.app/profile/d-rex.bsky.social",
            "https://drex.example.com",
        ]
        assert report["extracted_links"][0]["claiming_entities"] == [1]
        # Resolution binds NOTHING: no platform reference moved.
        assert connection.execute("SELECT COUNT(*) FROM platform_references").fetchone()[0] == 0


def test_claim_404_stays_unilateral(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/D_rex_art", entity_id=1)
        connection.commit()

        client = _StubClient(
            statuses={},
            profiles={
                "d_rex_art": ProviderUnavailable("User not found", reason="user_not_found", raw={})
            },
        )
        report = resolve_x_profile_claims(database, client, sleep=_no_sleep)

        assert report["outcomes"]["tombstone_404"] == 1
        # No account materialized, nothing bound, nothing extracted.
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM platform_references").fetchone()[0] == 0
        assert report["extracted_links"] == []


def test_changed_handle_accumulates_exactly_one_new_snapshot(
    tmp_path: Path,
) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/renamed_person", entity_id=1)
        connection.commit()

        before = _StubClient(
            statuses={},
            profiles={"renamed_person": _author("777", "old_handle")},
        )
        resolve_x_profile_claims(database, before, sleep=_no_sleep)

        # The handle changed since the first observation: a NEW profile
        # state, recorded as a new snapshot — history accumulates, it is
        # never rewritten.  Re-observing a live handle is the explicit
        # refresh path (ordinary acquisition skips fresh successes so
        # bounded batches advance).
        after = _StubClient(
            statuses={},
            profiles={"renamed_person": _author("777", "new_handle")},
        )
        report = resolve_x_profile_claims(database, after, refresh=True, sleep=_no_sleep)

        assert report["outcomes"]["reobserved_unchanged"] == 0
        account_id = int(
            connection.execute(
                "SELECT account_id FROM accounts WHERE native_account_id = '777'"
            ).fetchone()[0]
        )
        rows = _snapshots(connection, account_id)
        assert [row["handle"] for row in rows] == ["old_handle", "new_handle"]
        # An unchanged re-observation stays a no-op.
        again = resolve_x_profile_claims(database, after, refresh=True, sleep=_no_sleep)
        assert again["outcomes"]["reobserved_unchanged"] == 1
        assert len(_snapshots(connection, account_id)) == 2


def test_claims_respect_the_claim_bound_with_full_totals(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        for index in range(3):
            _seed_claim(connection, f"https://x.com/handle{index}", entity_id=index + 1)
        connection.commit()

        client = _StubClient(
            statuses={},
            profiles={
                f"handle{index}": _author(str(700 + index), f"handle{index}") for index in range(3)
            },
        )
        report = resolve_x_profile_claims(database, client, max_claims=2, sleep=_no_sleep)

        assert report["claims_total"] == 3  # full population counted
        assert report["planned_claims"] == 2
        assert report["remaining_claims"] == 1
        assert report["stopped_reason"] == "claim limit reached"


# ── reviewer-driven regressions (XEnrichmentReviewer, 2026-12-04) ───────


def _seed_handle_reference(connection: sqlite3.Connection, handle: str) -> int:
    """An unresolved handle-kind platform reference: the real-world shape
    of a historical claim (d-rex's two live rows look exactly like this)."""
    cursor = connection.execute(
        """INSERT INTO platform_references
               (platform_id, instance_host, object_kind, identifier_kind,
                native_identifier, canonical_target_url, recognizer_name,
                recognizer_version)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'x'),
                   '', 'account', 'handle', ?, ?, 'x-account',
                   'platform-recognizers-v1')""",
        (handle.casefold(), f"https://x.com/{handle}"),
    )
    return inserted_id(cursor)


def test_resolution_never_binds_an_unresolved_handle_reference(
    tmp_path: Path,
) -> None:
    """The inviolable constraint, pinned non-tautologically: a REAL
    unresolved handle reference exists, the claim resolves to a live
    account today, and the reference's resolved_account_id stays NULL —
    binding is a reviewed handle-bind decision, never a resolution side
    effect."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/d_rex_too", entity_id=1)
        reference_id = _seed_handle_reference(connection, "D_rex_too")
        connection.commit()

        profile = _author("1385825855339962369", "d_rex_too")
        client = _StubClient(statuses={}, profiles={"d_rex_too": profile})
        report = resolve_x_profile_claims(database, client, sleep=_no_sleep)

        assert report["outcomes"]["resolved"] == 1
        bound = connection.execute(
            "SELECT resolved_account_id FROM platform_references WHERE platform_reference_id = ?",
            (reference_id,),
        ).fetchone()
        assert bound is not None
        assert bound["resolved_account_id"] is None  # never silently bound


def test_tombstone_fetches_record_run_request_and_raw(tmp_path: Path) -> None:
    """Ledger honesty on the dead path (reviewer T4): a tombstoned fetch
    still records its run, its request, AND its response raw — the reason
    text a later reprocess or re-classification would need."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        client = _StubClient(
            statuses={
                "500": ProviderUnavailable(
                    "Post is protected",
                    reason="protected",
                    raw={"code": 404, "message": "Post is protected"},
                )
            },
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert report["outcomes"]["tombstone_exhausted"] == 1
        # One run, one request, one raw — for a fetch that returned a
        # tombstone payload.
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM remote_runs WHERE origin_kind = 'x_enrichment'"
            ).fetchone()[0]
            == 1
        )
        request = connection.execute("SELECT outcome FROM remote_requests").fetchone()
        assert request["outcome"] == "unavailable"
        raw_count = connection.execute("SELECT COUNT(*) FROM raw_observations").fetchone()[0]
        assert raw_count == 1


def test_transient_and_malformed_fetches_fail_their_runs(tmp_path: Path) -> None:
    """The error paths (reviewer T2): transient provider failures and
    author-less responses count as errors, fail their runs, and record
    their payloads; a fully error-exhausted author stays in the residual
    plan (it learned nothing — unlike tombstone exhaustion)."""
    from x_likes.provider import PostMetadata as _PostMetadata

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        transient_account = _seed_account(connection, "2001")
        _seed_post(connection, "700", transient_account)
        malformed_account = _seed_account(connection, "2002")
        _seed_post(connection, "800", malformed_account)
        connection.commit()

        malformed_status = _PostMetadata(
            post_id="800",
            post_url="https://x.com/i/status/800",
            text=None,
            account=None,  # author-less: malformed for the pass
            created_at=None,
            images=(),
            raw={"code": 200, "status": {"id": "800"}},
        )
        client = _StubClient(
            statuses={
                "700": ProviderError("FxTwitter returned HTTP 503", raw={"code": 503}),
                "800": malformed_status,
            },
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert report["outcomes"]["errors"] == 2
        assert report["outcomes"]["errors_exhausted"] == 2
        # Error-exhausted authors learned nothing: they stay residual.
        assert report["remaining_accounts"] == 2
        # Both runs failed honestly with their payloads retained.
        statuses = [
            str(row["status"]) for row in connection.execute("SELECT status FROM remote_runs")
        ]
        assert statuses == ["failed", "failed"]
        assert connection.execute("SELECT COUNT(*) FROM raw_observations").fetchone()[0] == 2


def test_verified_author_without_a_handle_never_fabricates_urls(
    tmp_path: Path,
) -> None:
    """A profile with a stable id but no handle (reviewer finding 5): no
    fabricated canonical_url, no duplicate state rows on re-runs."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "3001")
        _seed_post(connection, "900", account_id)
        connection.commit()

        handleless = _author("3001", None)
        client = _StubClient(statuses={"900": _status("900", handleless)}, profiles={})
        first = enrich_x_accounts(database, client, sleep=_no_sleep)
        second = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert first["outcomes"]["verified_no_handle"] == 1
        assert first["outcomes"]["enriched"] == 0
        # The account stays in the plan (a handle may appear later)...
        assert second["planned_accounts"] == 1
        # ...but re-observation of the same state adds no duplicate rows.
        snapshots = connection.execute(
            "SELECT COUNT(*) FROM account_snapshots WHERE account_id = ?",
            (account_id,),
        ).fetchone()[0]
        assert snapshots == 1
        canonical = connection.execute(
            "SELECT canonical_url FROM accounts WHERE account_id = ?",
            (account_id,),
        ).fetchone()[0]
        assert canonical is None  # never a fabricated URL


def test_cli_dispatch_wires_budgets_to_the_right_pass(monkeypatch, tmp_path: Path) -> None:
    """The CLI's explicit network authorization dispatches to the right
    pass with its bound (reviewer T3): posts → max_requests, claims →
    max_claims, both against a real catalog and the real client class."""
    import argparse

    import media_catalog.remote_sync.x_enrichment as service_module

    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_posts(database, client, *, max_requests):
        calls.append(("posts", {"max_requests": max_requests}))
        return {"channel": "posts", "stopped_reason": None}

    def fake_claims(database, client, *, max_claims, refresh=False):
        calls.append(("claims", {"max_claims": max_claims, "refresh": refresh}))
        return {"channel": "claims", "stopped_reason": None}

    # execute() lazy-imports the names, so patch the SOURCE module the
    # import resolves from.
    monkeypatch.setattr(service_module, "enrich_x_accounts", fake_posts)
    monkeypatch.setattr(service_module, "resolve_x_profile_claims", fake_claims)

    catalog = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(catalog):
        pass

    from media_catalog.cli_commands.x_enrichment import execute

    posts_result = execute(
        argparse.Namespace(
            command="x-enrich",
            x_enrich_command="posts",
            catalog=catalog,
            max_requests=7,
            json=True,
        )
    )
    assert posts_result["channel"] == "posts"

    claims_result = execute(
        argparse.Namespace(
            command="x-enrich",
            x_enrich_command="claims",
            catalog=catalog,
            max_claims=9,
            json=True,
        )
    )
    assert claims_result["channel"] == "claims"
    assert calls == [
        ("posts", {"max_requests": 7}),
        ("claims", {"max_claims": 9, "refresh": False}),
    ]


# ── batch-memory regressions (corpus-scale execution, 2026-12-05) ──────


class _RetryingStubClient(_StubClient):
    """A stub that reports transport retries, like the real client after
    a fetch that needed backoff: every fetch consumed N HTTP attempts,
    with a per-attempt status-code trail (None for transport errors)."""

    def __init__(
        self,
        attempts_per_fetch: int,
        status_codes: list[int | None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.last_request_attempts = attempts_per_fetch
        self.last_status_codes = list(status_codes or [])

    def fetch(self, post_id: str, *, attempts: int | None = None) -> PostMetadata:
        # A capped fetch consumes at most the caller's remaining budget.
        if attempts is not None:
            self.last_request_attempts = min(self.last_request_attempts, attempts)
            self.last_status_codes = self.last_status_codes[: self.last_request_attempts]
        return super().fetch(post_id)

    def fetch_profile(self, handle: str, *, attempts: int | None = None) -> AccountMetadata:
        if attempts is not None:
            self.last_request_attempts = min(self.last_request_attempts, attempts)
            self.last_status_codes = self.last_status_codes[: self.last_request_attempts]
        return super().fetch_profile(handle)


def test_retry_budget_counts_transport_retries(tmp_path: Path) -> None:
    """Budget honesty: a fetch that needed 3 HTTP attempts (2 transport
    retries) must count as 3 requests, not one pass-level fetch unit —
    and the persistent ledger records every attempt (reviewer: the
    remote-run/request ledger must reflect actual transport attempts)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        client = _RetryingStubClient(
            attempts_per_fetch=3,
            status_codes=[429, 429, 200],
            statuses={"500": _status("500", _author("1001", "retry_survivor"))},
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert report["outcomes"]["enriched"] == 1
        assert report["requests_used"] == 3  # 1 fetch + 2 transport retries
        run = connection.execute(
            """SELECT request_count FROM remote_runs
                WHERE origin_kind = 'x_enrichment' AND operation = 'fetch_post'"""
        ).fetchone()
        assert run["request_count"] == 3  # real attempts, not logical fetches
        attempts = connection.execute(
            """SELECT attempt_number, outcome, status_code
                 FROM remote_requests
                WHERE remote_run_id IN (
                    SELECT remote_run_id FROM remote_runs
                     WHERE origin_kind = 'x_enrichment' AND operation = 'fetch_post')
                ORDER BY attempt_number"""
        ).fetchall()
        assert [(a["attempt_number"], a["outcome"], a["status_code"]) for a in attempts] == [
            (1, "rate_limited", 429),
            (2, "rate_limited", 429),
            (3, "success", 200),
        ]
        # Only the final attempt links the raw payload.
        raw_link_count = connection.execute(
            """SELECT COUNT(*) FROM remote_requests
                WHERE raw_observation_id IS NOT NULL"""
        ).fetchone()[0]
        assert raw_link_count == 1


def test_budget_is_enforced_inside_the_retry_loop(tmp_path: Path) -> None:
    """The final fetch cannot overshoot the remaining budget (reviewer:
    transport overhead was previously added after the fetch completed):
    with 2 requests of budget left, a client that wants 3 attempts per
    fetch is capped to 2, and the run spends exactly the budget."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        client = _RetryingStubClient(
            attempts_per_fetch=3,
            status_codes=[429, 429, 200],
            statuses={"500": _status("500", _author("1001", "capped_handle"))},
            profiles={},
        )
        report = enrich_x_accounts(database, client, max_requests=2, sleep=_no_sleep)

        # The retry loop spent at most the 2 remaining attempts, and the
        # budget was never exceeded.
        assert client.last_request_attempts == 2
        assert report["requests_used"] == 2
        assert report["request_budget"] == 2
        run = connection.execute(
            "SELECT request_count, request_budget FROM remote_runs WHERE origin_kind='x_enrichment'"
        ).fetchone()
        assert run["request_count"] == 2
        assert run["request_budget"] == 2


def test_bounded_claims_batches_advance_through_the_population(
    tmp_path: Path,
) -> None:
    """Claims resumability (reviewer: the pass sliced the population
    before exclusions and never skipped fresh successes): an ordinary
    bounded run skips handles a recent probe already resolved, so the
    next batch starts where the last ended — and only the explicit
    refresh mode re-observes a live handle."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/first_handle")
        _seed_claim(connection, "https://x.com/second_handle")
        connection.commit()
        first = _author("111", "first_handle")
        second = _author("222", "second_handle")

        run_one_client = _StubClient(
            statuses={},
            profiles={
                "first_handle": first,
                "second_handle": second,
            },
        )
        run_one = resolve_x_profile_claims(database, run_one_client, max_claims=1, sleep=_no_sleep)
        assert run_one["outcomes"]["resolved"] == 1
        assert run_one["planned_claims"] == 1
        assert run_one["remaining_claims"] == 1  # the second claim waits

        # Ordinary acquisition: the fresh success is skipped, the batch
        # ADVANCES to the second claim instead of re-fetching the first.
        run_two_client = _StubClient(
            statuses={},
            profiles={
                "first_handle": first,
                "second_handle": second,
            },
        )
        run_two = resolve_x_profile_claims(database, run_two_client, max_claims=1, sleep=_no_sleep)
        assert run_two_client.fetched_profiles == ["second_handle"]
        assert run_two["outcomes"]["skipped_recent_resolutions"] == 1
        assert run_two["outcomes"]["resolved"] == 1
        assert run_two["remaining_claims"] == 0  # the population is done

        # Explicit refresh re-observes the live handles deliberately.
        run_three_client = _StubClient(
            statuses={},
            profiles={
                "first_handle": first,
                "second_handle": second,
            },
        )
        run_three = resolve_x_profile_claims(
            database, run_three_client, max_claims=5, refresh=True, sleep=_no_sleep
        )
        assert run_three["refresh"] is True
        assert sorted(run_three_client.fetched_profiles) == [
            "first_handle",
            "second_handle",
        ]
        assert run_three["outcomes"]["resolved"] == 2
        assert run_three["outcomes"]["reobserved_unchanged"] == 2


def test_recently_tombstoned_posts_stay_excluded_across_batches(
    tmp_path: Path,
) -> None:
    """Cross-batch tombstone memory: a post that ended a probe as
    deleted/unavailable is not re-probed by the NEXT batch — the author
    costs zero requests and counts as having no live candidates."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        connection.commit()

        first_client = _StubClient(
            statuses={"500": ProviderUnavailable("Post is deleted", reason="deleted", raw={})},
            profiles={},
        )
        first_report = enrich_x_accounts(database, first_client, sleep=_no_sleep)
        assert first_report["outcomes"]["tombstone_exhausted"] == 1
        assert first_report["requests_used"] == 1

        second_client = _StubClient(statuses={}, profiles={})
        second_report = enrich_x_accounts(database, second_client, sleep=_no_sleep)

        assert second_client.fetched_statuses == []  # nothing re-probed
        assert second_report["outcomes"]["no_live_candidates"] == 1
        assert second_report["requests_used"] == 0
        assert second_report["remaining_accounts"] == 0  # handled, not residual


def test_expired_tombstones_become_eligible_again(tmp_path: Path) -> None:
    """Cooldown expiry: a tombstone older than the cooldown window does
    not exclude its post — the next batch re-probes it (posts get
    un-protected, protection is bounded in time, not forever)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        # A stale tombstone: recorded years before any cooldown window.
        _begin_run(connection, "500", account_id)
        connection.commit()

        client = _StubClient(
            statuses={"500": _status("500", _author("1001", "revived_handle"))},
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert client.fetched_statuses == ["500"]  # eligible again
        assert report["outcomes"]["enriched"] == 1


def test_transient_failures_stay_eligible_across_batches(tmp_path: Path) -> None:
    """The exclusion is tombstone-shaped, not failure-shaped: a recent
    transient_provider run does NOT exclude its post — transient faults
    stay retry-eligible in the next batch."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        account_id = _seed_account(connection, "1001")
        _seed_post(connection, "500", account_id)
        # A recent transient failure: finished now, but not a tombstone.
        run_id = _begin_run(connection, "500", account_id)
        connection.execute(
            """UPDATE remote_runs
                  SET termination_outcome = 'transient_provider', finished_at = ?
                WHERE remote_run_id = ?""",
            (now(), run_id),
        )
        connection.commit()

        client = _StubClient(
            statuses={"500": _status("500", _author("1001", "second_try_handle"))},
            profiles={},
        )
        report = enrich_x_accounts(database, client, sleep=_no_sleep)

        assert client.fetched_statuses == ["500"]  # still eligible
        assert report["outcomes"]["enriched"] == 1


def test_claims_skip_recently_tombstoned_handles(tmp_path: Path) -> None:
    """Claims cross-batch memory: a handle that recently 404'd is not
    re-probed — and a re-claimed spelling of the same handle (different
    case) is still the same dead handle."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/Dead_Handle")
        connection.commit()

        first_client = _StubClient(
            statuses={},
            profiles={"dead_handle": ProviderUnavailable("User not found", reason="user", raw={})},
        )
        first_report = resolve_x_profile_claims(database, first_client, sleep=_no_sleep)
        assert first_report["outcomes"]["tombstone_404"] == 1

        # The claim returns, re-claimed in a different spelling.
        connection.execute("DELETE FROM attribution_urls")
        _seed_claim(connection, "https://x.com/dead_handle")
        connection.commit()

        second_client = _StubClient(statuses={}, profiles={})
        second_report = resolve_x_profile_claims(database, second_client, sleep=_no_sleep)

        assert second_client.fetched_profiles == []  # nothing re-probed
        assert second_report["outcomes"]["skipped_recent_tombstones"] == 1
        assert second_report["requests_used"] == 0


def _begin_run(connection: sqlite3.Connection, target: str, account_id: int) -> int:
    """A remote run row in the x_enrichment ledger shape, without the
    writer: tests seed history directly."""
    cursor = connection.execute(
        """INSERT INTO remote_runs
             (platform_id, operation, target, adapter_version, schema_version,
              status, request_budget, page_budget, record_budget,
              time_budget_seconds, termination_outcome, started_at,
              finished_at, origin_kind, origin_reference)
           SELECT platform_id, 'fetch_post', ?, 'fxtwitter-client-v1',
                  'fxtwitter-v2', 'failed', 1, 1, 1, 60, 'deleted',
                  '2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z', 'x_enrichment',
                  ?
             FROM platforms WHERE platform_key = 'x'""",
        (target, digest("x-enrichment", account_id)),
    )
    return inserted_id(cursor)


# ── existence checks (bead data-processing-fjf, oEmbed second source) ──


def _unavailable() -> ProviderUnavailable:
    return ProviderUnavailable("User not found", reason="user_not_found", raw={})


def test_existence_check_population_is_ledger_derived_and_bounded(
    tmp_path: Path,
) -> None:
    """The population is every distinct handle whose LATEST profile probe
    ended unavailable — the standing tombstones — ordered
    deterministically, bounded by the check budget, with live and
    resolved handles never entering."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/dead_one", entity_id=1)
        _seed_claim(connection, "https://x.com/dead_two", entity_id=2)
        _seed_claim(connection, "https://x.com/alive_one", entity_id=3)
        connection.commit()
        resolve_x_profile_claims(
            database,
            _StubClient(
                statuses={},
                profiles={
                    "dead_one": _unavailable(),
                    "dead_two": _unavailable(),
                    "alive_one": _author("42", "alive_one"),
                },
            ),
            sleep=_no_sleep,
        )
        connection.commit()

        probed: list[str] = []

        def probe(handle: str) -> tuple[int, dict[str, Any] | None]:
            probed.append(handle)
            return 200, {"url": f"https://x.com/{handle}"}

        report = check_x_handle_existence(database, probe, max_checks=1, sleep=_no_sleep)

        assert report["population"] == 2  # the two standing tombstones
        assert report["planned_targets"] == 1
        assert report["remaining_targets"] == 1
        assert report["stopped_reason"] == "check limit reached"
        assert probed == ["dead_one"]  # deterministic order; alive never enters


def test_existence_verdicts_record_in_the_ledger(tmp_path: Path) -> None:
    """One remote run per probe under the x_enrichment origin, operation
    check_existence, the x-oembed-v1 adapter identity: 200 records success
    (live — a lookup miss), 404 records unavailable (dead today — with the
    profile lookup's own not-found, a much stronger verdict), a transport
    failure records transient_provider for an honest retry.  The oracle is
    never a metadata source: no account materializes, nothing binds."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/live_miss", entity_id=1)
        _seed_claim(connection, "https://x.com/dead_both", entity_id=2)
        _seed_claim(connection, "https://x.com/flaky_oracle", entity_id=3)
        connection.commit()
        resolve_x_profile_claims(
            database,
            _StubClient(
                statuses={},
                profiles={
                    handle: _unavailable() for handle in ("live_miss", "dead_both", "flaky_oracle")
                },
            ),
            sleep=_no_sleep,
        )
        connection.commit()

        def probe(handle: str) -> tuple[int, dict[str, Any] | None]:
            if handle == "live_miss":
                return 200, {"url": "https://x.com/live_miss"}
            if handle == "dead_both":
                return 404, None
            return 0, None  # transport failure

        report = check_x_handle_existence(database, probe, sleep=_no_sleep)

        assert report["outcomes"] == {"live": 1, "not_found": 1, "transient": 1}
        assert report["requests_used"] == 3
        runs = connection.execute(
            """SELECT target, status, termination_outcome, adapter_version, operation
                 FROM remote_runs WHERE operation = 'check_existence'
                 ORDER BY remote_run_id"""
        ).fetchall()
        # The pass's documented deterministic order: alphabetically by
        # handle, not seed order.
        assert [(r["target"], r["status"], r["termination_outcome"]) for r in runs] == [
            ("dead_both", "complete", "unavailable"),
            ("flaky_oracle", "failed", "transient_provider"),
            ("live_miss", "complete", "success"),
        ]
        assert {r["adapter_version"] for r in runs} == {"x-oembed-v1"}
        # The oracle is an existence answer only: no account, no binding.
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM platform_references WHERE resolved_account_id IS NOT NULL"
            ).fetchone()[0]
            == 0
        )


def test_existence_skips_recent_checks_and_refresh_rechecks(tmp_path: Path) -> None:
    """A completed existence check is a durable answer: a later batch
    skips it (bounded batches advance); only refresh re-checks."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/dead_one", entity_id=1)
        connection.commit()
        resolve_x_profile_claims(
            database,
            _StubClient(statuses={}, profiles={"dead_one": _unavailable()}),
            sleep=_no_sleep,
        )
        connection.commit()

        calls: list[str] = []

        def probe(handle: str) -> tuple[int, dict[str, Any] | None]:
            calls.append(handle)
            return 200, {"url": f"https://x.com/{handle}"}

        first = check_x_handle_existence(database, probe, sleep=_no_sleep)
        assert first["planned_targets"] == 1
        second = check_x_handle_existence(database, probe, sleep=_no_sleep)
        assert second["eligible_targets"] == 0
        assert second["recently_checked_skipped"] == 1
        third = check_x_handle_existence(database, probe, refresh=True, sleep=_no_sleep)
        assert third["eligible_targets"] == 1
    assert calls == ["dead_one", "dead_one"]


def test_existence_cli_dispatch(tmp_path: Path, capsys, monkeypatch) -> None:
    """`catalog x-enrich existence` wires the bounded budget, pacing, and
    refresh flag into the pass."""
    import json

    import media_catalog.remote_sync.x_enrichment as enrichment_module
    from media_catalog.cli import main

    calls: list[dict[str, Any]] = []

    def fake_check(_database, probe, **kwargs):
        calls.append(kwargs)
        return {"channel": "existence"}

    monkeypatch.setattr(enrichment_module, "check_x_handle_existence", fake_check)
    catalog = _catalog(tmp_path)
    main(
        [
            "x-enrich",
            "existence",
            str(catalog),
            "--max-checks",
            "25",
            "--no-interval",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["channel"] == "existence"
    assert calls == [{"max_checks": 25, "minimum_interval_seconds": 0.0, "refresh": False}]


# ── post-first recovery (operator findings A2) ─────────────────────────


def _seed_status_link(connection: sqlite3.Connection, url: str) -> None:
    connection.execute(
        """INSERT INTO external_links (canonical_url, canonicalization_version,
                                        resolution_state)
           VALUES (?, 'url-canonicalizer-v1', 'recognized')""",
        (url,),
    )


def test_post_first_recovers_author_and_materializes_account(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/recover_me", entity_id=1)
        _seed_status_link(connection, "https://x.com/recover_me/status/1001")
        connection.commit()

        author = _author(
            "479314673",
            "recover_me",
            website_url="https://bsky.app/profile/recover-me",
        )
        client = _StubClient(statuses={"1001": _status("1001", author)}, profiles={})
        report = recover_x_handle_posts(database, client, sleep=_no_sleep)

        assert report["channel"] == "post-first"
        assert report["handles_total"] == 1
        assert report["outcomes"]["recovered_current_handle"] == 1
        assert report["examples"][0] == {
            "claimed_handle": "recover_me",
            "author_handle": "recover_me",
            "native_account_id": "479314673",
        }
        # The author materialized under its stable id with a today snapshot.
        row = connection.execute(
            "SELECT a.native_account_id, s.handle FROM accounts a"
            " JOIN account_snapshots s USING(account_id)"
            " JOIN platforms p ON p.platform_id = a.platform_id"
            " WHERE p.platform_key = 'x'"
        ).fetchone()
        assert (row["native_account_id"], row["handle"]) == ("479314673", "recover_me")
        # Reciprocal links extracted with the claiming entity named.
        assert report["extracted_links"][0]["links"] == ["https://bsky.app/profile/recover-me"]
        assert report["extracted_links"][0]["claiming_entities"] == [1]
        # Recovery binds NOTHING: no platform reference moved.
        assert connection.execute("SELECT COUNT(*) FROM platform_references").fetchone()[0] == 0
        # The run ledger recorded the post fetch under the handle's origin.
        run = connection.execute("SELECT operation, status, target FROM remote_runs").fetchone()
        assert (run["operation"], run["status"], run["target"]) == (
            "fetch_post",
            "complete",
            "1001",
        )

        # Resumability: the recovered handle is now a live account's current
        # spelling, so a rerun plans nothing.
        rerun = recover_x_handle_posts(
            database, _StubClient(statuses={}, profiles={}), sleep=_no_sleep
        )
        assert rerun["eligible_handles"] == 0
        assert rerun["outcomes"]["recovered_current_handle"] == 0


def test_post_first_records_renamed_author_as_evidence_never_a_bind(
    tmp_path: Path,
) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _seed_claim(connection, "https://x.com/old_spelling", entity_id=1)
        _seed_status_link(connection, "https://x.com/old_spelling/status/2002")
        connection.commit()

        # The cited post's live author holds a DIFFERENT handle today: the
        # URL's textual handle is the artist's citation, never proof of
        # historical ownership.
        author = _author("69509776", "new_spelling")
        client = _StubClient(statuses={"2002": _status("2002", author)}, profiles={})
        report = recover_x_handle_posts(database, client, sleep=_no_sleep)

        assert report["outcomes"]["recovered_renamed_handle"] == 1
        # The author still materializes (a real observation under its own
        # stable id) — but nothing binds the claimed handle to it.
        row = connection.execute(
            "SELECT a.native_account_id, s.handle FROM accounts a"
            " JOIN account_snapshots s USING(account_id)"
            " JOIN platforms p ON p.platform_id = a.platform_id"
            " WHERE p.platform_key = 'x'"
        ).fetchone()
        assert (row["native_account_id"], row["handle"]) == ("69509776", "new_spelling")
        assert connection.execute("SELECT COUNT(*) FROM platform_references").fetchone()[0] == 0


def test_post_first_join_plan_bounds_and_tombstone_fallback(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # A claim WITHOUT retained status URLs never enters the join.
        _seed_claim(connection, "https://x.com/never_joined", entity_id=1)
        # A claimed handle with two retained posts: the NEWEST (snowflake
        # order — the pass tries the most recent first) is a dead post
        # (terminal 404); the older one recovers the author.
        _seed_claim(connection, "https://x.com/fallback_handle", entity_id=2)
        _seed_status_link(connection, "https://x.com/fallback_handle/status/3001")
        _seed_status_link(connection, "https://twitter.com/fallback_handle/status/3002")
        connection.commit()

        author = _author("123", "fallback_handle")
        client = _StubClient(
            statuses={
                "3002": ProviderUnavailable(
                    "Post not found", reason="post_not_found", raw={"code": 404}
                ),
                "3001": _status("3001", author),
            },
            profiles={},
        )
        report = recover_x_handle_posts(database, client, posts_per_handle=2, sleep=_no_sleep)

        # The join only counts handles with retained status URLs.
        assert report["handles_total"] == 1
        assert client.fetched_statuses == ["3002", "3001"]  # newest first, then fallback
        assert report["outcomes"]["recovered_current_handle"] == 1
        # The dead post recorded its terminal tombstone honestly.
        outcomes = [
            (row["status"], row["termination_outcome"])
            for row in connection.execute(
                "SELECT status, termination_outcome FROM remote_runs ORDER BY remote_run_id"
            )
        ]
        assert outcomes == [("failed", "unavailable"), ("complete", "success")]

        # The post bound caps fallback: with one candidate allowed, the
        # dead post exhausts the handle (no recovery, no error class).
        _seed_claim(connection, "https://x.com/capped_handle", entity_id=3)
        _seed_status_link(connection, "https://x.com/capped_handle/status/4001")
        _seed_status_link(connection, "https://x.com/capped_handle/status/4002")
        connection.commit()
        capped_client = _StubClient(
            statuses={
                "4002": ProviderUnavailable(
                    "Post not found", reason="post_not_found", raw={"code": 404}
                )
            },
            profiles={},
        )
        capped = recover_x_handle_posts(
            database, capped_client, posts_per_handle=1, sleep=_no_sleep
        )
        assert capped["outcomes"]["tombstone_exhausted"] == 1
        assert capped_client.fetched_statuses == ["4002"]  # newest only, then the cap


def test_post_first_cli_dispatch(tmp_path: Path, capsys, monkeypatch) -> None:
    """`catalog x-enrich post-first` wires the explicit bounds to the pass."""
    import json

    import media_catalog.remote_sync.x_enrichment as service_module
    from media_catalog.cli import main

    calls: list[dict[str, Any]] = []

    def fake_recover(_database, _client, **kwargs):
        calls.append(kwargs)
        return {"channel": "post-first", "stopped_reason": None}

    monkeypatch.setattr(service_module, "recover_x_handle_posts", fake_recover)
    catalog = _catalog(tmp_path)
    main(
        [
            "x-enrich",
            "post-first",
            str(catalog),
            "--max-handles",
            "25",
            "--posts-per-handle",
            "3",
            "--max-requests",
            "60",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["channel"] == "post-first"
    assert calls == [
        {
            "max_handles": 25,
            "posts_per_handle": 3,
            "max_requests": 60,
            "refresh": False,
        }
    ]
