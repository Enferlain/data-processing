"""Evidence materialization for the automated resolution policy
(`resolution-policy-v1`, change add-automated-identity-resolution).

Converts signals the catalog already retains — acquired profile metadata,
reciprocal profile links, temporal handle windows — into machine-consumable
evidence rows on the candidates they support, through the SAME evidence
tables and provenance shape every other detector uses.  Materialization is
idempotent: evidence rows dedupe by digest, the candidate join dedupes by
(candidate, evidence), and rescoring follows the shared candidate generator
pattern exactly.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from media_catalog.discovery.support import now
from media_catalog.lexical import RUNGS, normalize_compact, normalize_nfkc, normalize_separator
from media_catalog.scoring import score_candidate_evidence

# The EVIDENCE FORMAT version, hashed into every evidence row's digest —
# bumping it re-materializes all rows as duplicates.  It is independent of
# the rule-policy version (policy.POLICY_VERSION): the materialized row
# format (kind + components + strength) has not changed since v1.
EVIDENCE_FORMAT_VERSION = "resolution-policy-v1"
DETECTOR = "resolution-policy"

_JOIN_TABLE = "attribution_candidate_evidence"
_JOIN_COLUMN = "attribution_candidate_id"


def _rung_of(name: str, other: str) -> str | None:
    """The strongest ladder rung at which two spellings agree (exact first)."""
    if name == other:
        return "exact"
    variants = (
        ("nfkc", normalize_nfkc(name), normalize_nfkc(other)),
        ("separator", normalize_separator(name), normalize_separator(other)),
        ("compact", normalize_compact(name), normalize_compact(other)),
    )
    for rung, left, right in variants:
        if left == right:
            return rung
    return None


def _insert_evidence(
    connection: sqlite3.Connection,
    *,
    evidence_kind: str,
    strength: str,
    observed_at: str,
    explanation: str,
    components: dict[str, Any],
) -> int:
    payload = json.dumps(
        {
            "evidence_kind": evidence_kind,
            "direction": "subject_to_target",
            "strength": strength,
            "detector": DETECTOR,
            "detector_version": EVIDENCE_FORMAT_VERSION,
            "components": components,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    connection.execute(
        """INSERT INTO match_evidence
           (evidence_digest, stance, evidence_kind, direction, strength, detector,
            detector_version, observed_at, explanation, components_json)
           VALUES (?, 'supports', ?, 'subject_to_target', ?, ?, ?, ?, ?, ?)
           ON CONFLICT(evidence_digest) DO NOTHING""",
        (
            digest,
            evidence_kind,
            strength,
            DETECTOR,
            EVIDENCE_FORMAT_VERSION,
            observed_at,
            explanation,
            json.dumps(components, ensure_ascii=False, sort_keys=True),
        ),
    )
    row = connection.execute(
        "SELECT evidence_id FROM match_evidence WHERE evidence_digest = ?", (digest,)
    ).fetchone()
    assert row is not None
    return int(row[0])


def _attach_and_rescore(
    connection: sqlite3.Connection, candidate_id: int, evidence_id: int
) -> None:
    """Join the evidence to the candidate and rescore, mirroring the shared
    candidate generator's attach path exactly."""
    connection.execute(
        f"""INSERT INTO {_JOIN_TABLE} ({_JOIN_COLUMN}, evidence_id)
            VALUES (?, ?) ON CONFLICT DO NOTHING""",
        (candidate_id, evidence_id),
    )
    score, components, generation = score_candidate_evidence(
        connection, _JOIN_TABLE, _JOIN_COLUMN, candidate_id
    )
    connection.execute(
        """UPDATE attribution_match_candidates
               SET score = ?, score_components_json = ?,
                   evidence_generation = ?, updated_at = ?
             WHERE attribution_candidate_id = ?""",
        (score, components, generation, now(), candidate_id),
    )


def _entity_names(connection: sqlite3.Connection, entity_id: int) -> list[tuple[str, str]]:
    """The entity's retained names with their kinds: the entity's primary
    provider name plus every attribution_names alias."""
    names: list[tuple[str, str]] = []
    row = connection.execute(
        """SELECT ae.provider_attribution_id, t.name
             FROM attribution_entities ae
             LEFT JOIN tags t ON t.tag_id = (
                    SELECT tl.tag_id FROM attribution_tag_links tl
                     WHERE tl.attribution_entity_id = ae.attribution_entity_id
                     ORDER BY tl.attribution_tag_link_id LIMIT 1)
            WHERE ae.attribution_entity_id = ?""",
        (entity_id,),
    ).fetchone()
    if row is not None and str(row["name"] or "").strip():
        names.append((str(row["name"]).strip(), "artist_tag"))
    for alias in connection.execute(
        """SELECT name, name_kind FROM attribution_names
            WHERE attribution_entity_id = ? AND name IS NOT NULL
            ORDER BY attribution_name_id""",
        (entity_id,),
    ):
        spelling = str(alias["name"]).strip()
        if spelling:
            names.append((spelling, str(alias["name_kind"])))
    return names


def _target_observed(connection: sqlite3.Connection, account_id: int) -> dict[str, str | None]:
    row = connection.execute(
        """SELECT s.handle, s.display_name
             FROM account_snapshots s
            WHERE s.account_id = ?
            ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1""",
        (account_id,),
    ).fetchone()
    if row is None:
        return {"handle": None, "display_name": None}
    return {
        "handle": str(row["handle"]) if row["handle"] else None,
        "display_name": str(row["display_name"]) if row["display_name"] else None,
    }


def materialize_alias_agreement(
    connection: sqlite3.Connection, candidate_ids: list[int]
) -> list[dict[str, Any]]:
    """Alias-agreement evidence on account-targeted candidates: the target
    account's observed handle or display name matching the subject entity's
    retained names at a lexical-ladder rung, with the rung and both raw
    spellings in components (the lexical pass's provenance shape)."""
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
        observed = _target_observed(connection, int(row["target_account_id"]))
        best: tuple[str, str, str, str, str] | None = None
        for field in ("handle", "display_name"):
            observed_value = observed[field]
            if not observed_value:
                continue
            for spelling, kind in _entity_names(connection, entity_id):
                rung = _rung_of(observed_value, spelling)
                if rung is None:
                    continue
                if best is None or RUNGS.index(rung) < RUNGS.index(best[0]):
                    best = (rung, field, observed_value, spelling, kind)
        if best is None:
            continue
        rung, field, observed_value, spelling, kind = best
        evidence_id = _insert_evidence(
            connection,
            evidence_kind="alias_agreement",
            strength="moderate",
            observed_at=timestamp,
            explanation=(
                f"acquired profile metadata ({field} {observed_value!r}) agrees with"
                f" the entity's retained {kind} name {spelling!r} at lexical rung {rung}"
            ),
            components={
                "rung": rung,
                "entity_name": spelling,
                "entity_name_kind": kind,
                "observed_field": field,
                "observed_value": observed_value,
            },
        )
        _attach_and_rescore(connection, candidate_id, evidence_id)
        materialized.append(
            {
                "candidate_id": candidate_id,
                "evidence_kind": "alias_agreement",
                "evidence_id": evidence_id,
                "rung": rung,
                "observed_field": field,
                "observed_value": observed_value,
                "entity_name": spelling,
            }
        )
    return materialized


def materialize_temporal_windows(
    connection: sqlite3.Connection, candidate_ids: list[int]
) -> list[dict[str, Any]]:
    """Temporal-window evidence on handle-reference candidates: the canonical
    handle-resolution classification (temporal / historical / ambiguous /
    unilateral) with its observation window, so the policy's bind rule reads
    the same classification the bind machinery enforces."""
    from media_catalog.projections.handle_resolution import reference_corroboration

    materialized: list[dict[str, Any]] = []
    timestamp = now()
    for candidate_id in candidate_ids:
        row = connection.execute(
            """SELECT target_reference_id
                 FROM attribution_match_candidates
                WHERE attribution_candidate_id = ?
                  AND target_reference_id IS NOT NULL""",
            (candidate_id,),
        ).fetchone()
        if row is None:
            continue
        reference_id = int(row["target_reference_id"])
        corroboration = reference_corroboration(connection, reference_id)
        classification = str(corroboration.get("classification") or "unknown")
        components: dict[str, Any] = {
            "classification": classification,
            "claim_observed_at": corroboration.get("claim_observed_at"),
            "candidate_accounts": [],
        }
        for candidate in corroboration.get("candidates") or []:
            components["candidate_accounts"].append(
                {
                    "account_id": candidate.get("account_id"),
                    "handle": candidate.get("handle"),
                    "first_observed_at": candidate.get("first_observed_at"),
                    "last_observed_at": candidate.get("last_observed_at"),
                    "temporal": candidate.get("temporal"),
                }
            )
        evidence_id = _insert_evidence(
            connection,
            evidence_kind="temporal_window",
            strength="weak",
            observed_at=timestamp,
            explanation=(
                f"canonical handle-resolution classification for the claimed handle:"
                f" {classification}"
            ),
            components=components,
        )
        _attach_and_rescore(connection, candidate_id, evidence_id)
        materialized.append(
            {
                "candidate_id": candidate_id,
                "evidence_kind": "temporal_window",
                "evidence_id": evidence_id,
                "classification": classification,
                "corroborating_accounts": len(components["candidate_accounts"]),
            }
        )
    return materialized


def account_reciprocal_reference(
    connection: sqlite3.Connection, account_id: int, entity_id: int
) -> sqlite3.Row | None:
    """The account's retained external links resolving to one of the
    subject entity's own claimed platform records — the reciprocal
    declaration.  Shared by the evidence materializer and the policy's
    reciprocal rules so the two can never drift.  The account side joins
    through the discovery ledger (``link_observations`` with
    ``subject_account_id``): the profile-acquisition channel's own link
    rows carry ``provider-metadata-v1`` canonicalization and never get
    reference rows, so they cannot resolve.

    SELF-REFERENCE EXCLUSION (the circularity guard for reciprocals): a
    link resolving to the account's OWN identity — its platform's
    reference for its native id or its latest observed handle, or any
    reference already resolved to this account — restates the claim, not
    the artist.  A squatter's profile satisfies it exactly as well as
    the artist's, so it is not corroboration.  Only declarations of the
    artist's OTHER claimed records count (the danbooru artist page, a
    declared pixiv profile, another platform's handle)."""
    account = connection.execute(
        """SELECT a.native_account_id, p.platform_key
             FROM accounts a JOIN platforms p ON p.platform_id = a.platform_id
            WHERE a.account_id = ?""",
        (account_id,),
    ).fetchone()
    if account is None:
        return None
    latest = connection.execute(
        """SELECT handle FROM account_snapshots
            WHERE account_id = ? AND handle IS NOT NULL
            ORDER BY observed_at DESC, account_snapshot_id DESC LIMIT 1""",
        (account_id,),
    ).fetchone()
    self_identifiers = {str(account["native_account_id"]).casefold()}
    if latest is not None and latest["handle"]:
        self_identifiers.add(str(latest["handle"]).casefold())
    placeholders = ",".join("?" for _ in self_identifiers)
    return connection.execute(
        f"""SELECT pr.platform_reference_id, pr.native_identifier, p.platform_key
             FROM link_observations lo
             JOIN external_link_references elr
               ON elr.external_link_id = lo.external_link_id
             JOIN platform_references pr
               ON pr.platform_reference_id = elr.platform_reference_id
             JOIN platforms p ON p.platform_id = pr.platform_id
            WHERE lo.subject_account_id = ?
              AND NOT EXISTS (  -- the account's own identity is not a reciprocal
                    SELECT 1
                      FROM platform_references self_pr
                      JOIN platforms self_p ON self_p.platform_id = self_pr.platform_id
                     WHERE self_pr.platform_reference_id = pr.platform_reference_id
                       AND (self_pr.resolved_account_id IS NOT NULL
                            AND self_pr.resolved_account_id = ?
                            OR (self_p.platform_key = ?
                                AND lower(self_pr.native_identifier) IN ({placeholders})))
              )
              AND EXISTS (
                    SELECT 1
                      FROM link_observations subject_lo
                      JOIN external_link_references subject_elr
                        ON subject_elr.external_link_id = subject_lo.external_link_id
                     WHERE subject_lo.subject_attribution_id = ?
                       AND subject_elr.platform_reference_id = pr.platform_reference_id
              )
            LIMIT 1""",
        (account_id, account_id, str(account["platform_key"]), *self_identifiers, entity_id),
    ).fetchone()


def materialize_reciprocal_links(
    connection: sqlite3.Connection, candidate_ids: list[int]
) -> list[dict[str, Any]]:
    """Reciprocal-declaration evidence on account-targeted candidates: the
    target account's retained external links resolving to the SAME
    platform reference the subject entity's own attribution URL produced
    (the profile links back to the artist).  The join runs through the
    discovery ledger both sides already share: the entity's attribution
    URL was observed as a link observation carrying
    ``subject_attribution_id``, and the account's profile/post links are
    observed as link observations carrying ``subject_account_id``
    (the discovery scan resolves the URLs the profile-acquisition channel
    retains; that channel's own external_links rows carry
    ``provider-metadata-v1`` canonicalization and never get reference
    rows, so the account side must read the discovery ledger, not
    ``account_external_links``)."""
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
        reciprocal = account_reciprocal_reference(connection, account_id, entity_id)
        if reciprocal is None:
            continue
        components = {
            "platform": str(reciprocal["platform_key"]),
            "native_identifier": str(reciprocal["native_identifier"]),
            "platform_reference_id": int(reciprocal["platform_reference_id"]),
        }
        evidence_id = _insert_evidence(
            connection,
            evidence_kind="reciprocal_link",
            strength="strong",
            observed_at=timestamp,
            explanation=(
                f"the target account's retained external links resolve to the subject"
                f" entity's own {components['platform']} record"
            ),
            components=components,
        )
        _attach_and_rescore(connection, candidate_id, evidence_id)
        materialized.append(
            {
                "candidate_id": candidate_id,
                "evidence_kind": "reciprocal_link",
                "evidence_id": evidence_id,
                "platform": components["platform"],
                "native_identifier": components["native_identifier"],
            }
        )
    return materialized


def materialize_all(
    connection: sqlite3.Connection, candidate_ids: list[int]
) -> dict[str, list[dict[str, Any]]]:
    """Materialize every resolution evidence kind over the given candidates."""
    return {
        "alias_agreement": materialize_alias_agreement(connection, candidate_ids),
        "temporal_window": materialize_temporal_windows(connection, candidate_ids),
        "reciprocal_link": materialize_reciprocal_links(connection, candidate_ids),
    }


def insert_resolution_evidence(
    connection: sqlite3.Connection,
    *,
    evidence_kind: str,
    strength: str,
    observed_at: str,
    explanation: str,
    components: dict[str, Any],
) -> int:
    """Public surface for the policy's own evidence materialization (e.g.
    portfolio overlap) — the same deduped insert every materializer uses."""
    return _insert_evidence(
        connection,
        evidence_kind=evidence_kind,
        strength=strength,
        observed_at=observed_at,
        explanation=explanation,
        components=components,
    )


def attach_resolution_evidence(
    connection: sqlite3.Connection, candidate_id: int, evidence_id: int
) -> None:
    """Public surface for the policy's own evidence materialization — the
    same join-and-rescore every materializer uses."""
    _attach_and_rescore(connection, candidate_id, evidence_id)
