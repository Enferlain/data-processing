"""Offline work-graph pass: shared-work portfolio overlap as artist-identity
evidence (jmo, corrected in review round 3).

One pass over the catalog's retained work-identity facts:

- **Derivation**: artist-pair lineages aggregate distinct work-equivalence
  components per platform-pair/tag-pair — N works over one artist pair are
  ONE lineage, never N observations (the kernel rule); mirrors and copied
  tag rows collapse into the components they restate; binding kinds
  (declared hash, reviewed relationship, operator label) stay distinguishable
  so added coverage is measured against the shared-md5 baseline.
- **Candidates**: a lineage whose sides resolve to retained attribution
  entities creates or corroborates ``same_identity`` attribution candidates
  through the existing candidate/evidence/review contracts — convergence is
  on the identity PROPOSITION, never the detector (review round 3, finding
  1).  ``artist_pair_lineage`` evidence names the distinct-work count and
  both raw tag spellings, rung-independent.  Resolution ambiguity blocks
  creation, never corroboration; nothing auto-confirms.
- **Scoping**: side resolution uses two recorded channels — retained tag
  links, and name agreement with entities of the SAME platform as the
  side's tag (finding 2: cross-provider name agreement restates the lexical
  signal and never resolves a side).
- **Queue**: name-disagreement lineages that resolve to no entities surface
  in the report as the alias-evidence queue — the complete eligible total
  with bounded shown examples, never a truncated count posing as one.
- **Measurement**: components, lineages, resolution outcomes, channels, and
  examples accompany every run regardless of creation budgets: limits gate
  creation only, never measurement (finding 4).

Artist identity and work identity stay separate decisions: the pass reads
work-identity facts without writing any, and artist verdicts record only
through candidate review.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from media_catalog.discovery.support import (
    digest,
    find_identity_candidate,
    identity_candidate_key,
    now,
)
from media_catalog.lexical import RUNGS, rung_key
from media_catalog.persistence.support import inserted_id
from media_catalog.scoring import score_candidate_evidence
from media_catalog.work_graph import Lineage, aggregate_lineages

SCORING_VERSION_KEY = "work-graph-calibrated-v2"

# Bounded display list per report entry; totals stay complete.
MAX_EXAMPLES = 5

TAG_LINKS_CHANNEL = "tag_links"
NAMES_CHANNEL = "names"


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
                "cross_platform_components": aggregation.cross_platform_components,
                "artist_tagged_components": aggregation.artist_tagged_components,
                "component_binding_kinds": aggregation.binding_kinds,
            }
        }
        agreement_counts = {**dict.fromkeys(RUNGS, 0), "none": 0}
        resolution = {
            "both_sides": 0,
            "one_side": 0,
            "neither": 0,
            "ambiguous_blocked_pairs": 0,
            "creation_skipped_by_limit": 0,
        }
        channel_counts: dict[str, int] = {}
        created = corroborated = 0
        alias_queue: list[dict[str, Any]] = []
        examples: list[dict[str, Any]] = []
        stopped: str | None = None

        tag_links = self._tag_links()
        name_index = self._name_index()

        for lineage in lineages:
            agreement = lineage.name_agreement()
            agreement_counts[agreement if agreement else "none"] += 1
            entities_a, channels_a = self._resolve_side(
                lineage.tag_ids_a, lineage.tag_a, lineage.platform_a, tag_links, name_index
            )
            entities_b, channels_b = self._resolve_side(
                lineage.tag_ids_b, lineage.tag_b, lineage.platform_b, tag_links, name_index
            )
            for channels in (channels_a, channels_b):
                key = "|".join(channels) if channels else "none"
                channel_counts[key] = channel_counts.get(key, 0) + 1
            if not entities_a and not entities_b:
                resolution["neither"] += 1
            elif not entities_a or not entities_b:
                resolution["one_side"] += 1
            else:
                resolution["both_sides"] += 1
            if not (entities_a and entities_b):
                # Name-disagreement pair reaching no retained entity: the
                # alias-evidence queue (report-only, never a verified
                # alias).  The queue always counts; display is bounded.
                if agreement is None:
                    alias_queue.append(self._alias_entry(lineage))
                continue
            unordered = {
                (x, y) if x < y else (y, x) for x in entities_a for y in entities_b if x != y
            }
            if not unordered:
                continue
            unique = len(entities_a) == 1 and len(entities_b) == 1
            for x, y in sorted(unordered):
                candidate_id = find_identity_candidate(self.connection, x, "attribution", y)
                if candidate_id is not None:
                    self._attach(candidate_id, x, y, lineage, agreement, channels_a, channels_b)
                    corroborated += 1
                    continue
                if not unique:
                    # Ambiguous resolution never invents a pair from a
                    # cross-product of entity sets.
                    resolution["ambiguous_blocked_pairs"] += 1
                    continue
                if self.max_candidates is not None and created >= self.max_candidates:
                    # Creation is budgeted; measurement is not: the loop
                    # keeps counting the full population.
                    resolution["creation_skipped_by_limit"] += 1
                    if stopped is None:
                        stopped = "candidate limit reached"
                    continue
                candidate_id = self._create_candidate(x, y)
                self._attach(candidate_id, x, y, lineage, agreement, channels_a, channels_b)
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

        report["lineages"] = {
            "total": len(lineages),
            "multi_work": sum(1 for item in lineages if item.distinct_works > 1),
            "single_work": sum(1 for item in lineages if item.distinct_works == 1),
            "multi_pair_works": sum(item.multi_pair_works for item in lineages),
        }
        report["name_agreement"] = agreement_counts
        report["resolution"] = {**resolution, "side_channels": channel_counts}
        report["candidates"] = {
            "created": created,
            "corroborated": corroborated,
            "corroborated_total": corroborated + created,
        }
        report["alias_queue"] = {
            "total": len(alias_queue),
            "shown": alias_queue[:MAX_EXAMPLES],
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

    def _name_index(self) -> dict[tuple[str, str, str], set[int]]:
        """Entity-name rung index keyed by (platform, rung, key): same-
        platform name agreement only.  Cross-provider name agreement is
        lexical evidence, never side resolution."""
        index: dict[tuple[str, str, str], set[int]] = {}
        for entity_id, platform, name in self.connection.execute(
            """SELECT e.attribution_entity_id, p.platform_key, n.name
                 FROM attribution_names n
                 JOIN attribution_entities e USING(attribution_entity_id)
                 JOIN platforms p USING(platform_id)"""
        ):
            for rung in RUNGS:
                key = (str(platform), rung, rung_key(str(name), rung))
                index.setdefault(key, set()).add(int(entity_id))
        return index

    def _resolve_side(
        self,
        tag_ids: frozenset[int],
        tag_name: str,
        platform: str,
        tag_links: dict[int, set[int]],
        name_index: dict[tuple[str, str, str], set[int]],
    ) -> tuple[set[int], list[str]]:
        """Entities reachable from one lineage side, with the channels that
        reached them: retained tag links (authoritative) and same-platform
        name agreement (weaker, recorded as such).  Set-valued by design:
        collisions surface as ambiguity, which blocks creation but never
        corroboration."""
        entities: set[int] = set()
        channels: list[str] = []
        linked: set[int] = set()
        for tag_id in tag_ids:
            linked |= tag_links.get(tag_id, set())
        if linked:
            entities |= linked
            channels.append(TAG_LINKS_CHANNEL)
        named: set[int] = set()
        for rung in RUNGS:
            named |= name_index.get((platform, rung, rung_key(tag_name, rung)), set())
        if named:
            entities |= named
            channels.append(NAMES_CHANNEL)
        return entities, channels

    def _alias_entry(self, lineage: Lineage) -> dict[str, Any]:
        return {
            "lineage": lineage.key,
            "distinct_works": lineage.distinct_works,
            "post_pairs": lineage.post_pairs,
        }

    # -- candidate attach-or-create --------------------------------------

    def _create_candidate(self, x: int, y: int) -> int:
        candidate_key = identity_candidate_key(x, "attribution", y)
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
        channels_a: list[str],
        channels_b: list[str],
    ) -> None:
        """One evidence row per candidate, lineage, and portfolio state: N
        works are one lineage row naming N, never N rows (the kernel rule
        inside the evidence ledger).  The digest keys on the component set
        the lineage was derived from, so a growing portfolio records a new
        observation of the same lineage while scoring de-duplicates by
        per-kind max."""
        evidence_digest = digest(
            "work-graph", lineage.key, min(x, y), max(x, y), sorted(lineage.works)
        )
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
                       'jmo-v2', ?, ?, ?) ON CONFLICT DO NOTHING""",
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
                        "work_bindings": sorted(lineage.bindings),
                        "side_channels": {
                            "a": channels_a,
                            "b": channels_b,
                        },
                        "example_work_keys": sorted(lineage.works)[:MAX_EXAMPLES],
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
