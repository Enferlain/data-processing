from __future__ import annotations

from typing import Any

from media_catalog.discovery.support import parse_match_ref, public_url
from media_catalog.records import validate_review_state


class DiscoveryQueries:
    """Read-only link and match queries used by the catalog CLI."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def links(self, **filters: object) -> dict[str, object]:
        clauses: list[str] = []
        parameters: list[object] = []
        mapping = {
            "subject_kind": "lo.subject_kind",
            "source_context": "lo.source_context",
            "platform": "p.platform_key",
            "instance": "pr.instance_host",
            "object_kind": "pr.object_kind",
            "state": "el.resolution_state",
        }
        for key, column in mapping.items():
            if filters.get(key) is not None:
                clauses.append(f"{column} = ?")
                parameters.append(filters[key])
        if filters.get("subject_id") is not None:
            clauses.append(
                "(lo.subject_account_id = ? OR lo.subject_post_id = ?"
                " OR lo.subject_attribution_id = ?)"
            )
            parameters.extend((filters["subject_id"], filters["subject_id"], filters["subject_id"]))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.connection.execute(
            f"""SELECT lo.link_observation_id, lo.subject_kind, lo.subject_account_id,
                       lo.subject_post_id, lo.subject_attribution_id,
                       lo.source_context, lo.original_url, lo.json_path,
                       el.canonical_url, el.resolution_state, el.resolution_reason,
                       p.platform_key, pr.instance_host, pr.object_kind, pr.identifier_kind,
                       pr.native_identifier,
                       pr.canonical_target_url
                FROM link_observations lo JOIN external_links el USING (external_link_id)
                LEFT JOIN external_link_references elr USING (external_link_id)
                LEFT JOIN platform_references pr USING (platform_reference_id)
                LEFT JOIN platforms p ON p.platform_id = pr.platform_id
                {where} ORDER BY lo.link_observation_id""",
            parameters,
        )
        results = [dict(row) for row in rows]
        for item in results:
            for field in ("original_url", "canonical_url", "canonical_target_url"):
                if item[field] is not None:
                    item[field] = public_url(str(item[field]))
        return {
            "filters": {key: value for key, value in filters.items() if value is not None},
            "results": results,
        }

    def candidates(self, *, kind: str | None = None, state: str | None = None) -> dict[str, object]:
        if state is not None:
            validate_review_state(state)
        kinds = (kind,) if kind else ("account", "attribution", "post")
        results: list[dict[str, Any]] = []
        for selected in kinds:
            if selected not in {"account", "attribution", "post"}:
                raise ValueError(f"unsupported candidate kind: {selected}")
            table = f"{selected}_match_candidates"
            id_column = f"{selected}_candidate_id"
            decision_table = f"{selected}_candidate_decisions"
            decision_id = f"{selected}_decision_id"
            sql = (
                f"SELECT c.*, ("
                f"  SELECT d.evidence_generation FROM {decision_table} d"
                f"  WHERE d.{id_column} = c.{id_column}"
                f"  ORDER BY d.{decision_id} DESC LIMIT 1"
                f") AS latest_decision_generation FROM {table} c"
            )
            parameters: tuple[object, ...] = ()
            if state:
                sql += " WHERE c.current_state = ?"
                parameters = (state,)
            sql += f" ORDER BY c.score DESC, c.{id_column}"
            for row in self.connection.execute(sql, parameters):
                item = dict(row)
                decided_generation = item.pop("latest_decision_generation")
                # Decided candidates whose evidence grew after the decision
                # are flagged for reconsideration (finding 6e); the state
                # itself never changes without review.
                item["new_evidence_since_decision"] = decided_generation is not None and int(
                    decided_generation
                ) < int(item["evidence_generation"])
                item["kind"] = selected
                item["match_ref"] = f"{selected}:{item[id_column]}"
                results.append(item)
        return {"filters": {"kind": kind, "state": state}, "results": results}

    def candidate(self, match_ref: str) -> dict[str, object]:
        kind, candidate_id = parse_match_ref(match_ref)
        table = f"{kind}_match_candidates"
        id_column = f"{kind}_candidate_id"
        row = self.connection.execute(
            f"SELECT * FROM {table} WHERE {id_column} = ?", (candidate_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"candidate not found: {match_ref}")
        join_table = f"{kind}_candidate_evidence"
        evidence = [
            dict(item)
            for item in self.connection.execute(
                f"""SELECT e.* FROM {join_table} ce
                    JOIN match_evidence e USING (evidence_id)
                    WHERE ce.{id_column} = ? ORDER BY e.evidence_id""",
                (candidate_id,),
            )
        ]
        decision_table = f"{kind}_candidate_decisions"
        history = [
            dict(item)
            for item in self.connection.execute(
                f"SELECT * FROM {decision_table} WHERE {id_column} = ? ORDER BY rowid",
                (candidate_id,),
            )
        ]
        identity: dict[str, Any] | None = None
        if kind == "attribution":
            identity = self._attribution_identity(int(row["subject_attribution_id"]))
        return {
            "match_ref": match_ref,
            "kind": kind,
            "candidate": dict(row),
            "evidence": evidence,
            "history": history,
            "identity": identity,
            "reconsideration": self._reconsideration(int(row["evidence_generation"]), history),
        }

    def _reconsideration(
        self,
        current_generation: int,
        history: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Whether evidence arrived after the latest decision (review round
        3, finding 6e): the decisions ledger snapshots the evidence
        generation at decision time, so growth past the latest decision's
        snapshot is new evidence.  Informational only — nothing reopens
        without an operator decision."""
        if not history:
            return {
                "decided": False,
                "last_decision": None,
                "decision_evidence_generation": None,
                "current_evidence_generation": current_generation,
                "new_evidence_since_decision": False,
            }
        latest = history[-1]
        decision_generation = int(latest["evidence_generation"])
        return {
            "decided": True,
            "last_decision": latest["decision"],
            "decision_evidence_generation": decision_generation,
            "current_evidence_generation": current_generation,
            "new_evidence_since_decision": current_generation > decision_generation,
        }

    def _attribution_identity(self, attribution_entity_id: int) -> dict[str, Any] | None:
        """The identity holding an attribution entity, with its members —
        confirmed attribution candidates join entities and accounts into one
        identity (bead data-processing-nw9)."""
        row = self.connection.execute(
            """SELECT identity_id FROM identity_attribution_entities
               WHERE attribution_entity_id = ?""",
            (attribution_entity_id,),
        ).fetchone()
        if row is None:
            return None
        identity_id = int(row[0])
        accounts = [
            {
                "account_id": int(item["account_id"]),
                "platform": str(item["platform_key"]),
                "native_account_id": str(item["native_account_id"]),
            }
            for item in self.connection.execute(
                """SELECT ia.account_id, p.platform_key, a.native_account_id
                     FROM identity_accounts ia
                     JOIN accounts a USING(account_id)
                     JOIN platforms p USING(platform_id)
                    WHERE ia.identity_id = ? ORDER BY ia.account_id""",
                (identity_id,),
            )
        ]
        entities = [
            {
                "attribution_entity_id": int(item["attribution_entity_id"]),
                "platform": str(item["platform_key"]),
                "provider_attribution_id": str(item["provider_attribution_id"]),
            }
            for item in self.connection.execute(
                """SELECT iae.attribution_entity_id, p.platform_key,
                          e.provider_attribution_id
                     FROM identity_attribution_entities iae
                     JOIN attribution_entities e
                       ON e.attribution_entity_id = iae.attribution_entity_id
                     JOIN platforms p ON p.platform_id = e.platform_id
                    WHERE iae.identity_id = ? ORDER BY iae.attribution_entity_id""",
                (identity_id,),
            )
        ]
        return {
            "identity_id": identity_id,
            "accounts": accounts,
            "attribution_entities": entities,
        }
