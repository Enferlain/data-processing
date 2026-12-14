"""The artist identity review-queue projection (change
``add-artist-identity-review``).

Report-only: groups the pending attribution candidates into underlying
propositions — one subject attribution entity related to one target (a
resolved account, a resolved attribution entity, or an unresolved platform
reference) — groups propositions by artist (keyed on the confirmed identity
when the subject is a member), classifies each proposition's evidence by
claim source and independence, flags conflicts (same-platform competition,
cross-platform bridge, confirmed-identity merge) and handle temporal
uncertainty, and orders a representative review sequence.

Nothing here records decisions, confirms candidates, binds references, or
mutates any candidate, review, or identity state.  The CLI queue command and
the browser review interface consume this one projection.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from media_catalog.projections.handle_resolution import reference_corroboration

_REPRESENTATIVE_POSTS = 4
_SHARED_WORKS = 4
#: Per-side attributed-post sample for shared-work detection (the display
#: sample stays at _REPRESENTATIVE_POSTS; this is the scan window).
_SHARED_SCAN = 200

#: ``link_observations.source_context`` values mapped to claim-source kinds.
_DIRECTORY_CONTEXTS = frozenset({"attribution.url"})
_ACCOUNT_CONTEXTS = frozenset(
    {"account.bio", "account.website", "account.profile", "account.social"}
)

#: State filter values the queue accepts (the candidate review states).
_QUEUE_STATES = frozenset({"pending", "confirmed", "rejected"})


def build_review_queue(
    connection: sqlite3.Connection,
    *,
    state: str = "pending",
    corroborator: _HandleCorroboration | None = None,
) -> dict[str, Any]:
    """Build the artist identity review queue from candidate state.

    One bounded pass over the candidates in ``state`` (default pending):
    proposition grouping, artist/identity grouping, evidence classification,
    conflict and temporal flags, representative artwork posts, and the
    review ordering — read-only.

    ``corroborator`` reuses a handle-corroboration cache across builds.
    The canonical policy reads only platform references, link
    observations, and account snapshots — none of which a confirm, reject,
    or defer touches — so a review session's rebuilds after decisions
    return identical corroborations.  The caller must invalidate a
    reference when a binding changes its resolution state (see
    ``_HandleCorroboration.invalidate``).
    """
    if state not in _QUEUE_STATES:
        raise ValueError(f"unsupported review state: {state}")
    rows = connection.execute(
        """SELECT c.attribution_candidate_id, c.subject_attribution_id,
                  c.target_attribution_id, c.target_account_id,
                  c.target_reference_id, c.score,
                  c.evidence_generation, c.review_revision
             FROM attribution_match_candidates c
            WHERE c.current_state = ?
            ORDER BY c.attribution_candidate_id""",
        (state,),
    ).fetchall()

    proposition_rows: dict[tuple[int, int | None, int | None, int | None], list[dict]] = {}
    for row in rows:
        # The proposition is the subject related to ONE target.  The
        # strongest target anchor wins: a resolved account or entity is the
        # target; the reference is provenance detail (several claimed URLs
        # resolving to one account consolidate).  Only an unresolved
        # reference is itself the target.
        target_account_id = row["target_account_id"]
        target_entity_id = row["target_attribution_id"]
        key = (
            int(row["subject_attribution_id"]),
            target_entity_id,
            target_account_id,
            row["target_reference_id"]
            if target_account_id is None and target_entity_id is None
            else None,
        )
        proposition_rows.setdefault(key, []).append(
            {
                "match_ref": f"attribution:{int(row['attribution_candidate_id'])}",
                "candidate_id": int(row["attribution_candidate_id"]),
                "score": int(row["score"]),
                "evidence_generation": int(row["evidence_generation"]),
                "review_revision": int(row["review_revision"]),
                "target_reference_id": row["target_reference_id"],
            }
        )

    entity_index = _EntityIndex(connection)
    if corroborator is None:
        corroborator = _HandleCorroboration(connection)
    propositions: list[dict[str, Any]] = []
    for key, candidates in proposition_rows.items():
        propositions.append(
            _build_proposition(connection, entity_index, corroborator, key, candidates)
        )

    _flag_competition_and_bridges(propositions)
    for proposition in propositions:
        proposition["lane"] = _lane(proposition)
    _annotate_bind_impact(propositions)
    _annotate_policy_resolutions(connection, propositions)
    propositions.sort(key=_ordering_key)
    artists = _artist_groups(propositions)

    # Flagged counts read flag VALUES (operator follow-up finding 6): a
    # proposition with every flag false is not flagged, and the old
    # nonempty-dict truthiness counted every proposition as flagged.
    def _flagged(proposition: dict[str, Any]) -> bool:
        return any(proposition["flags"].values())

    return {
        "state": state,
        "lanes": sorted(_LANE_ORDER),
        "totals": {
            "candidates": len(rows),
            "propositions": len(propositions),
            "artists": len(artists),
            "deferred": sum(1 for p in propositions if p["deferred"]),
            "flagged": sum(1 for p in propositions if _flagged(p)),
            # Lane counts cover ACTIVE review only (operator follow-up
            # round 3, finding 4): a deferred proposition leaves the
            # ordinary flow until the deferred view or materially new
            # evidence (its generation advanced past the deferral) brings
            # it back, so it must not sit in a lane count the operator
            # works through.
            "by_lane": {
                lane: sum(1 for p in propositions if p["lane"] == lane and not p["deferred"])
                for lane in sorted(_LANE_ORDER)
            },
            "by_flag": {
                "merge_conflict": sum(1 for p in propositions if p["flags"]["merge_conflict"]),
                "same_platform_competition": sum(
                    1 for p in propositions if p["flags"]["same_platform_competition"]
                ),
                "cross_platform_bridge": sum(
                    1 for p in propositions if p["flags"]["cross_platform_bridge"]
                ),
                "same_artist_claims": sum(
                    1 for p in propositions if p["flags"]["same_artist_claims"]
                ),
                "temporal_uncertainty": sum(
                    1 for p in propositions if p["flags"]["temporal_uncertainty"]
                ),
            },
        },
        "artists": artists,
        "propositions": propositions,
    }


class _EntityIndex:
    """Bounded lookups over attribution entities, their names, and identity
    membership, loaded once per queue build."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self._primary_names: dict[int, str] = {}
        self._aliases: dict[int, list[str]] = {}
        for row in connection.execute(
            """SELECT n.attribution_entity_id, n.name, n.name_kind
                 FROM attribution_names n
                WHERE n.name_kind IN ('primary', 'alias')
                ORDER BY n.attribution_name_id"""
        ):
            entity = int(row["attribution_entity_id"])
            name = str(row["name"])
            if row["name_kind"] == "primary":
                self._primary_names.setdefault(entity, name)
            else:
                aliases = self._aliases.setdefault(entity, [])
                # Provider re-fetches retain the same alias row twice; the
                # review surfaces show each name once (order preserved).
                if name.casefold() not in {a.casefold() for a in aliases}:
                    aliases.append(name)
        self._platforms: dict[int, str] = {
            int(row["attribution_entity_id"]): str(row["platform_key"])
            for row in connection.execute(
                """SELECT ae.attribution_entity_id, p.platform_key
                     FROM attribution_entities ae JOIN platforms p USING(platform_id)"""
            )
        }
        self._identities: dict[int, set[int]] = {}
        for row in connection.execute(
            "SELECT attribution_entity_id, identity_id FROM identity_attribution_entities"
        ):
            self._identities.setdefault(int(row["attribution_entity_id"]), set()).add(
                int(row["identity_id"])
            )

    def primary_name(self, entity_id: int | None) -> str | None:
        if entity_id is None:
            return None
        return self._primary_names.get(int(entity_id))

    def aliases(self, entity_id: int | None) -> list[str]:
        if entity_id is None:
            return []
        return list(self._aliases.get(int(entity_id), ()))

    def names(self, entity_id: int | None) -> list[str]:
        primary = self.primary_name(entity_id)
        aliases = self.aliases(entity_id)
        return ([primary] if primary else []) + aliases

    def platform(self, entity_id: int | None) -> str | None:
        if entity_id is None:
            return None
        return self._platforms.get(int(entity_id))

    def identities(self, entity_id: int | None) -> set[int]:
        if entity_id is None:
            return set()
        return set(self._identities.get(int(entity_id), ()))

    def label(self, entity_id: int | None) -> str:
        name = self.primary_name(entity_id)
        platform = self.platform(entity_id)
        if name and platform:
            return f"{name}@{platform}"
        return f"entity:{entity_id}"


class _HandleCorroboration:
    """Canonical temporal corroboration for the queue's claimed handles,
    delegated to the shared ``reference_corroboration`` policy (one policy
    for the handle-resolution report, this queue, and the bind-approval
    evidence — never a competing simplification): every candidate account
    with its observation window, ambiguity, and the window-based
    classification.  ``corroborating_account_id`` is the single
    unambiguous candidate for the bind hint — None when the handle is
    ambiguous or unobserved (the bind approval then names no account)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self._cache: dict[int, dict[str, Any]] = {}

    def for_reference(self, platform_reference_id: int) -> dict[str, Any]:
        cached = self._cache.get(int(platform_reference_id))
        if cached is not None:
            return cached
        result = dict(reference_corroboration(self.connection, int(platform_reference_id)))
        candidates = result.get("candidates") or []
        result["corroborating_account_id"] = (
            candidates[0]["account_id"] if len(candidates) == 1 else None
        )
        self._cache[int(platform_reference_id)] = result
        return result

    def invalidate(self, platform_reference_id: int) -> None:
        """Drop the cached corroboration for one reference.  A binding
        changes that reference's resolution state; the next build
        re-derives it through the canonical policy."""
        self._cache.pop(int(platform_reference_id), None)


def _confirmable(target: dict[str, Any]) -> bool:
    """Whether the reviewed confirm decision can land on a proposition of
    this target shape under the existing candidate review contracts:
    entity and account targets anchor a stable identity member directly,
    and a stable-id reference is materialized into its account at confirm
    time.  A bare HANDLE reference is not confirmable — identity membership
    requires a stable account id, and binding a handle to one is the
    separate reviewed handle-bind decision (after which the service
    retargets the pending candidates to their account)."""
    if target.get("kind") in {"account", "entity"}:
        return True
    return target.get("identifier_kind") == "stable_id"


def _claim_acquisition(
    connection: sqlite3.Connection, platform: str | None, handle: str | None
) -> dict[str, Any] | None:
    """The x-identity acquisition probe history for a claimed handle
    (operator follow-up, unresolved-claim diagnosis): whether the claim
    was ever submitted to the profile lookup, and what the probes found —
    so the operator never has to discover by hand that an "unresolvable"
    claim was simply never probed.

    Reads the remote-sync ledger — the wire history, not a
    reinterpretation: the latest ``fetch_account`` profile probe
    (FxTwitter), and, when that probe returned not-found, the latest
    ``check_existence`` second-source probe (X's own anonymous oEmbed,
    bead data-processing-fjf — measured live, 20 of 30 sampled
    profile-lookup misses were live accounts).  Returns ``None`` for
    non-X platforms (no acquisition channel exists for them), and a
    status dict otherwise:

    - ``never_queried``: no probe ever targeted the handle.
    - ``resolved``: the latest profile probe returned a profile.
    - ``live_lookup_miss``: the profile probe returned not-found but the
      oEmbed oracle confirms the account exists — a lookup miss, kept
      open for reciprocal evidence.
    - ``confirmed_unavailable``: BOTH sources say not-found — the handle
      is renamed, deleted, or suspended today, a much stronger verdict
      than either source alone.
    - ``unavailable_unverified``: the profile probe returned not-found
      and the second source has not answered yet.
    - ``transient_failure``: the latest relevant probe failed in
      transport — retry warranted.
    """
    if not handle or (platform or "").lower() not in {"x", "twitter"}:
        return None
    fetch = connection.execute(
        """SELECT status, termination_outcome, finished_at
             FROM remote_runs
            WHERE operation = 'fetch_account'
              AND origin_kind = 'x_enrichment'
              AND target = ? COLLATE NOCASE
            ORDER BY remote_run_id DESC
            LIMIT 1""",
        (handle,),
    ).fetchone()
    if fetch is None:
        return {"status": "never_queried"}
    if str(fetch["status"]) == "complete":
        return {"status": "resolved", "finished_at": fetch["finished_at"]}
    if str(fetch["termination_outcome"]) != "unavailable":
        return {"status": "transient_failure", "finished_at": fetch["finished_at"]}
    existence = connection.execute(
        """SELECT status, termination_outcome, finished_at
             FROM remote_runs
            WHERE operation = 'check_existence'
              AND origin_kind = 'x_enrichment'
              AND target = ? COLLATE NOCASE
            ORDER BY remote_run_id DESC
            LIMIT 1""",
        (handle,),
    ).fetchone()
    if existence is None or str(existence["status"]) == "running":
        return {"status": "unavailable_unverified", "finished_at": fetch["finished_at"]}
    if str(existence["status"]) == "failed":
        return {"status": "transient_failure", "finished_at": existence["finished_at"]}
    if str(existence["termination_outcome"]) == "success":
        return {
            "status": "live_lookup_miss",
            "finished_at": fetch["finished_at"],
            "checked_at": existence["finished_at"],
        }
    return {
        "status": "confirmed_unavailable",
        "finished_at": fetch["finished_at"],
        "checked_at": existence["finished_at"],
    }


def _reference_declarations(
    connection: sqlite3.Connection, reference_id: int
) -> list[dict[str, Any]]:
    """Catalog accounts whose retained profile links declare this account
    reference (reciprocal evidence, bead ``data-processing-ryw``): a
    link observation with an account subject attached to the reference —
    e.g. a fetched pixiv profile whose ``twitter_url`` names this x
    handle.  Raw retained facts (account, platform, context, when) for
    the operator's bind/confirm judgment — never a window classification
    and never an auto-binding; computed live per build so a discovery run
    landing mid-session is reflected on the next refresh."""
    rows = connection.execute(
        """SELECT a.account_id, p.platform_key, a.native_account_id,
                  lo.source_context, lo.observed_at
             FROM link_observations lo
             JOIN external_link_references elr
               ON elr.external_link_id = lo.external_link_id
             JOIN accounts a ON a.account_id = lo.subject_account_id
             JOIN platforms p ON p.platform_id = a.platform_id
            WHERE elr.platform_reference_id = ?
              AND lo.subject_kind = 'account'
              AND lo.source_context LIKE 'account.%'
            ORDER BY lo.observed_at DESC, a.account_id""",
        (int(reference_id),),
    ).fetchall()
    return [
        {
            "account_id": int(row["account_id"]),
            "platform": str(row["platform_key"]),
            "native_account_id": str(row["native_account_id"]),
            "source_context": str(row["source_context"]),
            "observed_at": row["observed_at"],
        }
        for row in rows
    ]


def _build_proposition(
    connection: sqlite3.Connection,
    entity_index: _EntityIndex,
    corroborator: _HandleCorroboration,
    key: tuple[int, int | None, int | None, int | None],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    subject_id, target_entity_id, target_account_id, target_reference_id = key
    # A handle reference that retargeted into a resolved account keeps its
    # identity on the candidate rows: the in-review bind refreshes the
    # queue and must be able to find the proposition its reference
    # retargeted into (consolidation anchors by account).
    retained_references = sorted(
        {
            int(row["target_reference_id"])
            for row in candidates
            if row["target_reference_id"] is not None
        }
    )
    candidate_rows = [
        {field: value for field, value in row.items() if field != "target_reference_id"}
        for row in candidates
    ]
    evidence = _proposition_evidence(connection, candidate_rows)
    claim_sources = {row["claim_source"] for row in evidence if row["claim_source"]}
    independent_directions = len(claim_sources & {"directory_claim", "account_self_claim"})
    evidence_kinds = sorted({row["evidence_kind"] for row in evidence})

    target = _target_presentation(
        connection,
        entity_index,
        corroborator,
        target_entity_id,
        target_account_id,
        target_reference_id,
    )
    if target.get("kind") == "account" and retained_references:
        target["reference_ids"] = retained_references
    if target.get("kind") == "handle":
        # The claim's probe history and reciprocal declarations ride
        # along live (never cached across rebuilds — an operator-gated
        # acquisition run or a discovery pass can change them).
        target["acquisition"] = _claim_acquisition(
            connection, target.get("platform"), target.get("claimed_handle")
        )
        target["declarations"] = _reference_declarations(connection, int(target["reference_id"]))

    if target.get("kind") == "handle":
        comparison_handle = target.get("claimed_handle")
    else:
        comparison_handle = target.get("handle")
    name_match = bool(comparison_handle) and _name_agreement(
        comparison_handle, entity_index.names(subject_id)
    )
    subject_identities = entity_index.identities(subject_id)
    target_identities = (
        entity_index.identities(target_entity_id) if target_entity_id is not None else set()
    )
    target_account_identities = (
        _account_identities(connection, target_account_id)
        if target_account_id is not None
        else set()
    )
    # Merge conflict (operator follow-up finding 4): the subject entity and
    # the target — ENTITY or resolved ACCOUNT — already belong to different
    # confirmed identities (account membership lives in identity_accounts).
    merge_conflict = bool(
        subject_identities
        and (
            (target_identities and subject_identities != target_identities)
            or (target_account_identities and subject_identities != target_account_identities)
        )
    )

    # Representative artworks (operator follow-up round 3, circularity):
    # the dossier's own attribution traversal per side, split by
    # provenance.  CONFIRMED attribution — artist tag links, accounts of
    # confirmed candidates, confirmed identity members — is independent
    # evidence.  INFERRED attribution — accounts resolved from claimed
    # references through reviewed handle bindings, identity membership NOT
    # confirmed — is reported separately and never feeds the comparison
    # metrics.  The proposed target account is excluded from the subject
    # side entirely: its artwork is the TARGET side of this very
    # proposition, and letting it back would make the proposal its own
    # evidence (finding 1).
    subject_entities = _identity_entities(connection, entity_index, subject_id)
    proposed_account_id = int(target["account_id"]) if target["kind"] == "account" else None
    subject_split = _subject_accounts(
        connection, entity_index, subject_id, exclude_account_id=proposed_account_id
    )
    # Confirmed MINUS the proposed target: for this proposition the
    # target's own artwork is the PROPOSED attribution — it lives in the
    # target pane, never as subject-side evidence, even when its
    # membership is already confirmed (an account never corroborates a
    # proposal of itself; tag-attributed subject posts still overlap the
    # target genuinely).
    subject_accounts = [a for a in subject_split["confirmed"] if a != proposed_account_id]
    subject_posts = _artist_posts(
        connection, subject_entities, subject_accounts, limit=_REPRESENTATIVE_POSTS
    )
    subject_total = _artist_post_total(connection, subject_entities, subject_accounts)
    subject_inferred_accounts = subject_split["inferred"]
    subject_inferred_posts = (
        _artist_posts(connection, [], subject_inferred_accounts, limit=_REPRESENTATIVE_POSTS)
        if subject_inferred_accounts
        else []
    )
    subject_inferred_total = (
        _artist_post_total(connection, [], subject_inferred_accounts)
        if subject_inferred_accounts
        else 0
    )
    if target["kind"] == "entity":
        target_entities = _identity_entities(connection, entity_index, int(target["entity_id"]))
        target_split = _subject_accounts(connection, entity_index, int(target["entity_id"]))
        target_accounts = target_split["confirmed"]
        target_inferred_accounts = target_split["inferred"]
        target_inferred_posts = (
            _artist_posts(connection, [], target_inferred_accounts, limit=_REPRESENTATIVE_POSTS)
            if target_inferred_accounts
            else []
        )
        target_inferred_total = (
            _artist_post_total(connection, [], target_inferred_accounts)
            if target_inferred_accounts
            else 0
        )
        target_posts = _artist_posts(
            connection, target_entities, target_accounts, limit=_REPRESENTATIVE_POSTS
        )
        target_total = _artist_post_total(connection, target_entities, target_accounts)
    elif target["kind"] == "account":
        target_accounts = [
            int(target["account_id"]),
            *sorted(
                co_member
                for identity in target_account_identities
                for co_member in _identity_account_members(connection, identity)
                if co_member != int(target["account_id"])
            ),
        ]
        target_inferred_accounts: list[int] = []
        target_inferred_posts: list[int] = []
        target_inferred_total = 0
        target_posts = _artist_posts(connection, [], target_accounts, limit=_REPRESENTATIVE_POSTS)
        target_total = _artist_post_total(connection, [], target_accounts)
    else:
        target_accounts = []
        target_inferred_accounts = []
        target_inferred_posts = []
        target_inferred_total = 0
        target_posts = []
        target_total = 0

    # Shared works compare CONFIRMED attribution only (inferred
    # bound-handle artwork must not corroborate its own proposal), within
    # the bounded recent-post scan; the distinct count is exact over the
    # scanned windows and the id list is a bounded sample of it.  The
    # subject-side window already excludes the proposed target account,
    # so an account never overlaps with itself.
    shared_works_total, shared_work_ids = _shared_works(
        connection,
        _artist_posts(connection, subject_entities, subject_accounts, limit=_SHARED_SCAN),
        _artist_posts(
            connection,
            target_entities if target["kind"] == "entity" else [],
            target_accounts,
            limit=_SHARED_SCAN,
        ),
    )

    return {
        "subject": {
            "entity_id": subject_id,
            "label": entity_index.label(subject_id),
            "primary_name": entity_index.primary_name(subject_id),
            "aliases": entity_index.aliases(subject_id),
            "platform": entity_index.platform(subject_id),
            "identity_ids": sorted(subject_identities),
        },
        "target": target,
        "candidate_rows": candidate_rows,
        "score": max(int(c["score"]) for c in candidate_rows),
        "evidence": evidence,
        "evidence_kinds": evidence_kinds,
        "claim_sources": sorted(claim_sources),
        "independent_directions": independent_directions,
        "distinct_sources": len(
            {row["external_link_id"] for row in evidence if row["external_link_id"] is not None}
        ),
        "restated_rows": _restated_rows(evidence),
        "lexical": "lexical_name" in evidence_kinds,
        "portfolio_overlap": "artist_pair_lineage" in evidence_kinds,
        # Distinct shared WORKS from the work-graph lineage evidence —
        # its own complete per-artist-pair measurement — not the number
        # of lineage evidence rows (operator follow-up round 3, finding
        # 3).  Several pairs may claim overlapping works; the strongest
        # single pair count is the honest aggregate without double
        # counting.
        "portfolio_overlap_count": max(
            (
                int(row.get("distinct_works") or 0)
                for row in evidence
                if row["evidence_kind"] == "artist_pair_lineage"
            ),
            default=0,
        ),
        "name_match": name_match,
        "confirmable": _confirmable(target),
        "deferred": _deferred(connection, candidate_rows),
        "flags": {
            "merge_conflict": merge_conflict,
            "same_platform_competition": False,
            "cross_platform_bridge": False,
            "same_artist_claims": False,
            "temporal_uncertainty": (
                (
                    # A stable native id pins the account (confirm
                    # materializes it): handle-window corroboration does
                    # not apply — its unilateral classification is an
                    # artifact of the handle policy, not uncertainty.
                    target.get("identifier_kind") != "stable_id"
                    and (
                        target.get("classification") in {"historical", "unilateral"}
                        or bool(target.get("ambiguous"))
                    )
                )
                if target.get("kind") == "handle"
                else False
            ),
        },
        "representative_posts": {
            "subject": subject_posts,
            "subject_total": subject_total,
            "subject_inferred": subject_inferred_posts,
            "subject_inferred_total": subject_inferred_total,
            "target": target_posts,
            "target_total": target_total,
            "target_inferred": target_inferred_posts,
            "target_inferred_total": target_inferred_total,
            # The id list is a bounded sample; shared_works_total is the
            # exact overlap count over the scanned attributed-post
            # windows (labeled bounded in the UI, distinct from the
            # complete work-graph lineage measurement above).
            "shared_work_ids": shared_work_ids,
            "shared_works_total": shared_works_total,
        },
    }


def _proposition_evidence(
    connection: sqlite3.Connection, candidates: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    rows = []
    for candidate in candidates:
        for row in connection.execute(
            """SELECT me.evidence_kind, me.strength, me.observed_at,
                      me.link_observation_id, me.platform_reference_id,
                      me.components_json,
                      lo.source_context, lo.external_link_id, lo.original_url
                 FROM attribution_candidate_evidence ace
                 JOIN match_evidence me USING(evidence_id)
                 LEFT JOIN link_observations lo USING(link_observation_id)
                WHERE ace.attribution_candidate_id = ?
                ORDER BY me.evidence_id""",
            (candidate["candidate_id"],),
        ):
            context = row["source_context"]
            claim_source = None
            if context in _DIRECTORY_CONTEXTS:
                claim_source = "directory_claim"
            elif context in _ACCOUNT_CONTEXTS:
                claim_source = "account_self_claim"
            entry: dict[str, Any] = {
                "evidence_kind": str(row["evidence_kind"]),
                "strength": str(row["strength"]),
                "observed_at": row["observed_at"],
                "claim_source": claim_source,
                "source_context": context,
                "external_link_id": row["external_link_id"],
                "original_url": row["original_url"],
                "platform_reference_id": row["platform_reference_id"],
            }
            if entry["evidence_kind"] == "artist_pair_lineage":
                # The work-graph lineage measurement carries its own
                # distinct-work count; surface it so the queue reports
                # DISTINCT SHARED WORKS, never the count of evidence rows
                # (operator follow-up round 3, finding 3).
                try:
                    components = json.loads(row["components_json"] or "{}")
                except (TypeError, ValueError):
                    components = {}
                entry["distinct_works"] = int(components.get("distinct_works") or 0)
            rows.append(entry)
    return rows


def _restated_rows(evidence: list[dict[str, Any]]) -> int:
    """Evidence rows that restate a source link another row already carries
    (official_link rows beyond the first per external link)."""
    seen: set[int] = set()
    restated = 0
    for row in evidence:
        if row["evidence_kind"] != "official_link" or row["external_link_id"] is None:
            continue
        if row["external_link_id"] in seen:
            restated += 1
        else:
            seen.add(row["external_link_id"])
    return restated


def _target_presentation(
    connection: sqlite3.Connection,
    entity_index: _EntityIndex,
    corroborator: _HandleCorroboration,
    target_entity_id: int | None,
    target_account_id: int | None,
    target_reference_id: int | None,
) -> dict[str, Any]:
    if target_account_id is not None:
        snapshot = connection.execute(
            """SELECT s.handle, s.display_name, s.bio, s.website_url,
                      s.avatar_url, s.profile_url, s.observed_at, p.platform_key
                 FROM accounts a
                 JOIN platforms p USING(platform_id)
                 LEFT JOIN account_snapshots s
                   ON s.account_snapshot_id = (
                      SELECT s2.account_snapshot_id FROM account_snapshots s2
                       WHERE s2.account_id = a.account_id
                       ORDER BY s2.observed_at DESC, s2.account_snapshot_id DESC LIMIT 1)
                WHERE a.account_id = ?""",
            (target_account_id,),
        ).fetchone()
        if snapshot is None:
            return {"kind": "account", "account_id": target_account_id, "exists": False}
        return {
            "kind": "account",
            "account_id": target_account_id,
            "platform": str(snapshot["platform_key"]),
            "handle": snapshot["handle"],
            "display_name": snapshot["display_name"],
            "bio": snapshot["bio"],
            "website_url": snapshot["website_url"],
            "avatar_url": snapshot["avatar_url"],
            "profile_url": snapshot["profile_url"],
            "observed_at": snapshot["observed_at"],
            "identity_ids": sorted(_account_identities(connection, int(target_account_id))),
            "exists": True,
        }
    if target_reference_id is not None:
        corroboration = corroborator.for_reference(int(target_reference_id))
        target: dict[str, Any] = {
            "kind": "handle",
            "reference_id": target_reference_id,
            **corroboration,
        }
        if corroboration.get("identifier_kind") == "stable_id":
            # The stable native id pins one account; a profile acquisition
            # may have materialized it already (bead data-processing-ryw):
            # show the operator WHO the confirm joins — handle, display
            # name, observation date — instead of a bare number.
            row = connection.execute(
                """SELECT a.account_id, s.handle, s.display_name, s.observed_at
                     FROM accounts a
                     LEFT JOIN account_snapshots s
                       ON s.account_snapshot_id = (
                          SELECT s2.account_snapshot_id FROM account_snapshots s2
                           WHERE s2.account_id = a.account_id
                           ORDER BY s2.observed_at DESC, s2.account_snapshot_id DESC LIMIT 1)
                    WHERE a.platform_id = (SELECT platform_id FROM platform_references
                                            WHERE platform_reference_id = ?)
                      AND a.native_account_id = ?""",
                (int(target_reference_id), corroboration.get("claimed_handle")),
            ).fetchone()
            if row is not None and row["observed_at"] is not None:
                target["materialized"] = {
                    "account_id": int(row["account_id"]),
                    "handle": row["handle"],
                    "display_name": row["display_name"],
                    "observed_at": row["observed_at"],
                }
        return target
    return {
        "kind": "entity",
        "entity_id": target_entity_id,
        "label": entity_index.label(target_entity_id),
        "primary_name": entity_index.primary_name(target_entity_id),
        "aliases": entity_index.aliases(target_entity_id),
        "platform": entity_index.platform(target_entity_id),
        "identity_ids": sorted(entity_index.identities(target_entity_id)),
    }


def _identity_entities(
    connection: sqlite3.Connection, entity_index: _EntityIndex, entity_id: int
) -> list[int]:
    """The entity plus its confirmed identity co-members (one level)."""
    entities = [entity_id]
    identities = entity_index.identities(entity_id)
    if identities:
        for (member,) in connection.execute(
            f"""SELECT attribution_entity_id FROM identity_attribution_entities
                WHERE identity_id IN ({",".join("?" * len(identities))})
                  AND attribution_entity_id != ?""",
            (*identities, entity_id),
        ):
            entities.append(int(member))
    return entities


def _account_identities(connection: sqlite3.Connection, account_id: int) -> set[int]:
    """Confirmed identity membership of an account (identity_accounts)."""
    return {
        int(row[0])
        for row in connection.execute(
            "SELECT identity_id FROM identity_accounts WHERE account_id = ?",
            (account_id,),
        )
    }


def _identity_account_members(connection: sqlite3.Connection, identity_id: int) -> list[int]:
    return [
        int(row[0])
        for row in connection.execute(
            "SELECT account_id FROM identity_accounts WHERE identity_id = ?",
            (identity_id,),
        )
    ]


def _subject_accounts(
    connection: sqlite3.Connection,
    entity_index: _EntityIndex,
    subject_id: int,
    *,
    exclude_account_id: int | None = None,
) -> dict[str, list[int]]:
    """Accounts attributed to the subject entity, split by attribution
    provenance (operator follow-up round 3, circularity):

    - ``confirmed``: accounts of CONFIRMED candidates and confirmed
      identity ACCOUNT members (identity_accounts) — independent of any
      pending proposal.
    - ``inferred``: accounts resolved from the entity's claimed references
      (reviewed handle bindings) that are NOT confirmed members and NOT
      ``exclude_account_id`` — a binding reviews the handle→account fact,
      never identity membership, so their artwork must not pass as
      independent membership evidence.

    ``exclude_account_id`` is the proposition's proposed target account:
    its artwork is the TARGET side of this very comparison — letting it
    back into the subject side would make the proposal its own evidence.
    The same exclusion applies to accounts resolved from the reference
    under review, which the retargeting service already keeps distinct.
    """
    entities = _identity_entities(connection, entity_index, subject_id)
    identities = entity_index.identities(subject_id)
    confirmed: set[int] = set()
    marks = ",".join("?" * len(entities))
    for (account_id,) in connection.execute(
        f"""SELECT DISTINCT target_account_id FROM attribution_match_candidates
             WHERE subject_attribution_id IN ({marks})
               AND target_account_id IS NOT NULL
               AND current_state = 'confirmed'""",
        tuple(entities),
    ):
        confirmed.add(int(account_id))
    if identities:
        id_marks = ",".join("?" * len(identities))
        for (account_id,) in connection.execute(
            f"""SELECT account_id FROM identity_accounts
                 WHERE identity_id IN ({id_marks})""",
            tuple(identities),
        ):
            confirmed.add(int(account_id))
    inferred: set[int] = set()
    for (account_id,) in connection.execute(
        f"""SELECT DISTINCT pr.resolved_account_id
              FROM link_observations lo
              JOIN external_link_references elr
                ON elr.external_link_id = lo.external_link_id
              JOIN platform_references pr
                ON pr.platform_reference_id = elr.platform_reference_id
             WHERE lo.subject_attribution_id IN ({marks})
               AND pr.resolved_account_id IS NOT NULL""",
        tuple(entities),
    ):
        account = int(account_id)
        if account in confirmed or account == exclude_account_id:
            continue
        inferred.add(account)
    return {"confirmed": sorted(confirmed), "inferred": sorted(inferred)}


def _artist_posts(
    connection: sqlite3.Connection,
    entity_ids: list[int],
    account_ids: list[int],
    *,
    limit: int,
) -> list[int]:
    """Recent posts attributed to one side of a proposition via the
    dossier's own traversal: posts tagged with the side's linked artist tags
    (``post_tags`` joined to ``attribution_tag_links``) UNION posts authored by the
    side's attributed accounts (``post_participants``) — most recent first,
    bounded.  Booru tag-based attribution appears even when no account is
    linked."""
    clauses: list[str] = []
    params: list[Any] = []
    if entity_ids:
        marks = ",".join("?" * len(entity_ids))
        clauses.append(
            f"""SELECT pt.post_id FROM post_tags pt
                  JOIN attribution_tag_links l ON l.tag_id = pt.tag_id
                 WHERE l.attribution_entity_id IN ({marks})"""
        )
        params.extend(entity_ids)
    if account_ids:
        marks = ",".join("?" * len(account_ids))
        clauses.append(
            f"""SELECT pp.post_id FROM post_participants pp
                 WHERE pp.account_id IN ({marks})
                   AND pp.role IN ('artist', 'author')"""
        )
        params.extend(account_ids)
    if not clauses:
        return []
    sql = "SELECT post_id FROM (" + " UNION ".join(clauses) + ") ORDER BY post_id DESC LIMIT ?"
    params.append(limit)
    return [int(row[0]) for row in connection.execute(sql, params)]


def _artist_post_total(
    connection: sqlite3.Connection, entity_ids: list[int], account_ids: list[int]
) -> int:
    """Total posts attributed to one side through the same traversal as
    ``_artist_posts`` — the honest count behind "no known artwork" versus
    artwork whose media cannot display."""
    clauses: list[str] = []
    params: list[Any] = []
    if entity_ids:
        marks = ",".join("?" * len(entity_ids))
        clauses.append(
            f"""SELECT pt.post_id FROM post_tags pt
                  JOIN attribution_tag_links l ON l.tag_id = pt.tag_id
                 WHERE l.attribution_entity_id IN ({marks})"""
        )
        params.extend(entity_ids)
    if account_ids:
        marks = ",".join("?" * len(account_ids))
        clauses.append(
            f"""SELECT pp.post_id FROM post_participants pp
                 WHERE pp.account_id IN ({marks})
                   AND pp.role IN ('artist', 'author')"""
        )
        params.extend(account_ids)
    if not clauses:
        return 0
    row = connection.execute(
        "SELECT COUNT(DISTINCT post_id) FROM (" + " UNION ".join(clauses) + ")",
        params,
    ).fetchone()
    return int(row[0])


def _shared_works(
    connection: sqlite3.Connection, subject_posts: list[int], target_posts: list[int]
) -> tuple[int, list[int]]:
    """Works reaching both sides of a proposition through the work graph:
    the origin post belongs to one side's attributed posts and a work
    representation reaches a post of the other side (either direction).

    Returns ``(total, sample)``: the exact distinct-work count over the
    scanned attributed-post windows, and a bounded representative sample
    for display.  The sample is never presented as the complete overlap;
    the work-graph lineage evidence carries the pipeline's own complete
    per-pair measurement (operator follow-up round 3, finding 3).
    """
    if not subject_posts or not target_posts:
        return 0, []
    subject_marks = ",".join("?" * len(subject_posts))
    target_marks = ",".join("?" * len(target_posts))
    both_directions = f"""SELECT w.work_id FROM works w
         WHERE (w.origin_post_id IN ({subject_marks})
                AND EXISTS (SELECT 1 FROM work_representations wr
                              JOIN media_occurrences mo
                                ON mo.media_occurrence_id = wr.media_occurrence_id
                             WHERE wr.work_id = w.work_id
                               AND mo.post_id IN ({target_marks})))
            OR (w.origin_post_id IN ({target_marks})
                AND EXISTS (SELECT 1 FROM work_representations wr
                              JOIN media_occurrences mo
                                ON mo.media_occurrence_id = wr.media_occurrence_id
                             WHERE wr.work_id = w.work_id
                               AND mo.post_id IN ({subject_marks})))"""
    params = (*subject_posts, *target_posts, *target_posts, *subject_posts)
    total = int(
        connection.execute(
            f"SELECT COUNT(DISTINCT work_id) FROM ({both_directions})",
            params,
        ).fetchone()[0]
    )
    sample = [
        int(row[0])
        for row in connection.execute(
            f"SELECT DISTINCT work_id FROM ({both_directions}) LIMIT ?",
            (*params, _SHARED_WORKS),
        )
    ]
    return total, sample


def _name_agreement(handle: str, names: list[str]) -> bool:
    """Case-insensitive containment between the claimed handle and any of
    the subject's names — the weakest honest signal, reported never scored."""
    normalized = handle.strip().lower()
    return bool(normalized) and any(normalized in name.strip().lower() for name in names if name)


def _deferred(connection: sqlite3.Connection, candidates: list[dict[str, Any]]) -> bool:
    """Whether the operator already deferred this proposition AND no
    materially new evidence arrived since: a candidate row carries a
    recorded `pending` decision whose evidence_generation still matches
    the row's current generation.  A defer is a revisit-later, never a
    discard — the deferred view keeps the proposition; but once the
    pipeline advances the evidence generation, the deferral is stale and
    the proposition re-enters ordinary review (operator follow-up round
    3, finding 4)."""
    for candidate in candidates:
        row = connection.execute(
            """SELECT evidence_generation FROM attribution_candidate_decisions
                WHERE attribution_candidate_id = ? AND decision = 'pending'
                ORDER BY attribution_decision_id DESC
                LIMIT 1""",
            (candidate["candidate_id"],),
        ).fetchone()
        if row is not None and int(row["evidence_generation"]) == int(
            candidate["evidence_generation"]
        ):
            return True
    return False


def _lane(proposition: dict[str, Any]) -> str:
    """The proposition's review lane (operator follow-up finding 7):
    confirmable (an immediate reviewed decision can land), needs_binding
    (a handle an unambiguous account demonstrably holds — the in-review
    bind unblocks confirmation), conflict (identity merge conflicts,
    same-platform competition, ambiguous handles), unresolved (a claim on
    a handle no catalog account was ever observed holding — unresolvable
    today, kept out of the operator's way until evidence appears)."""
    flags = proposition["flags"]
    target = proposition["target"]
    if flags["merge_conflict"] or flags["same_platform_competition"] or target.get("ambiguous"):
        return "conflict"
    if proposition["confirmable"]:
        return "confirmable"
    if target.get("classification") == "unilateral":
        return "unresolved"
    return "needs_binding"


def _flag_competition_and_bridges(propositions: list[dict[str, Any]]) -> None:
    """Flag propositions by what else claims their target, reading actual
    identity membership (operator follow-up finding 5): claims from members
    of ONE confirmed identity are the same artist corroborating itself
    across its own representations — neither conflict nor bridge.  Only
    claims from artists NOT confirmed to be one identity compete: across
    platforms that is the reviewable cross-platform bridge (the identity-1
    pattern), on one platform it is genuine same-platform competition."""
    by_target: dict[tuple, list[dict[str, Any]]] = {}
    for proposition in propositions:
        target = proposition["target"]
        key = (
            target.get("entity_id") if target["kind"] == "entity" else None,
            target.get("account_id") if target["kind"] == "account" else None,
            target.get("reference_id") if target["kind"] == "handle" else None,
        )
        by_target.setdefault(key, []).append(proposition)
    for propositions_on_target in by_target.values():
        if len(propositions_on_target) < 2:
            continue
        identity_sets = [
            frozenset(proposition["subject"]["identity_ids"])
            for proposition in propositions_on_target
        ]
        if identity_sets[0] and all(members == identity_sets[0] for members in identity_sets):
            # Every claiming subject is a member of one confirmed identity:
            # one artist, multiple provider representations.
            for proposition in propositions_on_target:
                proposition["flags"]["same_artist_claims"] = True
            continue
        platforms = {p["subject"]["platform"] for p in propositions_on_target}
        if len(platforms) > 1:
            for proposition in propositions_on_target:
                proposition["flags"]["cross_platform_bridge"] = True
        else:
            for proposition in propositions_on_target:
                proposition["flags"]["same_platform_competition"] = True


def _annotate_bind_impact(propositions: list[dict[str, Any]]) -> None:
    """Pre-bind disclosure (operator follow-up round 3, finding 2): a
    handle binding retargets EVERY pending claim on the reference — the
    reviewed decision is reference-wide, not proposition-local.  Each
    handle proposition lists the other propositions its bind would
    retarget (subject label and lane), so the operator approves with the
    full impact in view."""
    by_reference: dict[int, list[dict[str, Any]]] = {}
    for proposition in propositions:
        target = proposition["target"]
        if target.get("kind") == "handle" and target.get("reference_id") is not None:
            by_reference.setdefault(int(target["reference_id"]), []).append(proposition)
    for claiming in by_reference.values():
        for proposition in claiming:
            proposition["bind_impact"] = sorted(
                (
                    {
                        "label": other["subject"]["label"],
                        "lane": other["lane"],
                    }
                    for other in claiming
                    if other is not proposition
                ),
                key=lambda entry: str(entry["label"]),
            )


def _annotate_policy_resolutions(
    connection: sqlite3.Connection, propositions: list[dict[str, Any]]
) -> None:
    """Which of each artist's OTHER claims the automated resolution policy
    already settled (add-automated-identity-resolution): a pending
    proposition whose subject has policy-confirmed siblings carries their
    rule ids, so the operator sees what automation settled beside it —
    and can reverse any of them by deciding the same candidate."""
    subjects = {int(p["subject"]["entity_id"]) for p in propositions}
    if not subjects:
        return
    placeholders = ",".join("?" for _ in subjects)
    resolved: dict[int, set[str]] = {}
    for row in connection.execute(
        f"""SELECT c.subject_attribution_id AS subject, dp.rule_id AS rule
              FROM attribution_match_candidates c
              JOIN attribution_candidate_decisions d
                ON d.attribution_candidate_id = c.attribution_candidate_id
              JOIN decision_provenance dp
                ON dp.ledger = 'attribution_candidate_decisions'
               AND dp.decision_id = d.attribution_decision_id
             WHERE c.subject_attribution_id IN ({placeholders})
               AND d.decision = 'confirmed'
               AND dp.decision_author = 'policy'
               AND dp.rule_id IS NOT NULL
               AND d.attribution_decision_id = (
                    SELECT max(d2.attribution_decision_id)
                      FROM attribution_candidate_decisions d2
                     WHERE d2.attribution_candidate_id = c.attribution_candidate_id
               )""",
        tuple(sorted(subjects)),
    ):
        resolved.setdefault(int(row["subject"]), set()).add(str(row["rule"]))
    for proposition in propositions:
        rules = resolved.get(int(proposition["subject"]["entity_id"]))
        if rules:
            proposition["policy_resolved_siblings"] = sorted(rules)


_LANE_ORDER = {"confirmable": 0, "needs_binding": 1, "conflict": 2, "unresolved": 3}


def _ordering_key(proposition: dict[str, Any]) -> tuple[int, int, int, int, int, int]:
    """Actionable first (operator follow-up finding 7): confirmable
    propositions lead, then bindable ones, then conflicts, then unresolved
    claims last so unresolvable historical handles never crowd out useful
    candidates.  Within a lane: independent claim directions, name
    agreement, evidence breadth, then score."""
    return (
        _LANE_ORDER[proposition["lane"]],
        -proposition["independent_directions"],
        -int(proposition["name_match"]),
        -(proposition["distinct_sources"] + int(proposition["lexical"])),
        -proposition["score"],
        proposition["candidate_rows"][0]["candidate_id"],
    )


def _artist_groups(propositions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Groups keyed on the confirmed identity when the subject is a member
    (design D2), else the subject entity — in first-appearance order of the
    ordered proposition list."""

    def new_group(
        key: tuple, label: str, identity_ids: list[int], entity_id: int
    ) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "identity_ids": identity_ids,
            "entity_ids": [entity_id],
            "proposition_count": 0,
        }

    artists: list[dict[str, Any]] = []
    by_key: dict[tuple, dict[str, Any]] = {}
    for proposition in propositions:
        subject = proposition["subject"]
        identity_ids = subject["identity_ids"]
        key = ("identity", *identity_ids) if identity_ids else ("entity", subject["entity_id"])
        group = by_key.get(key)
        if group is None:
            group = new_group(key, subject["label"], identity_ids, subject["entity_id"])
            by_key[key] = group
            artists.append(group)
        elif subject["entity_id"] not in group["entity_ids"]:
            group["entity_ids"].append(subject["entity_id"])
        group["proposition_count"] = int(group["proposition_count"]) + 1
    return artists
