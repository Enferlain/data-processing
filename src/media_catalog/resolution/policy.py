"""The automated identity-resolution policy (`resolution-policy-v8`).

Conservative, explainable acceptance rules over evidence COMBINATIONS —
never bare score thresholds.  Every rule names the inputs it consumed; the
decision it produces carries the policy version, rule id, and those inputs
as provenance.  Conflicts always gate: the rules evaluate the SAME conflict
families the reviewed confirm path enforces (fail closed), plus
same-platform competition and corroborating-account ambiguity.

Rules (see docs/plans/automated-resolution.md §3 and the change's spec):

- R1 declared_link_alias — provider-declared profile link + materialized
  account + alias agreement + no conflicts → confirm identity.
- R2 reciprocal_link — the target profile links back to the subject's own
  platform record + no conflicts → confirm identity.
- R3 current_handle_bind — the claimed handle is the account's latest
  observed handle, one corroborating account, no ambiguity → bind.
- R4 historical_window — corroboration exists only outside the claim
  window → record evidence, abstain from binding (never resolves).
- R5 portfolio_overlap — shared declared md5s between entity-attributed
  works and the target account's posts → evidence only, never standalone.
- R6 current_profile_alias — exactly one account in history currently
  holds the claimed handle AND its current display name (a DIFFERING
  value; the circularity guard) matches a retained artist name at a
  conservative rung → bind.  Resolves temporally-unresolved claims
  (thin acquisition history) from current-profile evidence; the claim
  time may predate the observed window.
- R7 current_profile_reciprocal — the same temporally-unresolved shape,
  corroborated by a RECIPROCAL declaration instead of a display-name
  match (the account's retained links resolve to one of the artist's
  own claimed platform records).  Fires where R6 cannot — annotated
  display names past rung reach.
- R8 portfolio_link — the provider-declared link (the trust anchor R1
  uses) corroborated by WORK overlap instead of name matching: >=3
  distinct WORK COMPONENTS (the work-equivalence machinery — declared and
  file-verified byte identity, anchors, relationships, labels; never raw
  md5s, so pages and versions of one work count once) shared between
  the entity's attributed works and the target account's
  author-participating posts.  Fires where R1's alias
  agreement fails (renamed handles) and R2's reciprocal is absent.
- R9 entity_portfolio — ENTITY-to-entity candidates: >=3 shared work
  components between the two entities' attributed works, one
  CROSS-PLATFORM pair, + name agreement between their retained names at
  a conservative rung (the collaboration-collision guard: two distinct
  artists sharing collaborative works never share names) + conflicts
  gate → confirm.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from media_catalog.discovery.review import MatchReviewService
from media_catalog.lexical import RUNGS, strongest_rung
from media_catalog.persistence.support import now
from media_catalog.projections.handle_resolution import reference_corroboration
from media_catalog.resolution import evidence as evidence_module
from media_catalog.work_graph import SharedComponent, WorkComponentIndex

POLICY_VERSION = "resolution-policy-v8"

R1_DECLARED_LINK_ALIAS = "R1_declared_link_alias"
R2_RECIPROCAL_LINK = "R2_reciprocal_link"
R3_CURRENT_HANDLE_BIND = "R3_current_handle_bind"
R4_HISTORICAL_WINDOW = "R4_historical_window"
R5_PORTFOLIO_OVERLAP = "R5_portfolio_overlap"
R6_CURRENT_PROFILE_ALIAS = "R6_current_profile_alias"
R7_CURRENT_PROFILE_RECIPROCAL = "R7_current_profile_reciprocal"
R8_PORTFOLIO_LINK = "R8_portfolio_link"
R9_ENTITY_PORTFOLIO = "R9_entity_portfolio"
R10_OFFICIAL_ACCOUNT_LINK = "R10_official_account_link"


@dataclass(slots=True)
class RuleOutcome:
    """One rule's evaluation of one candidate."""

    rule_id: str
    candidate_id: int
    accepted: bool
    reason: str
    inputs: dict[str, Any] = field(default_factory=dict)


def _candidate_evidence(
    connection: sqlite3.Connection, candidate_id: int
) -> dict[str, list[dict[str, Any]]]:
    """The candidate's evidence rows keyed by kind (supports stance)."""
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for row in connection.execute(
        """SELECT me.evidence_kind, me.evidence_id, me.components_json, me.detector
             FROM attribution_candidate_evidence ace
             JOIN match_evidence me ON me.evidence_id = ace.evidence_id
            WHERE ace.attribution_candidate_id = ? AND me.stance = 'supports'""",
        (candidate_id,),
    ):
        import json

        entry = dict(row)
        try:
            entry["components"] = json.loads(entry.pop("components_json") or "{}")
        except ValueError:
            entry["components"] = {}
        by_kind.setdefault(entry["evidence_kind"], []).append(entry)
    return by_kind


def _same_platform_competition(
    connection: sqlite3.Connection, candidate_id: int, target_account_id: int
) -> bool:
    """Another pending candidate claims the SAME target account from a
    DIFFERENT subject — the target is contested.  Claimants whose subjects
    share a CONFIRMED identity are one artist in two provider
    representations, not competition (operator feedback 2026-12-15: the
    raw-entity-id comparison permanently blocked both sides of every
    merged pair — all 4 live cases were same-identity claimants, 0
    genuine contests)."""
    row = connection.execute(
        """SELECT 1
             FROM attribution_match_candidates other
            WHERE other.target_account_id = ?
              AND other.attribution_candidate_id != ?
              AND other.current_state = 'pending'
              AND other.relation_kind = 'same_identity'
              AND other.subject_attribution_id != (
                    SELECT subject_attribution_id FROM attribution_match_candidates
                     WHERE attribution_candidate_id = ?
              )
              AND NOT EXISTS (  -- same-identity subjects are ONE claimant
                    SELECT 1
                      FROM identity_attribution_entities a
                      JOIN identity_attribution_entities b
                        ON b.identity_id = a.identity_id
                     WHERE a.attribution_entity_id = other.subject_attribution_id
                       AND b.attribution_entity_id = (
                            SELECT subject_attribution_id
                              FROM attribution_match_candidates
                             WHERE attribution_candidate_id = ?
                       )
              )
            LIMIT 1""",
        (target_account_id, candidate_id, candidate_id, candidate_id),
    ).fetchone()
    return row is not None


def _materialized_with_snapshot(
    connection: sqlite3.Connection, account_id: int
) -> dict[str, str | None] | None:
    """The target account's latest observed snapshot, if any."""
    row = connection.execute(
        """SELECT s.handle, s.display_name
             FROM account_snapshots s
            WHERE s.account_id = ?
            ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1""",
        (account_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "handle": str(row["handle"]) if row["handle"] else None,
        "display_name": str(row["display_name"]) if row["display_name"] else None,
    }


def evaluate_r10_account(connection: sqlite3.Connection, candidate_id: int) -> RuleOutcome:
    """R10: confirm an account ``same_identity`` candidate with official-link evidence.

    Fail-closed abstentions:
    - unresolved target reference (``target_account_id IS NULL``);
    - missing ``official_link`` evidence;
    - any prior ``rejected`` decision on the candidate;
    - subject and target already belong to *different* identities.
    """
    row = connection.execute(
        """SELECT account_candidate_id, subject_account_id, target_account_id,
                  relation_kind, current_state, score
             FROM account_match_candidates
            WHERE account_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None:
        return RuleOutcome(R10_OFFICIAL_ACCOUNT_LINK, candidate_id, False, "candidate not found")
    if row["current_state"] != "pending":
        return RuleOutcome(R10_OFFICIAL_ACCOUNT_LINK, candidate_id, False, "not pending")
    if row["relation_kind"] != "same_identity":
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK, candidate_id, False, "relation kind is not same_identity"
        )
    if row["target_account_id"] is None:
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK, candidate_id, False, "target account reference unresolved"
        )
    subject_id = int(row["subject_account_id"])
    target_id = int(row["target_account_id"])
    if subject_id == target_id:
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK,
            candidate_id,
            False,
            "self-link cannot confirm identity",
        )

    # Abstain when the target account is unavailable/deleted (cannot verify
    # ownership or reciprocity against an empty/removed profile).
    target_row = connection.execute(
        "SELECT availability FROM accounts WHERE account_id = ?",
        (target_id,),
    ).fetchone()
    if target_row is None or str(target_row["availability"]) != "available":
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK,
            candidate_id,
            False,
            "target account unavailable blocks auto-confirm",
        )

    # Check prior rejections on this candidate, the reversed pair, and across
    # either account's current identity peer set.
    subj_id = connection.execute(
        "SELECT identity_id FROM identity_accounts WHERE account_id = ?", (subject_id,)
    ).fetchone()
    targ_id = connection.execute(
        "SELECT identity_id FROM identity_accounts WHERE account_id = ?", (target_id,)
    ).fetchone()
    if subj_id is not None and targ_id is not None and int(subj_id[0]) != int(targ_id[0]):
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK,
            candidate_id,
            False,
            f"identity conflict: {int(subj_id[0])} != {int(targ_id[0])}",
        )

    subj_peers = (
        {
            int(r[0])
            for r in connection.execute(
                "SELECT account_id FROM identity_accounts WHERE identity_id = ?",
                (int(subj_id[0]),),
            )
        }
        if subj_id is not None
        else {subject_id}
    )
    targ_peers = (
        {
            int(r[0])
            for r in connection.execute(
                "SELECT account_id FROM identity_accounts WHERE identity_id = ?",
                (int(targ_id[0]),),
            )
        }
        if targ_id is not None
        else {target_id}
    )
    subj_marks = ",".join("?" for _ in subj_peers)
    targ_marks = ",".join("?" for _ in targ_peers)
    rejected = connection.execute(
        f"""SELECT 1 FROM account_candidate_decisions d
              JOIN account_match_candidates c ON c.account_candidate_id = d.account_candidate_id
             WHERE d.decision = 'rejected'
               AND (
                   c.account_candidate_id = ?
                   OR (c.subject_account_id IN ({subj_marks})
                       AND c.target_account_id IN ({targ_marks}))
                   OR (c.subject_account_id IN ({targ_marks})
                       AND c.target_account_id IN ({subj_marks}))
               )
             LIMIT 1""",
        (candidate_id, *subj_peers, *targ_peers, *targ_peers, *subj_peers),
    ).fetchone()
    if rejected is not None:
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK, candidate_id, False, "prior rejection blocks auto-confirm"
        )

    contradicting = connection.execute(
        """SELECT 1
             FROM account_candidate_evidence ace
             JOIN match_evidence e ON e.evidence_id = ace.evidence_id
            WHERE ace.account_candidate_id = ?
              AND e.stance = 'contradicts'
            LIMIT 1""",
        (candidate_id,),
    ).fetchone()
    if contradicting is not None:
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK,
            candidate_id,
            False,
            "contradicting evidence blocks auto-confirm",
        )

    # Fail closed if ANY supporting official_link row is not an account-profile
    # link owned by the candidate's own subject_account_id.
    bad_official = connection.execute(
        """SELECT 1
             FROM account_candidate_evidence ace
             JOIN match_evidence e ON e.evidence_id = ace.evidence_id
             LEFT JOIN link_observations lo ON lo.link_observation_id = e.link_observation_id
            WHERE ace.account_candidate_id = ?
              AND e.evidence_kind = 'official_link'
              AND e.stance = 'supports'
              AND (
                  lo.link_observation_id IS NULL
                  OR lo.subject_kind != 'account'
                  OR lo.subject_account_id IS NOT ?
                  OR lo.source_context NOT IN (
                      'account.website', 'account.bio', 'account.profile', 'account.social'
                  )
              )
            LIMIT 1""",
        (candidate_id, subject_id),
    ).fetchone()
    if bad_official is not None:
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK,
            candidate_id,
            False,
            "non-profile or mismatched-subject official_link evidence blocks auto-confirm",
        )

    evidence = [
        int(ev[0])
        for ev in connection.execute(
            """SELECT e.evidence_id
                 FROM account_candidate_evidence ace
                 JOIN match_evidence e ON e.evidence_id = ace.evidence_id
                 JOIN link_observations lo ON lo.link_observation_id = e.link_observation_id
                WHERE ace.account_candidate_id = ?
                  AND e.evidence_kind = 'official_link'
                  AND e.stance = 'supports'
                  AND lo.subject_kind = 'account'
                  AND lo.subject_account_id = ?
                  AND lo.source_context IN (
                      'account.website', 'account.bio', 'account.profile', 'account.social'
                  )
                ORDER BY e.evidence_id""",
            (candidate_id, subject_id),
        )
    ]
    if not evidence:
        return RuleOutcome(
            R10_OFFICIAL_ACCOUNT_LINK,
            candidate_id,
            False,
            "no supporting account-profile official_link evidence",
        )

    return RuleOutcome(
        R10_OFFICIAL_ACCOUNT_LINK,
        candidate_id,
        True,
        "official_link evidence on resolved same_identity account pair",
        inputs={
            "account_candidate_id": candidate_id,
            "subject_account_id": subject_id,
            "target_account_id": target_id,
            "evidence_ids": evidence[:200],
            "evidence_count": len(evidence),
            "score": row["score"],
        },
    )


def evaluate_r1(
    connection: sqlite3.Connection,
    service: MatchReviewService,
    candidate_id: int,
) -> RuleOutcome:
    """R1: provider-declared profile link + materialized account + alias
    agreement (acquired-profile metadata) + no conflicts."""
    row = connection.execute(
        """SELECT subject_attribution_id, target_account_id, target_reference_id
             FROM attribution_match_candidates
            WHERE attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None:
        return RuleOutcome(R1_DECLARED_LINK_ALIAS, candidate_id, False, "candidate not found")
    if row["target_account_id"] is None:
        return RuleOutcome(R1_DECLARED_LINK_ALIAS, candidate_id, False, "no stable account target")
    account_id = int(row["target_account_id"])
    evidence = _candidate_evidence(connection, candidate_id)
    official_links = evidence.get("official_link") or []
    if not official_links:
        return RuleOutcome(R1_DECLARED_LINK_ALIAS, candidate_id, False, "no declared link")
    snapshot = _materialized_with_snapshot(connection, account_id)
    if snapshot is None:
        return RuleOutcome(
            R1_DECLARED_LINK_ALIAS, candidate_id, False, "target account has no observed snapshot"
        )
    alias_rows = evidence.get("alias_agreement") or []
    # Circularity guard (the squatter shape): a candidate retargeted from a
    # handle claim keeps its reference — and the account's observed HANDLE
    # equals the claimed handle by construction of the bind, while the
    # claimed handle is itself one of the artist's aliases.  Handle
    # agreement that merely restates the claim is not independent
    # corroboration; only a differing value (e.g. display-name agreement)
    # counts for those candidates.
    claimed_handle: str | None = None
    if row["target_reference_id"] is not None:
        reference = connection.execute(
            """SELECT native_identifier FROM platform_references
                WHERE platform_reference_id = ?""",
            (int(row["target_reference_id"]),),
        ).fetchone()
        if reference is not None and reference[0]:
            claimed_handle = str(reference[0]).casefold()
    independent_alias_rows = [
        alias
        for alias in alias_rows
        if not (
            claimed_handle is not None
            and str(alias["components"].get("observed_field") or "") == "handle"
            and str(alias["components"].get("observed_value") or "").casefold() == claimed_handle
        )
    ]
    if not independent_alias_rows:
        return RuleOutcome(
            R1_DECLARED_LINK_ALIAS,
            candidate_id,
            False,
            "alias agreement merely restates the claimed handle — not independent corroboration",
        )
    conflicts = service.evaluation_conflicts(candidate_id)
    if conflicts:
        return RuleOutcome(
            R1_DECLARED_LINK_ALIAS,
            candidate_id,
            False,
            "conflicts: " + "; ".join(kind for kind, _ in conflicts),
            {"conflicts": [kind for kind, _ in conflicts]},
        )
    if _same_platform_competition(connection, candidate_id, account_id):
        return RuleOutcome(
            R1_DECLARED_LINK_ALIAS,
            candidate_id,
            False,
            "same-platform competition for the target account",
        )
    # The combination holds: declared link + materialized profile whose
    # metadata INDEPENDENTLY matches a retained name (circular handle
    # restatements were filtered above) + no conflicts.
    alias = independent_alias_rows[0]["components"]
    inputs = {
        "official_link_evidence": official_links[0]["evidence_id"],
        "alias_evidence": independent_alias_rows[0]["evidence_id"],
        "alias_rung": alias.get("rung"),
        "observed_field": alias.get("observed_field"),
        "observed_value": alias.get("observed_value"),
        "entity_name": alias.get("entity_name"),
        "subject_entity": int(row["subject_attribution_id"]),
        "target_account": account_id,
    }
    return RuleOutcome(
        R1_DECLARED_LINK_ALIAS, candidate_id, True, "declared link + alias agreement", inputs
    )


def evaluate_r2(
    connection: sqlite3.Connection,
    service: MatchReviewService,
    candidate_id: int,
) -> RuleOutcome:
    """R2: reciprocal declaration — the target profile links back to the
    subject's own platform record — + no conflicts.  Outranks lexical
    agreement; does not require it.  The decision runs the SHARED live
    reciprocal query (self-referential links excluded): materialized
    evidence rows are append-only, so a rule that read them could fire on
    a stale circular row the fixed query would no longer produce."""
    row = connection.execute(
        """SELECT subject_attribution_id, target_account_id
             FROM attribution_match_candidates
            WHERE attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None or row["target_account_id"] is None:
        return RuleOutcome(R2_RECIPROCAL_LINK, candidate_id, False, "no stable account target")
    account_id = int(row["target_account_id"])
    reciprocal = evidence_module.account_reciprocal_reference(
        connection, account_id, int(row["subject_attribution_id"])
    )
    if reciprocal is None:
        return RuleOutcome(
            R2_RECIPROCAL_LINK,
            candidate_id,
            False,
            "no reciprocal declaration (self-referential links do not count)",
        )
    conflicts = service.evaluation_conflicts(candidate_id)
    if conflicts:
        return RuleOutcome(
            R2_RECIPROCAL_LINK,
            candidate_id,
            False,
            "conflicts: " + "; ".join(kind for kind, _ in conflicts),
            {"conflicts": [kind for kind, _ in conflicts]},
        )
    if _same_platform_competition(connection, candidate_id, account_id):
        return RuleOutcome(
            R2_RECIPROCAL_LINK,
            candidate_id,
            False,
            "same-platform competition for the target account",
        )
    inputs = {
        "reciprocal_platform": str(reciprocal["platform_key"]),
        "reciprocal_identifier": str(reciprocal["native_identifier"]),
        "reciprocal_reference": int(reciprocal["platform_reference_id"]),
        "subject_entity": int(row["subject_attribution_id"]),
        "target_account": account_id,
    }
    return RuleOutcome(R2_RECIPROCAL_LINK, candidate_id, True, "reciprocal declaration", inputs)


def evaluate_r3_bind(
    connection: sqlite3.Connection,
    candidate_id: int,
) -> RuleOutcome:
    """R3: bind the reference when exactly one corroborating account's
    history shows the claimed handle AND the claim time falls inside the
    observed handle window AND the handle is the account's latest.  The
    window is SUPPORTING evidence for a reviewed, reversible bind — it is
    not proof of uninterrupted ownership between first and last
    observation."""
    row = connection.execute(
        """SELECT target_reference_id, target_account_id
             FROM attribution_match_candidates
            WHERE attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None or row["target_reference_id"] is None:
        return RuleOutcome(R3_CURRENT_HANDLE_BIND, candidate_id, False, "not a handle reference")
    if row["target_account_id"] is not None:
        # A retargeted candidate keeps its reference as claim provenance;
        # the bind already happened — nothing for this rule to do.
        return RuleOutcome(R3_CURRENT_HANDLE_BIND, candidate_id, False, "already retargeted")
    reference_id = int(row["target_reference_id"])
    resolved = connection.execute(
        "SELECT resolved_account_id FROM platform_references WHERE platform_reference_id = ?",
        (reference_id,),
    ).fetchone()
    if resolved is not None and resolved[0] is not None:
        return RuleOutcome(R3_CURRENT_HANDLE_BIND, candidate_id, False, "reference already bound")
    corroboration = reference_corroboration(connection, reference_id)
    classification = str(corroboration.get("classification") or "unknown")
    candidates = list(corroboration.get("candidates") or [])
    if classification == "unilateral" or not candidates:
        return RuleOutcome(
            R3_CURRENT_HANDLE_BIND, candidate_id, False, "no account history shows the handle"
        )
    if classification == "ambiguous" or len(candidates) != 1:
        return RuleOutcome(
            R3_CURRENT_HANDLE_BIND,
            candidate_id,
            False,
            f"ambiguous: {len(candidates)} accounts' history shows the handle",
        )
    sole = candidates[0]
    account_id = int(sole["account_id"])
    # Temporal validity (the squatter-after-rename shape): current handle
    # equality alone is not enough — the claim time must fall INSIDE the
    # account's handle observation window, or a claim made when the
    # original artist held the handle would bind to whoever took it after
    # a rename.  A claim outside the window is historical, not current
    # ownership, and never auto-binds.
    if sole.get("corroboration") != "temporal":
        return RuleOutcome(
            R3_CURRENT_HANDLE_BIND,
            candidate_id,
            False,
            "claim time falls outside the account's handle window — current"
            " equality is historical, not proven ownership at claim time",
            {
                "claim_observed_at": corroboration.get("claim_observed_at"),
                "first_observed_at": sole.get("first_observed_at"),
                "last_observed_at": sole.get("last_observed_at"),
            },
        )
    snapshot = _materialized_with_snapshot(connection, account_id)
    claimed = connection.execute(
        "SELECT native_identifier FROM platform_references WHERE platform_reference_id = ?",
        (reference_id,),
    ).fetchone()
    if snapshot is None or claimed is None or not snapshot["handle"] or not claimed[0]:
        return RuleOutcome(R3_CURRENT_HANDLE_BIND, candidate_id, False, "no latest observed handle")
    if str(claimed[0]).casefold() != str(snapshot["handle"]).casefold():
        return RuleOutcome(
            R3_CURRENT_HANDLE_BIND,
            candidate_id,
            False,
            "claimed handle is not the account's latest observed handle"
            f" (claimed {claimed[0]!r}, latest {snapshot['handle']!r})",
        )
    inputs = {
        "platform_reference_id": reference_id,
        "account_id": account_id,
        "claimed_handle": str(claimed[0]),
        "latest_handle": str(snapshot["handle"]),
        "first_observed_at": sole.get("first_observed_at"),
        "last_observed_at": sole.get("last_observed_at"),
        "classification": classification,
    }
    return RuleOutcome(
        R3_CURRENT_HANDLE_BIND,
        candidate_id,
        True,
        "claim time inside the observed handle window — supporting evidence for a reversible bind",
        inputs,
    )


def evaluate_r4(
    connection: sqlite3.Connection,
    candidate_id: int,
) -> RuleOutcome:
    """R4: historical window — the account shows the handle only outside
    the claim window.  NEVER accepts and never classifies: the claim is
    recorded as TEMPORALLY UNRESOLVED (the window neither proves nor
    disproves ownership at claim time — it is not a demonstrated rename,
    dead account, or squatter); the evidence is kept for human review."""
    row = connection.execute(
        """SELECT target_reference_id
             FROM attribution_match_candidates
            WHERE attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None or row["target_reference_id"] is None:
        return RuleOutcome(R4_HISTORICAL_WINDOW, candidate_id, False, "not a handle reference")
    corroboration = reference_corroboration(connection, int(row["target_reference_id"]))
    classification = str(corroboration.get("classification") or "unknown")
    if classification not in {"historical", "temporal", "ambiguous", "unilateral", "unknown"}:
        classification = "unknown"
    if classification == "historical":
        # The temporal evidence is materialized by the evidence pass; the
        # rule's outcome is always an abstention for human review.
        return RuleOutcome(
            R4_HISTORICAL_WINDOW,
            candidate_id,
            False,
            "historical handle agreement recorded; ownership at claim time"
            " is not proven — human review",
            {"classification": classification},
        )
    return RuleOutcome(
        R4_HISTORICAL_WINDOW,
        candidate_id,
        False,
        f"classification {classification} is not historical",
        {"classification": classification},
    )


def _entity_retained_names(connection: sqlite3.Connection, entity_id: int) -> list[str]:
    """The entity's retained names and tag aliases, raw spellings."""
    return [
        str(row[0])
        for row in connection.execute(
            """SELECT name FROM attribution_names WHERE attribution_entity_id = ?
               UNION
               SELECT t.name FROM tags t
                 JOIN attribution_tag_links atl ON atl.tag_id = t.tag_id
                WHERE atl.attribution_entity_id = ?""",
            (entity_id, entity_id),
        )
    ]


def _unresolved_claim_current_owner(
    connection: sqlite3.Connection, candidate_id: int, rule_id: str
) -> RuleOutcome | dict[str, Any]:
    """Shared bind-rule preconditions (R6/R7): the candidate is an
    unbound handle-reference claim whose SOLE corroborating account
    currently holds the claimed handle, with the claim time OUTSIDE the
    observed window (the temporally-unresolved shape R3 must reject —
    young acquisition history, not rename evidence).  Returns the
    abstain RuleOutcome at the first failed gate, else the common input
    fields as a dict."""
    row = connection.execute(
        """SELECT subject_attribution_id, target_reference_id, target_account_id
             FROM attribution_match_candidates
            WHERE attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None or row["target_reference_id"] is None:
        return RuleOutcome(rule_id, candidate_id, False, "not a handle reference")
    if row["target_account_id"] is not None:
        return RuleOutcome(rule_id, candidate_id, False, "already retargeted")
    reference_id = int(row["target_reference_id"])
    resolved = connection.execute(
        "SELECT resolved_account_id FROM platform_references WHERE platform_reference_id = ?",
        (reference_id,),
    ).fetchone()
    if resolved is not None and resolved[0] is not None:
        return RuleOutcome(rule_id, candidate_id, False, "reference already bound")
    corroboration = reference_corroboration(connection, reference_id)
    candidates = list(corroboration.get("candidates") or [])
    if not candidates:
        return RuleOutcome(rule_id, candidate_id, False, "no account history shows the handle")
    if len(candidates) != 1:
        return RuleOutcome(
            rule_id,
            candidate_id,
            False,
            f"ambiguous: {len(candidates)} accounts' history shows the handle",
        )
    sole = candidates[0]
    if sole.get("corroboration") == "temporal":
        # The claim time falls inside the observed window — that is R3's
        # shape; these rules handle only the temporally-unresolved claims.
        return RuleOutcome(
            rule_id,
            candidate_id,
            False,
            "claim time falls inside the observed window — R3's shape",
        )
    account_id = int(sole["account_id"])
    snapshot = _materialized_with_snapshot(connection, account_id)
    claimed = connection.execute(
        "SELECT native_identifier FROM platform_references WHERE platform_reference_id = ?",
        (reference_id,),
    ).fetchone()
    if snapshot is None or claimed is None or not snapshot["handle"] or not claimed[0]:
        return RuleOutcome(rule_id, candidate_id, False, "no latest observed handle")
    if str(claimed[0]).casefold() != str(snapshot["handle"]).casefold():
        return RuleOutcome(
            rule_id,
            candidate_id,
            False,
            "claimed handle is not the account's latest observed handle"
            f" (claimed {claimed[0]!r}, latest {snapshot['handle']!r})",
        )
    return {
        "platform_reference_id": reference_id,
        "account_id": account_id,
        "claimed_handle": str(claimed[0]),
        "latest_handle": str(snapshot["handle"]),
        "first_observed_at": sole.get("first_observed_at"),
        "last_observed_at": sole.get("last_observed_at"),
        "classification": str(corroboration.get("classification")),
        "subject_entity": int(row["subject_attribution_id"]),
    }


def evaluate_r6_bind(
    connection: sqlite3.Connection,
    service: MatchReviewService,
    candidate_id: int,
) -> RuleOutcome:
    """R6: bind a temporally-unresolved handle claim from CURRENT profile
    ownership plus INDEPENDENT artist-side corroboration — the rule that
    resolves claims without historical snapshots.  The observed handle
    window is SUPPORTING evidence, never proof of uninterrupted
    ownership: the claim time may predate the account's first observation
    of the handle simply because platform acquisition is young."""
    precondition = _unresolved_claim_current_owner(
        connection, candidate_id, R6_CURRENT_PROFILE_ALIAS
    )
    if isinstance(precondition, RuleOutcome):
        return precondition
    inputs: dict[str, Any] = precondition
    account_id = int(inputs["account_id"])
    claimed_handle = str(inputs["claimed_handle"])
    snapshot = _materialized_with_snapshot(connection, account_id)
    display = str(snapshot["display_name"] or "") if snapshot is not None else ""
    if not display or display.casefold() == claimed_handle.casefold():
        # The circularity guard: handle restatements are not independent
        # corroboration; a squatter showing the bare handle proves nothing.
        return RuleOutcome(
            R6_CURRENT_PROFILE_ALIAS,
            candidate_id,
            False,
            "no differing-value corroboration on the current profile",
        )
    best: tuple[int, str] | None = None
    for name in _entity_retained_names(connection, int(inputs["subject_entity"])):
        rung = strongest_rung(display, name)
        if rung is None:
            continue
        rank = RUNGS.index(rung)
        if best is None or rank < best[0]:
            best = (rank, name)
    if best is None or best[0] > RUNGS.index("nfkc"):
        return RuleOutcome(
            R6_CURRENT_PROFILE_ALIAS,
            candidate_id,
            False,
            f"current display name {display!r} does not match a retained"
            " artist name at a conservative rung",
        )
    conflicts = service.evaluation_conflicts(candidate_id)
    if conflicts:
        return RuleOutcome(
            R6_CURRENT_PROFILE_ALIAS,
            candidate_id,
            False,
            "conflicts: " + "; ".join(kind for kind, _ in conflicts),
            {"conflicts": [kind for kind, _ in conflicts]},
        )
    if _same_platform_competition(connection, candidate_id, account_id):
        return RuleOutcome(
            R6_CURRENT_PROFILE_ALIAS,
            candidate_id,
            False,
            "same-platform competition for the target account",
        )
    inputs.update(
        {
            "display_name": display,
            "matched_name": best[1],
            "alias_rung": RUNGS[best[0]],
        }
    )
    return RuleOutcome(
        R6_CURRENT_PROFILE_ALIAS,
        candidate_id,
        True,
        "current profile ownership + differing-value alias agreement"
        " (temporally unresolved claim; window is supporting evidence)",
        inputs,
    )


def evaluate_r7_bind(
    connection: sqlite3.Connection,
    service: MatchReviewService,
    candidate_id: int,
) -> RuleOutcome:
    """R7: bind a temporally-unresolved handle claim from CURRENT profile
    ownership plus RECIPROCAL declaration — the account's retained links
    resolve to one of the artist's own claimed platform records.  The same
    evidence family R2 confirms identity on (R2 requires the reciprocal
    declaration alone; this rule adds current handle ownership), applied to
    the bind shape.  Fires where R6 cannot: real artists whose display
    names are annotated past lexical rung reach ('name | commissions
    open') — the reciprocal link is the artist-side corroboration."""
    precondition = _unresolved_claim_current_owner(
        connection, candidate_id, R7_CURRENT_PROFILE_RECIPROCAL
    )
    if isinstance(precondition, RuleOutcome):
        return precondition
    inputs: dict[str, Any] = precondition
    account_id = int(inputs["account_id"])
    reciprocal = evidence_module.account_reciprocal_reference(
        connection, account_id, int(inputs["subject_entity"])
    )
    if reciprocal is None:
        return RuleOutcome(
            R7_CURRENT_PROFILE_RECIPROCAL,
            candidate_id,
            False,
            "no reciprocal declaration from the current handle holder",
        )
    conflicts = service.evaluation_conflicts(candidate_id)
    if conflicts:
        return RuleOutcome(
            R7_CURRENT_PROFILE_RECIPROCAL,
            candidate_id,
            False,
            "conflicts: " + "; ".join(kind for kind, _ in conflicts),
            {"conflicts": [kind for kind, _ in conflicts]},
        )
    if _same_platform_competition(connection, candidate_id, account_id):
        return RuleOutcome(
            R7_CURRENT_PROFILE_RECIPROCAL,
            candidate_id,
            False,
            "same-platform competition for the target account",
        )
    inputs.update(
        {
            "reciprocal_platform": str(reciprocal["platform_key"]),
            "reciprocal_identifier": str(reciprocal["native_identifier"]),
            "reciprocal_reference": int(reciprocal["platform_reference_id"]),
        }
    )
    return RuleOutcome(
        R7_CURRENT_PROFILE_RECIPROCAL,
        candidate_id,
        True,
        "current profile ownership + reciprocal declaration"
        " (temporally unresolved claim; window is supporting evidence)",
        inputs,
    )


def _entity_post_ids(connection: sqlite3.Connection, entity_id: int) -> set[int]:
    """The posts attributed to the entity through retained tag links."""
    return {
        int(row[0])
        for row in connection.execute(
            """SELECT DISTINCT p.post_id
                 FROM posts p
                 JOIN post_tags pt ON pt.post_id = p.post_id
                 JOIN attribution_tag_links atl ON atl.tag_id = pt.tag_id
                WHERE atl.attribution_entity_id = ?""",
            (entity_id,),
        )
    }


def _account_post_ids(connection: sqlite3.Connection, account_id: int) -> set[int]:
    """The account's author-participating posts."""
    return {
        int(row[0])
        for row in connection.execute(
            """SELECT DISTINCT p.post_id
                 FROM posts p
                 JOIN post_participants pp ON pp.post_id = p.post_id
                WHERE pp.account_id = ? AND pp.role IN ('artist', 'author')""",
            (account_id,),
        )
    }


def _file_verified_shared_components(
    connection: sqlite3.Connection,
    components: WorkComponentIndex,
    entity_id: int,
    account_id: int,
    shared: list[SharedComponent],
) -> list[SharedComponent]:
    """The shared work components whose overlap is FILE-VERIFIED on the
    account side — the account-side verification requirement, preserved
    at component granularity (operator feedback 2026-12-17).  A
    component counts only when some md5 value it contains is BOTH
    declared on an entity-side post AND file-verified on an account-side
    post (the acquisition channel's bytes); components joined only by
    declared hashes or structural edges (work anchors, relationships,
    labels) are corroborating evidence (R5, R9), never file-verified
    overlap.  Components — not raw md5s — so multiple pages or
    re-encoded versions of ONE work can never inflate a threshold
    (operator feedback 2026-12-15)."""
    shared_keys = {component.key for component in shared}
    verified_keys: set[int] = set()
    for (value,) in connection.execute(
        """SELECT DISTINCT LOWER(mo.declared_md5) AS md5
             FROM media_occurrences mo
             JOIN posts p ON p.post_id = mo.post_id
             JOIN post_tags pt ON pt.post_id = p.post_id
             JOIN attribution_tag_links atl ON atl.tag_id = pt.tag_id
            WHERE atl.attribution_entity_id = ?
              AND mo.declared_md5 IS NOT NULL AND mo.declared_md5 != ''
           INTERSECT
           SELECT DISTINCT LOWER(a.verified_md5) AS md5
             FROM assets a
             JOIN occurrence_assets oa ON oa.asset_id = a.asset_id
             JOIN media_occurrences mo2 ON mo2.media_occurrence_id = oa.media_occurrence_id
             JOIN posts p2 ON p2.post_id = mo2.post_id
             JOIN post_participants pp ON pp.post_id = p2.post_id
            WHERE pp.account_id = ? AND pp.role IN ('artist', 'author')
              AND a.verified_md5 IS NOT NULL AND a.verified_md5 != ''""",
        (entity_id, account_id),
    ):
        # Every post carrying the value — declared or verified — joins ONE
        # component (the hash-value union), so any carrier identifies it.
        carrier = connection.execute(
            """SELECT mo.post_id FROM media_occurrences mo
                WHERE mo.declared_md5 IS NOT NULL AND mo.declared_md5 != ''
                  AND LOWER(mo.declared_md5) = ?
                LIMIT 1""",
            (str(value).lower(),),
        ).fetchone()
        component = components.component_for_post(int(carrier[0])) if carrier is not None else None
        if component is not None and component.key in shared_keys:
            verified_keys.add(component.key)
    return [component for component in shared if component.key in verified_keys]


def evaluate_r8(
    connection: sqlite3.Connection,
    service: MatchReviewService,
    candidate_id: int,
    *,
    components: WorkComponentIndex | None = None,
) -> RuleOutcome:
    """R8: the provider-declared link (the trust anchor R1 rests on)
    corroborated by FILE-VERIFIED WORK OVERLAP instead of name matching —
    the acceptance combination R5's evidence feeds.  >=3 shared work
    components whose overlap is file-verified on the ACCOUNT side: a
    component counts only when some md5 value it contains is BOTH
    declared on an entity-side post AND file-verified on an account-side
    post, so components joined only by declared hashes or structural
    edges (work anchors, relationships, labels) never count here
    (operator feedback 2026-12-17: the component-counting refactor must
    not relax the account-side verification requirement).  Components —
    not raw md5s — so pages and versions of ONE work count once.  A
    mirror aggregator reposting the works satisfies the overlap exactly
    as well, so the DECLARATION carries the identity and the works
    corroborate it — the same trust shape as R1, with byte-level
    corroboration instead of lexical.  Fires where R1's alias agreement
    fails (renamed handles) and R2's reciprocal is absent."""
    row = connection.execute(
        """SELECT subject_attribution_id, target_account_id
             FROM attribution_match_candidates
            WHERE attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None or row["target_account_id"] is None:
        return RuleOutcome(R8_PORTFOLIO_LINK, candidate_id, False, "no stable account target")
    account_id = int(row["target_account_id"])
    evidence = _candidate_evidence(connection, candidate_id)
    official_links = evidence.get("official_link") or []
    if not official_links:
        return RuleOutcome(R8_PORTFOLIO_LINK, candidate_id, False, "no declared link")
    if components is None:
        components = WorkComponentIndex(connection)
    shared = components.shared_between(
        _entity_post_ids(connection, int(row["subject_attribution_id"])),
        _account_post_ids(connection, account_id),
    )
    verified = _file_verified_shared_components(
        connection, components, int(row["subject_attribution_id"]), account_id, shared
    )
    if len(verified) < 3:
        return RuleOutcome(
            R8_PORTFOLIO_LINK,
            candidate_id,
            False,
            f"file-verified work overlap {len(verified)}/{len(shared)} components"
            " below the 3-work threshold",
        )
    conflicts = service.evaluation_conflicts(candidate_id)
    if conflicts:
        return RuleOutcome(
            R8_PORTFOLIO_LINK,
            candidate_id,
            False,
            "conflicts: " + "; ".join(kind for kind, _ in conflicts),
            {"conflicts": [kind for kind, _ in conflicts]},
        )
    if _same_platform_competition(connection, candidate_id, account_id):
        return RuleOutcome(
            R8_PORTFOLIO_LINK,
            candidate_id,
            False,
            "same-platform competition for the target account",
        )
    bindings: set[str] = set()
    for component in verified:
        bindings |= set(component.bindings)
    inputs = {
        "official_link_evidence": official_links[0]["evidence_id"],
        "file_verified_component_count": len(verified),
        "shared_component_total": len(shared),
        "component_bindings": sorted(bindings),
        "subject_entity": int(row["subject_attribution_id"]),
        "target_account": account_id,
    }
    return RuleOutcome(
        R8_PORTFOLIO_LINK,
        candidate_id,
        True,
        f"declared link + {len(verified)} file-verified shared work components"
        f" ({len(shared)} shared total; bindings: {', '.join(sorted(bindings)) or 'structural'})",
        inputs,
    )


def evaluate_r9(
    connection: sqlite3.Connection,
    service: MatchReviewService,
    candidate_id: int,
    *,
    components: WorkComponentIndex | None = None,
) -> RuleOutcome:
    """R9: entity-to-entity portfolio acceptance (operator item 3) — the
    conservative combination the work-graph pass's candidates were
    waiting for.  >=3 shared work components between the two entities'
    attributed works (the v6 component machinery — mirrors and
    multi-page works cannot inflate the count), one CROSS-PLATFORM pair
    (same-platform pairs are the provider's own records; cross-provider
    work overlap is the independent corroboration), and name agreement
    between their retained names at a conservative rung — the
    collaboration-collision guard: two DISTINCT artists sharing
    collaborative works never share names at exact/nfkc.  Conflicts
    gate as everywhere (the entity-pair shape carries the v6
    identity-peer expansion)."""
    row = connection.execute(
        """SELECT subject_attribution_id, target_attribution_id
             FROM attribution_match_candidates
            WHERE attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None or row["target_attribution_id"] is None:
        return RuleOutcome(R9_ENTITY_PORTFOLIO, candidate_id, False, "not an entity pair")
    subject_entity = int(row["subject_attribution_id"])
    target_entity = int(row["target_attribution_id"])
    platform_rows = connection.execute(
        """SELECT platform_id FROM attribution_entities
            WHERE attribution_entity_id IN (?, ?)""",
        (subject_entity, target_entity),
    ).fetchall()
    if len({int(r[0]) for r in platform_rows}) < 2:
        return RuleOutcome(
            R9_ENTITY_PORTFOLIO, candidate_id, False, "entity pair is not cross-platform"
        )
    if components is None:
        components = WorkComponentIndex(connection)
    shared = components.shared_between(
        _entity_post_ids(connection, subject_entity),
        _entity_post_ids(connection, target_entity),
    )
    bindings: set[str] = set()
    for component in shared:
        bindings |= set(component.bindings)
    if len(shared) < 3:
        return RuleOutcome(
            R9_ENTITY_PORTFOLIO,
            candidate_id,
            False,
            f"shared work components {len(shared)} below the 3-work threshold",
        )
    best: tuple[int, str, str] | None = None
    for name_a in _entity_retained_names(connection, subject_entity):
        for name_b in _entity_retained_names(connection, target_entity):
            rung = strongest_rung(name_a, name_b)
            if rung is None:
                continue
            rank = RUNGS.index(rung)
            if best is None or rank < best[0]:
                best = (rank, name_a, name_b)
    if best is None or best[0] > RUNGS.index("nfkc"):
        return RuleOutcome(
            R9_ENTITY_PORTFOLIO,
            candidate_id,
            False,
            "no name agreement between the entities at a conservative rung"
            " (collaboration-collision guard)",
        )
    conflicts = service.evaluation_conflicts(candidate_id)
    if conflicts:
        return RuleOutcome(
            R9_ENTITY_PORTFOLIO,
            candidate_id,
            False,
            "conflicts: " + "; ".join(kind for kind, _ in conflicts),
            {"conflicts": [kind for kind, _ in conflicts]},
        )
    inputs = {
        "shared_component_count": len(shared),
        "component_bindings": sorted(bindings),
        "name_agreement": RUNGS[best[0]],
        "matched_names": [best[1], best[2]],
        "subject_entity": subject_entity,
        "target_entity": target_entity,
    }
    return RuleOutcome(
        R9_ENTITY_PORTFOLIO,
        candidate_id,
        True,
        f"cross-platform entity pair + {len(shared)} shared works"
        f" + name agreement at {RUNGS[best[0]]}",
        inputs,
    )


def materialize_portfolio_overlap(
    connection: sqlite3.Connection, candidate_ids: list[int]
) -> list[dict[str, Any]]:
    """R5: shared md5s between works attributed to the subject entity and
    the target account's platform posts — declared provider md5s or
    file-VERIFIED asset md5s (the verification channel's hashes are
    stronger evidence than declared ones).  EVIDENCE ONLY, never a
    standalone acceptance (mirror aggregators make account-level
    attribution ambiguous)."""
    materialized: list[dict[str, Any]] = []
    timestamp = now()
    for candidate_id in candidate_ids:
        row = connection.execute(
            """SELECT subject_attribution_id, target_account_id
                 FROM attribution_match_candidates
                WHERE attribution_candidate_id = ?
                  AND target_account_id IS NOT NULL""",
            (candidate_id,),
        ).fetchone()
        if row is None:
            continue
        entity_id = int(row["subject_attribution_id"])
        account_id = int(row["target_account_id"])
        shared = connection.execute(
            """SELECT count(DISTINCT md5) FROM (
                   SELECT DISTINCT LOWER(mo.declared_md5) AS md5
                     FROM media_occurrences mo
                     JOIN posts p ON p.post_id = mo.post_id
                     JOIN post_tags pt ON pt.post_id = p.post_id
                     JOIN attribution_tag_links atl ON atl.tag_id = pt.tag_id
                    WHERE atl.attribution_entity_id = ?
                      AND mo.declared_md5 IS NOT NULL AND mo.declared_md5 != ''
                   INTERSECT
                   SELECT md5 FROM (
                       SELECT DISTINCT LOWER(mo2.declared_md5) AS md5
                         FROM media_occurrences mo2
                         JOIN posts p2 ON p2.post_id = mo2.post_id
                         JOIN post_participants pp ON pp.post_id = p2.post_id
                        WHERE pp.account_id = ? AND pp.role IN ('artist', 'author')
                          AND mo2.declared_md5 IS NOT NULL AND mo2.declared_md5 != ''
                       UNION
                       SELECT DISTINCT LOWER(a.verified_md5) AS md5
                         FROM assets a
                         JOIN occurrence_assets oa ON oa.asset_id = a.asset_id
                         JOIN media_occurrences mo3
                           ON mo3.media_occurrence_id = oa.media_occurrence_id
                         JOIN posts p3 ON p3.post_id = mo3.post_id
                         JOIN post_participants pp2 ON pp2.post_id = p3.post_id
                        WHERE pp2.account_id = ? AND pp2.role IN ('artist', 'author')
                          AND a.verified_md5 IS NOT NULL AND a.verified_md5 != ''
                   )
               )""",
            (entity_id, account_id, account_id),
        ).fetchone()
        count = int(shared[0]) if shared else 0
        if count < 2:
            continue
        components = {
            "shared_md5_count": count,
            "subject_entity": entity_id,
            "target_account": account_id,
        }
        evidence_id = evidence_module.insert_resolution_evidence(
            connection,
            evidence_kind="portfolio_overlap",
            strength="weak",
            observed_at=timestamp,
            explanation=(
                f"{count} works share declared md5s between the entity's attributed"
                " works and the target account's posts"
            ),
            components=components,
        )
        evidence_module.attach_resolution_evidence(connection, candidate_id, evidence_id)
        materialized.append(
            {
                "candidate_id": candidate_id,
                "evidence_kind": "portfolio_overlap",
                "evidence_id": evidence_id,
                "shared_md5_count": count,
            }
        )
    return materialized
