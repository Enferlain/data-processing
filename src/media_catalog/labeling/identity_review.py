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

import sqlite3
from pathlib import Path
from typing import Any

from media_catalog.labeling.media import resolve_post_media
from media_catalog.labeling.render import render_post_view
from media_catalog.labeling.sankaku import SankakuDisplayResolver
from media_catalog.projections.review_queue import build_review_queue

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
        self.queue = build_review_queue(self.connection, state="pending")
        self.cursor = 0

    # ── navigation ─────────────────────────────────────────────────────

    def refresh(self) -> None:
        """Rebuild the queue from candidate state (after decisions); the
        cursor stays, so it now points at the next undecided proposition
        (confirmed/rejected rows have left the pending queue)."""
        self.queue = build_review_queue(self.connection, state="pending")

    def current(self) -> dict[str, Any] | None:
        propositions = self.queue["propositions"]
        if not self._valid_cursor():
            return None
        return propositions[self.cursor]

    def _valid_cursor(self) -> bool:
        return 0 <= self.cursor < len(self.queue["propositions"])

    def advance(self, delta: int) -> None:
        propositions = self.queue["propositions"]
        self.cursor = max(0, min(len(propositions) - 1, self.cursor + delta))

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

    # ── page assembly ──────────────────────────────────────────────────

    def page(self) -> str | None:
        proposition = self.current()
        if proposition is None:
            return render_identity_queue_empty(self.queue["totals"])
        return render_identity_page(
            proposition,
            subject_art=self._artwork_views(proposition["representative_posts"]["subject"]),
            target_art=self._artwork_views(proposition["representative_posts"]["target"]),
            pos=self.cursor + 1,
            total=self.queue["totals"]["propositions"],
            group=self.group_of(proposition),
        )

    def dossier_page(self) -> str | None:
        """The composed artist dossier for the current proposition's
        subject, server-rendered with a link back."""
        proposition = self.current()
        if proposition is None:
            return None
        from media_catalog.projections.dossier import build_artist_dossier

        entry = f"attribution:{proposition['subject']['entity_id']}"
        dossier = build_artist_dossier(self.connection, entry)
        return render_dossier_page(dossier, entry)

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
          align-items: baseline; justify-content: space-between; }
 header b { font-size: 15px; }
 header .pos { color: #8ab4f8; }
 .group-line { padding: 6px 16px; color: #fdd663; font-size: 13px; background: #191919;
               border-bottom: 1px solid #282828; }
 .panels { display: flex; gap: 8px; padding: 8px; box-sizing: border-box; }
 .panel { flex: 1; background: #181818; border-radius: 6px; padding: 10px 12px; min-width: 0; }
 .panel h3 { margin: 0 0 6px 0; font-size: 14px; color: #8ab4f8; }
 .panel .row { font-size: 13px; color: #ccc; padding: 2px 0; overflow-wrap: anywhere; }
 .panel .row b { color: #eee; }
 .evidence { padding: 8px 16px; font-size: 13px; }
 .evidence h3 { margin: 0 0 4px 0; font-size: 13px; color: #8ab4f8; }
 .evidence table { border-collapse: collapse; width: 100%; }
 .evidence td { border-top: 1px solid #282828; padding: 4px 8px 4px 0; color: #ccc;
                vertical-align: top; }
 .badge { display: inline-block; font-size: 11px; font-weight: bold; padding: 3px 8px;
          border-radius: 4px; margin: 6px 16px 0 16px; text-transform: uppercase;
          letter-spacing: .5px; }
 .badge.merge { background: #7f1d1d; color: #fecaca; }
 .badge.competition { background: #7c2d12; color: #fed7aa; }
 .badge.bridge { background: #1e3a8a; color: #bfdbfe; }
 .badge.temporal { background: #713f12; color: #fde68a; }
 .art { padding: 8px 16px; display: flex; gap: 8px; }
 .art .thumb { flex: 1; background: #202020; border-radius: 6px; overflow: hidden;
               display: flex; flex-direction: column; max-width: 25%; }
 .art .thumb .media-elem { width: 100%; height: 140px; object-fit: contain; background: #000; }
 .art .thumb video.media-elem { height: 140px; }
 .art .thumb .meta { font-size: 11px; color: #aaa; padding: 4px 6px; overflow: hidden;
                     text-overflow: ellipsis; white-space: nowrap; }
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
 input[type=text] { flex: 1; font-size: 15px; padding: 10px; border-radius: 6px;
                    border: 1px solid #444; background: #2a2a2a; color: #eee; }
 .key { opacity: .6; font-size: 11px; display: block; }
 a.back { color: #8ab4f8; text-decoration: underline; }
 .art-title { padding: 8px 16px 0 16px; font-size: 13px; color: #8ab4f8; }
 .shared-line { padding: 4px 16px; font-size: 13px; color: #ccc; }
 .dossier h2 { font-size: 15px; color: #8ab4f8; margin: 16px 16px 4px 16px; }
 .statement { padding: 8px 16px 0 16px; font-size: 13px; color: #eee; }
 .statement .row b { font-size: 14px; }
 .legend { padding: 4px 16px; font-size: 12px; color: #9aa4b2; }
 .reason { margin: 8px 16px; padding: 8px 12px; background: #3a2a12; color: #fde68a;
           border: 1px solid #a16207; border-radius: 6px; font-size: 13px; }
"""

_KEY_HANDLER = """
<script>
function decide(decision) {{
  var bar = document.getElementById('status-bar');
  if (decision === 'confirm' && !CONFIRMABLE) {{
    bar.textContent = CONFIRM_REASON;
    bar.className = 'status-bar error';
    bar.style.display = 'block';
    return;
  }}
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
      window.location.href = decision === 'defer' ? '/next' : '/';
    }} else {{
      bar.textContent = await response.text();
      bar.className = 'status-bar error';
      bar.style.display = 'block';
    }}
  }}).catch(function (error) {{
    bar.textContent = 'request failed: ' + error;
    bar.className = 'status-bar error';
    bar.style.display = 'block';
  }});
}}
function navigate(delta) {{ window.location.href = delta > 0 ? '/next' : '/prev'; }}
document.addEventListener('keydown', function (event) {{
  if (event.target && event.target.tagName === 'INPUT') return;
  if (event.key === 'j') navigate(1);
  else if (event.key === 'k') navigate(-1);
  else if (event.key === 'c') decide('confirm');
  else if (event.key === 'x') decide('reject');
  else if (event.key === 'd') decide('defer');
  else if (event.key === 'o') window.location.href = '/dossier';
}});
</script>
"""


def _flag_badges(proposition: dict[str, Any]) -> str:
    flags = proposition["flags"]
    badges = []
    if flags["merge_conflict"]:
        badges.append('<span class="badge merge">merge conflict</span>')
    if flags["same_platform_competition"]:
        badges.append('<span class="badge competition">same-platform competition</span>')
    if flags["cross_platform_bridge"]:
        badges.append('<span class="badge bridge">cross-platform bridge</span>')
    if flags["temporal_uncertainty"]:
        badges.append('<span class="badge temporal">handle temporal uncertainty</span>')
    return "".join(badges)


def _identity_line(identity_ids: list[int]) -> str:
    if not identity_ids:
        return "no confirmed identity"
    return ", ".join(f"identity {identity}" for identity in identity_ids)


def _subject_panel(proposition: dict[str, Any]) -> str:
    subject = proposition["subject"]
    alias_line = _alias_line(subject)
    return (
        '<div class="panel"><h3>subject artist</h3>'
        f'<div class="row"><b>{_esc(subject["primary_name"])}</b>'
        f" · {_esc(subject['platform'])} · entity {subject['entity_id']}</div>"
        f'<div class="row">aliases: {_esc(alias_line)}</div>'
        f'<div class="row">confirmed identity: {_identity_line(subject["identity_ids"])}</div>'
        "</div>"
    )


def _target_panel(proposition: dict[str, Any]) -> str:
    target = proposition["target"]
    if target["kind"] == "account":
        rows = [
            f'<div class="row"><b>{_esc(target["handle"] or "?")}</b> · {_esc(target["platform"])}'
            f" · account {target['account_id']}</div>",
            f'<div class="row">display name: {_esc(target["display_name"] or "—")}</div>',
            f'<div class="row">bio: {_esc(target["bio"] or "—")}</div>',
            f'<div class="row">website: {_esc(target["website_url"] or "—")}</div>',
            f'<div class="row">last observed: {_esc(target["observed_at"] or "—")}</div>',
        ]
    elif target["kind"] == "handle":
        corroboration = _esc(target.get("classification", "?"))
        claim_observed = _esc(target.get("claim_observed_at") or "—")
        first_observed = _esc(target.get("first_observed_at") or "—")
        rows = [
            f'<div class="row"><b>handle {_esc(target.get("claimed_handle", "?"))}</b>'
            f" · {_esc(target.get('platform', '?'))} · reference {target['reference_id']}</div>",
            f'<div class="row">claim observed: {claim_observed}</div>',
            f'<div class="row">first account observation: {first_observed}</div>',
            f'<div class="row">corroboration: {corroboration}</div>',
        ]
    else:
        rows = [
            f'<div class="row"><b>{_esc(target["primary_name"] or "?")}</b>'
            f" · {_esc(target['platform'])} · entity {target['entity_id']}</div>",
            f'<div class="row">aliases: {_esc(_alias_line(target))}</div>',
            f'<div class="row">confirmed identity: {_identity_line(target["identity_ids"])}</div>',
        ]
    return '<div class="panel"><h3>target</h3>' + "".join(rows) + "</div>"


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
            f"<td>{_esc(str(url)[:100])}</td>"
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="4">no attached evidence rows</td></tr>')
    header = "<tr><td>kind · strength</td><td>claim source</td><td>observed</td><td>url</td></tr>"
    return header + "".join(rows)


def _art_pane(views: list[dict[str, str]], empty_note: str) -> str:
    if not views:
        return f'<div class="row" style="padding: 4px 16px;">{empty_note}</div>'
    panes = []
    for view in views:
        panes.append(
            f'<div class="thumb">{view["media_html"]}'
            f'<div class="meta">{_esc(view["name"])}</div></div>'
        )
    return f'<div class="art">{"".join(panes)}</div>'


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


def _proposition_statement(proposition: dict[str, Any]) -> str:
    """The proposition in one plain sentence, with what confirm would do —
    the operator should never have to reconstruct the question from raw
    field values."""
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
            " exactly like catalog match-review."
        )
    elif target["kind"] == "handle":
        lead = (
            f"{_esc(subject)} is claimed to own the {_esc(target.get('platform', '?'))}"
            f" handle <b>{_esc(target.get('claimed_handle', '?'))}</b>"
            f" (reference {target['reference_id']})."
        )
        meaning = (
            "Confirm records the claim as reviewed — but a bare handle has no stable"
            " account id, so it must be bound first (see the note below)."
        )
    else:
        lead = f"{_esc(subject)} and {_esc(target['label'])} are claimed to be the same artist."
        meaning = "Confirm records: both entries are one artist — it joins the identities."
    return f'<div class="row"><b>{lead}</b></div><div class="row">{_esc(meaning)}</div>'


def _flag_legend(proposition: dict[str, Any]) -> str:
    flags = proposition["flags"]
    parts = []
    if flags["merge_conflict"]:
        parts.append("merge conflict — both sides already belong to different confirmed identities")
    if flags["same_platform_competition"]:
        parts.append(
            "same-platform competition — multiple artists on one platform claim this"
            " target (a genuine conflict)"
        )
    if flags["cross_platform_bridge"]:
        parts.append(
            "cross-platform bridge — the same artist's pages on multiple platforms"
            " claim this target (corroboration, not conflict)"
        )
    if flags["temporal_uncertainty"]:
        parts.append(
            "temporal uncertainty — no account is provably bound to this handle under"
            " the claim's timeline (see corroboration)"
        )
    if not parts:
        return ""
    return f'<div class="legend">{" · ".join(_esc(part) for part in parts)}</div>'


def _confirm_reason(proposition: dict[str, Any]) -> str:
    """Why confirm cannot land on this proposition yet, and the reviewed
    path that unblocks it (binding is a separate decision — never done
    here)."""
    target = proposition["target"]
    if target.get("kind") != "handle":
        return ""
    account_id = target.get("corroborating_account_id")
    reference_id = target["reference_id"]
    if account_id is None:
        return (
            "No catalog account was ever observed holding this handle, so it cannot"
            " be confirmed — reject it as a false claim, or defer it until evidence"
            " appears."
        )
    reason = (
        "Confirm requires a stable account: bind the handle first"
        f" (catalog handle-bind {reference_id} --account {account_id} — a reviewed"
        " decision backed by the temporal handle evidence), re-run discover-links,"
        " then confirm. Reject and defer work now."
    )
    if target.get("classification") == "historical":
        reason += (
            " Note: the account acquired this handle only AFTER the claim was"
            " observed (handle-reuse risk) — binding is your reviewed call."
        )
    return reason


def _shared_works_line(shared_work_ids: list[int]) -> str:
    if not shared_work_ids:
        return "no shared works found"
    names = ", ".join(f"work {work_id}" for work_id in shared_work_ids)
    return f"shared works: {names}"


def render_identity_page(
    proposition: dict[str, Any],
    *,
    subject_art: list[dict[str, str]],
    target_art: list[dict[str, str]],
    pos: int,
    total: int,
    group: dict[str, Any] | None,
) -> str:
    """One proposition's review page: artist-grouped position, side-by-side
    profiles, evidence provenance with flags, representative artworks, and
    the decision bar with keyboard shortcuts."""
    subject = proposition["subject"]
    group_label = group["label"] if group else subject["label"]
    group_count = group["proposition_count"] if group else 1
    match_refs = [row["match_ref"] for row in proposition["candidate_rows"]]
    import json

    reason = _confirm_reason(proposition)
    keys = (
        _KEY_HANDLER.replace("PROPOSITION_INDEX", str(pos - 1))
        .replace("MATCH_REFS_JSON", json.dumps(match_refs))
        .replace("CONFIRMABLE", "true" if proposition.get("confirmable", True) else "false")
        .replace("CONFIRM_REASON", json.dumps(reason or ""))
        .replace("{{", "{")
        .replace("}}", "}")
    )
    shared = proposition["representative_posts"]["shared_work_ids"]
    shared_line = _shared_works_line(shared)
    disabled = "" if proposition.get("confirmable", True) else " disabled"
    restated_tail = (
        f" · {proposition['restated_rows']} restated row(s)" if proposition["restated_rows"] else ""
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>artist identity review</title>
<style>{_STYLE}</style></head>
<body>
<header>
  <b>artist identity review</b>
  <span class="pos">{pos} / {total} &nbsp; score {proposition["score"]}</span>
</header>
<div class="group-line">artist group: {_esc(group_label)} — {group_count} proposition(s);
  candidate rows: {len(match_refs)}</div>
<div class="statement">{_proposition_statement(proposition)}</div>
{_flag_badges(proposition)}
{_flag_legend(proposition)}
{f'<div class="reason">{_esc(reason)}</div>' if reason else ""}
<div class="panels">
{_subject_panel(proposition)}
{_target_panel(proposition)}
</div>
<div class="evidence">
<h3>evidence provenance — {proposition["independent_directions"]} independent claim direction(s),
  {proposition["distinct_sources"]} distinct source(s){restated_tail}</h3>
<table>{_evidence_rows(proposition)}</table>
</div>
<h3 class="art-title">representative artworks</h3>
{_art_pane(subject_art, "no media-usable subject works")}
{_art_pane(target_art, "no media-usable target works")}
<div class="shared-line">{_esc(shared_line)}</div>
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


def render_identity_queue_empty(totals: dict[str, Any]) -> str:
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>artist identity review</title>
<style>{_STYLE}</style></head>
<body>
<header><b>artist identity review</b><span class="pos">queue empty</span></header>
<div class="group-line">No pending propositions remain
 ({totals["candidates"]} candidate rows reviewed into {totals["propositions"]} propositions,
 {totals["flagged"]} flagged).  Nothing was auto-confirmed: every decision went through
 the reviewed candidate contracts.</div>
<div class="bar"><a class="back" href="/">reload queue</a></div>
</body></html>"""


def render_dossier_page(dossier: dict[str, Any], entry: str) -> str:
    """The composed artist dossier rendered in the app's style with a link
    back to the current proposition."""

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
    parts.append("</div></body></html>")
    return "".join(parts)
