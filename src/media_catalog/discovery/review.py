from __future__ import annotations

import json
from typing import Any

from media_catalog.discovery.support import parse_match_ref
from media_catalog.persistence.support import now
from media_catalog.projections.handle_resolution import reference_corroboration
from media_catalog.records import validate_review_state

DECISION_AUTHORS = frozenset({"operator", "policy"})


def _validate_decision_author(author: str) -> str:
    if author not in DECISION_AUTHORS:
        raise ValueError(f"unsupported decision author: {author}")
    return author


def _serialize_decision_inputs(inputs: dict[str, Any] | None) -> str | None:
    """Snapshot the evidence a policy decision consumed (its ids and the
    observed input values), bounded to the provenance row's inputs_json."""
    if not inputs:
        return None
    return json.dumps(inputs, ensure_ascii=False, sort_keys=True, default=str)[:20000]


def _record_decision_provenance(
    connection: Any,
    ledger: str,
    decision_id: int,
    decision_author: str,
    policy_version: str | None,
    rule_id: str | None,
    inputs_json: str | None,
) -> None:
    """Append the provenance row for a decision made by the policy (the
    ledger row itself is the operator record, so non-operator decisions
    carry a decision_provenance side row: author, policy version, rule,
    and the observed inputs that fired it — replay-safe storage, since
    repairs rewind and replay migrations and a side table never gets
    rebuilt)."""
    if decision_author == "operator":
        return
    connection.execute(
        """INSERT INTO decision_provenance
           (ledger, decision_id, decision_author, policy_version, rule_id,
            inputs_json, recorded_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (ledger, decision_id, decision_author, policy_version, rule_id, inputs_json, now()),
    )


class MatchReviewService:
    """Apply candidate review decisions and maintain account identities."""

    def __init__(self, database: Any) -> None:
        self.database = database
        self.connection = database.connection

    def review(
        self,
        match_ref: str,
        decision: str,
        *,
        note: str | None = None,
        expected_generation: int | None = None,
        expected_revision: int | None = None,
        decision_author: str = "operator",
        policy_version: str | None = None,
        rule_id: str | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> dict[str, object]:
        state = validate_review_state(decision)
        _validate_decision_author(decision_author)
        kind, candidate_id = parse_match_ref(match_ref)
        table = f"{kind}_match_candidates"
        id_column = f"{kind}_candidate_id"
        decision_table = f"{kind}_candidate_decisions"
        if kind == "attribution" and state == "confirmed":
            # Contradicting evidence must surface before the decision is
            # recorded: conflicts are recorded append-only and the confirm
            # fails closed (design D4).
            self._fail_closed_attribution_conflicts(candidate_id)
        with self.database.transaction():
            row = self.connection.execute(
                f"SELECT * FROM {table} WHERE {id_column} = ?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"candidate not found: {match_ref}")
            generation = int(row["evidence_generation"])
            revision = int(row["review_revision"])
            if expected_generation is not None and generation != expected_generation:
                raise ValueError(
                    f"stale review: expected evidence generation {expected_generation}, "
                    f"found {generation}"
                )
            if expected_revision is not None and revision != expected_revision:
                raise ValueError(
                    f"stale review: expected review revision {expected_revision}, found {revision}"
                )
            updated = self.connection.execute(
                f"""UPDATE {table} SET current_state = ?, review_revision = review_revision + 1,
                         updated_at = ? WHERE {id_column} = ? AND review_revision = ?""",
                (state, now(), candidate_id, revision),
            )
            if updated.rowcount != 1:
                raise ValueError("stale review: candidate changed concurrently")
            cursor = self.connection.execute(
                f"""INSERT INTO {decision_table}
                    ({id_column}, prior_state, decision, evidence_generation, note,
                     decided_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    candidate_id,
                    row["current_state"],
                    state,
                    generation,
                    note,
                    now(),
                ),
            )
            decision_id = int(cursor.lastrowid)
            _record_decision_provenance(
                self.connection,
                decision_table,
                decision_id,
                decision_author,
                policy_version,
                rule_id,
                _serialize_decision_inputs(inputs) if decision_author == "policy" else None,
            )
            identity_id = None
            materialization: dict[str, Any] | None = None
            if (
                kind == "account"
                and state == "confirmed"
                and row["relation_kind"] == "same_identity"
            ):
                identity_id = self.confirm_identity(row, candidate_id, decision_id)
            elif (
                kind == "account"
                and row["relation_kind"] == "same_identity"
                and row["current_state"] == "confirmed"
            ):
                self.rebuild_identity_component(
                    int(row["subject_account_id"]), row["target_account_id"]
                )
            elif (
                kind == "attribution"
                and state == "confirmed"
                and row["relation_kind"] == "same_identity"
            ):
                identity_id = self.confirm_attribution_identity(row, candidate_id, decision_id)
            elif (
                kind == "attribution"
                and row["relation_kind"] == "same_identity"
                and row["current_state"] == "confirmed"
            ):
                # Reversal: membership recomputed from the remaining
                # confirmed candidates; decisions retained (design D3).
                self.rebuild_identity_component(
                    subject_attribution_id=int(row["subject_attribution_id"])
                )
            elif kind == "post" and state == "confirmed":
                from media_catalog.persistence.writer import CatalogWriter
                from media_catalog.relationships.materialize_candidates import (
                    _materialize_one,
                )

                updated_row = self.connection.execute(
                    """SELECT post_candidate_id, subject_post_id, target_post_id,
                              relation_kind, current_state
                         FROM post_match_candidates
                        WHERE post_candidate_id = ?""",
                    (candidate_id,),
                ).fetchone()
                if updated_row is not None:
                    mat = _materialize_one(
                        CatalogWriter(self.database),
                        self.connection,
                        updated_row,
                        now(),
                    )
                    materialization = mat.as_dict()
        payload: dict[str, Any] = {
            "match_ref": match_ref,
            "decision_id": decision_id,
            "decision": state,
            "evidence_generation": generation,
            "review_revision": revision + 1,
            "identity_id": identity_id,
        }
        if materialization is not None:
            payload["materialization"] = materialization
        return payload

    def list_attribution_conflicts(
        self, *, attribution_candidate_id: int | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        clause = (
            "WHERE attribution_candidate_id = ?" if attribution_candidate_id is not None else ""
        )
        params: tuple[Any, ...] = (
            (attribution_candidate_id, limit) if attribution_candidate_id is not None else (limit,)
        )
        return [
            dict(row)
            for row in self.connection.execute(
                f"""SELECT attribution_conflict_id, attribution_candidate_id,
                           conflict_kind, detail, created_at
                      FROM attribution_identity_conflicts
                      {clause}
                     ORDER BY attribution_conflict_id DESC
                     LIMIT ?""",
                params,
            )
        ]

    def split_identity(
        self,
        identity_id: int,
        *,
        detach_accounts: tuple[int, ...] = (),
        detach_entities: tuple[int, ...] = (),
        note: str,
    ) -> dict[str, Any]:
        """Split an identity by reversing confirmed edges crossing the cut."""
        if not note.strip():
            raise ValueError("split note is required")
        detach_acc = set(detach_accounts)
        detach_ent = set(detach_entities)
        if not detach_acc and not detach_ent:
            raise ValueError("at least one --detach-account or --detach-entity is required")

        current_accounts = {
            int(row[0])
            for row in self.connection.execute(
                "SELECT account_id FROM identity_accounts WHERE identity_id = ?", (identity_id,)
            )
        }
        current_entities = {
            int(row[0])
            for row in self.connection.execute(
                "SELECT attribution_entity_id FROM identity_attribution_entities "
                "WHERE identity_id = ?",
                (identity_id,),
            )
        }
        if not current_accounts and not current_entities:
            raise ValueError(f"identity {identity_id} not found")
        if not detach_acc.issubset(current_accounts):
            missing = sorted(detach_acc - current_accounts)
            raise ValueError(f"accounts not in identity {identity_id}: {missing}")
        if not detach_ent.issubset(current_entities):
            missing = sorted(detach_ent - current_entities)
            raise ValueError(f"attribution entities not in identity {identity_id}: {missing}")
        if not (current_accounts - detach_acc) and not (current_entities - detach_ent):
            raise ValueError("split cannot detach every member of the identity")

        def _is_cut(
            left_acc: int | None,
            left_ent: int | None,
            right_acc: int | None,
            right_ent: int | None,
        ) -> bool:
            left_det = (left_acc in detach_acc) or (left_ent in detach_ent)
            right_det = (right_acc in detach_acc) or (right_ent in detach_ent)
            return left_det != right_det

        to_reverse: list[str] = []
        for row in self.connection.execute(
            """SELECT account_candidate_id, subject_account_id, target_account_id
                 FROM account_match_candidates
                WHERE current_state = 'confirmed' AND relation_kind = 'same_identity'
                  AND target_account_id IS NOT NULL"""
        ):
            sa, ta = int(row["subject_account_id"]), int(row["target_account_id"])
            if sa in current_accounts and ta in current_accounts and _is_cut(sa, None, ta, None):
                to_reverse.append(f"account:{int(row['account_candidate_id'])}")

        for row in self.connection.execute(
            """SELECT attribution_candidate_id, subject_attribution_id,
                      target_account_id, target_attribution_id
                 FROM attribution_match_candidates
                WHERE current_state = 'confirmed' AND relation_kind = 'same_identity'"""
        ):
            se = int(row["subject_attribution_id"])
            ta = int(row["target_account_id"]) if row["target_account_id"] is not None else None
            te = (
                int(row["target_attribution_id"])
                if row["target_attribution_id"] is not None
                else None
            )
            if se not in current_entities:
                continue
            if (ta is not None and ta in current_accounts and _is_cut(None, se, ta, None)) or (
                te is not None and te in current_entities and _is_cut(None, se, None, te)
            ):
                to_reverse.append(f"attribution:{int(row['attribution_candidate_id'])}")

        if not to_reverse:
            raise ValueError(
                "no confirmed same_identity candidates connect the detached subset to the rest"
            )

        # Apply every reversal and rebuild once inside one atomic transaction.
        timestamp = now()
        split_note = f"identity split ({identity_id}): {note}"
        with self.database.transaction():
            for ref in to_reverse:
                kind, raw_id = ref.split(":", 1)
                cid = int(raw_id)
                table = f"{kind}_match_candidates"
                key_col = f"{kind}_candidate_id"
                dec_table = f"{kind}_candidate_decisions"
                row = self.connection.execute(
                    f"SELECT current_state, evidence_generation, review_revision "
                    f"FROM {table} WHERE {key_col} = ?",
                    (cid,),
                ).fetchone()
                if row is None or row["current_state"] != "confirmed":
                    raise ValueError(f"candidate {ref} is no longer confirmed")
                self.connection.execute(
                    f"""UPDATE {table}
                           SET current_state = 'pending',
                               review_revision = ?,
                               updated_at = ?
                         WHERE {key_col} = ?""",
                    (int(row["review_revision"]) + 1, timestamp, cid),
                )
                self.connection.execute(
                    f"""INSERT INTO {dec_table} (
                           {key_col}, prior_state, decision, evidence_generation, note, decided_at
                       ) VALUES (?, 'confirmed', 'pending', ?, ?, ?)""",
                    (cid, int(row["evidence_generation"]), split_note, timestamp),
                )
            seed_account = next(iter(current_accounts), None)
            seed_entity = next(iter(current_entities), None)
            self.rebuild_identity_component(
                subject_account_id=seed_account,
                subject_attribution_id=seed_entity,
            )
        return {
            "identity_id": identity_id,
            "reversed_candidates": to_reverse,
            "reversed_count": len(to_reverse),
            "detached_accounts": sorted(detach_acc),
            "detached_entities": sorted(detach_ent),
        }

    def undo_decision(
        self,
        ledger: str,
        decision_id: int,
        *,
        new_state: str = "pending",
        note: str,
    ) -> dict[str, Any]:
        """Reverse the latest active confirmed/bound decision append-only."""
        if not note.strip():
            raise ValueError("undo note is required")
        if new_state not in {"pending", "rejected"}:
            raise ValueError("new_state must be 'pending' or 'rejected'")
        if ledger in {"attribution_candidate_decisions", "account_candidate_decisions"}:
            kind = "attribution" if ledger == "attribution_candidate_decisions" else "account"
            dec_pk = f"{kind}_decision_id"
            cand_pk = f"{kind}_candidate_id"
            row = self.connection.execute(
                f"SELECT {cand_pk} AS cid, decision FROM {ledger} WHERE {dec_pk} = ?",
                (decision_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"decision {decision_id} not found in {ledger}")
            if str(row["decision"]) != "confirmed":
                raise ValueError(
                    f"decision {decision_id} in {ledger} is '{row['decision']}', not 'confirmed'"
                )
            latest = self.connection.execute(
                f"SELECT MAX({dec_pk}) FROM {ledger} WHERE {cand_pk} = ?",
                (int(row["cid"]),),
            ).fetchone()
            if latest is None or int(latest[0]) != decision_id:
                raise ValueError(
                    f"decision {decision_id} in {ledger} is superseded by a newer decision"
                )
            return self.review(
                f"{kind}:{int(row['cid'])}",
                new_state,
                note=f"undo {ledger}:{decision_id}: {note}",
            )
        if ledger == "handle_binding_decisions":
            if new_state != "pending":
                raise ValueError(
                    "handle_binding_decisions undo only supports --state pending (release)"
                )
            row = self.connection.execute(
                """SELECT platform_reference_id, account_id, decision
                     FROM handle_binding_decisions
                    WHERE handle_binding_decision_id = ?""",
                (decision_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"decision {decision_id} not found in {ledger}")
            if str(row["decision"]) != "bound":
                raise ValueError(
                    f"decision {decision_id} in {ledger} is '{row['decision']}', not 'bound'"
                )
            latest = self.connection.execute(
                """SELECT MAX(handle_binding_decision_id) FROM handle_binding_decisions
                    WHERE platform_reference_id = ?""",
                (int(row["platform_reference_id"]),),
            ).fetchone()
            if latest is None or int(latest[0]) != decision_id:
                raise ValueError(
                    f"decision {decision_id} in {ledger} is superseded by a newer decision"
                )
            current_ref = self.connection.execute(
                "SELECT resolved_account_id FROM platform_references "
                "WHERE platform_reference_id = ?",
                (int(row["platform_reference_id"]),),
            ).fetchone()
            if current_ref is None or current_ref[0] is None:
                raise ValueError("handle reference is not currently bound")
            if int(current_ref[0]) != int(row["account_id"]):
                raise ValueError("handle reference is currently bound to a different account")
            return self.release_handle_reference(
                int(row["platform_reference_id"]),
                note=f"undo {ledger}:{decision_id}: {note}",
            )
        raise ValueError(f"unsupported undo ledger: {ledger}")

    def confirm_identity(self, candidate: Any, candidate_id: int, decision_id: int) -> int:
        subject_id = int(candidate["subject_account_id"])
        target_id = candidate["target_account_id"]
        reference_id = candidate["target_reference_id"]
        if target_id is None:
            reference = self.connection.execute(
                """SELECT pr.*, p.platform_key FROM platform_references pr
                   JOIN platforms p USING (platform_id) WHERE platform_reference_id = ?""",
                (reference_id,),
            ).fetchone()
            if reference is None or reference["object_kind"] != "account":
                raise ValueError("account candidate has no compatible target")
            stable = reference["identifier_kind"] == "stable_id"
            if not stable:
                raise ValueError("target account reference does not expose a stable native ID")
            timestamp = now()
            self.connection.execute(
                """INSERT INTO accounts
                   (platform_id, native_account_id, canonical_url, availability,
                    first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, 'unknown', ?, ?) ON CONFLICT DO NOTHING""",
                (
                    reference["platform_id"],
                    reference["native_identifier"],
                    reference["canonical_target_url"],
                    timestamp,
                    timestamp,
                ),
            )
            target_id = int(
                self.connection.execute(
                    """SELECT account_id FROM accounts
                       WHERE platform_id = ? AND native_account_id = ?""",
                    (reference["platform_id"], reference["native_identifier"]),
                ).fetchone()[0]
            )
            self.connection.execute(
                """UPDATE platform_references SET resolved_account_id = ?
                   WHERE platform_reference_id = ?""",
                (target_id, reference_id),
            )
            self.connection.execute(
                """UPDATE account_match_candidates
                   SET target_account_id = ?, target_reference_id = NULL
                   WHERE account_candidate_id = ?""",
                (target_id, candidate_id),
            )
        target_id = int(target_id)
        groups = {
            int(item["account_id"]): int(item["identity_id"])
            for item in self.connection.execute(
                """SELECT account_id, identity_id FROM identity_accounts
                   WHERE account_id IN (?, ?)""",
                (subject_id, target_id),
            )
        }
        if subject_id in groups and target_id in groups and groups[subject_id] != groups[target_id]:
            raise ValueError("identity conflict: accounts already belong to different identities")
        identity_id = groups.get(subject_id) or groups.get(target_id)
        if identity_id is None:
            identity_id = int(
                self.connection.execute(
                    "INSERT INTO identities (created_at) VALUES (?)", (now(),)
                ).lastrowid
            )
        for account_id in (subject_id, target_id):
            self.connection.execute(
                """INSERT INTO identity_accounts
                   (identity_id, account_id, account_candidate_id, decision_id, added_at)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(account_id) DO NOTHING""",
                (identity_id, account_id, candidate_id, decision_id, now()),
            )
        return identity_id

    def confirm_attribution_identity(
        self, candidate: Any, candidate_id: int, decision_id: int
    ) -> int:
        """Confirm a same-identity attribution candidate: resolve the target
        like an account candidate, then join the subject attribution entity
        and the target account into one identity (bead data-processing-nw9).
        Entity targets (bead eiw) join two entities directly — no
        intermediary account."""
        target_entity_id = candidate["target_attribution_id"]
        if target_entity_id is None and candidate["target_reference_id"] is not None:
            reference = self._account_reference(candidate["target_reference_id"])
            if reference is not None and reference["object_kind"] == "artist":
                # An unresolved artist reference retargets at confirm time
                # when the artist record has since been retained (the
                # account path creates its target; entities must already
                # exist — promotion or fetch retains them).
                entity_row = self.connection.execute(
                    """SELECT attribution_entity_id FROM attribution_entities
                        WHERE platform_id = ? AND instance_host = ?
                          AND provider_attribution_id = ?""",
                    (
                        reference["platform_id"],
                        reference["instance_host"],
                        reference["native_identifier"],
                    ),
                ).fetchone()
                if entity_row is None:
                    raise ValueError(
                        "attribution candidate's artist reference has no retained"
                        " entity; fetch the artist record (catalog leads promote"
                        " or a metadata fetch) before confirming"
                    )
                target_entity_id = int(entity_row[0])
                self.connection.execute(
                    """UPDATE attribution_match_candidates SET target_attribution_id = ?
                       WHERE attribution_candidate_id = ?""",
                    (target_entity_id, candidate_id),
                )
        if target_entity_id is not None:
            return self._confirm_entity_pair(
                int(candidate["subject_attribution_id"]),
                target_entity_id,
                candidate_id,
                decision_id,
            )
        subject_entity = int(candidate["subject_attribution_id"])
        target_id = candidate["target_account_id"]
        reference_id = candidate["target_reference_id"]
        if target_id is None:
            reference = self._account_reference(reference_id)
            if reference is None:
                raise ValueError("attribution candidate has no compatible target")
            if reference["identifier_kind"] != "stable_id":
                raise ValueError(
                    "attribution candidate target is a handle reference; confirmation "
                    "requires a stable account id (the handle-resolution report "
                    "supplies temporal candidates)"
                )
            timestamp = now()
            self.connection.execute(
                """INSERT INTO accounts
                   (platform_id, native_account_id, canonical_url, availability,
                    first_seen_at, last_seen_at)
                   VALUES (?, ?, ?, 'unknown', ?, ?) ON CONFLICT DO NOTHING""",
                (
                    reference["platform_id"],
                    reference["native_identifier"],
                    reference["canonical_target_url"],
                    timestamp,
                    timestamp,
                ),
            )
            target_id = int(
                self.connection.execute(
                    """SELECT account_id FROM accounts
                       WHERE platform_id = ? AND native_account_id = ?""",
                    (reference["platform_id"], reference["native_identifier"]),
                ).fetchone()[0]
            )
            self.connection.execute(
                """UPDATE platform_references SET resolved_account_id = ?
                   WHERE platform_reference_id = ?""",
                (target_id, reference_id),
            )
            # The reference is RETAINED on the candidate (unlike the account
            # path): the handle-resolution report reads it as claim
            # provenance for confirmed candidates.
            self.connection.execute(
                """UPDATE attribution_match_candidates SET target_account_id = ?
                   WHERE attribution_candidate_id = ?""",
                (target_id, candidate_id),
            )
        target_id = int(target_id)
        entity_row = self.connection.execute(
            """SELECT identity_id FROM identity_attribution_entities
               WHERE attribution_entity_id = ?""",
            (subject_entity,),
        ).fetchone()
        account_row = self.connection.execute(
            "SELECT identity_id FROM identity_accounts WHERE account_id = ?",
            (target_id,),
        ).fetchone()
        if (
            entity_row is not None
            and account_row is not None
            and int(entity_row[0]) != int(account_row[0])
        ):
            raise ValueError(
                "identity conflict: attribution entity and target account already "
                "belong to different identities"
            )
        identity_id = None
        if entity_row is not None:
            identity_id = int(entity_row[0])
        elif account_row is not None:
            identity_id = int(account_row[0])
        if identity_id is None:
            identity_id = int(
                self.connection.execute(
                    "INSERT INTO identities (created_at) VALUES (?)", (now(),)
                ).lastrowid
            )
        self.connection.execute(
            """INSERT INTO identity_attribution_entities
               (identity_id, attribution_entity_id, attribution_candidate_id,
                decision_id, added_at)
               VALUES (?, ?, ?, ?, ?) ON CONFLICT(attribution_entity_id) DO NOTHING""",
            (identity_id, subject_entity, candidate_id, decision_id, now()),
        )
        self.connection.execute(
            """INSERT INTO identity_accounts
               (identity_id, account_id, account_candidate_id, decision_id, added_at)
               VALUES (?, ?, ?, ?, ?) ON CONFLICT(account_id) DO NOTHING""",
            # Account-side provenance stays NULL: the attribution membership
            # row carries the candidate and decision (design D2).
            (identity_id, target_id, None, None, now()),
        )
        return identity_id

    def _confirm_entity_pair(
        self,
        subject_entity: int,
        target_entity: int,
        candidate_id: int,
        decision_id: int,
    ) -> int:
        """Join two attribution entities into one identity directly (bead
        eiw): both sides are retained entities, no account involved."""
        if subject_entity == target_entity:
            raise ValueError("attribution candidate pairs an entity with itself")
        subject_row = self.connection.execute(
            """SELECT identity_id FROM identity_attribution_entities
               WHERE attribution_entity_id = ?""",
            (subject_entity,),
        ).fetchone()
        target_row = self.connection.execute(
            """SELECT identity_id FROM identity_attribution_entities
               WHERE attribution_entity_id = ?""",
            (target_entity,),
        ).fetchone()
        if (
            subject_row is not None
            and target_row is not None
            and int(subject_row[0]) != int(target_row[0])
        ):
            raise ValueError(
                "identity conflict: attribution entities already belong to different identities"
            )
        identity_id = None
        if subject_row is not None:
            identity_id = int(subject_row[0])
        elif target_row is not None:
            identity_id = int(target_row[0])
        if identity_id is None:
            identity_id = int(
                self.connection.execute(
                    "INSERT INTO identities (created_at) VALUES (?)", (now(),)
                ).lastrowid
            )
        for entity_id in (subject_entity, target_entity):
            self.connection.execute(
                """INSERT INTO identity_attribution_entities
                   (identity_id, attribution_entity_id, attribution_candidate_id,
                    decision_id, added_at)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(attribution_entity_id) DO NOTHING""",
                (identity_id, entity_id, candidate_id, decision_id, now()),
            )
        return identity_id

    def _account_reference(self, reference_id: Any) -> Any:
        if reference_id is None:
            return None
        return self.connection.execute(
            """SELECT pr.*, p.platform_key FROM platform_references pr
               JOIN platforms p USING (platform_id) WHERE platform_reference_id = ?""",
            (reference_id,),
        ).fetchone()

    def _reference_account_id(self, reference: Any) -> int | None:
        """The account a stable-id account reference resolves to, if any."""
        if reference is None or reference["object_kind"] != "account":
            return None
        if reference["identifier_kind"] != "stable_id":
            return None
        if reference["resolved_account_id"] is not None:
            return int(reference["resolved_account_id"])
        row = self.connection.execute(
            """SELECT account_id FROM accounts
               WHERE platform_id = ? AND native_account_id = ?""",
            (reference["platform_id"], reference["native_identifier"]),
        ).fetchone()
        return int(row[0]) if row else None

    def _identity_peer_ids(self, entity_id: int) -> list[int]:
        """The entity and every attribution entity sharing its CONFIRMED
        identity — one artist's provider representations (operator
        feedback 2026-12-15: a decision recorded through one
        representation must carry to the others, or a rejection could be
        bypassed by confirming through a sibling entity)."""
        rows = self.connection.execute(
            """SELECT b.attribution_entity_id
                 FROM identity_attribution_entities a
                 JOIN identity_attribution_entities b
                   ON b.identity_id = a.identity_id
                WHERE a.attribution_entity_id = ?""",
            (entity_id,),
        ).fetchall()
        return sorted({int(row[0]) for row in rows} or {entity_id})

    def _attribution_confirm_conflicts(self, candidate_id: int) -> list[tuple[str, str]]:
        """Contradicting evidence against confirming one attribution
        candidate: a rejected same-identity claim on the same entity-target
        pair — the rejected subject expands through CONFIRMED identity
        peers, so a rejection recorded through one representation
        fails-close confirms through its siblings — or the entity and
        target already in different identities.
        Entity targets (bead eiw) check the entity pair in either
        direction."""
        candidate = self.connection.execute(
            """SELECT subject_attribution_id, target_account_id, target_reference_id,
                      target_attribution_id, relation_kind
                 FROM attribution_match_candidates WHERE attribution_candidate_id = ?""",
            (candidate_id,),
        ).fetchone()
        if candidate is None or candidate["relation_kind"] != "same_identity":
            return []
        entity_id = int(candidate["subject_attribution_id"])
        if candidate["target_attribution_id"] is not None:
            return self._entity_pair_conflicts(
                candidate_id, entity_id, int(candidate["target_attribution_id"])
            )
        account_id = candidate["target_account_id"]
        if account_id is None:
            account_id = self._reference_account_id(
                self._account_reference(candidate["target_reference_id"])
            )
        else:
            account_id = int(account_id)
        conflicts: list[tuple[str, str]] = []
        # A rejection recorded through ONE representation of the artist
        # fails-close confirms through every same-identity representation.
        subject_peers = self._identity_peer_ids(entity_id)
        peer_marks = ",".join("?" for _ in subject_peers)
        for row in self.connection.execute(
            f"""SELECT c.attribution_candidate_id, c.target_account_id,
                      c.target_reference_id
                 FROM attribution_match_candidates c
                 JOIN attribution_candidate_decisions d
                   ON d.attribution_candidate_id = c.attribution_candidate_id
                WHERE c.subject_attribution_id IN ({peer_marks})
                  AND c.attribution_candidate_id != ?
                  AND c.relation_kind = 'same_identity'
                  AND d.decision = 'rejected'
                ORDER BY c.attribution_candidate_id""",
            (*subject_peers, candidate_id),
        ):
            rejected_account = row["target_account_id"]
            if rejected_account is None:
                rejected_account = self._reference_account_id(
                    self._account_reference(row["target_reference_id"])
                )
            same_pair = (
                account_id is not None
                and rejected_account is not None
                and int(rejected_account) == int(account_id)
            ) or (
                candidate["target_reference_id"] is not None
                and row["target_reference_id"] == candidate["target_reference_id"]
            )
            if same_pair:
                conflicts.append(
                    (
                        "rejected_same_identity",
                        "attribution candidate "
                        f"{int(row['attribution_candidate_id'])} rejected this "
                        "same-identity pairing; reverse that rejection first",
                    )
                )
        if account_id is not None:
            entity_row = self.connection.execute(
                """SELECT identity_id FROM identity_attribution_entities
                   WHERE attribution_entity_id = ?""",
                (entity_id,),
            ).fetchone()
            account_row = self.connection.execute(
                "SELECT identity_id FROM identity_accounts WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            if (
                entity_row is not None
                and account_row is not None
                and int(entity_row[0]) != int(account_row[0])
            ):
                conflicts.append(
                    (
                        "conflicting_stable_id",
                        "attribution entity is in identity "
                        f"{int(entity_row[0])} but the target account is in "
                        f"identity {int(account_row[0])}",
                    )
                )
        return conflicts

    def _entity_pair_conflicts(
        self, candidate_id: int, entity_id: int, target_entity_id: int
    ) -> list[tuple[str, str]]:
        """Entity-pair conflict families: a rejected prior on the same
        (unordered) pair — expanded through CONFIRMED identity peers, so a
        rejection recorded through one representation fails-close the
        pair in every representation — or both entities already in
        different identities."""
        conflicts: list[tuple[str, str]] = []
        subject_peers = self._identity_peer_ids(entity_id)
        target_peers = self._identity_peer_ids(target_entity_id)
        subject_marks = ",".join("?" for _ in subject_peers)
        target_marks = ",".join("?" for _ in target_peers)
        for row in self.connection.execute(
            f"""SELECT c.attribution_candidate_id
                 FROM attribution_match_candidates c
                 JOIN attribution_candidate_decisions d
                   ON d.attribution_candidate_id = c.attribution_candidate_id
                WHERE c.relation_kind = 'same_identity'
                  AND d.decision = 'rejected'
                  AND c.attribution_candidate_id != ?
                  AND ((c.subject_attribution_id IN ({subject_marks})
                        AND c.target_attribution_id IN ({target_marks}))
                    OR (c.subject_attribution_id IN ({target_marks})
                        AND c.target_attribution_id IN ({subject_marks})))
                ORDER BY c.attribution_candidate_id""",
            (
                candidate_id,
                *subject_peers,
                *target_peers,
                *target_peers,
                *subject_peers,
            ),
        ):
            conflicts.append(
                (
                    "rejected_same_identity",
                    "attribution candidate "
                    f"{int(row['attribution_candidate_id'])} rejected this "
                    "same-identity entity pairing; reverse that rejection first",
                )
            )
        subject_row = self.connection.execute(
            """SELECT identity_id FROM identity_attribution_entities
               WHERE attribution_entity_id = ?""",
            (entity_id,),
        ).fetchone()
        target_row = self.connection.execute(
            """SELECT identity_id FROM identity_attribution_entities
               WHERE attribution_entity_id = ?""",
            (target_entity_id,),
        ).fetchone()
        if (
            subject_row is not None
            and target_row is not None
            and int(subject_row[0]) != int(target_row[0])
        ):
            conflicts.append(
                (
                    "conflicting_stable_id",
                    "attribution entity is in identity "
                    f"{int(subject_row[0])} but the target entity is in "
                    f"identity {int(target_row[0])}",
                )
            )
        return conflicts

    def evaluation_conflicts(self, candidate_id: int) -> list[tuple[str, str]]:
        """The conflicts that would fail a confirm of this candidate, WITHOUT
        recording or raising — the evaluation surface the resolution policy
        shares with the fail-closed confirm path (one implementation)."""
        return self._attribution_confirm_conflicts(candidate_id)

    def _fail_closed_attribution_conflicts(self, candidate_id: int) -> None:
        """Record conflicts in their own committed transaction, then fail the
        confirm so no hollow confirmation is written (design D4)."""
        conflicts = self._attribution_confirm_conflicts(candidate_id)
        if not conflicts:
            return
        with self.database.transaction():
            for kind, detail in conflicts:
                self.connection.execute(
                    """INSERT INTO attribution_identity_conflicts
                       (attribution_candidate_id, conflict_kind, detail, created_at)
                       VALUES (?, ?, ?, ?)""",
                    (candidate_id, kind, detail, now()),
                )
        raise ValueError("identity conflict: " + "; ".join(detail for _, detail in conflicts))

    def bind_handle_reference(
        self,
        reference_id: int,
        account_id: int,
        *,
        note: str | None = None,
        decision_author: str = "operator",
        policy_version: str | None = None,
        rule_id: str | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> dict[str, object]:
        """Bind a handle-kind account reference to a stable account through a
        reviewed decision backed by temporal evidence (bead ql8; the
        evidence derivation is the canonical handle policy, bead
        data-processing-gdn).

        Fail-closed unless the canonical handle-resolution policy shows
        the claimed handle in the account's snapshot history on the
        reference's platform.  Binding resolves the reference
        and retargets pending attribution candidates so the normal
        confirmation path can proceed; the decision records the evidence.
        """
        _validate_decision_author(decision_author)
        reference = self.connection.execute(
            """SELECT pr.*, p.platform_key FROM platform_references pr
               JOIN platforms p USING (platform_id)
                WHERE pr.platform_reference_id = ?""",
            (reference_id,),
        ).fetchone()
        if reference is None:
            raise ValueError(f"platform reference not found: {reference_id}")
        if reference["object_kind"] != "account" or reference["identifier_kind"] != "handle":
            raise ValueError("only handle-kind account references bind")
        if reference["resolved_account_id"] is not None:
            raise ValueError("reference is already bound; release it before binding again")
        account = self.connection.execute(
            """SELECT a.account_id, a.platform_id FROM accounts a
                WHERE a.account_id = ?""",
            (account_id,),
        ).fetchone()
        if account is None:
            raise ValueError(f"account not found: {account_id}")
        if int(account["platform_id"]) != int(reference["platform_id"]):
            raise ValueError("binding account platform does not match the reference platform")
        claimed = str(reference["native_identifier"])
        # The evidence gate is the CANONICAL handle policy (bead
        # data-processing-gdn): the same window derivation the
        # handle-resolution report, the review queue, and the bind
        # approval panel consume — one implementation, never a parallel
        # one.  The platform check above pins the account to this
        # reference's platform, so the policy's candidate window for the
        # account is authoritative; a missing candidate means the
        # account's history never shows the claimed handle.
        corroboration = reference_corroboration(self.connection, int(reference_id))
        evidence = next(
            (
                candidate
                for candidate in corroboration.get("candidates") or []
                if int(candidate["account_id"]) == int(account_id)
            ),
            None,
        )
        if evidence is None or evidence.get("first_observed_at") is None:
            raise ValueError(
                "no temporal evidence: the account's history does not show the"
                " claimed handle on this platform"
            )
        claim_time = corroboration.get("claim_observed_at")
        timestamp = now()
        with self.database.transaction():
            cursor = self.connection.execute(
                """INSERT INTO handle_binding_decisions
                       (platform_reference_id, account_id, decision,
                        evidence_first_observed_at, evidence_last_observed_at,
                        claim_observed_at, note, decided_at)
                   VALUES (?, ?, 'bound', ?, ?, ?, ?, ?)""",
                (
                    reference_id,
                    account_id,
                    evidence["first_observed_at"],
                    evidence["last_observed_at"],
                    claim_time,
                    note,
                    timestamp,
                ),
            )
            decision_id = int(cursor.lastrowid)
            _record_decision_provenance(
                self.connection,
                "handle_binding_decisions",
                decision_id,
                decision_author,
                policy_version,
                rule_id,
                _serialize_decision_inputs(inputs) if decision_author == "policy" else None,
            )
            self.connection.execute(
                """UPDATE platform_references SET resolved_account_id = ?
                    WHERE platform_reference_id = ?""",
                (account_id, reference_id),
            )
            retargeted = int(
                self.connection.execute(
                    """UPDATE attribution_match_candidates SET target_account_id = ?
                        WHERE target_reference_id = ? AND current_state = 'pending'""",
                    (account_id, reference_id),
                ).rowcount
            )
        return {
            "platform_reference_id": reference_id,
            "account_id": account_id,
            "decision_id": decision_id,
            "decision": "bound",
            "candidates_retargeted": retargeted,
            "claimed_handle": claimed,
            "evidence_first_observed_at": evidence["first_observed_at"],
            "evidence_last_observed_at": evidence["last_observed_at"],
            "claim_observed_at": claim_time,
        }

    def release_handle_reference(
        self,
        reference_id: int,
        *,
        note: str | None = None,
        decision_author: str = "operator",
        policy_version: str | None = None,
        rule_id: str | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> dict[str, object]:
        """Reverse a handle binding's live state; the decision ledger stays
        append-only.  Confirmed candidates keep their own decisions and
        membership — their reversal goes through candidate review."""
        _validate_decision_author(decision_author)
        reference = self.connection.execute(
            """SELECT * FROM platform_references WHERE platform_reference_id = ?""",
            (reference_id,),
        ).fetchone()
        if reference is None:
            raise ValueError(f"platform reference not found: {reference_id}")
        if reference["resolved_account_id"] is None:
            raise ValueError("reference is not bound")
        latest = self.connection.execute(
            """SELECT decision, account_id FROM handle_binding_decisions
                WHERE platform_reference_id = ?
                ORDER BY handle_binding_decision_id DESC LIMIT 1""",
            (reference_id,),
        ).fetchone()
        if latest is None or latest["decision"] != "bound":
            raise ValueError("reference has no live binding decision")
        account_id = int(latest["account_id"])
        timestamp = now()
        with self.database.transaction():
            cursor = self.connection.execute(
                """INSERT INTO handle_binding_decisions
                       (platform_reference_id, account_id, decision, note, decided_at)
                   VALUES (?, ?, 'released', ?, ?)""",
                (reference_id, account_id, note, timestamp),
            )
            decision_id = int(cursor.lastrowid)
            _record_decision_provenance(
                self.connection,
                "handle_binding_decisions",
                decision_id,
                decision_author,
                policy_version,
                rule_id,
                _serialize_decision_inputs(inputs) if decision_author == "policy" else None,
            )
            self.connection.execute(
                """UPDATE platform_references SET resolved_account_id = NULL
                    WHERE platform_reference_id = ?""",
                (reference_id,),
            )
            untargeted = int(
                self.connection.execute(
                    """UPDATE attribution_match_candidates SET target_account_id = NULL
                        WHERE target_reference_id = ? AND current_state = 'pending'
                          AND target_account_id = ?""",
                    (reference_id, account_id),
                ).rowcount
            )
        return {
            "platform_reference_id": reference_id,
            "account_id": account_id,
            "decision_id": decision_id,
            "decision": "released",
            "candidates_untargeted": untargeted,
        }

    def rebuild_identity_component(
        self,
        subject_account_id: int | None = None,
        target_account_id: int | None = None,
        subject_attribution_id: int | None = None,
    ) -> None:
        """Recompute identity membership for the component touching the seed
        nodes, from confirmed candidates on both sides: account candidates
        (account-account edges) and attribution candidates (entity-account
        edges).  Account-only behavior is unchanged; entity members join the
        same recompute so account-side merges can never orphan them."""
        involved_accounts: set[int] = set()
        involved_entities: set[int] = set()
        if subject_account_id is not None:
            involved_accounts.add(int(subject_account_id))
        if target_account_id is not None:
            involved_accounts.add(int(target_account_id))
        if subject_attribution_id is not None:
            involved_entities.add(int(subject_attribution_id))
        seed_identities: set[int] = set()
        for account_id in involved_accounts:
            row = self.connection.execute(
                "SELECT identity_id FROM identity_accounts WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            if row is not None:
                seed_identities.add(int(row[0]))
        for entity_id in involved_entities:
            row = self.connection.execute(
                """SELECT identity_id FROM identity_attribution_entities
                   WHERE attribution_entity_id = ?""",
                (entity_id,),
            ).fetchone()
            if row is not None:
                seed_identities.add(int(row[0]))
        old_account_groups: dict[int, int] = {}
        old_entity_groups: dict[int, int] = {}
        for identity_id in seed_identities:
            for item in self.connection.execute(
                "SELECT account_id FROM identity_accounts WHERE identity_id = ?",
                (identity_id,),
            ):
                involved_accounts.add(int(item["account_id"]))
                old_account_groups[int(item["account_id"])] = identity_id
            for item in self.connection.execute(
                """SELECT attribution_entity_id FROM identity_attribution_entities
                   WHERE identity_id = ?""",
                (identity_id,),
            ):
                involved_entities.add(int(item["attribution_entity_id"]))
                old_entity_groups[int(item["attribution_entity_id"])] = identity_id
        account_edges = [
            dict(row)
            for row in self.connection.execute(
                """SELECT c.account_candidate_id, c.subject_account_id, c.target_account_id,
                          (SELECT d.account_decision_id FROM account_candidate_decisions d
                           WHERE d.account_candidate_id = c.account_candidate_id
                             AND d.decision = 'confirmed'
                           ORDER BY d.account_decision_id DESC LIMIT 1) AS decision_id
                   FROM account_match_candidates c
                   WHERE c.current_state = 'confirmed' AND c.relation_kind = 'same_identity'
                     AND c.target_account_id IS NOT NULL"""
            )
        ]
        attribution_edges = [
            dict(row)
            for row in self.connection.execute(
                """SELECT c.attribution_candidate_id, c.subject_attribution_id,
                          c.target_account_id,
                          (SELECT d.attribution_decision_id
                             FROM attribution_candidate_decisions d
                            WHERE d.attribution_candidate_id = c.attribution_candidate_id
                              AND d.decision = 'confirmed'
                            ORDER BY d.attribution_decision_id DESC LIMIT 1) AS decision_id
                   FROM attribution_match_candidates c
                   WHERE c.current_state = 'confirmed' AND c.relation_kind = 'same_identity'
                     AND c.target_account_id IS NOT NULL"""
            )
        ]
        entity_pair_edges = [
            dict(row)
            for row in self.connection.execute(
                """SELECT c.attribution_candidate_id, c.subject_attribution_id,
                          c.target_attribution_id,
                          (SELECT d.attribution_decision_id
                             FROM attribution_candidate_decisions d
                            WHERE d.attribution_candidate_id = c.attribution_candidate_id
                              AND d.decision = 'confirmed'
                            ORDER BY d.attribution_decision_id DESC LIMIT 1) AS decision_id
                   FROM attribution_match_candidates c
                   WHERE c.current_state = 'confirmed' AND c.relation_kind = 'same_identity'
                     AND c.target_attribution_id IS NOT NULL"""
            )
        ]
        changed = True
        while changed:
            changed = False
            for edge in account_edges:
                endpoints = {
                    int(edge["subject_account_id"]),
                    int(edge["target_account_id"]),
                }
                if endpoints & involved_accounts and not endpoints <= involved_accounts:
                    involved_accounts.update(endpoints)
                    changed = True
            for edge in attribution_edges:
                entity = int(edge["subject_attribution_id"])
                account = int(edge["target_account_id"])
                touches = entity in involved_entities or account in involved_accounts
                contained = entity in involved_entities and account in involved_accounts
                if touches and not contained:
                    involved_entities.add(entity)
                    involved_accounts.add(account)
                    changed = True
            for edge in entity_pair_edges:
                endpoints = {
                    int(edge["subject_attribution_id"]),
                    int(edge["target_attribution_id"]),
                }
                if endpoints & involved_entities and not endpoints <= involved_entities:
                    involved_entities.update(endpoints)
                    changed = True
        if not involved_accounts and not involved_entities:
            return
        if involved_accounts:
            placeholders = ",".join("?" for _ in involved_accounts)
            self.connection.execute(
                f"DELETE FROM identity_accounts WHERE account_id IN ({placeholders})",
                tuple(involved_accounts),
            )
        if involved_entities:
            placeholders = ",".join("?" for _ in involved_entities)
            self.connection.execute(
                f"""DELETE FROM identity_attribution_entities
                    WHERE attribution_entity_id IN ({placeholders})""",
                tuple(involved_entities),
            )
        account_edges = [
            edge
            for edge in account_edges
            if int(edge["subject_account_id"]) in involved_accounts
            or int(edge["target_account_id"]) in involved_accounts
        ]
        attribution_edges = [
            edge
            for edge in attribution_edges
            if int(edge["subject_attribution_id"]) in involved_entities
            or int(edge["target_account_id"]) in involved_accounts
        ]
        entity_pair_edges = [
            edge
            for edge in entity_pair_edges
            if int(edge["subject_attribution_id"]) in involved_entities
            or int(edge["target_attribution_id"]) in involved_entities
        ]
        parent: dict[tuple[str, int], tuple[str, int]] = {}

        def find(node: tuple[str, int]) -> tuple[str, int]:
            parent.setdefault(node, node)
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        for edge in account_edges:
            first = ("a", int(edge["subject_account_id"]))
            second = ("a", int(edge["target_account_id"]))
            first_root, second_root = find(first), find(second)
            if first_root != second_root:
                parent[second_root] = first_root
        for edge in attribution_edges:
            first = ("e", int(edge["subject_attribution_id"]))
            second = ("a", int(edge["target_account_id"]))
            first_root, second_root = find(first), find(second)
            if first_root != second_root:
                parent[second_root] = first_root
        for edge in entity_pair_edges:
            first = ("e", int(edge["subject_attribution_id"]))
            second = ("e", int(edge["target_attribution_id"]))
            first_root, second_root = find(first), find(second)
            if first_root != second_root:
                parent[second_root] = first_root
        components: dict[tuple[str, int], list[tuple[str, int]]] = {}
        for node in parent:
            components.setdefault(find(node), []).append(node)
        used_identities: set[int] = set()
        for nodes in components.values():
            candidate_identities = [
                old_account_groups[member_id]
                for side, member_id in nodes
                if side == "a" and member_id in old_account_groups
            ] + [
                old_entity_groups[member_id]
                for side, member_id in nodes
                if side == "e" and member_id in old_entity_groups
            ]
            identity_id = next(
                (
                    old_identity
                    for old_identity in candidate_identities
                    if old_identity not in used_identities
                ),
                None,
            )
            if identity_id is None:
                identity_id = int(
                    self.connection.execute(
                        "INSERT INTO identities (created_at) VALUES (?)", (now(),)
                    ).lastrowid
                )
            used_identities.add(identity_id)
            for side, member_id in nodes:
                if side == "a":
                    evidence = next(
                        (
                            edge
                            for edge in account_edges
                            if member_id
                            in {
                                int(edge["subject_account_id"]),
                                int(edge["target_account_id"]),
                            }
                        ),
                        None,
                    )
                    if evidence is not None:
                        candidate_id = evidence["account_candidate_id"]
                        decision = evidence["decision_id"]
                    else:
                        # Membered only through an attribution claim: the
                        # attribution membership row carries the provenance.
                        candidate_id = None
                        decision = None
                    self.connection.execute(
                        """INSERT INTO identity_accounts
                           (identity_id, account_id, account_candidate_id, decision_id,
                            added_at)
                           VALUES (?, ?, ?, ?, ?)""",
                        (identity_id, member_id, candidate_id, decision, now()),
                    )
                else:
                    evidence = next(
                        (
                            edge
                            for edge in attribution_edges
                            if member_id == int(edge["subject_attribution_id"])
                        ),
                        None,
                    )
                    if evidence is None:
                        evidence = next(
                            (
                                edge
                                for edge in entity_pair_edges
                                if member_id
                                in {
                                    int(edge["subject_attribution_id"]),
                                    int(edge["target_attribution_id"]),
                                }
                            ),
                            None,
                        )
                    if evidence is None:
                        # No remaining confirmed edge holds this entity:
                        # the rebuild drops its membership by not re-inserting
                        # it (membership is derived from confirmed candidates).
                        continue
                    self.connection.execute(
                        """INSERT INTO identity_attribution_entities
                           (identity_id, attribution_entity_id, attribution_candidate_id,
                            decision_id, added_at)
                           VALUES (?, ?, ?, ?, ?)""",
                        (
                            identity_id,
                            member_id,
                            evidence["attribution_candidate_id"],
                            evidence["decision_id"],
                            now(),
                        ),
                    )
        self.connection.execute(
            """DELETE FROM identities WHERE NOT EXISTS (
                   SELECT 1 FROM identity_accounts ia
                    WHERE ia.identity_id = identities.identity_id
               ) AND NOT EXISTS (
                   SELECT 1 FROM identity_attribution_entities iae
                    WHERE iae.identity_id = identities.identity_id
               )"""
        )
