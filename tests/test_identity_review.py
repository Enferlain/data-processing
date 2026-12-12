"""The artist identity review mode (change ``add-artist-identity-review``):
session navigation and page data, rendered pages, the localhost server
routes, and the decision path through the existing review contracts."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

import httpx
import pytest
from test_review_queue import (
    AUG,
    JAN,
    JUN,
    LATER,
    NOW,
    _catalog,
    _reference_observation,
    _seed_account,
    _seed_candidate,
    _seed_discovery_run,
    _seed_entity,
    _seed_fetch_account_run,
    _seed_handle_reference,
    _seed_identity,
    _seed_link_observation,
    _seed_post,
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
        # Lane ordering (finding 7): the immediately confirmable head
        # leads; the merge-conflict proposition trails in its lane.
        head = state.current()
        assert head is not None
        assert head["lane"] == "confirmable"
        assert head["flags"]["merge_conflict"] is False
        state.advance(1)
        second = state.current()
        assert second is not None
        assert second["lane"] == "conflict"
        assert second["flags"]["merge_conflict"] is True
        # The cursor clamps at both ends of the visible slice.
        state.advance(5)
        assert state.current() is not None
        state.advance(-10)
        first = state.current()
        assert first is not None and first["lane"] == "confirmable"

        # A lane view narrows navigation to that lane's slice only: within
        # the conflict lane, the conflict proposition is both first and
        # last, and advancing never leaves the lane.
        state.set_view("conflict", deferred_only=False)
        pos, visible_total = state._visible_position()
        assert (pos, visible_total) == (1, 1)
        state.advance(1)
        current = state.current()
        assert current is not None and current["lane"] == "conflict"


def test_page_data_names_both_sides(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path))
        # The actionable head is the clean account-target proposition.
        page = state.page()
        assert page is not None
        # Subject side: primary name, alias, platform.
        assert "cleanartist" in page
        assert "artist_alias" in page
        assert "danbooru" in page
        # Target side: handle, display name, bio, website — as clickable
        # links where present.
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
        # The actionable head: the lane badge says the proposition is
        # ready to confirm, the plain statement names both sides, and the
        # lane chips offer the queue slices.
        assert "ready to confirm" in page
        assert "is claimed to be the x account" in page
        assert "<b>cleanartist</b>" in page
        assert "/?lane=" in page
        assert "deferred (" in page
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
        # An account-target proposition CAN take the confirm decision: the
        # button is enabled and the JS guard is permissive.
        assert (
            "onclick=\"decide('confirm')\"" in page
            and " disabled" not in page.split("decide('confirm')")[0][-30:]
        )
        assert "!true" in page

        # The conflict proposition is one advance away (its lane trails the
        # actionable head): its badge and legend explain the merge conflict.
        state.advance(1)
        conflict_page = state.page()
        assert conflict_page is not None
        assert "merge conflict" in conflict_page
        assert "both sides already belong to different confirmed identities" in conflict_page


def test_artwork_panes_reference_the_shared_media_routes(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path, with_media=True)
    with CatalogDatabase(catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path))
        # The actionable head IS the clean media proposition (its target
        # account authored the media post) — no navigation needed.
        page = state.page()
        assert page is not None
        assert "/remote-media/" in page
        # The artwork grid states its attribution totals honestly.
        assert "target works — 1 post(s) attributed" in page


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
        # Confirm is disabled; the in-review bind panel presents the
        # temporal evidence and an explicit approval button.
        assert 'class="hot" disabled onclick="decide(\'confirm\')"' in page
        assert "bind approval — temporal evidence" in page
        assert f"bind handle to account {account}" in page
        assert f"retarget to account {account}" in page
        assert "Binding is a separate reviewed decision" in page
        # The candidate account's window and classification are shown.
        assert f"<td>account {account}</td>" in page
        assert "historical" in page
        # The temporal legend explains the reuse shape explicitly.
        assert "historically plausible, not provable at claim time" in page
        # The JS guard is non-permissive for this target shape, the bind
        # handler is wired with the reference and account ids, and the
        # bind shortcut is armed.
        assert "!false" in page
        assert "&& true)" in page  # BINDABLE substituted for this bindable handle
        assert "function doBind(" in page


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
        index, subject, _account, match_refs = _clean_refs(state)
        result = state.record(index, "confirm", "browser decision", expected_match_refs=match_refs)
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


def _clean_refs(state: IdentityReviewState) -> tuple[int, int, int, list[str]]:
    """The clean proposition located by its subject label (never by
    position — lane ordering puts confirmable propositions first, so the
    clean artist leads the queue): returns (queue_index, subject, account,
    match_refs)."""
    for index, proposition in enumerate(state.queue["propositions"]):
        if proposition["subject"]["label"] == "cleanartist@danbooru":
            return (
                index,
                proposition["subject"]["entity_id"],
                proposition["target"].get("account_id"),
                [row["match_ref"] for row in proposition["candidate_rows"]],
            )
    raise AssertionError("clean proposition not found in queue")


def _candidate_id_of(connection: sqlite3.Connection, subject_id: int) -> int:
    return int(
        connection.execute(
            "SELECT MIN(attribution_candidate_id) FROM attribution_match_candidates"
            " WHERE subject_attribution_id = ?",
            (subject_id,),
        ).fetchone()[0]
    )


def test_dossier_confirms_claims_of_one_artist_in_place(tmp_path: Path) -> None:
    """The dossier lists every pending claim of its artist (operator
    follow-up): a claim the operator knows is correct is confirmable right
    there through the same reviewed /decide contract, a bind-needed claim
    links into the queue instead of a button, and the subject pin keeps
    the dossier on one artist across decisions."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "dualartist", [])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(
            connection,
            account,
            observed_at=NOW,
            handle="dualartist",
            display_name="Dual Artist",
        )
        resolved = _seed_handle_reference(connection, "dualartist", resolved_account_id=account)
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/dualartist",
            subject_attribution_id=subject,
        )
        clean_obs = _reference_observation(
            connection,
            run_id,
            resolved,
            link,
            source_context="attribution.url",
            subject_attribution_id=subject,
        )
        _seed_candidate(
            connection,
            subject,
            target_account_id=account,
            target_reference_id=resolved,
            evidence_observations=[(clean_obs, link)],
        )
        # A second claim of the same artist on a bare handle an account
        # demonstrably held historically — confirm cannot land on it yet.
        holder = _seed_account(connection, "x", "901")
        _seed_snapshot(connection, holder, observed_at=LATER, handle="dual_handle")
        bare = _seed_handle_reference(connection, "dual_handle")
        _obs2, link2 = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/dual_handle",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        bare_obs = _reference_observation(
            connection,
            run_id,
            bare,
            link2,
            source_context="attribution.url",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _seed_candidate(
            connection, subject, target_reference_id=bare, evidence_observations=[(bare_obs, link2)]
        )
        # A claim of a different artist — the pin must hold the dossier on
        # the first artist even while the cursor sits on this one.
        other_subject = _seed_entity(connection, "danbooru", "d:2", "other_artist", [])
        dead = _seed_handle_reference(connection, "unrelated_handle")
        _seed_candidate(connection, other_subject, target_reference_id=dead)
        connection.commit()

        state = IdentityReviewState(database, _media_root(tmp_path))
        claims = [
            (index, proposition)
            for index, proposition in enumerate(state.queue["propositions"])
            if proposition["subject"]["entity_id"] == subject
        ]
        assert len(claims) == 2
        confirmable = [entry for entry in claims if entry[1].get("confirmable")]
        bindable = [entry for entry in claims if not entry[1].get("confirmable")]
        assert len(confirmable) == 1 and len(bindable) == 1
        confirm_index, confirm_proposition = confirmable[0]
        bind_index = bindable[0][0]
        match_refs = [row["match_ref"] for row in confirm_proposition["candidate_rows"]]
        refs_map = {str(confirm_index): match_refs}

        page = state.dossier_page()
        assert page is not None
        # The confirmable claim carries the reviewed confirm button keyed to
        # its queue index; the script posts exactly the queue-page payload.
        assert f'<button class="hot" data-index="{confirm_index}">confirm</button>' in page
        assert f"var claimRefs = {json.dumps(refs_map)};" in page
        assert "records the reviewed confirm on this claim only" in page
        # The bind-needed claim gets no button — the honest block text and a
        # link into the queue where the reviewed bind is.
        assert f'<button class="hot" data-index="{bind_index}">confirm</button>' not in page
        assert f'<a href="/goto?i={bind_index}">review in queue</a>' in page
        assert "confirmation needs the reviewed bind first" in page
        # Confirming from the dossier stays on this artist's dossier.
        assert f'"/dossier?subject={subject}"' in page
        # The dossier's temp-scratch writes must not leak an open
        # transaction — the next reviewed decision would fail the
        # nested-transaction guard (live bug from the operator's pass:
        # every confirm after visiting the dossier 500'd once).
        assert not connection.in_transaction

        # The subject pin holds the dossier on one artist even when the
        # cursor points at another proposition.
        other = next(
            index
            for index, proposition in enumerate(state.queue["propositions"])
            if proposition["subject"]["entity_id"] != subject
        )
        state.cursor = other
        pinned = state.dossier_page(subject_id=subject)
        assert pinned is not None
        assert f"artist dossier · attribution:{subject}" in pinned

        # The dossier button's exact decision path: the same record() call
        # the queue page's decide() makes.  After it lands, the dossier
        # re-renders with only the bind-needed claim remaining.
        result = state.record(
            confirm_index,
            "confirm",
            "known correct from the dossier",
            expected_match_refs=match_refs,
        )
        assert all(row["ok"] for row in result["results"])
        after = state.dossier_page(subject_id=subject)
        assert after is not None
        assert "review in queue" in after
        assert "data-index=" not in after
        end = _confirmed_end_state(database.connection)
        assert [decision for decision, _generation in end["decisions"]] == ["confirmed"]
        assert subject in [row[1] for row in end["membership"]]


def test_stale_decision_is_rejected_and_records_nothing(tmp_path: Path) -> None:
    catalog = _review_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        state = IdentityReviewState(database, _media_root(tmp_path))
        index, subject, _account, match_refs = _clean_refs(state)
        candidate_id = _candidate_id_of(connection, subject)
        # The candidate changed after the page loaded.
        connection.execute(
            "UPDATE attribution_match_candidates SET review_revision = review_revision + 1"
            " WHERE attribution_candidate_id = ?",
            (candidate_id,),
        )
        connection.commit()

        result = state.record(index, "confirm", None, expected_match_refs=match_refs)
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
        _index, subject, account, _first_refs = _clean_refs(state)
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
        index, _subject, _account, match_refs = _clean_refs(state)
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

        result = state.record(index, "confirm", None, expected_match_refs=match_refs)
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


# ── operator follow-up round 2: bind flow, lanes, goto, deferred ──────


MID = "2026-03-01T00:00:00Z"


def _bindable_catalog(tmp_path: Path) -> tuple[Path, int, int]:
    """Two propositions: `cleanartist@danbooru` is an immediately
    confirmable resolved-account claim (lane confirmable, no name match),
    and `bindme@danbooru` is a needs_binding claim — the artist's
    directory claims the X handle `bindme`, which account 900 demonstrably
    holds with the claim inside the observation window.  After a bind the
    retargeted `bindme` proposition name-matches its account and sorts
    AHEAD of cleanartist, so a cursor that stayed put would land on the
    WRONG proposition — the regression the live catalog caught.  Returns
    (catalog, reference_id, account_id)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # The confirmable proposition that outranks the handle claim today.
        clean_entity = _seed_entity(connection, "danbooru", "d:2", "cleanartist", [])
        clean_account = _seed_account(connection, "x", "901")
        _seed_snapshot(connection, clean_account, observed_at=NOW, handle="unrelated")
        _seed_candidate(connection, clean_entity, target_account_id=clean_account)
        # The needs_binding proposition.
        subject = _seed_entity(connection, "danbooru", "d:1", "bindme", [])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=NOW, handle="bindme")
        _seed_snapshot(connection, account, observed_at=LATER, handle="bindme")
        reference = _seed_handle_reference(connection, "bindme")
        _obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/bindme",
            observed_at=MID,
            subject_attribution_id=subject,
        )
        obs = _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=MID,
            subject_attribution_id=subject,
        )
        _seed_candidate(
            connection, subject, target_reference_id=reference, evidence_observations=[(obs, link)]
        )
        connection.commit()
    return catalog, reference, account


def test_bind_retargets_refreshes_and_stays_on_the_proposition(tmp_path: Path) -> None:
    """Finding 2: the in-review bind goes through the existing binding
    service, resolves the reference, retargets the pending candidate to
    its account, refreshes the queue, and the cursor FOLLOWS the
    retargeted proposition — which re-sorts ahead of the confirmable
    candidate that outranked it before — ready for the separate confirm
    decision."""
    catalog, reference, account = _bindable_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        state = IdentityReviewState(database, _media_root(tmp_path))
        # cleanartist (confirmable, index 0) outranks the handle claim
        # (needs_binding, index 1) before the bind.
        assert state.current()["subject"]["label"] == "cleanartist@danbooru"
        state.goto(1)
        proposition = state.current()
        assert proposition is not None
        assert proposition["lane"] == "needs_binding"
        assert proposition["confirmable"] is False

        result = state.bind(reference, account, "browser bind")
        assert result["bound"] is True
        assert result["candidates_retargeted"] == 1

        # The service's own effects: binding decision recorded, reference
        # resolved, candidate retargeted — never a silent frontend write.
        assert (
            connection.execute(
                "SELECT resolved_account_id FROM platform_references"
                " WHERE platform_reference_id = ?",
                (reference,),
            ).fetchone()[0]
            == account
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM handle_binding_decisions"
                " WHERE platform_reference_id = ? AND decision = 'bound'",
                (reference,),
            ).fetchone()[0]
            == 1
        )
        assert (
            connection.execute(
                "SELECT target_account_id FROM attribution_match_candidates"
                " WHERE target_reference_id = ?",
                (reference,),
            ).fetchone()[0]
            == account
        )

        # Refreshed and located: the same proposition, now confirmable.
        current = state.current()
        assert current is not None
        assert current["target"]["kind"] == "account"
        assert current["target"]["account_id"] == account
        assert current["lane"] == "confirmable"
        assert current["confirmable"] is True


def test_bind_fails_closed_without_temporal_evidence(tmp_path: Path) -> None:
    """The binding service's fail-closed rule rides through the browser:
    binding to an account whose history never showed the handle records
    nothing and the proposition stays needs_binding."""
    catalog, reference, _account = _bindable_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        stranger = _seed_account(connection, "x", "902")
        _seed_snapshot(connection, stranger, observed_at=NOW, handle="someone_else")
        connection.commit()
        state = IdentityReviewState(database, _media_root(tmp_path))
        with pytest.raises(ValueError, match="temporal evidence"):
            state.bind(reference, stranger, None)
        assert (
            connection.execute(
                "SELECT resolved_account_id FROM platform_references"
                " WHERE platform_reference_id = ?",
                (reference,),
            ).fetchone()[0]
            is None
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM handle_binding_decisions WHERE platform_reference_id = ?",
                (reference,),
            ).fetchone()[0]
            == 0
        )


def test_server_bind_goto_and_deferred_routes(tmp_path: Path) -> None:
    """HTTP-level: POST /bind runs the reviewed bind, /goto jumps to a
    related proposition, and the lane/deferred query params select the
    visible slice."""
    catalog, reference, account = _bindable_catalog(tmp_path)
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
    server, _database, _state = holder
    port = server.server_address[1]
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
            # The needs_binding page (index 1; cleanartist is at 0)
            # offers the bind panel.
            page = client.get("/goto?i=1")
            assert "bind approval" in page.text
            assert "bindme" in page.text

            # The reviewed bind lands through the server.
            bound = client.post("/bind", json={"reference_id": reference, "account_id": account})
            assert bound.status_code == 200
            payload = json.loads(bound.text)
            assert payload["candidates_retargeted"] == 1

            # After the bind, the page re-renders the same proposition as a
            # confirmable account target.
            page = client.get("/")
            assert "ready to confirm" in page.text
            assert "onclick=\"decide('confirm')\"" in page.text

            # Bad binds fail closed through the route.
            failed = client.post("/bind", json={"reference_id": reference, "account_id": 99999})
            assert failed.status_code in (400, 500)

            # Lane chips and goto navigation work.
            lane_view = client.get("/?lane=needs_binding")
            assert "No pending propositions remain in lane 'needs_binding'" in lane_view.text
            goto = client.get("/goto?i=0")
            assert goto.status_code == 200
            # The explicit jump clears the lane view: it lands on the
            # requested proposition (index 0 = the retargeted bindme),
            # not a snap back into the (empty) lane slice.
            assert "bindme" in goto.text
            assert "ready to confirm" in goto.text
            bad_goto = client.get("/goto?i=abc")
            assert bad_goto.status_code == 400

            # The deferred view names its scope (nothing deferred yet).
            deferred_view = client.get("/?deferred=1")
            assert "queue empty" in deferred_view.text
            assert "in the deferred view" in deferred_view.text

            # The chips' own vocabulary: ?lane=all is the unfiltered view.
            all_view = client.get("/?lane=all")
            assert "ready to confirm" in all_view.text
            # In-page navigation carries the active view (j/k, prev/next,
            # decision redirects): each page embeds its view query.
            assert 'var viewQuery = "";' in all_view.text
            lane_page = client.get("/?lane=confirmable")
            assert 'var viewQuery = "?lane=confirmable"' in lane_page.text

            # A defer recorded from the browser lands in the deferred
            # view, and that page carries its own view query too.
            queue = json.loads(client.get("/queue.json").text)
            refs = [row["match_ref"] for row in queue["propositions"][0]["candidate_rows"]]
            decided = client.post(
                "/decide",
                json={"proposition": 0, "decision": "defer", "match_refs": refs},
            )
            assert decided.status_code == 200
            deferred_now = client.get("/?deferred=1")
            assert "bindme" in deferred_now.text
            assert 'var viewQuery = "?deferred=1"' in deferred_now.text
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_stable_id_reference_renders_ready_to_confirm_without_bind_panel(
    tmp_path: Path,
) -> None:
    """The live haku89 case: a stable-id (numeric pixiv id) claim is
    confirmable through the service's own materialization, and the page
    must say so — no contradictory unresolvable reason, no bind panel, no
    bind shortcut."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        entity = _seed_entity(connection, "danbooru", "d:1", "stable_artist", [])
        reference = _seed_handle_reference(connection, "9153585", identifier_kind="stable_id")
        _seed_candidate(connection, entity, target_reference_id=reference)
        connection.commit()
        state = IdentityReviewState(database, _media_root(tmp_path))
        page = state.page()
        assert page is not None
        assert "stable id" in page
        assert "confirm materializes it" in page
        assert "ready to confirm" in page  # CSS uppercases it on display
        assert "onclick=\"decide('confirm')\"" in page
        assert "bind approval" not in page
        assert "unresolvable today" not in page
        assert "BIND_REFERENCE_ID" not in page  # substitutions intact
        assert "'b' && false" in page  # the bind shortcut is gated off
        # Decisions give immediate feedback and cannot double-submit
        # (the operator's dead-click report: the POST is synchronous and
        # slow on the live catalog — without feedback it looks broken).
        assert "var inFlight" in page
        assert "setButtonsDisabled(true)" in page
        assert "recording ' + decision" in page
        # The rendered page's script must PARSE — string pins passed while
        # a template edit once mangled the if/else and killed every
        # button on the live page.
        import shutil
        import subprocess

        node = shutil.which("node")
        if node is not None:
            import re

            block = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
            path = tmp_path / "page_script.js"
            path.write_text(block)
            subprocess.run([node, "--check", str(path)], check=True)


# ── operator follow-up round 3: circularity, bind impact, deferral ───


def _historical_two_claim_catalog(tmp_path: Path) -> tuple[Path, int, int]:
    """Two artist entities claim one x handle; account 900 held it in
    January and renamed away in June, and the directory claim was observed
    in August — HISTORICAL corroboration, the exact shape the bind panel
    must not overstate.  Returns (catalog, reference_id, account_id)."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        first = _seed_entity(connection, "danbooru", "d:1", "hist_first", [])
        second = _seed_entity(connection, "e621", "e:1", "hist_second", [])
        run_id = _seed_discovery_run(connection)
        account = _seed_account(connection, "x", "900")
        _seed_snapshot(connection, account, observed_at=JAN, handle="histhandle")
        _seed_snapshot(connection, account, observed_at=JUN, handle="renamed_now")
        reference = _seed_handle_reference(connection, "histhandle")
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/histhandle",
            observed_at=AUG,
            subject_attribution_id=first,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=AUG,
            subject_attribution_id=first,
        )
        _seed_candidate(
            connection, first, target_reference_id=reference, evidence_observations=[(obs, link)]
        )
        _seed_candidate(connection, second, target_reference_id=reference)
        connection.commit()
    return catalog, reference, account


def test_bind_panel_discloses_historical_honesty_and_reference_wide_impact(
    tmp_path: Path,
) -> None:
    """Round 3, finding 2: the bind panel shows the OTHER pending claim the
    bind retargets (the decision is reference-wide) and states that
    historical agreement is not proven ownership at claim time — the same
    window policy the binding service enforces."""
    catalog, _reference, _account = _historical_two_claim_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        state = IdentityReviewState(database, _media_root(tmp_path))
        page = state.page()
        assert page is not None
        assert "bind approval" in page
        assert "historical agreement is not proven ownership at claim time" in page
        assert "this bind also retargets the other pending claim(s)" in page
        assert "hist_second@e621" in page  # the other claiming artist
        # The evidence table shows the rename the window policy derived.
        assert "renamed" in page or "(now: renamed_now)" in page


def test_bound_handle_artwork_renders_as_inferred_not_confirmed(tmp_path: Path) -> None:
    """Round 3, finding 1: the subject's grid shows only confirmed
    attribution; artwork from an account the subject's claimed handle
    resolved to renders in a clearly labeled INFERRED section and never
    leaks into the subject's confirmed count or shared works."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "inferred_artist", [])
        proposed = _seed_account(connection, "x", "901")
        bound = _seed_account(connection, "x", "900")
        _seed_post(connection, "x", "p-bound", bound)
        _seed_post(connection, "x", "p-proposed", proposed)
        reference = _seed_handle_reference(connection, "inferred_handle", resolved_account_id=bound)
        run_id = _seed_discovery_run(connection)
        obs, link = _seed_link_observation(
            connection,
            run_id,
            source_context="attribution.url",
            original_url="https://x.com/inferred_handle",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _reference_observation(
            connection,
            run_id,
            reference,
            link,
            source_context="attribution.url",
            observed_at=NOW,
            subject_attribution_id=subject,
        )
        _seed_candidate(
            connection,
            subject,
            target_account_id=proposed,
            target_reference_id=reference,
            evidence_observations=[(obs, link)],
        )
        connection.commit()

        state = IdentityReviewState(database, _media_root(tmp_path))
        page = state.page()
        assert page is not None
        assert "subject works — 0 post(s) attributed" in page
        assert "no known artwork through confirmed attribution" in page
        assert "inferred through bound handles — not confirmed membership: 1 post(s)" in page
        # The proposed target stays the target side; no shared works.
        assert "target works — 1 post(s) attributed" in page
        assert "no shared works found" in page


def test_deferred_proposition_leaves_the_default_view_until_revisited(tmp_path: Path) -> None:
    """Round 3, finding 4: after a defer, the proposition leaves ordinary
    review (default and lane views) and returns through the deferred
    view; the queue-empty page points the operator there; materially new
    evidence (generation advanced) re-admits it to ordinary review."""
    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        keep = _seed_entity(connection, "danbooru", "d:1", "keep_artist", [])
        keep_reference = _seed_handle_reference(connection, "keep_handle")
        gone_reference = _seed_handle_reference(connection, "gone_handle")
        _seed_candidate(connection, keep, target_reference_id=keep_reference)
        gone_candidate = _seed_candidate(connection, keep, target_reference_id=gone_reference)
        connection.commit()

        MatchReviewService(database).review(f"attribution:{gone_candidate}", "pending")
        state = IdentityReviewState(database, _media_root(tmp_path))
        page = state.page()
        assert page is not None
        assert "keep_artist" in page
        assert "gone_handle" not in page  # not even as a related-proposition link
        assert "also pending" not in page
        assert "1 / 1 visible" in page

        # An empty lane view points to the deferred propositions.
        state.set_view("confirmable", deferred_only=False)
        page = state.page()
        assert page is not None
        assert "1 proposition(s) you deferred are waiting in the deferred view" in page

        # Lane views hide it too — not even as a related-proposition link.
        state.set_view("unresolved", deferred_only=False)
        page = state.page()
        assert page is not None
        assert "gone_handle" not in page

        # The deferred view is the way back.
        state.set_view(None, deferred_only=True)
        page = state.page()
        assert page is not None
        assert "gone_handle" in page
        assert "previously deferred" in page

        # Materially new evidence re-admits it to ordinary review.
        state.set_view(None, deferred_only=False)
        connection.execute(
            "UPDATE attribution_match_candidates SET evidence_generation = 2"
            " WHERE attribution_candidate_id = ?",
            (gone_candidate,),
        )
        connection.commit()
        state.refresh()
        assert state.queue["totals"]["deferred"] == 0
        assert state.queue["totals"]["by_lane"]["unresolved"] == 2


def test_state_refresh_with_shared_cache_matches_a_fresh_build(tmp_path: Path) -> None:
    """The review state keeps ONE handle-corroboration cache across
    rebuilds (decisions are otherwise ~15s against the live catalog —
    the operator's dead-click report).  The cache must be invisible:
    a decision-and-refresh cycle on the same state produces the same
    queue a fresh, uncached build produces."""
    from media_catalog.projections.review_queue import build_review_queue

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        subject = _seed_entity(connection, "danbooru", "d:1", "cache_artist", [])
        reference = _seed_handle_reference(connection, "cache_handle")
        _seed_candidate(connection, subject, target_reference_id=reference)
        connection.commit()

        state = IdentityReviewState(database, _media_root(tmp_path))
        # Prime the cache with the initial build, then defer through the
        # state (the recorded service path) and refresh.
        state._corroborator.for_reference(reference)
        refs = [row["match_ref"] for row in state.current()["candidate_rows"]]
        state.record(state.cursor, "defer", None, expected_match_refs=refs)
        state.refresh()

        fresh = build_review_queue(connection)
        assert state.queue["propositions"] == fresh["propositions"]
        assert state.queue["totals"] == fresh["totals"]
        assert state.queue["totals"]["deferred"] == 1


def test_unresolved_reason_names_the_acquisition_status(tmp_path: Path) -> None:
    """The operator should never have to discover that an unresolved
    profile is actually active — the unresolved page says WHY the claim
    is unresolvable: never probed (with the exact acquisition command),
    probed and not-found, or transport-failed (retry), reading the live
    probe ledger rather than a generic apology."""

    catalog = _catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        never = _seed_entity(connection, "danbooru", "d:1", "never_artist", [])
        never_ref = _seed_handle_reference(connection, "never_handle")
        _seed_candidate(connection, never, target_reference_id=never_ref)
        gone = _seed_entity(connection, "danbooru", "d:2", "gone_artist", [])
        gone_ref = _seed_handle_reference(connection, "gone_handle")
        _seed_candidate(connection, gone, target_reference_id=gone_ref)
        missed = _seed_entity(connection, "danbooru", "d:6", "missed_artist", [])
        missed_ref = _seed_handle_reference(connection, "missed_handle")
        _seed_candidate(connection, missed, target_reference_id=missed_ref)
        dead = _seed_entity(connection, "danbooru", "d:7", "dead_artist", [])
        dead_ref = _seed_handle_reference(connection, "dead_handle")
        _seed_candidate(connection, dead, target_reference_id=dead_ref)
        flaky = _seed_entity(connection, "danbooru", "d:3", "flaky_artist", [])
        flaky_ref = _seed_handle_reference(connection, "flaky_handle")
        _seed_candidate(connection, flaky, target_reference_id=flaky_ref)
        _seed_fetch_account_run(connection, "gone_handle", status="failed", outcome="unavailable")
        _seed_fetch_account_run(connection, "missed_handle", status="failed", outcome="unavailable")
        _seed_fetch_account_run(
            connection,
            "missed_handle",
            status="complete",
            outcome="success",
            operation="check_existence",
        )
        _seed_fetch_account_run(connection, "dead_handle", status="failed", outcome="unavailable")
        _seed_fetch_account_run(
            connection,
            "dead_handle",
            status="complete",
            outcome="unavailable",
            operation="check_existence",
        )
        _seed_fetch_account_run(
            connection, "flaky_handle", status="failed", outcome="transient_provider"
        )
        connection.commit()

        state = IdentityReviewState(database, _media_root(tmp_path))
        queue = state.queue["propositions"]

        # Each claim renders its own acquisition-aware reason.
        for handle, expected in (
            ("never_handle", "never submitted to the X profile lookup"),
            (
                "gone_handle",
                "Run `catalog x-enrich existence <catalog>` for the second-source verdict",
            ),
            (
                "missed_handle",
                "X's own embed endpoint confirms the account behind this handle is",
            ),
            (
                "dead_handle",
                "BOTH the FxTwitter profile lookup and X's own embed endpoint return",
            ),
            ("flaky_handle", "failed in transport for this handle"),
        ):
            index = next(
                i for i, p in enumerate(queue) if p["target"].get("claimed_handle") == handle
            )
            state.goto(index)
            page = state.page()
            assert page is not None
            assert expected in page
            # The target panel carries the probe history as a fact row.
            assert "profile lookup:" in page


def test_bind_evidence_equals_the_canonical_policy_window(tmp_path: Path) -> None:
    """Bead data-processing-gdn: the binding service derives its recorded
    evidence from the CANONICAL handle policy — the ledger's window and
    claim time equal reference_corroboration's candidate fields exactly
    (case-insensitive handle match and snapshot-id tie-breaking included),
    so the service and the projection can never drift apart again."""
    from media_catalog.projections.handle_resolution import reference_corroboration

    catalog, reference, account = _bindable_catalog(tmp_path)
    with CatalogDatabase(catalog) as database:
        connection = database.connection
        # A case-differing earlier spelling of the same handle: through the
        # shared policy (lower() matching) the window must open here —
        # strictly before every fixture observation (JAN equals NOW).
        earliest = "2025-12-01T00:00:00Z"
        _seed_snapshot(connection, account, observed_at=earliest, handle="BindMe")
        connection.commit()

        outcome = MatchReviewService(database).bind_handle_reference(
            reference, account, note="equivalence"
        )
        corroboration = reference_corroboration(connection, reference)
        candidate = corroboration["candidates"][0]
        assert candidate["account_id"] == account
        ledger = connection.execute(
            """SELECT evidence_first_observed_at, evidence_last_observed_at,
                      claim_observed_at
                 FROM handle_binding_decisions
                WHERE platform_reference_id = ?""",
            (reference,),
        ).fetchone()
        assert tuple(ledger) == (
            candidate["first_observed_at"],
            candidate["last_observed_at"],
            corroboration["claim_observed_at"],
        )
        assert tuple(ledger) == (
            outcome["evidence_first_observed_at"],
            outcome["evidence_last_observed_at"],
            outcome["claim_observed_at"],
        )
        # The window opened at the case-differing earliest observation.
        assert ledger[0] == earliest
