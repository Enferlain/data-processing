"""Shared evidence-ledger write mechanics for match candidates.

Every candidate generator ends with the same five-step tail once its
evidence digest is composed: insert the ``match_evidence`` row (idempotent
on the digest), resolve the evidence id, join it to the candidate's
evidence table, rescore the candidate through the shared scorer, and
persist the score on the candidate row.

Digests are ALWAYS passed in already composed.  Each detector's digest
format is format-locked (bumping it re-materializes rows as duplicates),
so this module never computes or rewrites a digest; it also never
re-serializes components — callers pass the exact ``components_json``
string they digest over.
"""

from __future__ import annotations

import sqlite3

from media_catalog.scoring import score_candidate_evidence


def insert_evidence_row(
    connection: sqlite3.Connection,
    *,
    evidence_digest: str,
    evidence_kind: str,
    direction: str,
    strength: str,
    detector: str,
    detector_version: str,
    observed_at: str,
    explanation: str,
    components_json: str,
    link_observation_id: int | None = None,
    platform_reference_id: int | None = None,
) -> int:
    """Insert one ``match_evidence`` row idempotently; return its id.

    The stance is always ``supports`` — every current writer asserts
    evidence for a proposition, never against one.
    """
    connection.execute(
        """INSERT INTO match_evidence (
               evidence_digest, stance, evidence_kind, direction, strength, detector,
               detector_version, link_observation_id, platform_reference_id, observed_at,
               explanation, components_json
           ) VALUES (?, 'supports', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(evidence_digest) DO NOTHING""",
        (
            evidence_digest,
            evidence_kind,
            direction,
            strength,
            detector,
            detector_version,
            link_observation_id,
            platform_reference_id,
            observed_at,
            explanation,
            components_json,
        ),
    )
    row = connection.execute(
        "SELECT evidence_id FROM match_evidence WHERE evidence_digest = ?",
        (evidence_digest,),
    ).fetchone()
    if row is None:  # pragma: no cover - the insert above guarantees the row
        raise RuntimeError("failed to store evidence")
    return int(row[0])


def attach_and_rescore(
    connection: sqlite3.Connection,
    *,
    kind: str,
    candidate_id: int,
    evidence_id: int,
    observed_at: str,
) -> None:
    """Join one evidence row to a candidate and persist its rescored state.

    ``kind`` is the candidate family (``attribution`` or ``post``); the
    join table is ``{kind}_candidate_evidence`` and the candidate table
    is ``{kind}_match_candidates``.
    """
    join_table = f"{kind}_candidate_evidence"
    id_column = f"{kind}_candidate_id"
    connection.execute(
        f"""INSERT INTO {join_table} ({id_column}, evidence_id)
            VALUES (?, ?) ON CONFLICT DO NOTHING""",
        (candidate_id, evidence_id),
    )
    score, components, generation = score_candidate_evidence(
        connection, join_table, id_column, candidate_id
    )
    connection.execute(
        f"""UPDATE {kind}_match_candidates
                SET score = ?, score_components_json = ?, evidence_generation = ?,
                    updated_at = ?
              WHERE {id_column} = ?""",
        (score, components, generation, observed_at, candidate_id),
    )
