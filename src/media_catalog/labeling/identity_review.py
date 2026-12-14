"""The artist identity review mode of the localhost application (change
``add-artist-identity-review``).

``IdentityReviewState`` is the session facade: it builds the shared
review-queue projection at session start, owns the cursor over the
projection's ordering, assembles per-proposition page data (profiles,
evidence, flags, representative artworks, dossier entry), and applies
decisions through the EXISTING ``MatchReviewService`` contracts — one call
per consolidated candidate row, with the service's own optimistic
concurrency as the enforcement.  Rendering is pure string generation in
the ``render.py`` style: no database or filesystem access.

Work-identity pair labeling is untouched: separate queue, separate
routes, separate decision ledgers.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from media_catalog.labeling.media import resolve_post_media
from media_catalog.labeling.render import render_post_view
from media_catalog.labeling.sankaku import SankakuDisplayResolver
from media_catalog.projections.review_queue import _HandleCorroboration, build_review_queue

#: ``resolve_post_media`` kinds that display actual media (local storage or
#: a bounded remote fetch through the shared routes).
_USABLE_MEDIA_KINDS = frozenset({"local", "remote"})

#: Browser decisions → the candidate review states the service accepts.
_DECISION_STATES = {"confirm": "confirmed", "reject": "rejected", "defer": "pending"}


class IdentityReviewState:
    """Session state for the artist identity review mode: the shared queue
    projection, the review cursor, page-data assembly, and the decision
    path through the existing review service."""

    def __init__(self, database: Any, media_root: Path) -> None:
        self.database = database
        self.connection = database.connection
        self.media_root = media_root
        self._matched_root_ids = _find_matching_managed_roots(self.connection, media_root)
        self.sankaku_media = SankakuDisplayResolver()
        # One corroboration cache for the whole session (decisions never
        # touch the policy's inputs): a confirm/reject/defer rebuild costs
        # a bounded pass instead of re-deriving every claimed handle's
        # temporal evidence.  bind() invalidates the reference it binds.
        self._corroborator = _HandleCorroboration(self.connection)
        self.queue = build_review_queue(
            self.connection, state="pending", corroborator=self._corroborator
        )
        self.cursor = 0
        self.lane: str | None = None
        self.deferred_only = False
        self._located_reference_id: int | None = None
        self._located_subject_id: int | None = None

    # ── navigation ─────────────────────────────────────────────────────

    def refresh(self) -> None:
        """Rebuild the queue from candidate state (after decisions/binds).
        The cursor stays put — it now points at the proposition that took
        the decided one's place — is clamped to the queue, and a located
        target (a just-bound reference) keeps the operator on the same
        proposition, preferring the same subject when two propositions
        claim the bound reference; an active lane or deferred view
        re-snaps the cursor into the visible slice."""
        located = self._located_reference_id
        located_subject = self._located_subject_id
        self.queue = build_review_queue(
            self.connection, state="pending", corroborator=self._corroborator
        )
        self._located_reference_id = None
        self._located_subject_id = None
        self.cursor = max(0, min(self.cursor, len(self.queue["propositions"]) - 1))
        if located is not None:
            self._locate_reference(located, preferred_subject=located_subject)
        self._snap_into_view()

    def current(self) -> dict[str, Any] | None:
        propositions = self.queue["propositions"]
        if not self._valid_cursor():
            return None
        return propositions[self.cursor]

    def _valid_cursor(self) -> bool:
        return 0 <= self.cursor < len(self.queue["propositions"])

    # Lane and deferred filters select the VISIBLE slice of the ordered
    # queue (finding 7): the default view is the full lane-ordered queue —
    # actionable candidates first — and lane chips / the deferred view let
    # the operator work one slice at a time.
    def set_view(self, lane: str | None, deferred_only: bool) -> None:
        # The chips call the unfiltered view "all" (the all chip links to
        # bare "/"): honor `?lane=all` the same way rather than filtering
        # for a nonexistent lane and rendering an empty page.
        self.lane = None if lane in (None, "all") else lane
        self.deferred_only = deferred_only
        self._snap_into_view()

    def _snap_into_view(self) -> None:
        """Keep the cursor inside the visible slice: switching to a lane or
        deferred view (or a refresh that decided the current proposition)
        moves the cursor to the nearest visible proposition instead of
        rendering a hidden one at position 0."""
        visible = self._visible()
        if not visible:
            return
        indexes = [index for index, _proposition in visible]
        if self.cursor in indexes:
            return
        after = [index for index in indexes if index > self.cursor]
        self.cursor = min(after) if after else indexes[-1]

    def _visible(self) -> list[tuple[int, dict[str, Any]]]:
        propositions = self.queue["propositions"]
        visible = []
        for index, proposition in enumerate(propositions):
            if self.lane is not None and proposition["lane"] != self.lane:
                continue
            if self.deferred_only:
                # The deferred view: only previously deferred propositions.
                if not proposition["deferred"]:
                    continue
            elif proposition["deferred"]:
                # Ordinary active review hides deferred propositions
                # (operator follow-up round 3, finding 4): a defer is a
                # revisit-later — the proposition returns only through
                # this view or when materially new evidence (its
                # generation advanced) clears the deferral.
                continue
            visible.append((index, proposition))
        return visible

    def _visible_position(self) -> tuple[int, int]:
        """(1-based visible position, visible total) for the cursor."""
        visible = self._visible()
        for order, (index, _proposition) in enumerate(visible):
            if index == self.cursor:
                return order + 1, len(visible)
        return 0, len(visible)

    def advance(self, delta: int) -> None:
        visible = self._visible()
        if not visible:
            return
        positions = [index for index, _ in visible]
        try:
            spot = positions.index(self.cursor)
        except ValueError:
            spot = 0
        spot = max(0, min(len(visible) - 1, spot + delta))
        self.cursor = visible[spot][0]

    def goto(self, index: int) -> None:
        if 0 <= index < len(self.queue["propositions"]):
            self.cursor = index

    def locate_reference(self, reference_id: int) -> bool:
        """Move the cursor to the proposition claiming this reference."""
        return self._locate_reference(reference_id)

    def _locate_reference(self, reference_id: int, *, preferred_subject: int | None = None) -> bool:
        """Move the cursor to the proposition claiming this reference —
        a bare handle target (reference_id) or an account the reference
        retargeted into (reference_ids).  When several propositions claim
        it (two artist entries citing the same handle), prefer the one
        for ``preferred_subject`` so a bind keeps the operator on the
        proposition they bound from, falling back to the first match."""
        wanted = int(reference_id)
        fallback: int | None = None
        for index, proposition in enumerate(self.queue["propositions"]):
            target = proposition["target"]
            claims_reference = target.get("reference_id") == wanted or wanted in (
                target.get("reference_ids") or []
            )
            if not claims_reference:
                continue
            if (
                preferred_subject is None
                or proposition["subject"]["entity_id"] == preferred_subject
            ):
                self.cursor = index
                return True
            if fallback is None:
                fallback = index
        if fallback is not None:
            self.cursor = fallback
            return True
        return False

    def group_of(self, proposition: dict[str, Any]) -> dict[str, Any] | None:
        """The artist group (identity- or entity-keyed) the proposition's
        subject belongs to."""
        identity_ids = proposition["subject"]["identity_ids"]
        if identity_ids:
            key = ("identity", *identity_ids)
        else:
            key = ("entity", proposition["subject"]["entity_id"])
        for group in self.queue["artists"]:
            if tuple(group["key"]) == key:
                return group
        return None

    def related_in_group(self, proposition: dict[str, Any]) -> list[dict[str, Any]]:
        """Other propositions of the same artist group (bounded) — the
        operator sees what else this artist is claimed against without
        leaving the page.  Deferred propositions left ordinary review
        (round 3, finding 4): they return through the deferred view, so
        the ordinary context line lists only active siblings; from a
        deferred page the links still point back into active review."""
        group = self.group_of(proposition)
        if group is None:
            return []
        related = []
        for index, other in enumerate(self.queue["propositions"]):
            if index == self.cursor or other["deferred"]:
                continue
            if tuple(group["key"]) == (
                ("identity", *other["subject"]["identity_ids"])
                if other["subject"]["identity_ids"]
                else ("entity", other["subject"]["entity_id"])
            ):
                related.append({"queue_index": index, "proposition": other})
                if len(related) >= 6:
                    break
        return related

    # ── page assembly ──────────────────────────────────────────────────

    def page(self) -> str | None:
        # An active lane or deferred view selects the visible slice: an
        # EMPTY slice renders the queue-empty page (never a hidden
        # proposition at position 0), and a cursor left outside the slice
        # snaps back into it.
        self._snap_into_view()
        if not self._visible():
            return render_identity_queue_empty(
                self.queue["totals"], self.lane, deferred_only=self.deferred_only
            )
        proposition = self.current()
        if proposition is None:
            return render_identity_queue_empty(
                self.queue["totals"], self.lane, deferred_only=self.deferred_only
            )
        posts = proposition["representative_posts"]
        pos, visible_total = self._visible_position()
        return render_identity_page(
            proposition,
            queue=self.queue,
            lane=self.lane,
            deferred_only=self.deferred_only,
            subject_art=self._artwork_views(posts["subject"]),
            target_art=self._artwork_views(posts["target"]),
            subject_inferred_art=self._artwork_views(posts.get("subject_inferred") or []),
            target_inferred_art=self._artwork_views(posts.get("target_inferred") or []),
            pos=pos,
            visible_total=visible_total,
            queue_index=self.cursor,
            group=self.group_of(proposition),
            related=self.related_in_group(proposition),
        )

    def dossier_page(self, subject_id: int | None = None) -> str | None:
        """The composed artist dossier for the current proposition's
        subject, server-rendered with a link back.

        ``subject_id`` pins the dossier to one artist across decisions:
        a confirm recorded from the dossier redirects back with the
        subject held, so the operator works one artist's claims in place
        instead of being bounced to whatever the cursor next points at.
        A subject with no pending propositions left falls back to the
        current proposition (its queue work is done)."""
        proposition = self.current()
        if subject_id is not None:
            for index, other in enumerate(self.queue["propositions"]):
                if int(other["subject"]["entity_id"]) == subject_id:
                    self.cursor = index
                    proposition = other
                    break
        if proposition is None:
            return None
        from media_catalog.projections.dossier import build_artist_dossier

        subject_entity = int(proposition["subject"]["entity_id"])
        entry = f"attribution:{subject_entity}"
        dossier = build_artist_dossier(self.connection, entry)
        pending = [
            {"queue_index": index, "proposition": other}
            for index, other in enumerate(self.queue["propositions"])
            if int(other["subject"]["entity_id"]) == subject_entity
        ]
        return render_dossier_page(dossier, entry, pending=pending)

    def _artwork_views(self, post_ids: list[int]) -> list[dict[str, str]]:
        """Media-usable artwork views for the given posts — resolved through
        the same paths pair labeling uses, filtered to displayable media."""
        views: list[dict[str, str]] = []
        for post_id in post_ids:
            resolved = resolve_post_media(
                self.connection, self.media_root, self._matched_root_ids, post_id
            )
            if resolved.get("kind") not in _USABLE_MEDIA_KINDS:
                continue
            views.append(render_post_view(resolved))
        return views

    # ── decisions (existing contracts; no review logic here) ───────────

    def record(
        self,
        proposition_index: int,
        decision: str,
        note: str | None,
        *,
        expected_match_refs: list[str],
    ) -> dict[str, Any]:
        """Apply one operator decision to every consolidated candidate row of
        the proposition at ``proposition_index``, each through
        ``MatchReviewService`` with the loaded generation/revision.

        Per-row results are returned; the first failure stops the batch
        with the failing row named — the ledger stays per-row truthful and
        the remaining rows are re-submittable.
        """
        if decision not in _DECISION_STATES:
            raise ValueError(f"unsupported decision: {decision}")
        if not 0 <= proposition_index < len(self.queue["propositions"]):
            raise ValueError("the queue changed underneath the page — reload")
        proposition = self.queue["propositions"][proposition_index]
        rows = {row["match_ref"]: row for row in proposition["candidate_rows"]}
        if sorted(rows) != sorted(expected_match_refs):
            raise ValueError("the queue changed underneath the page — reload")

        from media_catalog.discovery.review import MatchReviewService

        service = MatchReviewService(self.database)
        state = _DECISION_STATES[decision]
        results: list[dict[str, Any]] = []
        decided_any = False
        for match_ref in sorted(rows):
            row = rows[match_ref]
            try:
                outcome = service.review(
                    match_ref,
                    state,
                    note=note,
                    expected_generation=row["evidence_generation"],
                    expected_revision=row["review_revision"],
                )
            except (ValueError, sqlite3.Error) as error:
                results.append({"match_ref": match_ref, "ok": False, "error": str(error)})
                break
            decided_any = True
            results.append(
                {
                    "match_ref": match_ref,
                    "ok": True,
                    "decision_id": outcome["decision_id"],
                    "identity_id": outcome["identity_id"],
                }
            )
        if decided_any:
            self.refresh()
        return {"decision": decision, "results": results}

    def bind(self, reference_id: int, account_id: int, note: str | None) -> dict[str, Any]:
        """Record a reviewed handle binding through the EXISTING binding
        service (fail-closed on temporal evidence), then refresh and stay
        on the same proposition: the service resolves the reference and
        retargets its pending candidates, so the proposition re-presents as
        a confirmable account target.  Binding is its own decision — the
        identity confirmation still goes through the candidate review.
        """
        from media_catalog.discovery.review import MatchReviewService

        viewed = self.current()
        viewed_subject = int(viewed["subject"]["entity_id"]) if viewed is not None else None
        service = MatchReviewService(self.database)
        outcome = service.bind_handle_reference(int(reference_id), int(account_id), note=note)
        self._located_reference_id = int(reference_id)
        self._located_subject_id = viewed_subject
        # The binding changed this reference's resolution state: its
        # cached corroboration is stale until re-derived.
        self._corroborator.invalidate(int(reference_id))
        self.refresh()
        return {
            "bound": True,
            "platform_reference_id": int(reference_id),
            "account_id": int(account_id),
            "candidates_retargeted": outcome["candidates_retargeted"],
            "decision_id": outcome["decision_id"],
        }


def _find_matching_managed_roots(connection: sqlite3.Connection, media_root: Path) -> set[int]:
    """Managed roots matching the media root by strict dev:ino identity —
    the same check the pair-labeling state performs."""
    import contextlib

    resolved = media_root.resolve()
    current_identity = None
    with contextlib.suppress(OSError):
        st = resolved.stat()
        current_identity = f"{st.st_dev}:{st.st_ino}"
    if not current_identity:
        return set()
    matched: set[int] = set()
    with contextlib.suppress(sqlite3.Error):
        for row in connection.execute(
            "SELECT managed_root_id, root_identity FROM managed_roots WHERE root_kind = 'managed'"
        ).fetchall():
            if row[1] is not None and str(row[1]) == current_identity:
                matched.add(int(row[0]))
    return matched


# ── rendering (pure string generation) ───────────────────────────────────

_STYLE = """
 body { font-family: system-ui, sans-serif; background: #111; color: #eee; margin: 0; }
 header { padding: 10px 16px; background: #1d1d1d; display: flex; gap: 16px;
          align-items: baseline; justify-content: space-between; flex-wrap: wrap; }
 header b { font-size: 15px; }
 header .pos { color: #8ab4f8; }
 .lanes { padding: 6px 16px; background: #171717; border-bottom: 1px solid #262626;
          display: flex; gap: 8px; flex-wrap: wrap; font-size: 13px; }
 .lanes a { color: #8ab4f8; text-decoration: none; padding: 3px 10px; border-radius: 10px;
            background: #242424; }
 .lanes a.active { background: #1f4d8f; color: #fff; }
 .lanes a.dimmed { color: #777; }
 .group-line { padding: 6px 16px; color: #fdd663; font-size: 13px; background: #191919;
               border-bottom: 1px solid #282828; }
 .related { padding: 4px 16px 8px 16px; font-size: 12px; color: #9aa4b2; }
 .related a { color: #8ab4f8; text-decoration: none; }
 .statement { padding: 8px 16px 0 16px; font-size: 13px; color: #eee; }
 .statement .row b { font-size: 14px; }
 .statement a, .panel a, .reason a { color: #8ab4f8; }
 .legend { padding: 4px 16px; font-size: 12px; color: #9aa4b2; }
 .reason { margin: 8px 16px; padding: 8px 12px; background: #3a2a12; color: #fde68a;
           border: 1px solid #a16207; border-radius: 6px; font-size: 13px; }
 .bind { margin: 8px 16px; padding: 10px 12px; background: #12283a; color: #bfdbfe;
         border: 1px solid #1e4d8f; border-radius: 6px; font-size: 13px; }
 .bind table { border-collapse: collapse; margin: 6px 0; }
 .bind td { padding: 3px 12px 3px 0; color: #bfdbfe; font-size: 12px; }
 .badge { display: inline-block; font-size: 11px; font-weight: bold; padding: 3px 8px;
          border-radius: 4px; margin: 6px 16px 0 16px; text-transform: uppercase;
          letter-spacing: .5px; }
 .badge.merge { background: #7f1d1d; color: #fecaca; }
 .badge.competition { background: #7c2d12; color: #fed7aa; }
 .badge.bridge { background: #1e3a8a; color: #bfdbfe; }
 .badge.temporal { background: #713f12; color: #fde68a; }
 .badge.same-artist { background: #14532d; color: #bbf7d0; }
 .panels { display: flex; gap: 8px; padding: 8px; box-sizing: border-box; }
 .panel { flex: 1; background: #181818; border-radius: 6px; padding: 10px 12px; min-width: 0; }
 .panel h3 { margin: 0 0 6px 0; font-size: 14px; color: #8ab4f8; }
 .panel .row { font-size: 13px; color: #ccc; padding: 2px 0; overflow-wrap: anywhere; }
 .panel .row b { color: #eee; }
 .panel img.avatar { width: 48px; height: 48px; border-radius: 6px; float: right;
                     margin-left: 10px; background: #222; }
 .evidence { padding: 8px 16px; font-size: 13px; }
 .evidence h3 { margin: 0 0 4px 0; font-size: 13px; color: #8ab4f8; }
 .evidence table { border-collapse: collapse; width: 100%; }
 .evidence td { border-top: 1px solid #282828; padding: 4px 8px 4px 0; color: #ccc;
                vertical-align: top; }
 .art-title { padding: 8px 16px 0 16px; font-size: 13px; color: #8ab4f8; }
 .art { padding: 4px 16px; display: flex; gap: 8px; flex-wrap: wrap; }
 .art .thumb { background: #202020; border-radius: 6px; overflow: hidden;
               display: flex; flex-direction: column; max-width: 23%; }
 .art .thumb .media-elem { width: 100%; height: 140px; object-fit: contain; background: #000; }
 .art .thumb video.media-elem { height: 140px; }
 .art .thumb .meta { font-size: 11px; color: #aaa; padding: 4px 6px; overflow: hidden;
                     text-overflow: ellipsis; white-space: nowrap; }
 .art-note { padding: 2px 16px; font-size: 12px; color: #9aa4b2; }
 .shared-line { padding: 4px 16px; font-size: 13px; color: #ccc; }
 .status-bar { position: fixed; bottom: 64px; left: 16px; right: 16px; padding: 8px 16px;
              font-size: 13px; border-radius: 4px; z-index: 100; }
 .status-bar.error { background: #5c1d1d; color: #ffcdd2; border: 1px solid #ef5350; }
 .status-bar.success { background: #1b4d2e; color: #c8e6c9; border: 1px solid #4caf50; }
 .bar { position: fixed; bottom: 0; left: 0; right: 0; background: #1d1d1d; padding: 10px 16px;
        display: flex; gap: 8px; align-items: center; border-top: 1px solid #333; }
 button { font-size: 15px; padding: 10px 16px; border: 1px solid #444; border-radius: 6px;
          background: #2a2a2a; color: #eee; cursor: pointer; }
 button:disabled { opacity: 0.5; cursor: not-allowed; }
 button.hot { background: #1f4d8f; border-color: #2b6cb0; }
 button.hot:hover:not(:disabled) { background: #2762b3; }
 button.bindhot { background: #166534; border-color: #15803d; }
 input[type=text] { flex: 1; font-size: 15px; padding: 10px; border-radius: 6px;
                    border: 1px solid #444; background: #2a2a2a; color: #eee; min-width: 100px; }
 .key { opacity: .6; font-size: 11px; display: block; }
 a.back { color: #8ab4f8; text-decoration: underline; }
 .dossier h2 { font-size: 15px; color: #8ab4f8; margin: 16px 16px 4px 16px; }
 .dossier .section { padding: 4px 16px 8px 16px; font-size: 13px; color: #ccc; }
 .claim-action { padding: 6px 16px; display: flex; gap: 10px; align-items: center; }
 .claim-action .section { color: #9aa4b2; font-size: 12px; padding: 0; }
 .claim-action button { font-size: 13px; padding: 6px 14px; }
 .dossier input#note { margin: 8px 16px; padding: 8px 10px; font-size: 13px;
                       background: #181818; color: #eee; border: 1px solid #444;
                       border-radius: 6px; width: calc(100% - 32px); box-sizing: border-box; }
"""

_KEY_HANDLER = """
<script>
var inFlight = false;
var viewQuery = VIEW_QUERY;
function setButtonsDisabled(disabled) {{
  var buttons = document.querySelectorAll('.bar button, .bind button');
  for (var i = 0; i < buttons.length; i++) {{ buttons[i].disabled = disabled; }}
}}
function decide(decision) {{
  var bar = document.getElementById('status-bar');
  if (decision === 'confirm' && !CONFIRMABLE) {{
    bar.textContent = CONFIRM_REASON;
    bar.className = 'status-bar error';
    bar.style.display = 'block';
    return;
  }}
  if (inFlight) return;
  inFlight = true;
  setButtonsDisabled(true);
  bar.textContent = 'recording ' + decision + '\u2026';
  bar.className = 'status-bar success';
  bar.style.display = 'block';
  var note = document.getElementById('note');
  var body = JSON.stringify({{
    proposition: PROPOSITION_INDEX,
    decision: decision,
    match_refs: MATCH_REFS_JSON,
    note: note ? note.value : null,
  }});
  fetch('/decide', {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
        body: body}}).then(async function (response) {{
    if (response.ok) {{
      window.location.href = (decision === 'defer' ? '/next' : '/') + viewQuery;
    }} else {{
      inFlight = false;
      setButtonsDisabled(false);
      bar.textContent = await response.text();
      bar.className = 'status-bar error';
      bar.style.display = 'block';
    }}
  }}).catch(function (error) {{
    inFlight = false;
    setButtonsDisabled(false);
    bar.textContent = 'request failed: ' + error;
    bar.className = 'status-bar error';
    bar.style.display = 'block';
  }});
}}
function doBind() {{
  var bar = document.getElementById('status-bar');
  if (inFlight) return;
  inFlight = true;
  setButtonsDisabled(true);
  bar.textContent = 'binding handle\u2026';
  bar.className = 'status-bar success';
  bar.style.display = 'block';
  var note = document.getElementById('note');
  var body = JSON.stringify({{
    reference_id: BIND_REFERENCE_ID,
    account_id: BIND_ACCOUNT_ID,
    note: note ? note.value : null,
  }});
  fetch('/bind', {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
        body: body}}).then(async function (response) {{
    if (response.ok) {{
      window.location.href = '/' + viewQuery;
    }} else {{
      inFlight = false;
      setButtonsDisabled(false);
      bar.textContent = await response.text();
      bar.className = 'status-bar error';
      bar.style.display = 'block';
    }}
  }}).catch(function (error) {{
    inFlight = false;
    setButtonsDisabled(false);
    bar.textContent = 'request failed: ' + error;
    bar.className = 'status-bar error';
    bar.style.display = 'block';
  }});
}}
function navigate(delta) {{ window.location.href = (delta > 0 ? '/next' : '/prev') + viewQuery; }}
document.addEventListener('keydown', function (event) {{
  // Modifier-held keys are never review shortcuts: Ctrl+C must stay copy,
  // and Ctrl+X/D must not confirm/reject under an operator's terminal
  // reflexes.  Typed text in any editable field is the operator's, too.
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  var tag = event.target && event.target.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
  if (event.target && event.target.isContentEditable) return;
  if (event.key === 'j') navigate(1);
  else if (event.key === 'k') navigate(-1);
  else if (event.key === 'c') decide('confirm');
  else if (event.key === 'x') decide('reject');
  else if (event.key === 'd') decide('defer');
  else if (event.key === 'b' && BINDABLE) doBind();
  else if (event.key === 'o') window.location.href = '/dossier';
}});
</script>
"""


def _esc(value: str) -> str:
    import html

    return html.escape(str(value), quote=True)


def _dedupe(names: list[str]) -> list[str]:
    """Order-preserving case-insensitive dedupe — provider re-fetches retain
    the same alias rows twice; the display shows each name once."""
    seen: set[str] = set()
    unique: list[str] = []
    for name in names:
        key = name.strip().casefold()
        if key and key not in seen:
            seen.add(key)
            unique.append(name)
    return unique


def _alias_line(target: dict[str, Any]) -> str:
    aliases = _dedupe(target.get("aliases") or [])
    return ", ".join(aliases) if aliases else "—"


def _link(url: str | None, text: str | None = None) -> str:
    """Clickable external URL (opened in a new tab), or an em dash."""
    if not url:
        return "—"
    label = _esc(text or url)
    return f'<a href="{_esc(url)}" target="_blank" rel="noopener">{label}</a>'


def _identity_line(identity_ids: list[int]) -> str:
    if not identity_ids:
        return "no confirmed identity"
    return ", ".join(f"identity {identity}" for identity in identity_ids)


def _acquisition_line(acquisition: dict[str, Any]) -> str:
    """The X acquisition history for a claimed handle, as one honest fact
    row (operator follow-up: the operator must see whether an unresolved
    claim was never probed, not-found by one source, confirmed dead by
    both, or a live lookup miss — never discover an active profile by
    hand)."""
    status = str(acquisition.get("status"))
    finished = acquisition.get("finished_at")
    when = f" ({str(finished)[:10]})" if finished else ""
    checked = acquisition.get("checked_at")
    checked_when = f" ({str(checked)[:10]})" if checked else ""
    return {
        "never_queried": "never probed — run `catalog x-enrich claims <catalog>`",
        "unavailable_unverified": (
            f"not-found by the profile lookup{when}; the embed existence check has"
            " not answered — run `catalog x-enrich existence <catalog>`"
        ),
        "live_lookup_miss": (
            f"LIVE — X's own embed endpoint confirms the account{checked_when};"
            f" the profile lookup missed it{when}"
        ),
        "confirmed_unavailable": (
            f"not-found by BOTH the profile lookup and X's embed endpoint{when}"
            " — dead today, the strongest available verdict"
        ),
        "transient_failure": f"transport failure{when} — retry the acquisition",
        "resolved": f"resolved{when}",
    }.get(status, "—")


def _flag_badges(proposition: dict[str, Any]) -> str:
    flags = proposition["flags"]
    badges = []
    lane_badge = {
        "confirmable": "ready to confirm",
        "needs_binding": "needs handle binding",
        "conflict": "conflicting claims",
        "unresolved": "unresolved claim",
    }
    badges.append(f'<span class="badge bridge">{lane_badge[proposition["lane"]]}</span>')
    if flags["merge_conflict"]:
        badges.append('<span class="badge merge">merge conflict</span>')
    if flags["same_platform_competition"]:
        badges.append('<span class="badge competition">same-platform competition</span>')
    if flags["cross_platform_bridge"]:
        badges.append('<span class="badge bridge">cross-platform bridge</span>')
    if flags["same_artist_claims"]:
        badges.append('<span class="badge same-artist">same artist, multiple claims</span>')
    if flags["temporal_uncertainty"]:
        badges.append('<span class="badge temporal">handle temporal uncertainty</span>')
    return "".join(badges)


def _flag_legend(proposition: dict[str, Any]) -> str:
    flags = proposition["flags"]
    target = proposition["target"]
    parts = []
    if flags["merge_conflict"]:
        parts.append("merge conflict — both sides already belong to different confirmed identities")
    if flags["same_platform_competition"]:
        parts.append(
            "same-platform competition — artists on one platform not confirmed to be"
            " one identity claim this target (a genuine conflict)"
        )
    if flags["cross_platform_bridge"]:
        parts.append(
            "cross-platform bridge — artists on different platforms claim this target"
            " (the reviewable identity-1 pattern)"
        )
    if flags["same_artist_claims"]:
        parts.append(
            "same artist — every claiming entry is a confirmed member of one identity;"
            " these are one artist's own representations agreeing, not competing artists"
        )
    if flags["temporal_uncertainty"]:
        classification = target.get("classification")
        if target.get("ambiguous"):
            parts.append(
                "temporal uncertainty — more than one account's history shows this"
                " handle (possible reuse): binding would be ambiguous"
            )
        elif classification == "historical":
            parts.append(
                "temporal uncertainty — an account shows this handle but OUTSIDE the"
                " claim's window (acquired after or renamed away): historically"
                " plausible, not provable at claim time"
            )
        else:
            parts.append(
                "temporal uncertainty — no account is provably bound to this handle"
                " (see corroboration): an unresolvable claim is NOT a false claim"
            )
    if not parts:
        return ""
    return f'<div class="legend">{" · ".join(_esc(part) for part in parts)}</div>'


def _lane_chips(queue: dict[str, Any], lane: str | None, deferred_only: bool) -> str:
    """Lane and deferred navigation chips (finding 7): the default view is
    the full lane-ordered queue; each chip narrows the visible slice."""
    by_lane = queue["totals"]["by_lane"]
    deferred_count = queue["totals"]["deferred"]
    if lane is None and not deferred_only:
        chips = ['<a href="/" class="active">all</a>']
    else:
        chips = ['<a href="/">all</a>']
    for name in queue["lanes"]:
        count = by_lane.get(name, 0)
        active = "active" if lane == name and not deferred_only else ""
        dim = "" if count else " dimmed"
        chips.append(f'<a class="{active}{dim}" href="/?lane={name}">{name} ({count})</a>')
    deferred_class = "active" if deferred_only else ""
    chips.append(f'<a class="{deferred_class}" href="/?deferred=1">deferred ({deferred_count})</a>')
    return f'<div class="lanes">{"".join(chips)}</div>'


def _proposition_statement(proposition: dict[str, Any]) -> str:
    """The proposition in one plain sentence, plus what each decision would
    record for THIS target shape (finding 8: clear explanation of what
    each decision changes)."""
    subject = proposition["subject"]["label"]
    target = proposition["target"]
    if target["kind"] == "account":
        lead = (
            f"{_esc(subject)} is claimed to be the {_esc(target['platform'])} account"
            f" <b>{_esc(target['handle'] or '?')}</b>"
            f" (account {target['account_id']})."
        )
        meaning = (
            "Confirm records: this account IS this artist — it joins the identity"
            " exactly like catalog match-review. Reject records: the claim is false."
            " Defer keeps it pending for the deferred lane."
        )
    elif target["kind"] == "handle":
        if target.get("identifier_kind") == "stable_id":
            lead = (
                f"{_esc(subject)} is claimed to be the {_esc(target.get('platform', '?'))}"
                f" account <b>{_esc(target.get('claimed_handle', '?'))}</b>"
                f" (stable id, reference {target['reference_id']})."
            )
            meaning = (
                "The stable id pins one account: confirm materializes it into a"
                " catalog account and joins the identity exactly like catalog"
                " match-review. Reject records: the claim is false. Defer keeps it"
                " pending for the deferred lane."
            )
        else:
            lead = (
                f"{_esc(subject)} is claimed to own the {_esc(target.get('platform', '?'))}"
                f" handle <b>{_esc(target.get('claimed_handle', '?'))}</b>"
                f" (reference {target['reference_id']})."
            )
            meaning = (
                "A bare handle has no stable account id, so confirm needs the reviewed"
                " bind below first. Reject records the CLAIM as false (a dead handle is"
                " not proof of that). Defer keeps it pending."
            )
    else:
        lead = f"{_esc(subject)} and {_esc(target['label'])} are claimed to be the same artist."
        meaning = (
            "Confirm records: both entries are one artist — it joins the identities"
            " exactly like catalog match-review. Reject records: they are not."
            " Defer keeps it pending."
        )
    return f'<div class="row"><b>{lead}</b></div><div class="row">{_esc(meaning)}</div>'


def _confirm_reason(proposition: dict[str, Any]) -> str:
    """Why confirm cannot land on this proposition yet.  For a handle an
    unambiguous account demonstrably holds, the in-review bind below is
    the unblock path; for a dead or ambiguous handle the claim is
    unresolvable today — reject or defer, never a silent confirm."""
    target = proposition["target"]
    if target.get("kind") != "handle":
        return ""
    if target.get("identifier_kind") == "stable_id":
        # A stable native id pins the account: confirm materializes it
        # through the review service's own contract — no bind needed.
        return ""
    if target.get("ambiguous"):
        return (
            "More than one account's history shows this handle — binding would be"
            " ambiguous. Reject the claim as unverifiable, or defer it until the"
            " handle history resolves."
        )
    if target.get("corroborating_account_id") is None:
        acquisition = target.get("acquisition") or {}
        status = acquisition.get("status")
        if status == "never_queried":
            return (
                "No catalog account was ever observed holding this handle and the claim was"
                " never submitted to the X profile lookup — it is unresolvable only because"
                " it has not been probed. Run `catalog x-enrich claims <catalog>` (the"
                " operator-gated bounded pass) and revisit; rejecting now would record the"
                " claim as false, and a dead handle is not proof of that. Defer keeps it"
                " pending."
            )
        if status == "confirmed_unavailable":
            return (
                "BOTH the FxTwitter profile lookup and X's own embed endpoint return"
                " not-found for this handle — renamed, deleted, or suspended today,"
                " the strongest available verdict. It cannot be confirmed; rejecting"
                " records the claim as false (a handle that is dead today is not"
                " proof the claim was false when made). Defer keeps it pending."
            )
        if status == "live_lookup_miss":
            return (
                "X's own embed endpoint confirms the account behind this handle is"
                " LIVE — the profile lookup simply missed it. No catalog account"
                " corroborates the claim yet, so no reviewed bind can land today;"
                " a reciprocal declaration (a linked profile naming this handle) can"
                " still support one. Reject records the claim as false (an"
                " unfetchable profile is not proof of that). Defer keeps it pending."
            )
        if status == "unavailable_unverified":
            return (
                "The X profile lookup returned not-found for this handle — renamed,"
                " deleted, or suspended today, or a lookup miss (this endpoint does"
                " miss some live profiles, so not-found is weaker than a direct"
                " check). Run `catalog x-enrich existence <catalog>` for the"
                " second-source verdict before treating it as dead; rejecting"
                " records the claim as false (not finding is not proof of that)."
                " Defer keeps it pending."
            )
        if status == "transient_failure":
            return (
                "The X profile lookup failed in transport for this handle, so nothing is"
                " proven either way — re-run `catalog x-enrich claims <catalog>` before"
                " treating the claim as unresolvable. Reject records the claim as false"
                " (a dead handle is not proof of that). Defer keeps it pending."
            )
        if status == "resolved":
            # The probe says the profile exists, yet no account snapshot
            # corroborates the claim — the operator's fourth bucket; it
            # should be impossible, so name it instead of hiding it.
            return (
                "The X profile lookup resolved this handle, yet no catalog account"
                " corroborates the claim — the review projection is out of sync with the"
                " acquisition ledger. Report this; reject or defer records the claim"
                " without fixing it."
            )
        return (
            "No catalog account was ever observed holding this handle, so it cannot"
            " be confirmed — the claim is unresolvable today, not proven false."
            " Reject it as a claim you cannot accept, or defer it until evidence"
            " appears."
        )
    return (
        "Confirm requires a stable account: bind the handle below (a reviewed"
        " decision, fail-closed on temporal evidence), then confirm the retargeted"
        " proposition. Reject and defer work now."
    )


def _bind_panel(proposition: dict[str, Any]) -> str:
    """The in-review bind approval (finding 2): the canonical temporal
    evidence for the candidate account, an explicit operator-approval
    button, and the distinction between binding and confirming."""
    target = proposition["target"]
    if (
        target.get("kind") != "handle"
        or target.get("ambiguous")
        or target.get("identifier_kind") == "stable_id"
    ):
        return ""
    account_id = target.get("corroborating_account_id")
    if account_id is None:
        return ""
    rows = []
    for candidate in target.get("candidates") or []:
        window = (
            f"{candidate['first_observed_at'] or '?'} to {candidate['last_observed_at'] or '?'}"
        )
        rename = f" (now: {candidate['latest_handle']})" if candidate.get("renamed") else ""
        rows.append(
            "<tr>"
            f"<td>account {candidate['account_id']}</td>"
            f"<td>{_esc(candidate['corroboration'])}</td>"
            f"<td>{_esc(window)}{rename}</td>"
            "</tr>"
        )
    # Pre-bind disclosure (operator follow-up round 3, finding 2): the
    # retargeting is reference-wide — list every other pending claim on
    # this reference the bind will also retarget.
    impact_rows = []
    for entry in proposition.get("bind_impact") or []:
        impact_rows.append(
            f"<tr><td>{_esc(entry['label'])}</td><td>{_esc(entry['lane'])}</td></tr>"
        )
    impact_html = ""
    if impact_rows:
        impact_html = (
            "<div><b>this bind also retargets the other pending claim(s) on"
            " reference "
            f"{target['reference_id']}:</b></div>"
            "<table>"
            "<tr><td>claiming artist</td><td>lane</td></tr>" + "".join(impact_rows) + "</table>"
        )
    # Historical honesty (operator follow-up round 3, finding 2): the
    # binding service and the review projection share the canonical
    # windows, but a window OUTSIDE the claim proves the account held the
    # handle at another time — never proven ownership at claim time.
    historical = any(
        candidate.get("corroboration") == "historical"
        for candidate in (target.get("candidates") or [])
    )
    temporal_note = (
        "<div><b>historical agreement is not proven ownership at claim"
        " time</b> — this account held the handle outside the claim's"
        " observation window (renamed away, or acquired later).  The bind"
        " records the reviewed judgment that the handle IS this account,"
        " not that it was this account when the claim was made.</div>"
        if historical
        else ""
    )
    return (
        '<div class="bind">'
        "<b>bind approval — temporal evidence</b>"
        "<table>"
        "<tr><td>candidate</td><td>corroboration</td><td>handle window on the account</td></tr>"
        + "".join(rows)
        + "</table>"
        + temporal_note
        + impact_html
        + "<div>Binding records: the claimed handle IS this account — the reference"
        f" resolves and its pending candidates retarget to account {account_id}."
        " Binding is a separate reviewed decision; the identity confirmation"
        " still needs your confirm afterwards.</div>"
        f'<button class="bindhot" onclick="doBind()">bind handle to account {account_id}'
        ' <span class="key">b</span></button>'
        "</div>"
    )


def _subject_panel(proposition: dict[str, Any]) -> str:
    subject = proposition["subject"]
    return (
        '<div class="panel"><h3>subject artist</h3>'
        f'<div class="row"><b>{_esc(subject["primary_name"])}</b>'
        f" · {_esc(subject['platform'])} · entity {subject['entity_id']}</div>"
        f'<div class="row">aliases: {_esc(_alias_line(subject))}</div>'
        f'<div class="row">confirmed identity: {_identity_line(subject["identity_ids"])}</div>'
        "</div>"
    )


def _target_panel(proposition: dict[str, Any]) -> str:
    target = proposition["target"]
    avatar = ""
    if target.get("avatar_url"):
        avatar = (
            f'<img class="avatar" src="{_esc(target["avatar_url"])}"'
            ' onerror="this.remove()" alt="">'
        )
    if target["kind"] == "account":
        handle = target.get("handle")
        profile = target.get("profile_url") or (
            f"https://{target['platform']}.com/{handle}" if handle else None
        )
        rows = [
            f'<div class="row"><b>{_link(profile, handle or "?")}</b>'
            f" · {_esc(target['platform'])} · account {target['account_id']}</div>",
            f'<div class="row">display name: {_esc(target["display_name"] or "—")}</div>',
            f'<div class="row">bio: {_esc(target["bio"] or "—")}</div>',
            f'<div class="row">website: {_link(target.get("website_url"))}</div>',
            f'<div class="row">last observed: {_esc(target["observed_at"] or "—")}</div>',
            '<div class="row">confirmed identity: '
            + _identity_line(target.get("identity_ids") or [])
            + "</div>",
        ]
    elif target["kind"] == "handle":
        claim_observed = _esc(target.get("claim_observed_at") or "—")
        ambiguous_note = " (ambiguous)" if target.get("ambiguous") else ""
        acquisition = target.get("acquisition")
        rows = [
            f'<div class="row"><b>{_link(target.get("claimed_url"))}</b>'
            f" · {_esc(target.get('platform', '?'))} · reference {target['reference_id']}</div>",
            f'<div class="row">claim observed: {claim_observed}</div>',
            '<div class="row">corroboration: '
            + _esc(target.get("classification", "?"))
            + ambiguous_note
            + "</div>",
        ]
        if acquisition is not None:
            rows.append(
                '<div class="row">profile lookup: '
                + _esc(_acquisition_line(acquisition))
                + "</div>"
            )
        for declaration in target.get("declarations") or []:
            when = str(declaration.get("observed_at") or "")[:10]
            observed_note = f", observed {when}" if when else ""
            rows.append(
                '<div class="row">declared by: '
                + _esc(
                    f"{declaration['platform']} account {declaration['native_account_id']}"
                    f" (account {declaration['account_id']},"
                    f" {declaration['source_context']}{observed_note})"
                )
                + "</div>"
            )
        materialized = target.get("materialized")
        if materialized:
            # A profile acquisition already materialized this stable-id
            # account: show WHO the confirm joins, not a bare number.
            when = str(materialized.get("observed_at") or "")[:10]
            observed_note = f", profile observed {when}" if when else ""
            rows.append(
                '<div class="row">confirms account: '
                + _esc(
                    f"{materialized['handle'] or '?'}"
                    f" ({materialized['display_name'] or '?'}),"
                    f" account {materialized['account_id']}{observed_note}"
                )
                + "</div>"
            )
    else:
        rows = [
            f'<div class="row"><b>{_esc(target["primary_name"] or "?")}</b>'
            f" · {_esc(target['platform'])} · entity {target['entity_id']}</div>",
            f'<div class="row">aliases: {_esc(_alias_line(target))}</div>',
            f'<div class="row">confirmed identity: {_identity_line(target["identity_ids"])}</div>',
        ]
    return '<div class="panel"><h3>target</h3>' + avatar + "".join(rows) + "</div>"


def _evidence_rows(proposition: dict[str, Any]) -> str:
    rows = []
    for row in proposition["evidence"]:
        claim_source = row["claim_source"] or "—"
        url = row["original_url"] or ""
        rows.append(
            "<tr>"
            f"<td>{_esc(row['evidence_kind'])} · {_esc(row['strength'])}</td>"
            f"<td>{_esc(claim_source)}</td>"
            f"<td>{_esc(row['observed_at'] or '—')}</td>"
            f"<td>{_link(url, str(url)[:80])}</td>"
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="4">no attached evidence rows</td></tr>')
    header = "<tr><td>kind · strength</td><td>claim source</td><td>observed</td><td>url</td></tr>"
    return header + "".join(rows)


def _art_pane(
    views: list[dict[str, str]],
    side: str,
    total: int,
    *,
    inferred_views: list[dict[str, str]] | None = None,
    inferred_total: int = 0,
) -> str:
    """One side's artwork grid, split by attribution provenance (operator
    follow-up round 3, finding 1): the main grid shows CONFIRMED
    attribution (artist tag links, confirmed candidates and identity
    members); a labeled sub-section shows INFERRED attribution —
    accounts resolved from claimed handles through bindings, membership
    not confirmed — never presented as independent membership evidence.
    The honest zero-case distinction stays: no known artwork versus
    artwork whose media cannot be displayed here."""
    title = f'<div class="art-title">{side} works — {total} post(s) attributed</div>'
    if not views:
        if total:
            note = (
                f"{total} post(s) attributed; none displayable here (no local or fetchable media)"
            )
        else:
            note = "no known artwork through confirmed attribution (tags, confirmed"
            " candidates, identity members)"
        main_grid = f'<div class="art-note">{_esc(note)}</div>'
    else:
        panes = []
        for view in views:
            panes.append(
                f'<div class="thumb">{view["media_html"]}'
                f'<div class="meta">{_esc(view["name"])}</div></div>'
            )
        main_grid = f'<div class="art">{"".join(panes)}</div>'
    inferred_grid = ""
    if inferred_views or inferred_total:
        if inferred_views:
            panes = []
            for view in inferred_views:
                panes.append(
                    f'<div class="thumb">{view["media_html"]}'
                    f'<div class="meta">{_esc(view["name"])}</div></div>'
                )
            body = f'<div class="art">{"".join(panes)}</div>'
        else:
            body = (
                f'<div class="art-note">{inferred_total} post(s) through bound handles;'
                " none displayable here</div>"
            )
        inferred_grid = (
            '<div class="art-title">inferred through bound handles — not confirmed'
            f" membership: {inferred_total} post(s)</div>{body}"
        )
    return title + main_grid + inferred_grid


def _shared_works_line(proposition: dict[str, Any]) -> str:
    """Distinct shared-work counts (operator follow-up round 3, finding
    3): the work-graph lineage measurement (complete per pair), the exact
    overlap over the scanned attribution windows, and a clearly labeled
    bounded sample — never the count of lineage evidence rows."""
    posts = proposition["representative_posts"]
    parts = []
    lineage = proposition.get("portfolio_overlap_count", 0)
    if lineage:
        parts.append(f"work-graph: {lineage} distinct shared work(s)")
    scan_total = posts.get("shared_works_total", 0)
    sample = posts.get("shared_work_ids") or []
    if scan_total:
        shown = ", ".join(f"work {work_id}" for work_id in sample)
        sample_note = f" (sample: {shown})" if shown else ""
        parts.append(
            f"{scan_total} shared work(s) across both sides' attributed posts"
            f" (bounded scan of recent attribution){sample_note}"
        )
    if not parts:
        parts.append("no shared works found")
    return " · ".join(parts)


def _related_line(related: list[dict[str, Any]]) -> str:
    """Links to the same artist group's other propositions (goto)."""
    if not related:
        return ""
    links = []
    for entry in related:
        proposition = entry["proposition"]
        target = proposition["target"]
        if target["kind"] == "account":
            label = f"account {target.get('handle') or target['account_id']}"
        elif target["kind"] == "handle":
            label = f"handle {target.get('claimed_handle')}"
        else:
            label = f"entity {target.get('label')}"
        links.append(
            f'<a href="/goto?i={entry["queue_index"]}">{_esc(label)}</a> ({proposition["lane"]})'
        )
    return f'<div class="related">also pending for this artist: {" · ".join(links)}</div>'


def _policy_resolved_line(proposition: dict[str, Any]) -> str:
    """Names the artist's OTHER claims the automated resolution policy
    already settled (add-automated-identity-resolution): the operator sees
    what automation concluded beside this pending claim, with the rule
    that fired — and every one of them is reversible by deciding the same
    candidate through this review flow."""
    rules = proposition.get("policy_resolved_siblings") or []
    if not rules:
        return ""
    return (
        '<div class="related">policy already settled other claim(s) of this artist under'
        f" rule(s) {_esc(', '.join(rules))} — machine decisions carry provenance and"
        " reverse through this review flow</div>"
    )


def render_identity_page(
    proposition: dict[str, Any],
    *,
    queue: dict[str, Any],
    lane: str | None,
    deferred_only: bool,
    subject_art: list[dict[str, str]],
    target_art: list[dict[str, str]],
    subject_inferred_art: list[dict[str, str]],
    target_inferred_art: list[dict[str, str]],
    pos: int,
    visible_total: int,
    queue_index: int,
    group: dict[str, Any] | None,
    related: list[dict[str, Any]],
) -> str:
    """One proposition's review page: lane navigation, artist-group context
    with related propositions, plain statement and decision meanings, flag
    badges with legend, the bind approval for bindable handles,
    side-by-side panels with clickable URLs and avatar, evidence provenance,
    artwork grids from both sides, and the decision bar."""
    group_label = group["label"] if group else proposition["subject"]["label"]
    group_count = group["proposition_count"] if group else 1
    match_refs = [row["match_ref"] for row in proposition["candidate_rows"]]

    target = proposition["target"]
    bindable = (
        target.get("kind") == "handle"
        and target.get("identifier_kind") != "stable_id"
        and not target.get("ambiguous")
        and target.get("corroborating_account_id") is not None
    )
    reason = _confirm_reason(proposition)
    # The active view rides along on in-page navigation (j/k, the
    # prev/next buttons, and the post-decision redirect) so working a
    # lane or the deferred queue never silently drops the slice.
    view_query = "?deferred=1" if deferred_only else (f"?lane={lane}" if lane else "")
    keys = (
        _KEY_HANDLER.replace("PROPOSITION_INDEX", str(queue_index))
        .replace("MATCH_REFS_JSON", json.dumps(match_refs))
        .replace("CONFIRMABLE", "true" if proposition.get("confirmable", True) else "false")
        .replace("CONFIRM_REASON", json.dumps(reason or ""))
        .replace("BIND_REFERENCE_ID", str(target.get("reference_id") or 0))
        .replace("BIND_ACCOUNT_ID", str(target.get("corroborating_account_id") or 0))
        .replace("BINDABLE", "true" if bindable else "false")
        .replace("VIEW_QUERY", json.dumps(view_query))
        .replace("{{", "{")
        .replace("}}", "}")
    )
    disabled = "" if proposition.get("confirmable", True) else " disabled"
    restated_tail = (
        f" · {proposition['restated_rows']} restated row(s)" if proposition["restated_rows"] else ""
    )
    deferred_tail = (
        ' <span class="badge temporal">previously deferred</span>'
        if proposition["deferred"]
        else ""
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>artist identity review</title>
<style>{_STYLE}</style></head>
<body>
<header>
  <b>artist identity review</b>
  <span class="pos">{pos} / {visible_total} visible · {queue["totals"]["propositions"]} total
  &nbsp; score {proposition["score"]}{deferred_tail}</span>
</header>
{_lane_chips(queue, lane, deferred_only)}
<div class="group-line">artist group: {_esc(group_label)} — {group_count} proposition(s);
  candidate rows: {len(match_refs)}</div>
{_related_line(related)}
{_policy_resolved_line(proposition)}
<div class="statement">{_proposition_statement(proposition)}</div>
{_flag_badges(proposition)}
{_flag_legend(proposition)}
{f'<div class="reason">{_esc(reason)}</div>' if reason else ""}
{_bind_panel(proposition)}
<div class="panels">
{_subject_panel(proposition)}
{_target_panel(proposition)}
</div>
<div class="evidence">
<h3>evidence provenance — {proposition["independent_directions"]} independent claim direction(s),
  {proposition["distinct_sources"]} distinct source(s){restated_tail}</h3>
<table>{_evidence_rows(proposition)}</table>
</div>
{
        _art_pane(
            subject_art,
            "subject",
            proposition["representative_posts"]["subject_total"],
            inferred_views=subject_inferred_art,
            inferred_total=proposition["representative_posts"].get("subject_inferred_total", 0),
        )
    }
{
        _art_pane(
            target_art,
            "target",
            proposition["representative_posts"]["target_total"],
            inferred_views=target_inferred_art,
            inferred_total=proposition["representative_posts"].get("target_inferred_total", 0),
        )
    }
<div class="shared-line">{_esc(_shared_works_line(proposition))}</div>
<div id="status-bar" class="status-bar" style="display:none;"></div>
<div class="bar">
  <a class="back" href="/dossier">dossier <span class="key">o</span></a>
  <button onclick="navigate(-1)">prev <span class="key">k</span></button>
  <button onclick="navigate(1)">next <span class="key">j</span></button>
  <input type="text" id="note" placeholder="decision note (optional)">
  <button class="hot"{disabled} onclick="decide('confirm')" title="{_esc(reason)}">
    confirm <span class="key">c</span></button>
  <button class="hot" onclick="decide('reject')">reject <span class="key">x</span></button>
  <button onclick="decide('defer')">defer <span class="key">d</span></button>
</div>
{keys}
</body></html>"""


def render_identity_queue_empty(
    totals: dict[str, Any], lane: str | None = None, *, deferred_only: bool = False
) -> str:
    scope = f" in lane '{lane}'" if lane else (" in the deferred view" if deferred_only else "")
    deferred_tail = ""
    if not deferred_only and int(totals.get("deferred") or 0):
        deferred_tail = (
            f"  {totals['deferred']} proposition(s) you deferred are waiting in the deferred view."
        )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>artist identity review</title>
<style>{_STYLE}</style></head>
<body>
<header><b>artist identity review</b><span class="pos">queue empty</span></header>
<div class="group-line">No pending propositions remain{scope}{deferred_tail}
 ({totals["candidates"]} candidate rows reviewed into {totals["propositions"]} propositions,
 {totals["flagged"]} flagged).  Nothing was auto-confirmed: every decision went through
 the reviewed candidate contracts.</div>
<div class="bar"><a class="back" href="/">reload queue</a></div>
</body></html>"""


def render_dossier_page(
    dossier: dict[str, Any], entry: str, *, pending: list[dict[str, Any]] | None = None
) -> str:
    """The composed artist dossier rendered in the app's style with a link
    back to the current proposition — plus the artist's pending claims with
    the operator's confirm affordance (operator follow-up: claims the
    operator knows are correct must be confirmable from the identity view,
    not only from the queue's one-proposition-at-a-time page)."""

    def section_rows(items: list[Any]) -> str:
        if not items:
            return '<div class="section">—</div>'
        rows = []
        for item in items:
            if isinstance(item, dict):
                text = ", ".join(f"{k}={v}" for k, v in sorted(item.items()) if v is not None)
            else:
                text = str(item)
            rows.append(f'<div class="section">{_esc(text[:400])}</div>')
        return "".join(rows)

    parts = [
        f'<!doctype html><html><head><meta charset="utf-8"><title>dossier</title>'
        f"<style>{_STYLE}</style></head><body>"
        f"<header><b>artist dossier · {_esc(entry)}</b>"
        '<span class="pos"><a class="back" href="/">back to review</a></span></header>'
        '<div class="dossier">'
    ]
    for key, value in dossier.items():
        if isinstance(value, dict):
            for sub_key in ("identity", "summary", "shown", "total"):
                if sub_key in value:
                    parts.append(f"<h2>{_esc(key)} · {_esc(sub_key)}</h2>")
                    inner = value[sub_key]
                    parts.append(section_rows(inner if isinstance(inner, list) else [inner]))
        elif isinstance(value, list):
            parts.append(f"<h2>{_esc(key)}</h2>")
            parts.append(section_rows(value))
    parts.append("</div>")
    subject_raw = entry.partition(":")[2]
    parts.append(
        f'<div class="dossier">{_dossier_claims_section(pending or [], subject_raw)}</div>'
    )
    parts.append("</body></html>")
    return "".join(parts)


_DOSSIER_CLAIMS_SCRIPT = """
<script>
var inFlight = false;
var claimRefs = CLAIM_REFS_JSON;
function confirmClaim(index) {
  var bar = document.getElementById('status-bar');
  if (inFlight) return;
  var refs = claimRefs[index];
  if (!refs) return;
  inFlight = true;
  var note = document.getElementById('note');
  bar.textContent = 'recording confirm\\u2026';
  bar.className = 'status-bar success';
  bar.style.display = 'block';
  fetch('/decide', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({proposition: index, decision: 'confirm',
                              match_refs: refs,
                              note: note ? note.value : null})})
    .then(async function (response) {
      if (response.ok) {
        window.location.href = REDIRECT_URL;
      } else {
        inFlight = false;
        bar.textContent = await response.text();
        bar.className = 'status-bar error';
        bar.style.display = 'block';
      }
    })
    .catch(function (error) {
      inFlight = false;
      bar.textContent = 'request failed: ' + error;
      bar.className = 'status-bar error';
      bar.style.display = 'block';
    });
}
var buttons = document.querySelectorAll('button[data-index]');
for (var i = 0; i < buttons.length; i++) {
  buttons[i].addEventListener('click', function () {
    confirmClaim(parseInt(this.getAttribute('data-index'), 10));
  });
}
</script>
"""


def _dossier_claims_section(pending: list[dict[str, Any]], subject_raw: str) -> str:
    """This artist's pending claims, each with the action its target shape
    honestly supports (operator follow-up): a confirmable proposition gets
    the same reviewed /decide confirm the queue page records; a bare-handle
    claim names why confirmation cannot land yet and links into the queue
    where the reviewed bind is.  Nothing here bypasses the review
    contracts — no shortcut, no auto-confirm."""
    if not pending:
        return ""
    rows: list[str] = []
    refs_map: dict[str, list[str]] = {}
    for entry in pending:
        proposition = entry["proposition"]
        match_refs = [row["match_ref"] for row in proposition["candidate_rows"]]
        deferred_badge = (
            ' <span class="badge temporal">previously deferred</span>'
            if proposition["deferred"]
            else ""
        )
        row = (
            '<div class="statement">'
            f"{_proposition_statement(proposition)}"
            f' <span class="badge">{_esc(proposition["lane"])}</span>{deferred_badge}'
            "</div>"
        )
        if proposition.get("confirmable", True):
            # The refs map mirrors the buttons exactly — a queue index is
            # confirmable from the dossier iff it has an entry here.
            refs_map[str(entry["queue_index"])] = match_refs
            row += (
                '<div class="claim-action">'
                f'<button class="hot" data-index="{entry["queue_index"]}">confirm</button>'
                '<span class="section">records the reviewed confirm on this claim only</span>'
                "</div>"
            )
        else:
            row += (
                '<div class="claim-action">'
                f'<a href="/goto?i={entry["queue_index"]}">review in queue</a>'
                '<span class="section">confirmation needs the reviewed bind first</span>'
                "</div>"
            )
        reason = _confirm_reason(proposition)
        if reason:
            row += f'<div class="reason">{_esc(reason)}</div>'
        rows.append(row)
    script = _DOSSIER_CLAIMS_SCRIPT.replace("CLAIM_REFS_JSON", json.dumps(refs_map)).replace(
        "REDIRECT_URL", json.dumps(f"/dossier?subject={subject_raw}")
    )
    return (
        "<h2>pending claims</h2>"
        '<div class="section">Confirm here records the same reviewed decision as the'
        " queue page — the resolution policy settles well-supported cases on its"
        " own, this surface is for the rest — and a note can be attached to each"
        " decision.</div>"
        + "".join(rows)
        + '<input type="text" id="note" placeholder="decision note (optional)">'
        + '<div id="status-bar" class="status-bar" style="display:none;"></div>'
        + script
    )
