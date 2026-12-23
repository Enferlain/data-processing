from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.candidates import CandidateGenerator
from media_catalog.discovery.orchestration import (
    LOOKUP_PROVIDERS,
    DiscoveryOrchestrator,
)
from media_catalog.discovery.posts import PostMatchManager
from media_catalog.discovery.queries import DiscoveryQueries
from media_catalog.discovery.review import MatchReviewService
from media_catalog.discovery.scan import LinkOccurrenceScanner
from media_catalog.discovery.support import digest as _digest
from media_catalog.links import (
    CANONICALIZER_VERSION,
    EXTRACTOR_VERSION,
    RECOGNIZER_VERSION,
    SCORING_VERSION,
    recognize_url,
)
from media_catalog.persistence.support import now as _now
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import LinkOccurrence


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    run_id: int
    status: str
    versions: dict[str, str]
    counts: dict[str, int]

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


class DiscoveryService:
    def __init__(self, database: CatalogDatabase) -> None:
        self.database = database
        self.connection = database.connection
        self.writer = CatalogWriter(database)
        self._scanner = LinkOccurrenceScanner(self.connection)
        self._candidate_generator = CandidateGenerator(self.connection)
        self._queries = DiscoveryQueries(self.connection)
        self._review_service = MatchReviewService(database)
        self._post_matches = PostMatchManager(database)

    def discover(
        self,
        *,
        batch_size: int = 1000,
        max_batches: int | None = None,
        resume_from_run_id: int | None = None,
    ) -> DiscoveryResult:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if max_batches is not None and max_batches <= 0:
            raise ValueError("max_batches must be positive")
        from media_catalog.discovery.scan import SCAN_SOURCES

        now = _now()
        versions = {
            "extractor": EXTRACTOR_VERSION,
            "canonicalizer": CANONICALIZER_VERSION,
            "recognizer": RECOGNIZER_VERSION,
            "scoring": SCORING_VERSION,
        }
        start_source = SCAN_SOURCES[0]
        after_id = 0
        if resume_from_run_id is not None:
            run_row = self.connection.execute(
                """SELECT status, extractor_version, canonicalizer_version,
                          recognizer_version, scoring_version,
                          scanned_count, observed_count, recognized_count,
                          unresolved_count, existing_count, failed_count
                     FROM discovery_runs
                    WHERE discovery_run_id = ?""",
                (resume_from_run_id,),
            ).fetchone()
            if run_row is None:
                raise ValueError(f"discovery run {resume_from_run_id} not found")
            if str(run_row["status"]) != "running":
                raise ValueError(
                    f"discovery run {resume_from_run_id} is {run_row['status']}, not resumable"
                )
            if (
                str(run_row["extractor_version"]) != EXTRACTOR_VERSION
                or str(run_row["canonicalizer_version"]) != CANONICALIZER_VERSION
                or str(run_row["recognizer_version"]) != RECOGNIZER_VERSION
                or str(run_row["scoring_version"]) != SCORING_VERSION
            ):
                raise ValueError(
                    f"discovery run {resume_from_run_id} versions do not match current code"
                )
            cp = self.connection.execute(
                """SELECT source_name, last_source_id, complete
                     FROM discovery_run_checkpoints
                    WHERE discovery_run_id = ?""",
                (resume_from_run_id,),
            ).fetchone()
            if cp is None:
                raise ValueError(f"discovery run {resume_from_run_id} has no checkpoint")
            if int(cp["complete"]) == 1:
                raise ValueError(f"discovery run {resume_from_run_id} checkpoint is complete")
            run_id = int(resume_from_run_id)
            start_source = str(cp["source_name"])
            after_id = int(cp["last_source_id"])
            counts = {
                "scanned": int(run_row["scanned_count"]),
                "observed": int(run_row["observed_count"]),
                "recognized": int(run_row["recognized_count"]),
                "unresolved": int(run_row["unresolved_count"]),
                "existing": int(run_row["existing_count"]),
                "failed": int(run_row["failed_count"]),
            }
        else:
            counts = dict.fromkeys(
                ("scanned", "observed", "recognized", "unresolved", "existing", "failed"), 0
            )
            with self.database.transaction():
                run_id = self.writer.begin_discovery(
                    extractor_version=EXTRACTOR_VERSION,
                    canonicalizer_version=CANONICALIZER_VERSION,
                    recognizer_version=RECOGNIZER_VERSION,
                    scoring_version=SCORING_VERSION,
                    started_at=now,
                )
                self.connection.execute(
                    """INSERT INTO discovery_run_checkpoints (
                           discovery_run_id, source_name, last_source_id, complete, updated_at
                       ) VALUES (?, ?, 0, 0, ?)""",
                    (run_id, start_source, now),
                )

        batches_done = 0
        exhausted = True
        batch_iter = self._iter_batches(
            counts,
            batch_size=batch_size,
            start_source=start_source,
            after_id=after_id,
        )
        while True:
            if max_batches is not None and batches_done >= max_batches:
                exhausted = False
                break
            item = next(batch_iter, None)
            if item is None:
                break
            source_name, last_source_id, batch = item
            batch_now = _now()
            with self.database.transaction():
                for occurrence in batch:
                    counts["scanned"] += 1
                    try:
                        result = recognize_url(occurrence.original_url)
                        digest = _digest(
                            occurrence.subject_kind,
                            occurrence.subject_id,
                            occurrence.account_snapshot_id,
                            occurrence.raw_observation_id,
                            occurrence.source_context,
                            occurrence.json_path or "",
                            occurrence.original_url,
                            occurrence.observed_at,
                        )
                        stored, reference_id = self.writer.store_link_observation(
                            run_id,
                            occurrence,
                            canonical_url=result.canonical.canonical_url,
                            canonicalization_version=CANONICALIZER_VERSION,
                            resolution_state=result.canonical.state,
                            resolution_reason=result.canonical.reason,
                            extractor_version=EXTRACTOR_VERSION,
                            occurrence_digest=digest,
                            original_query=result.canonical.original_query,
                            original_fragment=result.canonical.original_fragment,
                            reference=result.reference,
                        )
                        counts["existing" if stored.outcome == "existing" else "observed"] += 1
                        counts["recognized" if reference_id is not None else "unresolved"] += 1
                        if reference_id is not None:
                            self._generate_candidate(occurrence, stored.id, reference_id, batch_now)
                    except (TypeError, ValueError, json.JSONDecodeError):
                        counts["failed"] += 1
                cp_cur = self.connection.execute(
                    """UPDATE discovery_run_checkpoints
                          SET source_name = ?, last_source_id = ?, updated_at = ?
                        WHERE discovery_run_id = ? AND complete = 0""",
                    (source_name, last_source_id, batch_now, run_id),
                )
                if cp_cur.rowcount != 1:
                    raise ValueError(f"discovery run {run_id} checkpoint was modified concurrently")
                run_cur = self.connection.execute(
                    """UPDATE discovery_runs
                          SET scanned_count = ?, observed_count = ?, recognized_count = ?,
                              unresolved_count = ?, existing_count = ?, failed_count = ?
                        WHERE discovery_run_id = ? AND status = 'running'""",
                    (
                        counts["scanned"],
                        counts["observed"],
                        counts["recognized"],
                        counts["unresolved"],
                        counts["existing"],
                        counts["failed"],
                        run_id,
                    ),
                )
                if run_cur.rowcount != 1:
                    raise ValueError(f"discovery run {run_id} status changed concurrently")
            batches_done += 1

        if not exhausted:
            return DiscoveryResult(run_id, "running", versions, counts)

        with self.database.transaction():
            # A link is garbage only when nothing references it. Metadata sync
            # attaches links through post_external_references and
            # account_external_links without discovery observations, so those
            # attach points must spare a link just like observations do.
            self.connection.execute(
                """DELETE FROM external_link_references
                   WHERE NOT EXISTS (
                       SELECT 1 FROM link_observations lo
                       WHERE lo.external_link_id = external_link_references.external_link_id
                   ) AND NOT EXISTS (
                       SELECT 1 FROM post_external_references per
                       WHERE per.external_link_id = external_link_references.external_link_id
                   ) AND NOT EXISTS (
                       SELECT 1 FROM account_external_links ael
                       WHERE ael.external_link_id = external_link_references.external_link_id
                   )"""
            )
            self.connection.execute(
                """DELETE FROM external_links
                   WHERE NOT EXISTS (
                       SELECT 1 FROM link_observations lo
                       WHERE lo.external_link_id = external_links.external_link_id
                   ) AND NOT EXISTS (
                       SELECT 1 FROM external_link_references elr
                       WHERE elr.external_link_id = external_links.external_link_id
                   ) AND NOT EXISTS (
                       SELECT 1 FROM post_external_references per
                       WHERE per.external_link_id = external_links.external_link_id
                   ) AND NOT EXISTS (
                       SELECT 1 FROM account_external_links ael
                       WHERE ael.external_link_id = external_links.external_link_id
                   )"""
            )
            cp_done = self.connection.execute(
                """UPDATE discovery_run_checkpoints
                      SET complete = 1, updated_at = ?
                    WHERE discovery_run_id = ? AND complete = 0""",
                (_now(), run_id),
            )
            if cp_done.rowcount != 1:
                raise ValueError(f"discovery run {run_id} was already completed concurrently")
            self.writer.finish_discovery(
                run_id, status="complete", finished_at=_now(), counts=counts
            )
        return DiscoveryResult(run_id, "complete", versions, counts)

    def _iter_batches(
        self,
        counts: dict[str, int],
        *,
        batch_size: int,
        start_source: str,
        after_id: int,
    ):
        return self._scanner.iter_batches(
            counts,
            batch_size=batch_size,
            start_source=start_source,
            after_id=after_id,
        )

    def _occurrences(self, counts: dict[str, int]) -> list[LinkOccurrence]:
        return self._scanner.scan(counts)

    def _generate_candidate(
        self, occurrence: LinkOccurrence, observation_id: int, reference_id: int, now: str
    ) -> None:
        self._candidate_generator.generate(
            occurrence,
            observation_id,
            reference_id,
            now,
            extractor_version=EXTRACTOR_VERSION,
            scoring_version=SCORING_VERSION,
        )

    def links(self, **filters: object) -> dict[str, object]:
        return self._queries.links(**filters)

    def candidates(self, *, kind: str | None = None, state: str | None = None) -> dict[str, object]:
        return self._queries.candidates(kind=kind, state=state)

    def candidate(self, match_ref: str) -> dict[str, object]:
        return self._queries.candidate(match_ref)

    def review(
        self,
        match_ref: str,
        decision: str,
        *,
        note: str | None = None,
        expected_generation: int | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, object]:
        return self._review_service.review(
            match_ref,
            decision,
            note=note,
            expected_generation=expected_generation,
            expected_revision=expected_revision,
        )

    def bind_handle_reference(
        self, reference_id: int, account_id: int, *, note: str | None = None
    ) -> dict[str, object]:
        return self._review_service.bind_handle_reference(reference_id, account_id, note=note)

    def release_handle_reference(
        self, reference_id: int, *, note: str | None = None
    ) -> dict[str, object]:
        return self._review_service.release_handle_reference(reference_id, note=note)

    def add_characteristic(
        self,
        match_ref: str,
        characteristic: str,
        *,
        direction: str = "none",
        source_label: str = "manual",
    ) -> None:
        self._post_matches.add_characteristic(
            match_ref,
            characteristic,
            direction=direction,
            source_label=source_label,
        )

    def create_post_candidate(
        self,
        subject_post_id: int,
        target_post_id: int,
        relation: str,
        *,
        explanation: str,
        strength: str = "moderate",
    ) -> str:
        return self._post_matches.create_post_candidate(
            subject_post_id,
            target_post_id,
            relation,
            explanation=explanation,
            strength=strength,
            scoring_version=SCORING_VERSION,
        )


__all__ = [
    "LOOKUP_PROVIDERS",
    "DiscoveryOrchestrator",
]
