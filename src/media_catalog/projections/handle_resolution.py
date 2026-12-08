"""The ``handle-resolution`` projection: temporal evidence for handle references.

One row per handle-kind account platform reference joined against the
recovered account snapshot handle history — a candidate account row for
every account on the reference's platform whose own history shows the
claimed handle, plus a unilateral row for a reference no account's history
shows.  A handle is a platform-namespaced label: accounts of other
platforms never candidate.  Corroboration distinguishes temporal ownership
(the account already held the handle when the claim was observed) from
historical agreement (the account acquired the handle only after the claim
— handle-reuse risk — or the claim time is unknown), and rows carry an
ambiguity flag when more than one account shows the handle (X recycles
handles).  An artist directory listing the URL remains a unilateral
attribution claim (the audit's a24 W4 direction); renamed accounts surface
as temporal discontinuities for review.

The projection is report-only: it never resolves a reference, confirms a
candidate, or writes any review state — the reviewed binding operation
consumes this evidence elsewhere.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from media_catalog.projections.spec import ProjectionResult, enforce_allowlist

KIND = "handle-resolution"

ALLOWLIST = (
    "platform_reference_id",
    "platform",
    "claimed_handle",
    "claimed_url",
    "corroboration",
    "claim_observed_at",
    "candidate_account_id",
    "candidate_native_id",
    "first_observed_at",
    "claimed_handle_last_observed_at",
    "latest_handle",
    "latest_handle_observed_at",
    "distinct_handle_count",
    "renamed",
    "ambiguous",
    "claims",
)

POLICIES = {
    "selection": "handle_account_references_joined_to_platform_scoped_snapshot_handle_history",
    "ordering": "platform, claimed handle, candidate account",
    "dedup": "one_row_per_reference_candidate_pair_plus_unmatched",
    "preferred_representation": "one_row_per_candidate",
    "field_source": ("platform_references_account_snapshots_and_claim_observation_times"),
    "url_handling": "canonical_target_urls_emitted",
}

IDENTIFIERS = {
    "row_identifier": "platform_reference_id",
    "platform_identity": "platform and claimed handle",
    "evidence": (
        "platform_reference_id references platform_references; "
        "candidate_account_id references accounts; claims reference "
        "attribution_match_candidates and link_observations"
    ),
}

_REFERENCE_SQL = """
    SELECT pr.platform_reference_id, pr.platform_id, pr.native_identifier,
           pr.canonical_target_url, pr.resolved_account_id, p.platform_key
      FROM platform_references pr
      JOIN platforms p ON p.platform_id = pr.platform_id
     WHERE pr.object_kind = 'account' AND pr.identifier_kind = 'handle'
     ORDER BY p.platform_key, pr.native_identifier, pr.platform_reference_id
"""

_CANDIDATE_SQL = """
    SELECT a.account_id, a.native_account_id,
           (SELECT s.observed_at FROM account_snapshots s
             WHERE s.account_id = a.account_id AND s.handle IS NOT NULL
               AND lower(s.handle) = lower(:claimed)
             ORDER BY s.observed_at ASC, s.account_snapshot_id ASC LIMIT 1
           ) AS first_observed_at,
           (SELECT s.observed_at FROM account_snapshots s
             WHERE s.account_id = a.account_id AND s.handle IS NOT NULL
               AND lower(s.handle) = lower(:claimed)
             ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1
           ) AS claimed_handle_last_observed_at,
           (SELECT s.handle FROM account_snapshots s
             WHERE s.account_id = a.account_id AND s.handle IS NOT NULL
             ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1
           ) AS latest_handle,
           (SELECT s.observed_at FROM account_snapshots s
             WHERE s.account_id = a.account_id AND s.handle IS NOT NULL
             ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1
           ) AS latest_handle_observed_at,
           (SELECT COUNT(DISTINCT lower(s.handle)) FROM account_snapshots s
             WHERE s.account_id = a.account_id AND s.handle IS NOT NULL
           ) AS distinct_handle_count
      FROM accounts a
      JOIN account_snapshots s ON s.account_id = a.account_id
     WHERE a.platform_id = :platform_id
       AND s.handle IS NOT NULL AND lower(s.handle) = lower(:claimed)
     GROUP BY a.account_id
     ORDER BY a.account_id
"""

_CLAIM_TIME_SQL = """
    SELECT MIN(lo.observed_at) AS claim_observed_at
      FROM link_observations lo
      JOIN external_link_references elr
        ON elr.external_link_id = lo.external_link_id
     WHERE elr.platform_reference_id = :reference_id
"""

_CLAIMS_SQL = """
    SELECT amc.attribution_candidate_id, amc.subject_attribution_id,
           amc.current_state,
           (SELECT n.name FROM attribution_names n
             WHERE n.attribution_entity_id = amc.subject_attribution_id
               AND n.name_kind = 'primary'
             ORDER BY n.attribution_name_id LIMIT 1) AS primary_name
      FROM attribution_match_candidates amc
     WHERE amc.target_reference_id = :reference_id
     ORDER BY amc.attribution_candidate_id
"""
_POST_CLAIMS_SQL = """
    SELECT COUNT(DISTINCT lo.link_observation_id) AS post_claim_count
      FROM link_observations lo
      JOIN external_link_references elr
        ON elr.external_link_id = lo.external_link_id
     WHERE lo.subject_post_id IS NOT NULL
       AND lo.subject_attribution_id IS NULL
       AND elr.platform_reference_id = :reference_id
"""


def reference_corroboration(connection: sqlite3.Connection, reference_id: int) -> dict[str, Any]:
    """Canonical temporal corroboration for one handle-kind account
    reference — the ONE policy the handle-resolution report, the
    review-queue projection, and the bind-approval evidence share.

    Returns every candidate account whose platform history shows the
    claimed handle (never a LIMIT-1 pick), each with its observation
    window and the window-based classification: temporal when the
    claimed handle's window on that account CONTAINS the claim
    observation, historical when the account shows the handle but the
    window does not contain the claim (acquired after — reuse risk —
    renamed away before the claim, or times unknown).  The
    reference-level classification is temporal when any candidate is
    temporal, historical when candidates exist but none is, unilateral
    when no account shows the handle.  ``ambiguous`` marks the
    handle-reuse shape where more than one account's history shows it.
    """
    row = connection.execute(
        """SELECT pr.platform_id, pr.native_identifier, p.platform_key,
                  pr.identifier_kind, pr.canonical_target_url
             FROM platform_references pr JOIN platforms p USING(platform_id)
            WHERE pr.platform_reference_id = ?""",
        (reference_id,),
    ).fetchone()
    if row is None:
        return {
            "classification": "unknown",
            "candidates": [],
            "ambiguous": False,
            "claimed_handle": None,
            "platform": None,
            "claimed_url": None,
            "identifier_kind": None,
            "claim_observed_at": None,
        }
    claimed = str(row["native_identifier"])
    claim_observed_at = connection.execute(
        _CLAIM_TIME_SQL, {"reference_id": reference_id}
    ).fetchone()["claim_observed_at"]
    matched = connection.execute(
        _CANDIDATE_SQL,
        {"claimed": claimed, "platform_id": int(row["platform_id"])},
    ).fetchall()
    candidates: list[dict[str, Any]] = []
    for account in matched:
        first = account["first_observed_at"]
        handle_last = account["claimed_handle_last_observed_at"]
        temporal = (
            claim_observed_at is not None
            and first is not None
            and handle_last is not None
            and str(first) <= str(claim_observed_at)
            and str(claim_observed_at) <= str(handle_last)
        )
        candidates.append(
            {
                "account_id": int(account["account_id"]),
                "native_account_id": str(account["native_account_id"]),
                "first_observed_at": first,
                "last_observed_at": handle_last,
                "latest_handle": account["latest_handle"],
                "latest_handle_observed_at": account["latest_handle_observed_at"],
                "renamed": str(account["latest_handle"]).lower() != claimed.lower(),
                "distinct_handle_count": int(account["distinct_handle_count"]),
                "corroboration": "temporal" if temporal else "historical",
            }
        )
    if not candidates:
        classification = "unilateral"
    elif any(candidate["corroboration"] == "temporal" for candidate in candidates):
        classification = "temporal"
    else:
        classification = "historical"
    return {
        "classification": classification,
        "candidates": candidates,
        "ambiguous": len(candidates) > 1,
        "claimed_handle": claimed,
        "platform": str(row["platform_key"]),
        "claimed_url": str(row["canonical_target_url"]),
        "identifier_kind": str(row["identifier_kind"]),
        "claim_observed_at": claim_observed_at,
    }


def build(
    connection: sqlite3.Connection, *, limit: int, platform: str | None = None
) -> ProjectionResult:
    references = connection.execute(_REFERENCE_SQL).fetchall()
    exclusions: dict[str, int] = {}
    candidates: list[dict[str, Any]] = []
    for row in references:
        if platform is not None and str(row["platform_key"]) != platform:
            exclusions["platform_filtered"] = exclusions.get("platform_filtered", 0) + 1
            continue
        reference_id = int(row["platform_reference_id"])
        # One canonical policy: the per-reference corroboration shared with
        # the review queue and the bind-approval evidence.
        corroboration = reference_corroboration(connection, reference_id)
        claims = _claims(connection, reference_id)
        matched = corroboration["candidates"]
        if not matched:
            candidates.append(
                enforce_allowlist(
                    {
                        "platform_reference_id": reference_id,
                        "platform": corroboration["platform"],
                        "claimed_handle": corroboration["claimed_handle"],
                        "claimed_url": corroboration["claimed_url"],
                        "corroboration": "unilateral",
                        "claim_observed_at": corroboration["claim_observed_at"],
                        "candidate_account_id": None,
                        "candidate_native_id": None,
                        "first_observed_at": None,
                        "claimed_handle_last_observed_at": None,
                        "latest_handle": None,
                        "latest_handle_observed_at": None,
                        "distinct_handle_count": None,
                        "renamed": None,
                        "ambiguous": False,
                        "claims": claims,
                    },
                    ALLOWLIST,
                )
            )
            continue
        ambiguous = corroboration["ambiguous"]
        for account in matched:
            candidates.append(
                enforce_allowlist(
                    {
                        "platform_reference_id": reference_id,
                        "platform": corroboration["platform"],
                        "claimed_handle": corroboration["claimed_handle"],
                        "claimed_url": corroboration["claimed_url"],
                        "corroboration": account["corroboration"],
                        "claim_observed_at": corroboration["claim_observed_at"],
                        "candidate_account_id": account["account_id"],
                        "candidate_native_id": account["native_account_id"],
                        "first_observed_at": account["first_observed_at"],
                        "claimed_handle_last_observed_at": account["last_observed_at"],
                        "latest_handle": account["latest_handle"],
                        "latest_handle_observed_at": account["latest_handle_observed_at"],
                        "distinct_handle_count": account["distinct_handle_count"],
                        "renamed": account["renamed"],
                        "ambiguous": ambiguous,
                        "claims": claims,
                    },
                    ALLOWLIST,
                )
            )
    excluded_by_limit = max(0, len(candidates) - limit)
    rows = candidates[:limit]
    if excluded_by_limit:
        exclusions["excluded_by_limit"] = excluded_by_limit
    selection_keys = [str(row["platform_reference_id"]) for row in rows]
    return ProjectionResult(
        rows,
        selection_keys,
        len(rows),
        [{"reason": reason, "count": count} for reason, count in sorted(exclusions.items())],
    )


def _claims(connection: sqlite3.Connection, reference_id: int) -> dict[str, Any]:
    """Claim provenance for one reference: attribution candidates and their
    subjects, plus how many post-subject link observations saw the URL."""
    attribution_claims = [
        {
            "attribution_candidate_id": int(row["attribution_candidate_id"]),
            "subject_attribution_id": int(row["subject_attribution_id"]),
            "subject_name": str(row["primary_name"]) if row["primary_name"] else None,
            "state": str(row["current_state"]),
        }
        for row in connection.execute(_CLAIMS_SQL, {"reference_id": reference_id})
    ]
    post_claim_count = int(
        connection.execute(_POST_CLAIMS_SQL, {"reference_id": reference_id}).fetchone()[
            "post_claim_count"
        ]
    )
    return {
        "attribution": attribution_claims,
        "attribution_claim_count": len(attribution_claims),
        "post_claim_count": post_claim_count,
    }
