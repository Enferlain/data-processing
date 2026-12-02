"""Offline work-graph pass: shared-work portfolio overlap as artist-identity
evidence (jmo).

One pass over the catalog's retained work-identity facts:

- **Derivation**: artist-pair lineages aggregate distinct shared works per
  platform-pair/tag-pair — N works over one artist pair are ONE lineage,
  never N observations (the kernel rule); mirrors and copied tag rows
  collapse into the works they restate.
- **Candidates**: a lineage whose sides resolve to retained attribution
  entities creates or corroborates ``same_identity`` attribution candidates
  through the existing candidate/evidence/review contracts —
  ``artist_pair_lineage`` evidence naming the distinct-work count and both
  raw tag spellings, rung-independent.  Resolution ambiguity blocks
  creation, never corroboration; nothing auto-confirms.
- **Queue**: name-disagreement lineages that resolve to no entities surface
  in the report as the alias-evidence queue — evidence for reviewed
  name-inferred links, never verified aliases.
- **Measurement**: pairs, lineages, resolution outcomes, name-agreement
  distribution, and examples accompany every run, reproducible from
  retained data alone.

Artist identity and work identity stay separate decisions: the pass reads
work-identity facts without writing any, and artist verdicts record only
through candidate review.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from media_catalog.discovery.support import digest, now
from media_catalog.lexical import RUNGS, rung_key
from media_catalog.persistence.support import inserted_id
from media_catalog.scoring import score_candidate_evidence
from media_catalog.work_graph import Lineage, aggregate_lineages

SCORING_VERSION_KEY = "work-graph-calibrated-v1"

# Bounded display list per report entry; lineages carry the full set.
MAX_EXAMPLES = 5


@dataclass
class WorkGraphPass:
    """Derive lineages; corroborate or create artist-identity candidates."""

    def __init__(self, database: Any, *, max_candidates: int | None = 500) -> None:
        self.database = database
        self.connection = database.connection
        self.max_candidates = max_candidates

    def run(self) -> dict[str, Any]:
        aggregation = aggregate_lineages(self.connection)
        lineages = aggregation.lineages
        report: dict[str, Any] = {
            "pairs": {
                "cross_platform_pairs": aggregation.cross_platform_pairs,
                "artist_tagged_pairs": aggregation.artist_tagged_pairs,
            }
        }
        agreement_counts = {**dict.fromkeys(RUNGS, 0), "none": 0}
        resolution = {
            "both_sides": 0,
            "one_side": 0,
            "neither": 0,
            "ambiguous_blocked_pairs": 0,
        }
        created = corroborated = 0
        alias_queue: list[dict[str, Any]] = []
        examples: list[dict[str, Any]] = []
        stopped: str | None = None

        tag_links = self._tag_links()
        name_index = self._name_index()

        for lineage in lineages:
            agreement = lineage.name_agreement()
            agreement_counts[agreement if agreement else "none"] += 1
            entities_a = self._resolve_side(lineage.tag_ids_a, lineage.tag_a, tag_links, name_index)
            entities_b = self._resolve_side(lineage.tag_ids_b, lineage.tag_b, tag_links, name_index)
            if not entities_a and not entities_b:
                resolution["neither"] += 1
            elif not entities_a or not entities_b:
                resolution["one_side"] += 1
            else:
                resolution["both_sides"] += 1
            if not (entities_a and entities_b):
                # Name-disagreement pair reaching no retained entity: the
                # alias-evidence queue (report-only, never a verified
                # alias).
                if agreement is None and len(alias_queue) < MAX_EXAMPLES * 4:
                    alias_queue.append(self._alias_entry(lineage))
                continue
            unordered = {
                (x, y) if x < y else (y, x) for x in entities_a for y in entities_b if x != y
            }
            if not unordered:
                continue
            unique = len(entities_a) == 1 and len(entities_b) == 1
            for x, y in sorted(unordered):
                candidate_id = self._pair_candidate(x, y)
                if candidate_id is not None:
                    self._attach(candidate_id, x, y, lineage, agreement)
                    corroborated += 1
                    continue
                if not unique:
                    # Ambiguous resolution never invents a pair from a
                    # cross-product of entity sets.
                    resolution["ambiguous_blocked_pairs"] += 1
                    continue
                if self.max_candidates is not None and created >= self.max_candidates:
                    stopped = "candidate limit reached"
                    break
                candidate_id = self._create_candidate(x, y)
                self._attach(candidate_id, x, y, lineage, agreement)
                created += 1
                if len(examples) < MAX_EXAMPLES:
                    examples.append(
                        {
                            "pair": f"attribution:{x}↔attribution:{y}",
                            "lineage": lineage.key,
                            "distinct_works": lineage.distinct_works,
                            "name_agreement": agreement,
                        }
                    )
            if stopped is not None:
                break

        report["lineages"] = {
            "total": len(lineages),
            "multi_work": sum(1 for item in lineages if item.distinct_works > 1),
            "single_work": sum(1 for item in lineages if item.distinct_works == 1),
            "multi_pair_works": sum(item.multi_pair_works for item in lineages),
        }
        report["name_agreement"] = agreement_counts
        report["resolution"] = resolution
        report["candidates"] = {
            "created": created,
            "corroborated": corroborated,
            "corroborated_total": corroborated + created,
        }
        report["alias_queue"] = {
            "reported": len(alias_queue),
            "examples": alias_queue[:MAX_EXAMPLES],
        }
        report["examples"] = examples
        report["stopped_reason"] = stopped
        self.connection.commit()
        return report

    # -- resolution -----------------------------------------------------

    def _tag_links(self) -> dict[int, set[int]]:
        links: dict[int, set[int]] = {}
        for tag_id, entity_id in self.connection.execute(
            "SELECT tag_id, attribution_entity_id FROM attribution_tag_links"
        ):
            links.setdefault(int(tag_id), set()).add(int(entity_id))
        return links

    def _name_index(self) -> dict[tuple[str, str], set[int]]:
        """Entity-name rung index: (rung, key) -> entities carrying the name."""
        index: dict[tuple[str, str], set[int]] = {}
        for entity_id, name in self.connection.execute(
            "SELECT attribution_entity_id, name FROM attribution_names"
        ):
            for rung in RUNGS:
                key = (rung, rung_key(str(name), rung))
                index.setdefault(key, set()).add(int(entity_id))
        return index

    def _resolve_side(
        self,
        tag_ids: frozenset[int],
        tag_name: str,
        tag_links: dict[int, set[int]],
        name_index: dict[tuple[str, str], set[int]],
    ) -> set[int]:
        """Entities reachable from one lineage side: tag links plus entity
        names agreeing with the tag name at any rung.  Set-valued by design:
        collisions surface as ambiguity, which blocks creation but never
        corroboration."""
        entities: set[int] = set()
        for tag_id in tag_ids:
            entities |= tag_links.get(tag_id, set())
        for rung in RUNGS:
            entities |= name_index.get((rung, rung_key(tag_name, rung)), set())
        return entities

    def _alias_entry(self, lineage: Lineage) -> dict[str, Any]:
        return {
            "lineage": lineage.key,
            "distinct_works": lineage.distinct_works,
            "post_pairs": lineage.post_pairs,
        }

    # -- candidate attach-or-create --------------------------------------

    def _pair_candidate(self, x: int, y: int) -> int | None:
        row = self.connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE relation_kind = 'same_identity'
                  AND ((subject_attribution_id = ? AND target_attribution_id = ?)
                    OR (subject_attribution_id = ? AND target_attribution_id = ?))""",
            (x, y, y, x),
        ).fetchone()
        return int(row[0]) if row is not None else None

    def _create_candidate(self, x: int, y: int) -> int:
        candidate_key = digest("work-graph", x, y)
        cursor = self.connection.execute(
            """INSERT INTO attribution_match_candidates
                   (candidate_key, subject_attribution_id, target_attribution_id,
                    relation_kind, current_state, score_version, created_at, updated_at)
               VALUES (?, ?, ?, 'same_identity', 'pending', ?, ?, ?)""",
            (candidate_key, x, y, SCORING_VERSION_KEY, now(), now()),
        )
        return inserted_id(cursor)

    def _attach(
        self,
        candidate_id: int,
        x: int,
        y: int,
        lineage: Lineage,
        agreement: str | None,
    ) -> None:
        """One evidence row per candidate, lineage, and portfolio state: N
        works are one lineage row naming N, never N rows (the kernel rule
        inside the evidence ledger).  The digest keys on the byte-identity
        facts observed, so a growing portfolio records a new observation of
        the same lineage while scoring de-duplicates by per-kind max."""
        evidence_digest = digest("work-graph", lineage.key, min(x, y), max(x, y), lineage.md5s)
        strength = "weak" if lineage.distinct_works == 1 else "moderate"
        explanation = (
            f"Artist pair {lineage.tag_a!r} ({lineage.platform_a}) and "
            f"{lineage.tag_b!r} ({lineage.platform_b}) co-attributed across "
            f"{lineage.distinct_works} distinct shared work"
            f"{'s' if lineage.distinct_works != 1 else ''}"
            + (
                f"; names agree at the {agreement} rung."
                if agreement
                else "; names disagree at every rung."
            )
        )[:1000]
        self.connection.execute(
            """INSERT INTO match_evidence
               (evidence_digest, stance, evidence_kind, direction, strength, detector,
                detector_version, observed_at, explanation, components_json)
               VALUES (?, 'supports', 'artist_pair_lineage', 'symmetric', ?, 'work-graph',
                       'jmo-v1', ?, ?, ?) ON CONFLICT DO NOTHING""",
            (
                evidence_digest,
                strength,
                now(),
                explanation,
                json.dumps(
                    {
                        "platform_a": lineage.platform_a,
                        "tag_a": lineage.tag_a,
                        "platform_b": lineage.platform_b,
                        "tag_b": lineage.tag_b,
                        "distinct_works": lineage.distinct_works,
                        "post_pairs": lineage.post_pairs,
                        "multi_pair_works": lineage.multi_pair_works,
                        "name_agreement": agreement,
                        "example_md5s": list(lineage.md5s[:MAX_EXAMPLES]),
                    },
                    sort_keys=True,
                ),
            ),
        )
        evidence_id = int(
            self.connection.execute(
                "SELECT evidence_id FROM match_evidence WHERE evidence_digest = ?",
                (evidence_digest,),
            ).fetchone()[0]
        )
        self.connection.execute(
            """INSERT INTO attribution_candidate_evidence
                   (attribution_candidate_id, evidence_id) VALUES (?, ?)
               ON CONFLICT DO NOTHING""",
            (candidate_id, evidence_id),
        )
        score, components, generation = score_candidate_evidence(
            self.connection,
            "attribution_candidate_evidence",
            "attribution_candidate_id",
            candidate_id,
        )
        self.connection.execute(
            """UPDATE attribution_match_candidates
                  SET score = ?, score_components_json = ?, evidence_generation = ?,
                      updated_at = ?
                WHERE attribution_candidate_id = ?""",
            (score, components, generation, now(), candidate_id),
        )
