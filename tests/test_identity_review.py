"""The artist identity review mode (change ``add-artist-identity-review``):
session navigation and page data, rendered pages, the localhost server
routes, and the decision path through the existing review contracts."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

import httpx
from test_review_queue import (
    LATER,
    NOW,
    _catalog,
    _reference_observation,
    _seed_account,
    _seed_candidate,
    _seed_discovery_run,
    _seed_entity,
    _seed_handle_reference,
    _seed_identity,
    _seed_link_observation,
    _seed_snapshot,
)

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.review import MatchReviewService
from media_catalog.labeling.identity_review import IdentityReviewState
from media_catalog.labeling.server import create_identity_review_server


def _seed_remote_media(connection: sqlite3.Connection, post_id: int) -> int:
    """One remote media occurrence on a danbooru post — displayable through
    the shared bounded remote-media route."""
    from media_catalog.persistence.support import inserted_id

    cursor = connection.execute(
        """INSERT INTO media_occurrences
               (post_id, source_key, media_index, media_type, role, remote_url,
                mime_type, width, height, observed_at)
           VALUES (?, 'remote', 0, 'image', 'original',
                   'https://cdn.donmai.us/original.png', 'image/png', 100, 100, ?)""",
        (post_id, NOW),
    )
    return inserted_id(cursor)


def _media_root(tmp_path: Path) -> Path:
    root = tmp_path / "media"
    root.mkdir(exist_ok=True)
    return root


def _clean_proposition(
    connection: sqlite3.Connection, *, with_media: bool = False
) -> tuple[int, int, list[str]]:
    """The clean name-matched proposition: danbooru entity `cleanartist`
    claiming the X handle `cleanartist`, resolved to an account with bio and
    website; returns (subject_entity, account_id, match_refs)."""
    subject = _seed_entity(connection, "danbooru", "d:1", "cleanartist", ["artist_alias"])
    run_id = _seed_discovery_run(connection)
    account = _seed_account(connection, "x", "900")
    _seed_snapshot(
        connection,
        account,
        observed_at=NOW,
        handle="cleanartist",
        display_name="Clean Artist",
        bio="commissions open",
        website_url="https://cleanartist.example",
    )
    reference = _seed_handle_reference(connection, "cleanartist", resolved_account_id=account)
    _obs, link = _seed_link_observation(
        connection,
        run_id,
        source_context="attribution.url",
        original_url="https://x.com/cleanartist",
        subject_attribution_id=subject,
    )
    clean_obs = _reference_observation(
        connection,
        run_id,
        reference,
        link,
        source_context="attribution.url",
        subject_attribution_id=subject,
    )
    if with_media:
        from test_review_queue import _seed_post

        post_id = _seed_post(connection, "danbooru", "9100", account)
        _seed_remote_media(connection, post_id)
    candidate_id = _seed_candidate(
        connection,
        subject,
        target_account_id=account,
        target_reference_id=reference,
        evidence_observations=[(clean_obs, link)],
    )
    return subject, account, [f"attribution:{candidate_id}"]


def _flagged_proposition(connection: sqlite3.Connection) -> tuple[int, int]:
    """A confirmed-identity merge-conflict proposition."""
    conflict_subject = _seed_entity(connection, "danbooru", "d:2", "conflicted", [])
    conflict_target = _seed_entity(connection, "e621", "e:2", "other_side", [])
    _seed_identity(connection, [conflict_subject])
    _seed_identity(connection, [conflict_target])
    candidate_id = _seed_candidate(
        connection, conflict_subject, target_attribution_id=conflict_target
    )
    return conflict_subject, candidate_id


def _review_catalog(tmp_path: Path, *, with_media: bool = False) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        _clean_proposition(connection, with_media=with_media)
        _flagged_proposition(connection)
        connection.commit()
    return catalog


# ── 3.1 state: navigation and page data ────────────────────────────────


def test_navigation_follows_projection_order(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path))
        assert state.queue["totals"]["propositions"] == 2
        # The flagged (merge-conflict) proposition orders first.
        current = state.current()
        assert current is not None
        assert current["flags"]["merge_conflict"] is True
        state.advance(1)
        clean = state.current()
        assert clean is not None
        assert clean["flags"]["merge_conflict"] is False
        state.advance(5)
        assert state.current() is not None
        state.advance(-10)
        first = state.current()
        assert first is not None and first["flags"]["merge_conflict"] is True


def test_page_data_names_both_sides(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path))
        state.advance(1)  # to the clean proposition
        page = state.page()
        assert page is not None
        # Subject side: primary name, alias, platform.
        assert "cleanartist" in page
        assert "artist_alias" in page
        assert "danbooru" in page
        # Target side: handle, display name, bio, website.
        assert "Clean Artist" in page
        assert "commissions open" in page
        assert "https://cleanartist.example" in page


# ── 3.2 rendering ─────────────────────────────────────────────────────


def test_rendered_page_carries_flags_shortcuts_and_media_routes(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path, with_media=True)
    with CatalogDatabase(catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path))
        page = state.page()
        assert page is not None
        # The conflict badge renders for the flagged head.
        assert "merge conflict" in page
        # The plain-sentence proposition statement and the flag legend
        # explain what is being decided and what each flag means.
        assert "are claimed to be the same artist" in page
        assert "both sides already belong to different confirmed identities" in page
        # Keyboard shortcuts are documented on the page.
        for key, action in (
            ("c", "confirm"),
            ("x", "reject"),
            ("d", "defer"),
            ("j", "next"),
            ("k", "prev"),
            ("o", "dossier"),
        ):
            assert f">{key}</span>" in page and action in page
        # Decision intents go to the identity-mode route, never the pair
        # labeling one.
        assert "/decide" in page
        assert "/label" not in page
        # The inline key-handler script must be real JavaScript: the
        # format-style doubled braces were collapsed by the substitution
        # (a doubled brace here is a guaranteed browser SyntaxError), and
        # the proposition's match_refs are embedded for the decision body.
        assert "{{" not in page and "}}" not in page
        assert "function decide(" in page
        assert "attribution:" in page
        # An entity-target proposition CAN take the confirm decision: the
        # button is enabled and the JS guard is permissive.
        assert 'class="hot" onclick="decide(\'confirm\')"' in page
        assert "!true" in page


def test_artwork_panes_reference_the_shared_media_routes(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path, with_media=True)
    with CatalogDatabase(catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path))
        state.advance(1)  # clean proposition: its account authored the media post
        page = state.page()
        assert page is not None
        assert "/remote-media/" in page


def test_handle_target_disables_confirm_with_bind_hint(tmp_path: Path) -> None:
    """A proposition claiming a handle that an account demonstrably holds
    (historical corroboration): confirm cannot land on a bare handle — the
    button is disabled and the reason names the reviewed unblock path
    (bind, re-scan, then confirm) instead of inviting a rejected POST."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=LATER, handle="reused_handle")
        reference = _seed_handle_reference(connection, "reused_handle")
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/reused_handle",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        obs = _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _seed_candidate(
            connection, subject, target_reference_id=reference, evidence_observations=[(obs, link)]
        )
        connection.commit()

        state = IdentityReviewState(database, _media_root(tmp_path))
        page = state.page()
        assert page is not None
        # The plain statement says what is claimed.
        assert "is claimed to own the x handle" in page
        # Confirm is disabled with the reviewed unblock path named.
        assert 'class="hot" disabled onclick="decide(\'confirm\')"' in page
        assert "catalog handle-bind" in page
        assert f"--account {account}" in page
        assert "re-run discover-links" in page
        # The temporal legend explains the flag, and the JS guard is
        # non-permissive for this target shape.
        assert "no account is provably bound to this handle" in page
        assert "!false" in page


def test_dead_handle_disables_confirm_without_bind_hint(tmp_path: Path) -> None:
    """A claim on a handle no account was ever observed holding: nothing to
    bind, so the reason says reject or defer — never a silent confirm."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "artist_one", [])
        reference = _seed_handle_reference(connection, "dead_handle")
        _seed_candidate(connection, subject, target_reference_id=reference)
        connection.commit()

        state = IdentityReviewState(database, _media_root(tmp_path))
        page = state.page()
        assert page is not None
        assert 'class="hot" disabled onclick="decide(\'confirm\')"' in page
        assert "No catalog account was ever observed holding this handle" in page
        assert "catalog handle-bind" not in page
        assert "!false" in page


# ── 3.3 server routes ──────────────────────────────────────────────────


def test_server_serves_pages_queue_and_dossier(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path)
    media_root = _media_root(tmp_path)
    holder: list = []
    ready = threading.Event()

    def run_worker() -> None:
        server, database, state = create_identity_review_server(catalog, media_root, port=0)
        holder.extend((server, database, state))
        ready.set()
        try:
            server.serve_forever()
        finally:
            server.server_close()
            database.close()

    thread = threading.Thread(target=run_worker, daemon=True)
    thread.start()
    assert ready.wait(timeout=10)
    server, _database, state = holder
    port = server.server_address[1]
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
            page = client.get("/")
            assert page.status_code == 200
            assert "artist identity review" in page.text

            queue = client.get("/queue.json")
            assert queue.status_code == 200
            payload = json.loads(queue.text)
            assert payload["totals"] == state.queue["totals"]
            assert [p["subject"]["entity_id"] for p in payload["propositions"]] == [
                p["subject"]["entity_id"] for p in state.queue["propositions"]
            ]

            dossier = client.get("/dossier")
            assert dossier.status_code == 200
            assert "artist dossier" in dossier.text
            assert "back to review" in dossier.text

            # Navigation re-renders from current state.
            nxt = client.get("/next")
            assert nxt.status_code == 200
            prev = client.get("/prev")
            assert prev.status_code == 200

            # The pair-labeling decision route does not exist here.
            label = client.post("/label", json={"pair": 0, "verdict": "same"})
            assert label.status_code == 404
    finally:
        server.shutdown()
        thread.join(timeout=5)


# ── 3.4 decisions through the existing contracts ──────────────────────


def _confirmed_end_state(connection: sqlite3.Connection) -> dict:
    decisions = [
        tuple(row)
        for row in connection.execute(
            "SELECT decision, evidence_generation FROM attribution_candidate_decisions"
            " ORDER BY attribution_decision_id"
        )
    ]
    states = [
        tuple(row)
        for row in connection.execute(
            "SELECT attribution_candidate_id, current_state FROM attribution_match_candidates"
            " ORDER BY attribution_candidate_id"
        )
    ]
    membership = [
        tuple(row)
        for row in connection.execute(
            "SELECT identity_id, attribution_entity_id FROM identity_attribution_entities"
            " ORDER BY identity_id, attribution_entity_id"
        )
    ]
    return {"decisions": decisions, "states": states, "membership": membership}


def test_browser_confirm_lands_exactly_as_the_cli_path(tmp_path: Path) -> None:
    browser_catalog = _review_catalog(tmp_path / "browser")
    cli_catalog = _review_catalog(tmp_path / "cli")

    with CatalogDatabase(browser_catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path / "browser"))
        subject, _account, match_refs = _clean_refs(state)
        result = state.record(1, "confirm", "browser decision", expected_match_refs=match_refs)
        assert all(row["ok"] for row in result["results"])
        assert result["results"][0]["identity_id"] is not None
        browser_end = _confirmed_end_state(database.connection)
        # The decided proposition left the pending queue.
        assert state.queue["totals"]["propositions"] == 1
        assert state.queue["totals"]["candidates"] == 1

    with CatalogDatabase(cli_catalog) as database:
        service = MatchReviewService(database)
        service.review(
            f"attribution:{_candidate_id_of(database.connection, subject)}",
            "confirmed",
            note="cli decision",
        )
        cli_end = _confirmed_end_state(database.connection)

    # Same ledger shape, same membership — the browser path IS the CLI path.
    assert browser_end == cli_end
    del _account


def _clean_refs(state: IdentityReviewState) -> tuple[int, int, list[str]]:
    """The clean proposition's (subject, account, match_refs) by position 1
    in the ordering (flagged orders first)."""
    proposition = state.queue["propositions"][1]
    subject = proposition["subject"]["entity_id"]
    account = proposition["target"].get("account_id")
    return subject, account, [row["match_ref"] for row in proposition["candidate_rows"]]


def _candidate_id_of(connection: sqlite3.Connection, subject_id: int) -> int:
    return int(
        connection.execute(
            "SELECT MIN(attribution_candidate_id) FROM attribution_match_candidates"
            " WHERE subject_attribution_id = ?",
            (subject_id,),
        ).fetchone()[0]
    )


def test_stale_decision_is_rejected_and_records_nothing(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        state = IdentityReviewState(database, _media_root(tmp_path))
        subject, _account, match_refs = _clean_refs(state)
        candidate_id = _candidate_id_of(connection, subject)
        # The candidate changed after the page loaded.
        connection.execute(
            "UPDATE attribution_match_candidates SET review_revision = review_revision + 1"
            " WHERE attribution_candidate_id = ?",
            (candidate_id,),
        )
        connection.commit()

        result = state.record(1, "confirm", None, expected_match_refs=match_refs)
        failures = [row for row in result["results"] if not row["ok"]]
        assert len(failures) == 1
        assert "stale" in failures[0]["error"]
        # Nothing was recorded: no decision row, the candidate stays pending.
        assert _confirmed_end_state(connection)["decisions"] == []
        assert (
            connection.execute(
                "SELECT current_state FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (candidate_id,),
            ).fetchone()[0]
            == "pending"
        )


def test_two_row_proposition_partial_failure_names_the_row(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # A second claimed spelling of the same URL family resolving to the
        # same account: a second candidate row on the SAME proposition.
        state = IdentityReviewState(database, _media_root(tmp_path))
        subject, account, _first_refs = _clean_refs(state)
        run_id = _seed_discovery_run(connection)
        second_reference = _seed_handle_reference(
            connection, "cleanartist_", resolved_account_id=account
        )
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/cleanartist_",
            subject_attribution_id=subject,
        )
        second_obs = _reference_observation(
            connection,
            run_id,
            second_reference,
            link,
            source_context="attribution.url",
            subject_attribution_id=subject,
        )
        second_candidate = _seed_candidate(
            connection,
            subject,
            target_account_id=account,
            target_reference_id=second_reference,
            evidence_observations=[(second_obs, link)],
        )
        connection.commit()
        state.refresh()
        proposition = state.queue["propositions"][1]
        match_refs = [row["match_ref"] for row in proposition["candidate_rows"]]
        assert len(match_refs) == 2

        # The second-sorted row changed after the page loaded.
        stale_ref = sorted(match_refs)[1]
        stale_id = int(stale_ref.split(":")[1])
        connection.execute(
            "UPDATE attribution_match_candidates SET review_revision = review_revision + 1"
            " WHERE attribution_candidate_id = ?",
            (stale_id,),
        )
        connection.commit()

        result = state.record(1, "confirm", None, expected_match_refs=match_refs)
        ok_rows = [row for row in result["results"] if row["ok"]]
        failed_rows = [row for row in result["results"] if not row["ok"]]
        assert len(ok_rows) == 1
        assert len(failed_rows) == 1
        assert failed_rows[0]["match_ref"] == stale_ref
        # The succeeded row is recorded and confirmed; the stale row is not.
        decided = connection.execute(
            "SELECT attribution_candidate_id, decision FROM attribution_candidate_decisions"
        ).fetchall()
        assert [int(row[0]) for row in decided] == [int(sorted(match_refs)[0].split(":")[1])]
        assert decided[0][1] == "confirmed"
        assert (
            connection.execute(
                "SELECT current_state FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (stale_id,),
            ).fetchone()[0]
            == "pending"
        )
        assert second_candidate > 0


# ── 4.1 launch wiring ─────────────────────────────────────────────────


def test_review_ui_registers_on_the_parser() -> None:
    from media_catalog.cli import build_parser

    parser = build_parser()
    arguments = parser.parse_args(
        ["review", "ui", "some-catalog.sqlite3", "--media-root", "/tmp/media", "--port", "8800"]
    )
    assert arguments.review_command == "ui"
    assert str(arguments.catalog) == "some-catalog.sqlite3"
    assert str(arguments.media_root) == "/tmp/media"
    assert arguments.port == 8800


def test_review_ui_dispatch_constructs_the_server(monkeypatch, tmp_path: Path) -> None:
    """The explicit launch command hands the catalog, media root, and port
    to the identity review server."""
    import argparse

    import media_catalog.labeling.server as server_module
    from media_catalog.cli_commands.review import execute

    calls: list[tuple] = []

    def fake_serve(catalog, media_root, *, port):
        calls.append((catalog, media_root, port))

    monkeypatch.setattr(server_module, "serve_identity_review", fake_serve)
    catalog = _review_catalog(tmp_path)
    media_root = _media_root(tmp_path)
    result = execute(
        argparse.Namespace(
            command="review",
            review_command="ui",
            catalog=catalog,
            media_root=media_root,
            port=8791,
            json=True,
        )
    )
    assert result["status"] == "stopped"
    assert calls == [(catalog, media_root, 8791)]


def test_review_ui_help_shows_launch_options(capsys) -> None:
    import pytest

    from media_catalog.cli import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["review", "ui", "--help"])
    out = capsys.readouterr().out
    assert "--media-root" in out
    assert "--port" in out
    assert "reviewed candidate contracts" in out


def test_speculative_preconnect_does_not_block_requests(tmp_path: Path) -> None:
    """A browser's speculative preconnect opens a socket without ever
    sending a request.  Without the handler socket timeout the
    single-threaded server blocks forever in the request readline and the
    whole interface hangs (found live against the browser); with it, the
    stalled connection is dropped and the next real request is served."""
    import socket
    from http.server import HTTPServer

    from media_catalog.labeling.server import create_identity_review_handler

    catalog = _review_catalog(tmp_path)
    media_root = _media_root(tmp_path)
    database = CatalogDatabase(catalog)
    try:
        state = IdentityReviewState(database, media_root)
        handler_class = create_identity_review_handler(state, media_root)
        assert handler_class.timeout is not None  # the fix under regression
        handler_class.timeout = 0.5  # drop stalled connections fast in-test
        server = HTTPServer(("127.0.0.1", 0), handler_class)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stalled = None
        try:
            # The speculative preconnect: accepted, no bytes ever sent.
            stalled = socket.create_connection(("127.0.0.1", port), timeout=5)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                timeout=10,
            ) as client:
                page = client.get("/")
                assert page.status_code == 200
                assert "artist identity review" in page.text
        finally:
            if stalled is not None:
                stalled.close()
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
    finally:
        database.close()
