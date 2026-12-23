"""Resolution run orchestration (`resolution-policy-v1`).

One command materializes the policy's evidence, evaluates every rule over
the pending population, and either reports a dry-run simulation or applies
the decisions (bounded, idempotent, gated on the operator's dry-run
acknowledgement).

Run order (design D4, refined for digest stability): materialize evidence
→ evaluate every rule over the ORIGINAL pending population (the decision
shape a dry-run and an apply compute identically) → build the report → in
apply mode, verify the acknowledged digest matches, THEN write the binds
and confirmations through the reviewed machinery.  Candidates that a bind
retargets re-evaluate in the NEXT run — a bind never changes what the same
run confirms, so the acknowledged dry-run shape is exactly what apply
delivers.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.review import MatchReviewService
from media_catalog.persistence.support import caller_connection
from media_catalog.resolution import evidence as evidence_module
from media_catalog.resolution.policy import (
    POLICY_VERSION,
    R1_DECLARED_LINK_ALIAS,
    R2_RECIPROCAL_LINK,
    R3_CURRENT_HANDLE_BIND,
    R4_HISTORICAL_WINDOW,
    R6_CURRENT_PROFILE_ALIAS,
    R7_CURRENT_PROFILE_RECIPROCAL,
    R8_PORTFOLIO_LINK,
    R9_ENTITY_PORTFOLIO,
    R10_OFFICIAL_ACCOUNT_LINK,
    evaluate_r1,
    evaluate_r2,
    evaluate_r3_bind,
    evaluate_r4,
    evaluate_r6_bind,
    evaluate_r7_bind,
    evaluate_r8,
    evaluate_r9,
    evaluate_r10_account,
    materialize_portfolio_overlap,
)
from media_catalog.work_graph import WorkComponentIndex

MAX_EXAMPLES_PER_RULE = 5


def _pending_candidates(
    connection: sqlite3.Connection, *, identity_id: int | None = None
) -> list[int]:
    if identity_id is None:
        return [
            int(row[0])
            for row in connection.execute(
                """SELECT attribution_candidate_id
                     FROM attribution_match_candidates
                    WHERE current_state = 'pending'
                    ORDER BY attribution_candidate_id"""
            )
        ]
    return [
        int(row[0])
        for row in connection.execute(
            """SELECT c.attribution_candidate_id
                 FROM attribution_match_candidates c
                WHERE c.current_state = 'pending'
                  AND (c.subject_attribution_id IN (
                           SELECT attribution_entity_id
                             FROM identity_attribution_entities
                            WHERE identity_id = ?
                       )
                       OR c.target_attribution_id IN (
                           SELECT attribution_entity_id
                             FROM identity_attribution_entities
                            WHERE identity_id = ?
                       )
                       OR c.target_account_id IN (
                           SELECT account_id FROM identity_accounts WHERE identity_id = ?
                       ))
                ORDER BY c.attribution_candidate_id""",
            (identity_id, identity_id, identity_id),
        )
    ]


def _pending_account_candidates(
    connection: sqlite3.Connection, *, identity_id: int | None = None
) -> list[int]:
    if identity_id is None:
        return [
            int(row[0])
            for row in connection.execute(
                """SELECT account_candidate_id FROM account_match_candidates
                    WHERE current_state = 'pending'
                    ORDER BY account_candidate_id"""
            )
        ]
    return [
        int(row[0])
        for row in connection.execute(
            """SELECT c.account_candidate_id
                 FROM account_match_candidates c
                WHERE c.current_state = 'pending'
                  AND (c.subject_account_id IN (
                           SELECT account_id FROM identity_accounts WHERE identity_id = ?
                       )
                       OR c.target_account_id IN (
                           SELECT account_id FROM identity_accounts WHERE identity_id = ?
                       ))
                ORDER BY c.account_candidate_id""",
            (identity_id, identity_id),
        )
    ]


def _candidate_label(connection: sqlite3.Connection, candidate_id: int) -> dict[str, Any]:
    """A human-readable descriptor for the report's examples."""
    row = connection.execute(
        """SELECT c.subject_attribution_id,
                  ae.provider_attribution_id AS subject,
                  p.platform_key AS target_platform,
                  a.native_account_id AS target_native_id,
                  pr.native_identifier AS target_handle,
                  te.provider_attribution_id AS target_entity,
                  tep.platform_key AS target_entity_platform
             FROM attribution_match_candidates c
             JOIN attribution_entities ae
               ON ae.attribution_entity_id = c.subject_attribution_id
             LEFT JOIN attribution_entities te
               ON te.attribution_entity_id = c.target_attribution_id
             LEFT JOIN platforms tep ON tep.platform_id = te.platform_id
             LEFT JOIN accounts a ON a.account_id = c.target_account_id
             LEFT JOIN platforms p ON p.platform_id = a.platform_id
             LEFT JOIN platform_references pr
               ON pr.platform_reference_id = c.target_reference_id
            WHERE c.attribution_candidate_id = ?""",
        (candidate_id,),
    ).fetchone()
    if row is None:
        return {"candidate_id": candidate_id}
    if row["target_entity"] is not None:
        return {
            "candidate_id": candidate_id,
            "subject": str(row["subject"]),
            "target": str(row["target_entity"]),
            "target_platform": str(row["target_entity_platform"] or "attribution-entity"),
        }
    return {
        "candidate_id": candidate_id,
        "subject": str(row["subject"]),
        "target": str(row["target_native_id"] or row["target_handle"] or "—"),
        "target_platform": str(row["target_platform"] or "handle-reference"),
    }


def run_resolution(
    database: CatalogDatabase,
    *,
    apply: bool = False,
    acknowledge_dry_run: str | None = None,
    max_candidates: int = 500,
    auto_apply: bool = False,
    identity_id: int | None = None,
) -> dict[str, Any]:
    """Run the resolution policy over pending candidates (optionally identity-scoped).

    Dry-run (``apply=False``): the only writes are the policy's evidence
    materialization (the simulation must evaluate the evidence apply
    would see); no candidate state, decision, identity, or binding
    changes.

    Apply (``apply=True``): records the rule decisions through the
    existing confirm/bind machinery with author ``policy``, bounded by
    ``max_candidates`` confirmations per run.  The operator-facing gate
    (``acknowledge_dry_run`` matched against this run's decision-shape
    digest) binds an ad-hoc apply to a validated dry-run report.
    ``auto_apply=True`` is the integrated-workflow mode for AFTER the
    policy's initial operator validation: the same run evaluates and
    applies without the per-batch acknowledgement (the validation covers
    the policy, not each batch; the report is still produced, decisions
    still carry provenance, and reversal stays one operator decision).
    """
    if identity_id is not None and identity_id <= 0:
        raise ValueError("identity_id must be positive")
    connection = caller_connection(database)
    service = MatchReviewService(database)
    pending = _pending_candidates(connection, identity_id=identity_id)
    # R8/R9 count distinct WORK COMPONENTS through the work-equivalence
    # machinery; build lazily only when there are attribution candidates so
    # account-only scoped runs skip the catalog-wide work-graph scan.
    work_components = WorkComponentIndex(connection) if pending else None

    # Phase 1: evidence materialization (identical in dry-run and apply —
    # the simulation must evaluate what apply would see; idempotent).
    materialized = {
        "alias_agreement": evidence_module.materialize_alias_agreement(connection, pending),
        "temporal_window": evidence_module.materialize_temporal_windows(connection, pending),
        "reciprocal_link": evidence_module.materialize_reciprocal_links(connection, pending),
        "portfolio_overlap": [],
    }

    # Phase 2: evaluate every rule over the ORIGINAL pending population so
    # a dry-run and an apply compute the same decision shape.  Bind targets
    # re-enter as account targets in the NEXT run after the bind applies.
    bind_would: list[dict[str, Any]] = []
    confirmable: dict[int, dict[str, Any]] = {}
    confirm_evaluations: list[dict[str, Any]] = []
    abstentions: list[dict[str, Any]] = []
    for candidate_id in pending:
        bind_outcome = evaluate_r3_bind(connection, candidate_id)
        bind_would.append(
            {
                "rule_id": bind_outcome.rule_id,
                "candidate_id": candidate_id,
                "accepted": bind_outcome.accepted,
                "reason": bind_outcome.reason,
                **({"inputs": bind_outcome.inputs} if bind_outcome.accepted else {}),
            }
        )
        if not bind_outcome.accepted:
            # R6/R7 handle the temporally-unresolved shape R3 must
            # reject: current profile ownership + differing-value alias
            # agreement (R6), or + reciprocal declaration where no
            # display value reaches a rung (R7).
            for fallback in (evaluate_r6_bind, evaluate_r7_bind):
                fallback_outcome = fallback(connection, service, candidate_id)
                bind_would.append(
                    {
                        "rule_id": fallback_outcome.rule_id,
                        "candidate_id": candidate_id,
                        "accepted": fallback_outcome.accepted,
                        "reason": fallback_outcome.reason,
                        **(
                            {"inputs": fallback_outcome.inputs} if fallback_outcome.accepted else {}
                        ),
                    }
                )
                if fallback_outcome.accepted:
                    break

        confirmed_by: str | None = None
        for rule_id, evaluator in (
            (R1_DECLARED_LINK_ALIAS, evaluate_r1),
            (R2_RECIPROCAL_LINK, evaluate_r2),
            (
                R8_PORTFOLIO_LINK,
                lambda c, s, cid: evaluate_r8(c, s, cid, components=work_components),
            ),
            (
                R9_ENTITY_PORTFOLIO,
                lambda c, s, cid: evaluate_r9(c, s, cid, components=work_components),
            ),
        ):
            outcome = evaluator(connection, service, candidate_id)
            entry: dict[str, Any] = {
                "rule_id": rule_id,
                "candidate_id": candidate_id,
                "accepted": outcome.accepted and confirmed_by is None,
                "reason": (
                    f"shadowed by {confirmed_by}"
                    if outcome.accepted and confirmed_by is not None
                    else outcome.reason
                ),
            }
            if outcome.accepted and confirmed_by is None:
                entry["inputs"] = outcome.inputs
                confirmable[candidate_id] = entry
                confirmed_by = rule_id
            confirm_evaluations.append(entry)

        if confirmed_by is None:
            r4 = evaluate_r4(connection, candidate_id)
            historical = r4.rule_id == R4_HISTORICAL_WINDOW and r4.reason.startswith("historical")
            abstentions.append(
                {
                    "candidate_id": candidate_id,
                    "rule_id": R4_HISTORICAL_WINDOW if historical else None,
                    "reason": (
                        r4.reason if historical else "no rule's full evidence combination holds"
                    ),
                }
            )

    # Phase 3: R5 portfolio evidence (never standalone acceptance).
    materialized["portfolio_overlap"] = materialize_portfolio_overlap(connection, pending)

    # The evidence writes above open sqlite's implicit transaction; commit
    # them so the decision writes below (review/bind open their own
    # transactions through the service) never hit the nested-transaction
    # guard.  Evidence retention is identical in dry-run and apply.
    connection.commit()

    # Evaluate R10 account candidates against the same pre-apply state so
    # dry-run reports and acknowledged digests cover every confirm apply writes.
    account_pending = _pending_account_candidates(connection, identity_id=identity_id)
    account_accepted: list[dict[str, Any]] = []
    account_abstained: dict[str, int] = {}
    for acct_cid in account_pending:
        outcome = evaluate_r10_account(connection, acct_cid)
        if outcome.accepted:
            account_accepted.append(
                {
                    "account_candidate_id": acct_cid,
                    "rule_id": outcome.rule_id,
                    "inputs": outcome.inputs,
                }
            )
        else:
            account_abstained[outcome.reason] = account_abstained.get(outcome.reason, 0) + 1

    # Phase 4: the report over the decision shape (before any decision
    # writes, so the digest is mode-independent).
    report = _build_report(
        connection,
        materialized=materialized,
        bind_would=bind_would,
        confirm_evaluations=confirm_evaluations,
        abstentions=abstentions,
        applied_binds=[],
        applied_confirms=[],
        apply=False,
        pending_total=len(pending),
        max_candidates=max_candidates,
        scope=f"identity:{identity_id}" if identity_id is not None else None,
    )
    if account_pending:
        report["account_candidates"] = {
            "rule_id": R10_OFFICIAL_ACCOUNT_LINK,
            "pending_total": len(account_pending),
            "would_confirm": len(account_accepted),
            "abstained": dict(account_abstained),
            "applied_confirms": 0,
            "applied": [],
            "apply_failures": [],
        }
        report["report_digest"] = _report_digest(report)

    applied_binds: list[dict[str, Any]] = []
    applied_confirms: list[dict[str, Any]] = []
    applied_account_confirms: list[dict[str, Any]] = []
    account_apply_failures: list[dict[str, Any]] = []
    if apply:
        if not auto_apply:
            verify_acknowledgement(report, acknowledge_dry_run)
        # Strict identity scoping: never bind a handle reference to an account
        # owned by another identity or retarget pending candidates outside scope.
        if identity_id is not None:
            for entry in bind_would:
                if not entry["accepted"]:
                    continue
                b_inputs = entry["inputs"]
                other_owner = connection.execute(
                    """SELECT 1 FROM identity_accounts
                        WHERE account_id = ? AND identity_id != ?
                        LIMIT 1""",
                    (int(b_inputs["account_id"]), identity_id),
                ).fetchone()
                if other_owner is not None:
                    entry["accepted"] = False
                    entry["reason"] = (
                        "bind skipped in identity-scoped run: target account belongs "
                        "to another identity"
                    )
                    continue
                shared_outside = connection.execute(
                    """SELECT 1 FROM attribution_match_candidates c
                        WHERE c.target_reference_id = ?
                          AND c.current_state = 'pending'
                          AND c.attribution_candidate_id NOT IN ({marks})
                        LIMIT 1""".format(marks=", ".join("?" for _ in pending)),
                    (int(b_inputs["platform_reference_id"]), *pending),
                ).fetchone()
                if shared_outside is not None:
                    entry["accepted"] = False
                    entry["reason"] = (
                        "bind skipped in identity-scoped run: reference is shared "
                        "with candidates outside identity scope"
                    )
        # Binds first: each bind resolves the reference and retargets its
        # pending candidates (they re-evaluate next run).
        for entry in bind_would:
            if not entry["accepted"]:
                continue
            inputs = entry["inputs"]
            try:
                result = service.bind_handle_reference(
                    int(inputs["platform_reference_id"]),
                    int(inputs["account_id"]),
                    decision_author="policy",
                    policy_version=POLICY_VERSION,
                    rule_id=str(entry["rule_id"]),
                    inputs=inputs,
                )
                applied_binds.append(
                    {
                        "candidate_id": entry["candidate_id"],
                        "platform_reference_id": result["platform_reference_id"],
                        "account_id": result["account_id"],
                        "candidates_retargeted": result["candidates_retargeted"],
                    }
                )
            except ValueError as error:
                entry["accepted"] = False
                entry["reason"] = f"bind failed: {error}"
        for candidate_id, entry in confirmable.items():
            if len(applied_confirms) >= max_candidates:
                break
            try:
                result = service.review(
                    f"attribution:{candidate_id}",
                    "confirmed",
                    decision_author="policy",
                    policy_version=POLICY_VERSION,
                    rule_id=entry["rule_id"],
                    inputs=entry["inputs"],
                )
                applied_confirms.append(
                    {
                        "candidate_id": candidate_id,
                        "rule_id": entry["rule_id"],
                        "identity_id": result["identity_id"],
                    }
                )
            except (ValueError, sqlite3.Error) as error:
                entry["accepted"] = False
                entry["reason"] = f"confirm failed: {error}"
        # Shared max_candidates budget across attribution + account confirms.
        for entry in account_accepted:
            if len(applied_confirms) + len(applied_account_confirms) >= max_candidates:
                break
            try:
                res = service.review(
                    f"account:{entry['account_candidate_id']}",
                    "confirmed",
                    decision_author="policy",
                    policy_version=POLICY_VERSION,
                    rule_id=R10_OFFICIAL_ACCOUNT_LINK,
                    inputs=entry["inputs"],
                )
                applied_account_confirms.append(
                    {
                        "account_candidate_id": entry["account_candidate_id"],
                        "identity_id": res["identity_id"],
                    }
                )
            except (ValueError, sqlite3.Error) as error:
                account_apply_failures.append(
                    {
                        "account_candidate_id": entry["account_candidate_id"],
                        "reason": f"confirm failed: {error}",
                    }
                )
        report["mode"] = "apply"
        report["applied_binds"] = applied_binds
        report["applied_confirms"] = applied_confirms
        report["auto_apply"] = bool(auto_apply)
        if account_pending:
            report["account_candidates"]["applied_confirms"] = len(applied_account_confirms)
            report["account_candidates"]["applied"] = applied_account_confirms
            report["account_candidates"]["apply_failures"] = account_apply_failures

    connection.commit()
    return report


def _build_report(
    connection: sqlite3.Connection,
    *,
    materialized: dict[str, list[dict[str, Any]]],
    bind_would: list[dict[str, Any]],
    confirm_evaluations: list[dict[str, Any]],
    abstentions: list[dict[str, Any]],
    applied_binds: list[dict[str, Any]],
    applied_confirms: list[dict[str, Any]],
    apply: bool,
    pending_total: int,
    max_candidates: int,
    scope: str | None = None,
) -> dict[str, Any]:
    """The auditable simulation/apply report with a stratified sample."""
    by_rule: dict[str, dict[str, Any]] = {
        R1_DECLARED_LINK_ALIAS: {
            "label": "R1 declared link + alias agreement",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
        R2_RECIPROCAL_LINK: {
            "label": "R2 reciprocal declaration",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
        R8_PORTFOLIO_LINK: {
            "label": "R8 declared link + verified work overlap",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
        R9_ENTITY_PORTFOLIO: {
            "label": "R9 entity pair + shared works + name agreement",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
        R3_CURRENT_HANDLE_BIND: {
            "label": "R3 current-handle bind (claim inside observed window)",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
        R6_CURRENT_PROFILE_ALIAS: {
            "label": "R6 current-profile bind (differing-value alias agreement)",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
        R7_CURRENT_PROFILE_RECIPROCAL: {
            "label": "R7 current-profile bind (reciprocal declaration)",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
        R4_HISTORICAL_WINDOW: {
            "label": "R4 historical window",
            "would_accept": 0,
            "abstained": 0,
            "examples": [],
        },
    }
    for entry in bind_would + confirm_evaluations:
        bucket = by_rule[str(entry["rule_id"])]
        if entry["accepted"]:
            bucket["would_accept"] += 1
            if len(bucket["examples"]) < MAX_EXAMPLES_PER_RULE:
                example = _candidate_label(connection, int(entry["candidate_id"]))
                example["reason"] = entry["reason"]
                if "inputs" in entry:
                    example["inputs"] = entry["inputs"]
                bucket["examples"].append(example)
        else:
            bucket["abstained"] += 1
    unruled = 0
    for entry in abstentions:
        if entry["rule_id"] is not None:
            by_rule[R4_HISTORICAL_WINDOW]["abstained"] += 1
        else:
            unruled += 1

    report = {
        "policy_version": POLICY_VERSION,
        "mode": "apply" if apply else "dry-run",
        "pending_total": pending_total,
        "max_candidates": max_candidates,
        "evidence_materialized": {kind: len(rows) for kind, rows in materialized.items()},
        "rules": by_rule,
        "would_bind": sum(1 for e in bind_would if e["accepted"]),
        "would_confirm": sum(1 for e in confirm_evaluations if e["accepted"]),
        "abstained_no_rule": unruled,
        "abstained_total": len(abstentions),
        "applied_binds": applied_binds,
        "applied_confirms": applied_confirms,
    }
    if scope is not None:
        report["scope"] = scope
    report["report_digest"] = _report_digest(report)
    return report


def _report_digest(report: dict[str, Any]) -> str:
    """A stable digest over the decision-relevant shape (counts, not
    examples) — the token the operator acknowledges before an apply."""
    digest_body: dict[str, Any] = {
        "policy_version": report["policy_version"],
        "pending_total": report["pending_total"],
        "would_bind": report["would_bind"],
        "would_confirm": report["would_confirm"],
        "abstained_no_rule": report["abstained_no_rule"],
        "abstained_total": report["abstained_total"],
        "rules": {
            str(rule): {
                "would_accept": data["would_accept"],
                "abstained": data["abstained"],
            }
            for rule, data in report["rules"].items()
        },
    }
    if "scope" in report:
        digest_body["scope"] = report["scope"]
    if "account_candidates" in report:
        ac = report["account_candidates"]
        digest_body["account_candidates"] = {
            "rule_id": ac["rule_id"],
            "pending_total": ac["pending_total"],
            "would_confirm": ac["would_confirm"],
            "abstained": ac["abstained"],
        }
    return hashlib.sha256(json.dumps(digest_body, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def verify_acknowledgement(report: dict[str, Any], acknowledgement: str | None) -> None:
    """The apply gate: the acknowledgement must carry the dry-run report's
    decision-shape digest, so the operator's stratified-sample sign-off is
    bound to exactly the decisions apply will write."""
    if not acknowledgement:
        raise ValueError(
            "apply requires --acknowledge-dry-run <report digest>: run the dry-run"
            " first, validate its stratified sample, then carry its digest"
        )
    if acknowledgement != report.get("report_digest"):
        raise ValueError(
            f"acknowledged digest {acknowledgement!r} does not match this run's"
            f" report digest {report.get('report_digest')!r} — re-run the dry-run"
            " and acknowledge the current report"
        )


def resolution_state_report(connection: sqlite3.Connection) -> dict[str, Any]:
    """Read-only summary of identities, candidate lanes, policy provenance, and evidence."""
    identities_total = int(connection.execute("SELECT COUNT(*) FROM identities").fetchone()[0])
    identity_accounts = int(
        connection.execute("SELECT COUNT(*) FROM identity_accounts").fetchone()[0]
    )
    identity_entities = int(
        connection.execute("SELECT COUNT(*) FROM identity_attribution_entities").fetchone()[0]
    )
    mix_row = connection.execute(
        """SELECT
               SUM(CASE WHEN has_acc AND has_ent THEN 1 ELSE 0 END) AS both_kinds,
               SUM(CASE WHEN NOT has_acc AND has_ent THEN 1 ELSE 0 END) AS entity_only,
               SUM(CASE WHEN has_acc AND NOT has_ent THEN 1 ELSE 0 END) AS account_only,
               SUM(CASE WHEN NOT has_acc AND NOT has_ent THEN 1 ELSE 0 END) AS empty
             FROM (
                 SELECT i.identity_id,
                        EXISTS (
                            SELECT 1 FROM identity_accounts ia WHERE ia.identity_id = i.identity_id
                        ) AS has_acc,
                        EXISTS (
                            SELECT 1 FROM identity_attribution_entities ie
                             WHERE ie.identity_id = i.identity_id
                        ) AS has_ent
                   FROM identities i
             )"""
    ).fetchone()

    def _lane_states(table: str) -> dict[str, int]:
        rows = connection.execute(
            f"SELECT current_state, COUNT(*) AS count FROM {table} GROUP BY current_state"
        ).fetchall()
        return {str(row["current_state"]): int(row["count"]) for row in rows}

    confirmed_unmembered = int(
        connection.execute(
            """SELECT COUNT(*)
                 FROM attribution_match_candidates c
                WHERE c.current_state = 'confirmed'
                  AND (
                      NOT EXISTS (
                          SELECT 1 FROM identity_attribution_entities ie
                           WHERE ie.attribution_entity_id = c.subject_attribution_id
                      )
                      OR (
                          c.target_account_id IS NOT NULL
                          AND NOT EXISTS (
                              SELECT 1 FROM identity_accounts ia
                               WHERE ia.account_id = c.target_account_id
                          )
                      )
                      OR (
                          c.target_attribution_id IS NOT NULL
                          AND NOT EXISTS (
                              SELECT 1 FROM identity_attribution_entities ie
                               WHERE ie.attribution_entity_id = c.target_attribution_id
                          )
                      )
                      OR (c.target_account_id IS NULL AND c.target_attribution_id IS NULL)
                  )"""
        ).fetchone()[0]
    )

    confirmed_split = int(
        connection.execute(
            """SELECT COUNT(*)
                 FROM attribution_match_candidates c
                 JOIN identity_attribution_entities subj
                   ON subj.attribution_entity_id = c.subject_attribution_id
            LEFT JOIN identity_accounts tacc
                   ON tacc.account_id = c.target_account_id
            LEFT JOIN identity_attribution_entities tent
                   ON tent.attribution_entity_id = c.target_attribution_id
                WHERE c.current_state = 'confirmed'
                  AND (
                      (tacc.identity_id IS NOT NULL AND subj.identity_id != tacc.identity_id)
                      OR (tent.identity_id IS NOT NULL AND subj.identity_id != tent.identity_id)
                  )"""
        ).fetchone()[0]
    )

    decisions = {
        table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in (
            "attribution_candidate_decisions",
            "account_candidate_decisions",
            "post_candidate_decisions",
            "handle_binding_decisions",
        )
    }

    provenance_by_rule: dict[str, int] = {}
    provenance_by_ledger_author: list[dict[str, Any]] = []
    for row in connection.execute(
        """SELECT ledger, decision_author, COALESCE(rule_id, '') AS rule_id, COUNT(*) AS count
             FROM decision_provenance
            GROUP BY ledger, decision_author, COALESCE(rule_id, '')
            ORDER BY ledger, decision_author, rule_id"""
    ):
        count = int(row["count"])
        rule_id = str(row["rule_id"])
        if rule_id:
            provenance_by_rule[rule_id] = provenance_by_rule.get(rule_id, 0) + count
        provenance_by_ledger_author.append(
            {
                "ledger": str(row["ledger"]),
                "decision_author": str(row["decision_author"]),
                "rule_id": rule_id or None,
                "count": count,
            }
        )

    evidence_by_kind = {
        str(row["evidence_kind"]): int(row["count"])
        for row in connection.execute(
            """SELECT evidence_kind, COUNT(*) AS count
                 FROM match_evidence
                GROUP BY evidence_kind
                ORDER BY count DESC, evidence_kind"""
        )
    }

    conflicts_by_kind = {
        str(row["conflict_kind"]): int(row["count"])
        for row in connection.execute(
            """SELECT conflict_kind, COUNT(*) AS count
                 FROM attribution_identity_conflicts
                GROUP BY conflict_kind
                ORDER BY conflict_kind"""
        )
    }

    return {
        "identities": {
            "total": identities_total,
            "identity_accounts": identity_accounts,
            "identity_attribution_entities": identity_entities,
            "membership_mix": {
                "both": int(mix_row["both_kinds"] or 0),
                "entity_only": int(mix_row["entity_only"] or 0),
                "account_only": int(mix_row["account_only"] or 0),
                "empty": int(mix_row["empty"] or 0),
            },
        },
        "candidates": {
            "attribution": _lane_states("attribution_match_candidates"),
            "account": _lane_states("account_match_candidates"),
            "post": _lane_states("post_match_candidates"),
            "confirmed_attribution_unmembered": confirmed_unmembered,
            "confirmed_attribution_split_identity": confirmed_split,
        },
        "decisions": decisions,
        "decision_provenance": {
            "total": sum(item["count"] for item in provenance_by_ledger_author),
            "by_rule": dict(sorted(provenance_by_rule.items())),
            "breakdown": provenance_by_ledger_author,
        },
        "match_evidence": {
            "total": sum(evidence_by_kind.values()),
            "by_kind": evidence_by_kind,
        },
        "attribution_identity_conflicts": {
            "total": sum(conflicts_by_kind.values()),
            "by_kind": conflicts_by_kind,
        },
    }
