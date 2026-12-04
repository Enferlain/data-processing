from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from media_catalog.scoring import STRENGTH_SCORES as STRENGTH_SCORES


def digest(*values: object) -> str:
    encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def find_identity_candidate(
    connection: sqlite3.Connection,
    subject_entity_id: int,
    target_kind: str,
    target_id: int,
) -> int | None:
    """Locate the existing ``same_identity`` candidate for one identity
    proposition — the candidate's identity is the PROPOSITION (subject
    entity x target), never the detector that discovered it (review round
    3, finding 1).

    Entity pairs are orientation-safe: a candidate holding the pair either
    way is the same proposition.  Entity-account propositions are
    directional: the subject is always the attribution entity.  Reference-
    and account-keyed generator rows participate through this lookup; the
    generator itself keeps its reference-provenance keys.
    """
    if target_kind == "attribution":
        row = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE relation_kind = 'same_identity'
                  AND ((subject_attribution_id = ? AND target_attribution_id = ?)
                    OR (subject_attribution_id = ? AND target_attribution_id = ?))""",
            (subject_entity_id, target_id, target_id, subject_entity_id),
        ).fetchone()
    elif target_kind == "account":
        row = connection.execute(
            """SELECT attribution_candidate_id FROM attribution_match_candidates
                WHERE relation_kind = 'same_identity'
                  AND subject_attribution_id = ? AND target_account_id = ?""",
            (subject_entity_id, target_id),
        ).fetchone()
    else:
        raise ValueError(f"unsupported identity target kind: {target_kind}")
    return int(row[0]) if row is not None else None


def identity_candidate_key(
    subject_entity_id: int,
    target_kind: str,
    target_id: int,
) -> str:
    """The canonical creation key for one identity proposition: any writer
    creating candidates through this key converges on one row per
    proposition.  Pairs are order-normalized; account propositions stay
    directional."""
    if target_kind == "attribution":
        low, high = sorted((subject_entity_id, target_id))
        return digest("identity-pair", low, high)
    if target_kind == "account":
        return digest("identity", subject_entity_id, "account", target_id)
    raise ValueError(f"unsupported identity target kind: {target_kind}")


def parse_match_ref(value: str) -> tuple[str, int]:
    kind, separator, raw_id = value.partition(":")
    if not separator or kind not in {"account", "attribution", "post"} or not raw_id.isdigit():
        raise ValueError(f"invalid candidate reference: {value}")
    return kind, int(raw_id)


def now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def public_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if parsed.port is not None:
            host = f"{host}:{parsed.port}"
    except ValueError:
        return "<invalid-url>"
    safe_keys = {"page", "s", "id"}
    query = urlencode(
        [
            (key, item if key.lower() in safe_keys else "<redacted>")
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
        ],
        doseq=True,
    )
    return urlunsplit((parsed.scheme, host, parsed.path, query, ""))
