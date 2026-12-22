from __future__ import annotations

import json
from typing import Any

from media_catalog.discovery.support import STRENGTH_SCORES, digest, parse_match_ref
from media_catalog.persistence.evidence import attach_and_rescore, insert_evidence_row
from media_catalog.persistence.support import now
from media_catalog.records import validate_relation


class PostMatchManager:
    """Manage manually asserted post characteristics and relationships."""

    def __init__(self, database: Any) -> None:
        self.database = database
        self.connection = database.connection

    def add_characteristic(
        self,
        match_ref: str,
        characteristic: str,
        *,
        direction: str = "none",
        source_label: str = "manual",
    ) -> None:
        kind, candidate_id = parse_match_ref(match_ref)
        if kind != "post":
            raise ValueError("image characteristics apply only to post candidates")
        with self.database.transaction():
            self.connection.execute(
                """INSERT INTO post_candidate_characteristics
                   (post_candidate_id, characteristic, direction, source_label, added_at)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                (candidate_id, characteristic, direction, source_label, now()),
            )

    def create_post_candidate(
        self,
        subject_post_id: int,
        target_post_id: int,
        relation: str,
        *,
        explanation: str,
        strength: str = "moderate",
        scoring_version: str,
    ) -> str:
        validate_relation(relation, candidate_kind="post")
        if subject_post_id == target_post_id:
            raise ValueError("post candidate endpoints must be different")
        if strength not in STRENGTH_SCORES:
            raise ValueError(f"unsupported evidence strength: {strength}")
        if relation == "same_work":
            subject_post_id, target_post_id = sorted((subject_post_id, target_post_id))
        key = digest("post", subject_post_id, relation, "local", target_post_id)
        timestamp = now()
        with self.database.transaction():
            self.connection.execute(
                """INSERT INTO post_match_candidates
                   (candidate_key, subject_post_id, target_post_id, relation_kind,
                    score_version, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(candidate_key) DO NOTHING""",
                (
                    key,
                    subject_post_id,
                    target_post_id,
                    relation,
                    scoring_version,
                    timestamp,
                    timestamp,
                ),
            )
            candidate_id = int(
                self.connection.execute(
                    """SELECT post_candidate_id FROM post_match_candidates
                       WHERE candidate_key = ?""",
                    (key,),
                ).fetchone()[0]
            )
            evidence_digest = digest("manual", key, explanation, strength)
            evidence_id = insert_evidence_row(
                self.connection,
                evidence_digest=evidence_digest,
                evidence_kind="manual_assessment",
                direction="symmetric" if relation == "same_work" else "subject_to_target",
                strength=strength,
                detector="manual",
                detector_version="manual-v1",
                observed_at=timestamp,
                explanation=explanation,
                components_json=json.dumps(
                    {"strength_points": STRENGTH_SCORES[strength]}, sort_keys=True
                ),
            )
            attach_and_rescore(
                self.connection,
                kind="post",
                candidate_id=candidate_id,
                evidence_id=evidence_id,
                observed_at=timestamp,
            )
        return f"post:{candidate_id}"
