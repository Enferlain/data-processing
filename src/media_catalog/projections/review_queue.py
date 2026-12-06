"""The artist identity review-queue projection (change
``add-artist-identity-review``).

Report-only: groups the pending attribution candidates into underlying
propositions — one subject attribution entity related to one target (a
resolved account, a resolved attribution entity, or an unresolved platform
reference) — groups propositions by artist (keyed on the confirmed identity
when the subject is a member), classifies each proposition's evidence by
claim source and independence, flags conflicts (same-platform competition,
cross-platform bridge, confirmed-identity merge) and handle temporal
uncertainty, and orders a representative review sequence.

Nothing here records decisions, confirms candidates, binds references, or
mutates any candidate, review, or identity state.  The CLI queue command and
the browser review interface consume this one projection.
"""

from __future__ import annotations

import sqlite3
from typing import Any

_ARTIST_ROLES = ("artist", "author")
_REPRESENTATIVE_POSTS = 4
_SHARED_WORKS = 4

#: ``link_observations.source_context`` values mapped to claim-source kinds.
_DIRECTORY_CONTEXTS = frozenset({"attribution.url"})
_ACCOUNT_CONTEXTS = frozenset({"account.bio", "account.website", "account.profile"})

#: State filter values the queue accepts (the candidate review states).
_QUEUE_STATES = frozenset({"pending", "confirmed", "rejected"})


def build_review_queue(connection: sqlite3.Connection, *, state: str = "pending") -> dict[str, Any]:
    """Build the artist identity review queue from candidate state.

    One bounded pass over the candidates in ``state`` (default pending):
    proposition grouping, artist/identity grouping, evidence classification,
    conflict and temporal flags, representative artwork posts, and the
    review ordering — read-only.
    """
    if state not in _QUEUE_STATES:
        raise ValueError(f"unsupported review state: {state}")
    rows = connection.execute(
        """SELECT c.attribution_candidate_id, c.subject_attribution_id,
                  c.target_attribution_id, c.target_account_id,
                  c.target_reference_id, c.score,
                  c.evidence_generation, c.review_revision
             FROM attribution_match_candidates c
            WHERE c.current_state = ?
            ORDER BY c.attribution_candidate_id""",
        (state,),
    ).fetchall()

    proposition_rows: dict[tuple[int, int | None, int | None, int | None], list[dict]] = {}
    for row in rows:
        # The proposition is the subject related to ONE target.  The
        # strongest target anchor wins: a resolved account or entity is the
        # target; the reference is provenance detail (several claimed URLs
        # resolving to one account consolidate).  Only an unresolved
        # reference is itself the target.
        target_account_id = row["target_account_id"]
        target_entity_id = row["target_attribution_id"]
        key = (
            int(row["subject_attribution_id"]),
            target_entity_id,
            target_account_id,
            row["target_reference_id"]
            if target_account_id is None and target_entity_id is None
            else None,
        )
        proposition_rows.setdefault(key, []).append(
            {
                "match_ref": f"attribution:{int(row['attribution_candidate_id'])}",
                "candidate_id": int(row["attribution_candidate_id"]),
                "score": int(row["score"]),
                "evidence_generation": int(row["evidence_generation"]),
                "review_revision": int(row["review_revision"]),
            }
        )

    entity_index = _EntityIndex(connection)
    corroborator = _HandleCorroboration(connection)
    propositions: list[dict[str, Any]] = []
    for key, candidates in proposition_rows.items():
        propositions.append(
            _build_proposition(connection, entity_index, corroborator, key, candidates)
        )

    _flag_competition_and_bridges(propositions)

    propositions.sort(key=_ordering_key)
    artists = _artist_groups(propositions)

    flagged = sum(1 for p in propositions if p["flags"])
    return {
        "state": state,
        "totals": {
            "candidates": len(rows),
            "propositions": len(propositions),
            "artists": len(artists),
            "flagged": flagged,
            "by_flag": {
                "merge_conflict": sum(1 for p in propositions if p["flags"]["merge_conflict"]),
                "same_platform_competition": sum(
                    1 for p in propositions if p["flags"]["same_platform_competition"]
                ),
                "cross_platform_bridge": sum(
                    1 for p in propositions if p["flags"]["cross_platform_bridge"]
                ),
                "temporal_uncertainty": sum(
                    1 for p in propositions if p["flags"]["temporal_uncertainty"]
                ),
            },
        },
        "artists": artists,
        "propositions": propositions,
    }


class _EntityIndex:
    """Bounded lookups over attribution entities, their names, and identity
    membership, loaded once per queue build."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self._primary_names: dict[int, str] = {}
        self._aliases: dict[int, list[str]] = {}
        for row in connection.execute(
            """SELECT n.attribution_entity_id, n.name, n.name_kind
                 FROM attribution_names n
                WHERE n.name_kind IN ('primary', 'alias')
                ORDER BY n.attribution_name_id"""
        ):
            entity = int(row["attribution_entity_id"])
            name = str(row["name"])
            if row["name_kind"] == "primary":
                self._primary_names.setdefault(entity, name)
            else:
                aliases = self._aliases.setdefault(entity, [])
                # Provider re-fetches retain the same alias row twice; the
                # review surfaces show each name once (order preserved).
                if name.casefold() not in {a.casefold() for a in aliases}:
                    aliases.append(name)
        self._platforms: dict[int, str] = {
            int(row["attribution_entity_id"]): str(row["platform_key"])
            for row in connection.execute(
                """SELECT ae.attribution_entity_id, p.platform_key
                     FROM attribution_entities ae JOIN platforms p USING(platform_id)"""
            )
        }
        self._identities: dict[int, set[int]] = {}
        for row in connection.execute(
            "SELECT attribution_entity_id, identity_id FROM identity_attribution_entities"
        ):
            self._identities.setdefault(int(row["attribution_entity_id"]), set()).add(
                int(row["identity_id"])
            )

    def primary_name(self, entity_id: int | None) -> str | None:
        if entity_id is None:
            return None
        return self._primary_names.get(int(entity_id))

    def aliases(self, entity_id: int | None) -> list[str]:
        if entity_id is None:
            return []
        return list(self._aliases.get(int(entity_id), ()))

    def names(self, entity_id: int | None) -> list[str]:
        primary = self.primary_name(entity_id)
        aliases = self.aliases(entity_id)
        return ([primary] if primary else []) + aliases

    def platform(self, entity_id: int | None) -> str | None:
        if entity_id is None:
            return None
        return self._platforms.get(int(entity_id))

    def identities(self, entity_id: int | None) -> set[int]:
        if entity_id is None:
            return set()
        return set(self._identities.get(int(entity_id), ()))

    def label(self, entity_id: int | None) -> str:
        name = self.primary_name(entity_id)
        platform = self.platform(entity_id)
        if name and platform:
            return f"{name}@{platform}"
        return f"entity:{entity_id}"


class _HandleCorroboration:
    """Temporal corroboration for the queue's claimed handles only
    (design D6): the first platform observation of each handle against the
    claim's observation time — temporal, historical, or unilateral."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self._cache: dict[int, dict[str, Any]] = {}

    def for_reference(self, platform_reference_id: int) -> dict[str, Any]:
        cached = self._cache.get(int(platform_reference_id))
        if cached is not None:
            return cached
        reference = self.connection.execute(
            """SELECT pr.platform_id, pr.native_identifier, p.platform_key,
                      pr.identifier_kind
                 FROM platform_references pr JOIN platforms p USING(platform_id)
                WHERE pr.platform_reference_id = ?""",
            (platform_reference_id,),
        ).fetchone()
        if reference is None:
            result = {
                "classification": "unknown",
                "first_observed_at": None,
                "claim_observed_at": None,
                "corroborating_account_id": None,
                "identifier_kind": None,
            }
        else:
            first_snapshot = self.connection.execute(
                """SELECT s.account_id, s.observed_at
                     FROM account_snapshots s
                     JOIN accounts a USING(account_id)
                    WHERE a.platform_id = ?
                      AND s.handle IS NOT NULL
                      AND lower(s.handle) = lower(?)
                    ORDER BY s.observed_at ASC, s.account_snapshot_id ASC
                    LIMIT 1""",
                (int(reference["platform_id"]), str(reference["native_identifier"])),
            ).fetchone()
            first = first_snapshot["observed_at"] if first_snapshot is not None else None
            claim = self.connection.execute(
                """SELECT MIN(lo.observed_at)
                     FROM link_observations lo
                     JOIN external_link_references elr
                       ON elr.external_link_id = lo.external_link_id
                    WHERE elr.platform_reference_id = ?""",
                (platform_reference_id,),
            ).fetchone()[0]
            result = {
                "claimed_handle": str(reference["native_identifier"]),
                "platform": str(reference["platform_key"]),
                "identifier_kind": str(reference["identifier_kind"]),
                "first_observed_at": first,
                "claim_observed_at": claim,
                "corroborating_account_id": (
                    int(first_snapshot["account_id"]) if first_snapshot is not None else None
                ),
                "classification": _classify_corroboration(first, claim),
            }
        self._cache[int(platform_reference_id)] = result
        return result


def _classify_corroboration(first_observed: str | None, claim_observed: str | None) -> str:
    """Temporal (held at claim time), historical (acquired after), or
    unilateral (no account shows the handle); unorderable when either
    timestamp is missing."""
    if first_observed is None:
        return "unilateral"
    if claim_observed is None or first_observed > claim_observed:
        return "historical"
    return "temporal"


def _confirmable(target: dict[str, Any]) -> bool:
    """Whether the reviewed confirm decision can land on a proposition of
    this target shape under the existing candidate review contracts:
    entity and account targets anchor a stable identity member directly,
    and a stable-id reference is materialized into its account at confirm
    time.  A bare HANDLE reference is not confirmable — identity membership
    requires a stable account id, and binding a handle to one is the
    separate reviewed handle-bind decision (after which a link re-scan
    upgrades the candidate to its account target)."""
    if target.get("kind") in {"account", "entity"}:
        return True
    return target.get("identifier_kind") == "stable_id"


def _build_proposition(
    connection: sqlite3.Connection,
    entity_index: _EntityIndex,
    corroborator: _HandleCorroboration,
    key: tuple[int, int | None, int | None, int | None],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    subject_id, target_entity_id, target_account_id, target_reference_id = key
    evidence = _proposition_evidence(connection, candidates)
    claim_sources = {row["claim_source"] for row in evidence if row["claim_source"]}
    independent_directions = len(claim_sources & {"directory_claim", "account_self_claim"})
    evidence_kinds = sorted({row["evidence_kind"] for row in evidence})

    target = _target_presentation(
        connection,
        entity_index,
        corroborator,
        target_entity_id,
        target_account_id,
        target_reference_id,
    )
    subject_accounts = _subject_accounts(connection, entity_index, subject_id)
    subject_posts = _recent_posts(connection, subject_accounts)
    shared_work_ids = (
        _shared_works(connection, subject_accounts, target_account_id)
        if target_account_id is not None and subject_accounts
        else []
    )

    claimed_handle = target.get("claimed_handle") if target.get("kind") == "handle" else None
    name_match = bool(claimed_handle) and _name_agreement(
        claimed_handle, entity_index.names(subject_id)
    )
    subject_identities = entity_index.identities(subject_id)
    target_identities = (
        entity_index.identities(target_entity_id) if target_entity_id is not None else set()
    )

    return {
        "subject": {
            "entity_id": subject_id,
            "label": entity_index.label(subject_id),
            "primary_name": entity_index.primary_name(subject_id),
            "aliases": entity_index.aliases(subject_id),
            "platform": entity_index.platform(subject_id),
            "identity_ids": sorted(subject_identities),
        },
        "target": target,
        "candidate_rows": candidates,
        "score": max(int(c["score"]) for c in candidates),
        "evidence": evidence,
        "evidence_kinds": evidence_kinds,
        "claim_sources": sorted(claim_sources),
        "independent_directions": independent_directions,
        "distinct_sources": len(
            {row["external_link_id"] for row in evidence if row["external_link_id"] is not None}
        ),
        "restated_rows": _restated_rows(evidence),
        "lexical": "lexical_name" in evidence_kinds,
        "portfolio_overlap": "artist_pair_lineage" in evidence_kinds,
        "name_match": name_match,
        "confirmable": _confirmable(target),
        "flags": {
            "merge_conflict": bool(
                subject_identities and target_identities and subject_identities != target_identities
            ),
            "same_platform_competition": False,
            "cross_platform_bridge": False,
            "temporal_uncertainty": (
                target.get("classification") in {"historical", "unilateral"}
                if target.get("kind") == "handle"
                else False
            ),
        },
        "representative_posts": {
            "subject": subject_posts,
            "target": _recent_posts(connection, [target_account_id])
            if target_account_id is not None
            else [],
            "shared_work_ids": shared_work_ids,
        },
    }


def _proposition_evidence(
    connection: sqlite3.Connection, candidates: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    rows = []
    for candidate in candidates:
        for row in connection.execute(
            """SELECT me.evidence_kind, me.strength, me.observed_at,
                      me.link_observation_id, me.platform_reference_id,
                      lo.source_context, lo.external_link_id, lo.original_url
                 FROM attribution_candidate_evidence ace
                 JOIN match_evidence me USING(evidence_id)
                 LEFT JOIN link_observations lo USING(link_observation_id)
                WHERE ace.attribution_candidate_id = ?
                ORDER BY me.evidence_id""",
            (candidate["candidate_id"],),
        ):
            context = row["source_context"]
            claim_source = None
            if context in _DIRECTORY_CONTEXTS:
                claim_source = "directory_claim"
            elif context in _ACCOUNT_CONTEXTS:
                claim_source = "account_self_claim"
            rows.append(
                {
                    "evidence_kind": str(row["evidence_kind"]),
                    "strength": str(row["strength"]),
                    "observed_at": row["observed_at"],
                    "claim_source": claim_source,
                    "source_context": context,
                    "external_link_id": row["external_link_id"],
                    "original_url": row["original_url"],
                    "platform_reference_id": row["platform_reference_id"],
                }
            )
    return rows


def _restated_rows(evidence: list[dict[str, Any]]) -> int:
    """Evidence rows that restate a source link another row already carries
    (official_link rows beyond the first per external link)."""
    seen: set[int] = set()
    restated = 0
    for row in evidence:
        if row["evidence_kind"] != "official_link" or row["external_link_id"] is None:
            continue
        if row["external_link_id"] in seen:
            restated += 1
        else:
            seen.add(row["external_link_id"])
    return restated


def _target_presentation(
    connection: sqlite3.Connection,
    entity_index: _EntityIndex,
    corroborator: _HandleCorroboration,
    target_entity_id: int | None,
    target_account_id: int | None,
    target_reference_id: int | None,
) -> dict[str, Any]:
    if target_account_id is not None:
        snapshot = connection.execute(
            """SELECT s.handle, s.display_name, s.bio, s.website_url,
                      s.observed_at, p.platform_key
                 FROM accounts a
                 JOIN platforms p USING(platform_id)
                 LEFT JOIN account_snapshots s
                   ON s.account_snapshot_id = (
                      SELECT s2.account_snapshot_id FROM account_snapshots s2
                       WHERE s2.account_id = a.account_id
                       ORDER BY s2.observed_at DESC, s2.account_snapshot_id DESC LIMIT 1)
                WHERE a.account_id = ?""",
            (target_account_id,),
        ).fetchone()
        if snapshot is None:
            return {"kind": "account", "account_id": target_account_id, "exists": False}
        return {
            "kind": "account",
            "account_id": target_account_id,
            "platform": str(snapshot["platform_key"]),
            "handle": snapshot["handle"],
            "display_name": snapshot["display_name"],
            "bio": snapshot["bio"],
            "website_url": snapshot["website_url"],
            "observed_at": snapshot["observed_at"],
            "exists": True,
        }
    if target_reference_id is not None:
        corroboration = corroborator.for_reference(int(target_reference_id))
        return {"kind": "handle", "reference_id": target_reference_id, **corroboration}
    return {
        "kind": "entity",
        "entity_id": target_entity_id,
        "label": entity_index.label(target_entity_id),
        "primary_name": entity_index.primary_name(target_entity_id),
        "aliases": entity_index.aliases(target_entity_id),
        "platform": entity_index.platform(target_entity_id),
        "identity_ids": sorted(entity_index.identities(target_entity_id)),
    }


def _subject_accounts(
    connection: sqlite3.Connection, entity_index: _EntityIndex, subject_id: int
) -> list[int]:
    """Accounts attributed to the subject entity: accounts of confirmed
    candidates, accounts resolved from the entity's claimed references, and
    the same for its confirmed identity co-members (one level, bounded)."""
    entities = [subject_id]
    identities = entity_index.identities(subject_id)
    if identities:
        for (member,) in connection.execute(
            f"""SELECT attribution_entity_id FROM identity_attribution_entities
                WHERE identity_id IN ({",".join("?" * len(identities))})
                  AND attribution_entity_id != ?""",
            (*identities, subject_id),
        ):
            entities.append(int(member))
    accounts: set[int] = set()
    marks = ",".join("?" * len(entities))
    for (account_id,) in connection.execute(
        f"""SELECT DISTINCT target_account_id FROM attribution_match_candidates
             WHERE subject_attribution_id IN ({marks})
               AND target_account_id IS NOT NULL
               AND current_state = 'confirmed'""",
        tuple(entities),
    ):
        accounts.add(int(account_id))
    for (account_id,) in connection.execute(
        f"""SELECT DISTINCT pr.resolved_account_id
              FROM link_observations lo
              JOIN external_link_references elr
                ON elr.external_link_id = lo.external_link_id
              JOIN platform_references pr
                ON pr.platform_reference_id = elr.platform_reference_id
             WHERE lo.subject_attribution_id IN ({marks})
               AND pr.resolved_account_id IS NOT NULL""",
        tuple(entities),
    ):
        accounts.add(int(account_id))
    return sorted(accounts)


def _recent_posts(connection: sqlite3.Connection, account_ids: list[int]) -> list[int]:
    if not account_ids:
        return []
    marks = ",".join("?" * len(account_ids))
    return [
        int(row[0])
        for row in connection.execute(
            f"""SELECT pp.post_id FROM post_participants pp
                 WHERE pp.account_id IN ({marks})
                   AND pp.role IN ('artist', 'author')
                 ORDER BY pp.post_id DESC LIMIT ?""",
            (*account_ids, _REPRESENTATIVE_POSTS),
        )
    ]


def _shared_works(
    connection: sqlite3.Connection, subject_accounts: list[int], target_account_id: int
) -> list[int]:
    """Works reaching both sides: the origin post belongs to one side's
    accounts and a work representation reaches a post of the other side's
    account (either direction, deduplicated, bounded)."""
    work_ids: list[int] = []
    seen: set[int] = set()
    directions = (
        (subject_accounts, (target_account_id,)),
        ((target_account_id,), subject_accounts),
    )
    for origin_accounts, member_accounts in directions:
        origin_marks = ",".join("?" * len(origin_accounts))
        member_marks = ",".join("?" * len(member_accounts))
        for (work_id,) in connection.execute(
            f"""SELECT DISTINCT w.work_id
                  FROM works w
                  JOIN post_participants pp
                    ON pp.post_id = w.origin_post_id AND pp.role IN ('artist', 'author')
                 WHERE pp.account_id IN ({origin_marks})
                   AND EXISTS (
                       SELECT 1 FROM work_representations wr
                         JOIN media_occurrences mo
                           ON mo.media_occurrence_id = wr.media_occurrence_id
                         JOIN post_participants tp
                           ON tp.post_id = mo.post_id
                          AND tp.role IN ('artist', 'author')
                        WHERE wr.work_id = w.work_id
                          AND tp.account_id IN ({member_marks}))
                 LIMIT ?""",
            (*origin_accounts, *member_accounts, _SHARED_WORKS),
        ):
            if work_id not in seen:
                seen.add(work_id)
                work_ids.append(int(work_id))
    return work_ids


def _name_agreement(handle: str, names: list[str]) -> bool:
    """Case-insensitive containment between the claimed handle and any of
    the subject's names — the weakest honest signal, reported never scored."""
    normalized = handle.strip().lower()
    return bool(normalized) and any(normalized in name.strip().lower() for name in names if name)


def _flag_competition_and_bridges(propositions: list[dict[str, Any]]) -> None:
    """Flag propositions by what else claims their target.  Subjects on
    DIFFERENT platforms claiming one shared target corroborate the artist
    across platforms (cross-platform bridge — the identity-1 pattern);
    subjects on the SAME platform are competing claims (competition)."""
    by_target: dict[tuple, list[dict[str, Any]]] = {}
    for proposition in propositions:
        target = proposition["target"]
        key = (
            target.get("entity_id") if target["kind"] == "entity" else None,
            target.get("account_id") if target["kind"] == "account" else None,
            target.get("reference_id") if target["kind"] == "handle" else None,
        )
        by_target.setdefault(key, []).append(proposition)
    for propositions_on_target in by_target.values():
        if len(propositions_on_target) < 2:
            continue
        platforms = {p["subject"]["platform"] for p in propositions_on_target}
        if len(platforms) > 1:
            for proposition in propositions_on_target:
                proposition["flags"]["cross_platform_bridge"] = True
        else:
            for proposition in propositions_on_target:
                proposition["flags"]["same_platform_competition"] = True


def _ordering_key(proposition: dict[str, Any]) -> tuple[int, int, int, int, int]:
    """Flagged first, then the clean head ranked by independent claim
    directions and name agreement, then score."""
    flags = proposition["flags"]
    flagged = int(any(flags.values()))
    return (
        -flagged,
        -proposition["independent_directions"],
        -int(proposition["name_match"]),
        -(proposition["distinct_sources"] + int(proposition["lexical"])),
        -proposition["score"],
    )


def _artist_groups(propositions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Groups keyed on the confirmed identity when the subject is a member
    (design D2), else the subject entity — in first-appearance order of the
    ordered proposition list."""

    def new_group(
        key: tuple, label: str, identity_ids: list[int], entity_id: int
    ) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "identity_ids": identity_ids,
            "entity_ids": [entity_id],
            "proposition_count": 0,
        }

    artists: list[dict[str, Any]] = []
    by_key: dict[tuple, dict[str, Any]] = {}
    for proposition in propositions:
        subject = proposition["subject"]
        identity_ids = subject["identity_ids"]
        key = ("identity", *identity_ids) if identity_ids else ("entity", subject["entity_id"])
        group = by_key.get(key)
        if group is None:
            group = new_group(key, subject["label"], identity_ids, subject["entity_id"])
            by_key[key] = group
            artists.append(group)
        elif subject["entity_id"] not in group["entity_ids"]:
            group["entity_ids"].append(subject["entity_id"])
        group["proposition_count"] = int(group["proposition_count"]) + 1
    return artists
