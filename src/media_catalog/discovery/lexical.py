"""Offline lexical retrieval over the catalog's artist identifiers (vqv).

One pass, three outputs, existing contracts only:

- **Leads**: the catalog's retained identifier pool — artist-category
  tags, attribution entity names and aliases, and current AND historical
  account handles and display names — probes every registered artist
  identifier index's primary names and aliases through the normalization
  ladder; hits record as ``discovery_artist_leads`` (artist-page URL,
  snapshot revision preserved), never bulk-copied directory entries.
- **Candidates**: lexical agreement between a retained attribution
  entity and another entity or an account identifier produces
  attribution candidates through the EXISTING candidate machinery with
  ``lexical_name`` evidence (weak, rung + raw spellings in components) —
  entity-entity targets use the direct pair; nothing auto-confirms.
- **Measurement**: per rung — pool sizes, key collisions, index hits,
  ambiguity distributions, cross-provider agreement (one key hitting both
  indexes — evidence, not same-provider competition), candidate yield,
  and representative examples.

Artist-record retrieval (fetch a record), attributed-post retrieval (find
posts tagged X), and identity candidate generation stay distinct
operations; the ladder keys are always derived alongside raw spellings.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from media_catalog.discovery.support import (
    digest,
    find_identity_candidate,
    identity_candidate_key,
    now,
)
from media_catalog.lexical import RUNGS, rung_key
from media_catalog.scoring import score_candidate_evidence

SCORING_VERSION_KEY = "lexical-calibrated-v1"

# A key agreeing across more identifiers than this is reported as
# too ambiguous to review pair-wise (the measurement keeps the counts).
MAX_BUCKET = 8

MAX_EXAMPLES = 5

_POOL_SQL = """
    SELECT 'tag' AS kind, t.tag_id AS source_id, t.name AS name,
           p.platform_key AS platform, p.base_url AS base_url,
           COALESCE(GROUP_CONCAT(DISTINCT atl.attribution_entity_id), '') AS linked_entity_ids
      FROM tags t
      JOIN platforms p ON p.platform_id = t.platform_id
      LEFT JOIN attribution_tag_links atl ON atl.tag_id = t.tag_id
     WHERE t.category = 'artist' AND t.name != ''
     GROUP BY t.tag_id
    UNION ALL
    SELECT 'entity_name' AS kind, ae.attribution_entity_id AS source_id,
           n.name AS name, p.platform_key AS platform, p.base_url AS base_url,
           ae.attribution_entity_id AS linked_entity_ids
      FROM attribution_names n
      JOIN attribution_entities ae USING(attribution_entity_id)
      JOIN platforms p USING(platform_id)
     WHERE n.name != ''
    UNION ALL
    SELECT 'account_identifier' AS kind, a.account_id AS source_id,
           s.handle AS name, p.platform_key AS platform, p.base_url AS base_url,
           NULL AS linked_entity_ids
      FROM account_snapshots s JOIN accounts a USING(account_id)
      JOIN platforms p USING(platform_id)
     WHERE s.handle IS NOT NULL AND s.handle != ''
    UNION ALL
    SELECT 'account_identifier' AS kind, a.account_id AS source_id,
           s.display_name AS name, p.platform_key AS platform,
           p.base_url AS base_url, NULL AS linked_entity_ids
      FROM account_snapshots s JOIN accounts a USING(account_id)
      JOIN platforms p USING(platform_id)
     WHERE s.display_name IS NOT NULL AND s.display_name != ''
"""


@dataclass
class PoolItem:
    kind: str
    source_id: int
    name: str
    platform: str
    linked_entity_ids: tuple[int, ...]

    @property
    def entity_id(self) -> int | None:
        """The retained entity this identifier stands for, if any —
        entity names stand for their entity; a linked tag stands for
        EVERY entity its tag links resolve to (the vnq bridge); a tag
        linked to several entities stands for all of them, never an
        arbitrarily picked one (review round 3, finding 6a)."""
        if self.kind == "entity_name":
            return self.source_id
        if self.kind == "tag":
            return self.linked_entity_ids[0] if self.linked_entity_ids else None
        return None

    @property
    def entity_ids(self) -> tuple[int, ...]:
        """Every retained entity this identifier stands for (entity names
        stand for exactly one; tags for all their linked entities)."""
        if self.kind == "entity_name":
            return (self.source_id,)
        if self.kind == "tag":
            return self.linked_entity_ids
        return ()

    @property
    def reference(self) -> str:
        """The stable catalog reference for the originating identifier."""
        if self.kind == "entity_name":
            return f"attribution:{self.source_id}"
        if self.kind == "tag":
            return f"tag:{self.source_id}"
        return f"account:{self.source_id}"


@dataclass
class _RungStats:
    pool_keys: int = 0
    collisions: int = 0
    max_bucket: int = 0
    collision_examples: list[str] = field(default_factory=list)


@dataclass
class LexicalPass:
    """Probe the identifier pool against the artist indexes; record leads
    and lexical candidates; measure every rung."""

    def __init__(
        self,
        database: Any,
        *,
        rungs: tuple[str, ...] = RUNGS,
        max_leads: int | None = 1000,
        max_candidates: int | None = 500,
    ) -> None:
        self.database = database
        self.connection = database.connection
        self.rungs = rungs
        self.max_leads = max_leads
        self.max_candidates = max_candidates

    def run(self) -> dict[str, Any]:
        started = now()
        pool = self._pool()
        report: dict[str, Any] = {
            "started_at": started,
            "rungs": list(self.rungs),
            "pool": {},
            "per_rung": {},
            "indexes": {},
            "cross_provider": {},
            "candidates": {},
            "stopped_reason": None,
        }

        # Per-rung key sets over the pool, with collision measurement.
        keys_by_rung: dict[str, dict[str, list[PoolItem]]] = {rung: {} for rung in self.rungs}
        for item in pool:
            for rung in self.rungs:
                keys_by_rung[rung].setdefault(rung_key(item.name, rung), []).append(item)
        report["pool"] = {
            "names": len({item.name for item in pool}),
            "by_kind": {
                kind: sum(1 for item in pool if item.kind == kind)
                for kind in sorted({item.kind for item in pool})
            },
        }
        for rung, buckets in keys_by_rung.items():
            stats = _RungStats(pool_keys=len(buckets))
            for key, items in buckets.items():
                spellings = {item.name for item in items}
                if len(spellings) > 1:
                    stats.collisions += 1
                    if len(stats.collision_examples) < MAX_EXAMPLES:
                        stats.collision_examples.append(f"{key!r} <- {sorted(spellings)[:3]}")
                stats.max_bucket = max(stats.max_bucket, len(spellings))
            report["per_rung"][rung] = {
                "pool_keys": stats.pool_keys,
                "collisions": stats.collisions,
                "max_bucket": stats.max_bucket,
                "collision_examples": stats.collision_examples,
            }

        # Probe every artist identifier index.
        session_id = self._open_session(started)
        lead_counts = {"inserted": 0, "existing": 0, "skipped": 0}
        lead_totals = {"inserted": 0, "existing": 0, "skipped": 0}
        hit_keys_by_provider: dict[str, set[str]] = {}
        ambiguity_by_provider: dict[str, dict[int, int]] = {}
        examples: list[dict[str, Any]] = []
        stopped: str | None = None
        for target in self._artist_targets():
            provider = target.provider
            index = sqlite3.connect(f"file:{target.path}?mode=ro", uri=True)
            index.row_factory = sqlite3.Row
            try:
                base_url = self._provider_base_url(provider)
                hits: dict[int, dict[str, Any]] = {}
                provider_hit_keys: dict[str, set[int]] = {}
                probed = 0
                for row in index.execute(
                    """SELECT artist_id, name, is_primary, is_active
                         FROM (SELECT artist_id, name, 1 AS is_primary, is_active
                                 FROM artist_entries
                               UNION ALL
                               SELECT artist_id, name, 0 AS is_primary, 1 AS is_active
                                 FROM artist_names)"""
                ):
                    probed += 1
                    name = str(row["name"])
                    artist_id = int(row["artist_id"])
                    name_kind = "primary" if row["is_primary"] else "alias"
                    bucket: list[PoolItem] | None = None
                    matched_rung: str | None = None
                    for rung in self.rungs:
                        rung_bucket = keys_by_rung[rung].get(rung_key(name, rung))
                        if rung_bucket:
                            # Every rung's key counts toward the hit-key and
                            # ambiguity measurements; matching itself uses
                            # only the strongest rung with a bucket.
                            provider_hit_keys.setdefault(rung_key(name, rung), set()).add(artist_id)
                            if bucket is None:
                                bucket = rung_bucket
                                matched_rung = rung
                    if bucket is None or matched_rung is None:
                        continue
                    entry = hits.setdefault(
                        artist_id,
                        {
                            "primary": name if row["is_primary"] else None,
                            "record_is_active": None,
                            "hit_items": [],
                        },
                    )
                    if row["is_primary"]:
                        if entry["primary"] is None:
                            entry["primary"] = name
                        # The artist RECORD's status — never the alias row's
                        # (review round 3, finding 6c): an inactive artist
                        # matched through an alias keeps its status.
                        entry["record_is_active"] = int(row["is_active"])
                    # Every matching pool item at the matched rung is a
                    # supporting match — bucket[0] discarded the rest
                    # (finding 3).
                    for item in bucket:
                        entry["hit_items"].append((item, matched_rung, name, name_kind))
                for artist_id, entry in hits.items():
                    if entry["primary"] is None:
                        row = index.execute(
                            "SELECT name FROM artist_entries WHERE artist_id = ?",
                            (artist_id,),
                        ).fetchone()
                        entry["primary"] = str(row["name"]) if row else ""
                    if entry["record_is_active"] is None:
                        # Only alias rows matched this artist: read the
                        # record's own status rather than trusting the
                        # alias union's forced active flag.
                        row = index.execute(
                            "SELECT is_active FROM artist_entries WHERE artist_id = ?",
                            (artist_id,),
                        ).fetchone()
                        entry["record_is_active"] = int(row["is_active"]) if row else 1
                    others = [
                        str(item["name"])
                        for item in index.execute(
                            """SELECT name FROM artist_names
                                WHERE artist_id = ? AND kind = 'other'""",
                            (artist_id,),
                        )
                    ]
                    if self.max_leads is not None and (lead_counts["inserted"] >= self.max_leads):
                        stopped = "lead limit reached"
                        lead_counts["skipped"] += 1
                        continue
                    if base_url is None:
                        lead_counts["skipped"] += 1
                        continue
                    outcome = self._record_lead(
                        session_id,
                        provider=provider,
                        artist_native_id=str(artist_id),
                        artist_name=entry["primary"],
                        other_names=others,
                        matched_url=f"{base_url}/artists/{artist_id}",
                        is_active=int(entry["record_is_active"]),
                        snapshot_revision=target.snapshot.revision if target.snapshot else "",
                        hit_items=entry["hit_items"],
                    )
                    lead_counts[outcome] += 1
                    if len(examples) < MAX_EXAMPLES and entry["hit_items"]:
                        item, rung, name, _kind = entry["hit_items"][0]
                        examples.append(
                            {
                                "pool_kind": item.kind,
                                "pool_name": item.name,
                                "index_name": name,
                                "rung": rung,
                                "provider": provider,
                                "artist_native_id": str(artist_id),
                            }
                        )
                hit_keys_by_provider[provider] = {
                    key for key in provider_hit_keys if provider_hit_keys[key]
                }
                ambiguity_by_provider[provider] = {}
                for _key, artists in provider_hit_keys.items():
                    count = len(artists)
                    ambiguity_by_provider[provider][count] = (
                        ambiguity_by_provider[provider].get(count, 0) + 1
                    )
                report["indexes"][provider] = {
                    "target": target.name,
                    "snapshot_revision": target.snapshot.revision if target.snapshot else None,
                    "names_probed": probed,
                    "artists_hit": len(hits),
                    "ambiguity_distribution": {
                        str(count): value
                        for count, value in sorted(ambiguity_by_provider[provider].items())
                    },
                    "lead_counts": dict(lead_counts),
                }
                for state, count in lead_counts.items():
                    lead_totals[state] += count
                lead_counts = {"inserted": 0, "existing": 0, "skipped": 0}
            finally:
                index.close()

        # Cross-provider agreement: one pool key hitting BOTH indexes —
        # evidence about the same artist, never same-provider competition.
        providers = sorted(hit_keys_by_provider)
        agreement_keys: set[str] = set()
        for index_a, provider_a in enumerate(providers):
            for provider_b in providers[index_a + 1 :]:
                agreement_keys |= (
                    hit_keys_by_provider[provider_a] & hit_keys_by_provider[provider_b]
                )
        report["cross_provider"] = {
            "agreement_keys": len(agreement_keys),
            "examples": sorted(agreement_keys)[:MAX_EXAMPLES],
        }
        # Candidate generation is a separate budget from the lead cap: it
        # always runs, and its stop reason (if any) joins the report.
        candidate_stop = self._record_candidates(keys_by_rung, report)
        if candidate_stop is not None:
            stopped = f"{stopped}; {candidate_stop}" if stopped else candidate_stop

        self._finish_session(session_id, report, stopped)
        report["leads"] = lead_totals
        report["stopped_reason"] = stopped
        report["finished_at"] = now()
        return report

    # ── pool ──────────────────────────────────────────────────────────

    def _pool(self) -> list[PoolItem]:
        pool: list[PoolItem] = []
        for row in self.connection.execute(_POOL_SQL):
            kind = str(row["kind"])
            linked: tuple[int, ...] = ()
            if kind == "tag":
                raw = str(row["linked_entity_ids"] or "")
                linked = tuple(int(value) for value in raw.split(",") if value.strip().isdigit())
            elif kind == "entity_name":
                value = row["linked_entity_ids"]
                linked = (int(value),) if value is not None else ()
            pool.append(
                PoolItem(
                    kind=kind,
                    source_id=int(row["source_id"]),
                    name=str(row["name"]),
                    platform=str(row["platform"]),
                    linked_entity_ids=linked,
                )
            )
        return pool

    # ── index targets ─────────────────────────────────────────────────

    def _artist_targets(self) -> list[Any]:
        from media_catalog.search_index.projection import registered_targets

        targets = []
        for target in registered_targets(self.connection):
            if target.problem is not None or target.snapshot is None:
                continue
            if "artist_identifier" not in target.snapshot.capabilities:
                continue
            targets.append(target)
        if not targets:
            raise ValueError("no artist identifier indexes are registered")
        return targets

    def _provider_base_url(self, provider: str) -> str | None:
        # The artist-page host for lead matched URLs.  The platforms table
        # seeds some base_urls empty (e621), so the artist-index providers'
        # canonical hosts are mapped explicitly; anything else falls back
        # to the catalog's base_url and, when absent, skips its leads with
        # the reason recorded rather than guessing a host.
        known_hosts = {
            "e621": "https://e621.net",
            "e926": "https://e926.net",
            "danbooru": "https://danbooru.donmai.us",
            "aibooru": "https://aibooru.moe",
        }
        if provider in known_hosts:
            return known_hosts[provider]
        row = self.connection.execute(
            "SELECT base_url FROM platforms WHERE platform_key = ?", (provider,)
        ).fetchone()
        if row is None or not row["base_url"]:
            return None
        return str(row["base_url"]).rstrip("/")

    # ── outputs ───────────────────────────────────────────────────────

    def _open_session(self, started: str) -> int:
        cursor = self.connection.execute(
            """INSERT INTO discovery_sessions (input_kind, status, started_at)
               VALUES ('lexical', 'planning', ?)""",
            (started,),
        )
        session_id = int(cursor.lastrowid)
        self.connection.commit()
        return session_id

    def _finish_session(self, session_id: int, report: dict[str, Any], stopped: str | None) -> None:
        summary = json.dumps(
            {
                "pool": report["pool"],
                "cross_provider": report["cross_provider"],
                "stopped_reason": stopped,
            },
            sort_keys=True,
        )[:1000]
        self.connection.execute(
            """INSERT INTO discovery_steps
                   (discovery_session_id, step_order, source_kind, source, method,
                    status, outcome, result_count, detail)
               VALUES (?, 1, 'catalog', 'lexical', 'lexical_name', 'complete', ?,
                       ?, ?)""",
            (
                session_id,
                "measured" if stopped is None else "partial",
                report["candidates"].get("total", 0),
                summary,
            ),
        )
        self.connection.execute(
            "UPDATE discovery_sessions SET status = 'complete', finished_at = ?"
            " WHERE discovery_session_id = ?",
            (now(), session_id),
        )
        self.connection.commit()

    def _record_lead(
        self,
        session_id: int,
        *,
        provider: str,
        artist_native_id: str,
        artist_name: str,
        other_names: list[str],
        matched_url: str,
        is_active: int,
        snapshot_revision: str,
        hit_items: list[tuple[PoolItem, str, str, str]],
    ) -> str:
        """One lead per (provider, artist, revision) — refresh-repeatable —
        with EVERY distinct supporting match recorded as an origin row:
        the originating pool identifier's kind and stable reference, its
        raw spelling, the matched index name, the matched rung, and
        primary-vs-alias (review round 3, finding 3).  The artist-page URL
        is composed from the index hit, never observed: recorded as
        generated."""
        # Refresh-repeatable idempotence: one live lead row per
        # (provider, artist, snapshot revision).  Re-running the pass adds
        # missing origins, never a duplicate lead.
        existing = self.connection.execute(
            """SELECT discovery_artist_lead_id FROM discovery_artist_leads
                WHERE provider = ? AND artist_native_id = ? AND snapshot_revision = ?""",
            (provider, artist_native_id, snapshot_revision),
        ).fetchone()
        if existing is not None:
            lead_id = int(existing[0])
            outcome = "existing"
        else:
            cursor = self.connection.execute(
                """INSERT INTO discovery_artist_leads
                       (discovery_session_id, provider, artist_native_id, artist_name,
                        other_names, matched_url, matched_url_origin, is_active,
                        snapshot_revision, recorded_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'generated', ?, ?, ?)""",
                (
                    session_id,
                    provider,
                    artist_native_id,
                    artist_name,
                    " ".join(other_names),
                    matched_url,
                    is_active,
                    snapshot_revision,
                    now(),
                ),
            )
            lead_id = int(cursor.lastrowid)
            outcome = "inserted"
        for item, rung, index_name, name_kind in hit_items:
            self.connection.execute(
                """INSERT INTO discovery_artist_lead_origins
                       (discovery_artist_lead_id, origin_kind, origin_reference,
                        origin_raw, matched_index_name, matched_rung, matched_name_kind,
                        recorded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT DO NOTHING""",
                (
                    lead_id,
                    item.kind,
                    item.reference,
                    item.name,
                    index_name,
                    rung,
                    name_kind,
                    now(),
                ),
            )
        return outcome

    def _record_candidates(
        self,
        keys_by_rung: dict[str, dict[str, list[PoolItem]]],
        report: dict[str, Any],
    ) -> str | None:
        """Candidates from lexical agreement: a retained entity's name vs
        another entity (direct pair, bead eiw) or an account identifier —
        through the existing candidate and evidence contracts, weak and
        pending, never confirmed.  A tag linked to several entities stands
        for all of them (finding 6a); the candidate budget gates CREATION
        only — measurement counts the full population either way
        (finding 4)."""
        inserted = {"entity_entity": 0, "entity_account": 0}
        existing = {"entity_entity": 0, "entity_account": 0}
        too_ambiguous = 0
        creation_skipped = 0
        examples: list[dict[str, Any]] = []
        stopped: str | None = None
        seen_pairs: set[tuple[int, str, int]] = set()
        budget_reached = False
        for rung in self.rungs:
            for _key, items in keys_by_rung[rung].items():
                entities: dict[int, PoolItem] = {}
                accounts: dict[int, PoolItem] = {}
                for item in items:
                    for entity_id in item.entity_ids:
                        entities.setdefault(entity_id, item)
                    if item.kind == "account_identifier":
                        accounts.setdefault(item.source_id, item)
                if len(entities) + len(accounts) > MAX_BUCKET:
                    too_ambiguous += 1
                    continue
                for subject_id, subject in entities.items():
                    for target_id, target in entities.items():
                        if target_id <= subject_id:
                            continue
                        pair = (subject_id, "attribution", target_id)
                        if pair in seen_pairs:
                            continue
                        seen_pairs.add(pair)
                        if budget_reached:
                            creation_skipped += 1
                            continue
                        outcome = self._upsert_candidate(
                            subject_id, "attribution", target_id, subject, target, rung
                        )
                        inserted["entity_entity"] += outcome == "inserted"
                        existing["entity_entity"] += outcome == "existing"
                        if outcome == "inserted" and len(examples) < MAX_EXAMPLES:
                            examples.append(
                                {
                                    "pair": f"attribution:{subject_id}↔attribution:{target_id}",
                                    "rung": rung,
                                    "names": [subject.name, target.name],
                                }
                            )
                        if (
                            self.max_candidates is not None
                            and inserted["entity_entity"] + inserted["entity_account"]
                            >= self.max_candidates
                        ):
                            budget_reached = True
                            stopped = "candidate limit reached"
                    for account_id, account in accounts.items():
                        pair = (subject_id, "account", account_id)
                        if pair in seen_pairs:
                            continue
                        seen_pairs.add(pair)
                        if budget_reached:
                            creation_skipped += 1
                            continue
                        outcome = self._upsert_candidate(
                            subject_id, "account", account_id, subject, account, rung
                        )
                        inserted["entity_account"] += outcome == "inserted"
                        existing["entity_account"] += outcome == "existing"
                        if outcome == "inserted" and len(examples) < MAX_EXAMPLES:
                            examples.append(
                                {
                                    "pair": f"attribution:{subject_id}↔account:{account_id}",
                                    "rung": rung,
                                    "names": [subject.name, account.name],
                                }
                            )
                        if (
                            self.max_candidates is not None
                            and inserted["entity_entity"] + inserted["entity_account"]
                            >= self.max_candidates
                        ):
                            budget_reached = True
                            stopped = "candidate limit reached"
        report["candidates"] = {
            "inserted": inserted,
            "existing": existing,
            "total": sum(inserted.values()) + sum(existing.values()),
            "too_ambiguous_keys": too_ambiguous,
            "creation_skipped_by_limit": creation_skipped,
            "examples": examples,
        }
        return stopped

    def _upsert_candidate(
        self,
        subject_id: int,
        target_kind: str,
        target_id: int,
        subject: PoolItem,
        target: PoolItem,
        rung: str,
    ) -> str:
        """Converge on the identity PROPOSITION, never the detector (review
        round 3, finding 1): an existing ``same_identity`` candidate for
        this proposition — either orientation for pairs — receives the
        lexical evidence; only a proposition with no candidate creates a
        row, under the canonical proposition key.  The evidence digest
        keys on the candidate's own key, so attaching to an existing row
        keeps its digest history stable — no duplicate evidence lands
        through convergence."""
        existing_id = find_identity_candidate(self.connection, subject_id, target_kind, target_id)
        if existing_id is not None:
            row = self.connection.execute(
                "SELECT candidate_key FROM attribution_match_candidates"
                " WHERE attribution_candidate_id = ?",
                (existing_id,),
            ).fetchone()
            self._record_evidence(existing_id, str(row["candidate_key"]), subject, target, rung)
            return "existing"
        candidate_key = identity_candidate_key(subject_id, target_kind, target_id)
        target_column = (
            "target_attribution_id" if target_kind == "attribution" else "target_account_id"
        )
        cursor = self.connection.execute(
            f"""INSERT INTO attribution_match_candidates
                (candidate_key, subject_attribution_id, {target_column}, relation_kind,
                 current_state, score_version, created_at, updated_at)
                VALUES (?, ?, ?, 'same_identity', 'pending', ?, ?, ?)""",
            (
                candidate_key,
                subject_id,
                target_id,
                SCORING_VERSION_KEY,
                now(),
                now(),
            ),
        )
        candidate_id = int(cursor.lastrowid)
        self._record_evidence(candidate_id, candidate_key, subject, target, rung)
        return "inserted"

    def _record_evidence(
        self,
        candidate_id: int,
        candidate_key: str,
        subject: PoolItem,
        target: PoolItem,
        rung: str,
    ) -> None:
        evidence_digest = digest("lexical", candidate_key, rung, subject.name, target.name)
        explanation = (
            f"Names agree at the {rung} normalization rung: "
            f"{subject.name!r} ({subject.kind} on {subject.platform}) ↔ "
            f"{target.name!r} ({target.kind} on {target.platform})."
        )[:1000]
        self.connection.execute(
            """INSERT INTO match_evidence
               (evidence_digest, stance, evidence_kind, direction, strength, detector,
                detector_version, observed_at, explanation, components_json)
               VALUES (?, 'supports', 'lexical_name', 'symmetric', 'weak', 'lexical-ladder',
                       'vqv-v1', ?, ?, ?) ON CONFLICT DO NOTHING""",
            (
                evidence_digest,
                now(),
                explanation,
                json.dumps(
                    {
                        "rung": rung,
                        "subject_raw": subject.name,
                        "subject_kind": subject.kind,
                        "target_raw": target.name,
                        "target_kind": target.kind,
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
