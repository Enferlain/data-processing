"""Read-only, deterministic target resolution for artist-library expansion."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

from media_catalog.adapters.danbooru.adapter import ADAPTER_VERSION as DANBOORU_ADAPTER_VERSION
from media_catalog.adapters.danbooru.config import AIBOORU, DANBOORU
from media_catalog.adapters.e621.config import (
    ADAPTER_VERSION as E621_ADAPTER_VERSION,
)
from media_catalog.adapters.e621.config import (
    PROVIDER_KEY as E621_PROVIDER_KEY,
)
from media_catalog.adapters.e621.config import (
    SCHEMA_VERSION as E621_SCHEMA_VERSION,
)
from media_catalog.adapters.pixiv.transport import PIXIV_ADAPTER_VERSION, PIXIV_SCHEMA_VERSION
from media_catalog.database import CatalogDatabase
from media_catalog.library.contracts import (
    ExpansionAuthority,
    ExpansionAuthorityMode,
    ExpansionCapability,
    ExpansionEstimate,
    ExpansionLimits,
    ExpansionTarget,
    ExpansionTargetChoice,
    ExpansionTargetKind,
    LibraryExpansionPlan,
)
from media_catalog.persistence.reads import read_connection
from media_catalog.persistence.support import stable_digest

DatabaseSource = CatalogDatabase | Path | str
MAX_EXCLUSIONS = 100
CAPABILITY_VERSION = "library-expansion-v1"

_CAPABILITIES = {
    ("pixiv", ExpansionTargetKind.ACCOUNT): ExpansionCapability(
        "pixiv-account-artworks",
        CAPABILITY_VERSION,
        "pixiv",
        ExpansionTargetKind.ACCOUNT,
        "list_account_posts",
        PIXIV_ADAPTER_VERSION,
        PIXIV_SCHEMA_VERSION,
        "pixiv-account-count",
    ),
    ("danbooru", ExpansionTargetKind.ATTRIBUTION): ExpansionCapability(
        "danbooru-attribution-posts",
        CAPABILITY_VERSION,
        "danbooru",
        ExpansionTargetKind.ATTRIBUTION,
        "list_account_posts",
        DANBOORU_ADAPTER_VERSION,
        DANBOORU.schema_version,
    ),
    ("aibooru", ExpansionTargetKind.ATTRIBUTION): ExpansionCapability(
        "aibooru-attribution-posts",
        CAPABILITY_VERSION,
        "aibooru",
        ExpansionTargetKind.ATTRIBUTION,
        "list_account_posts",
        DANBOORU_ADAPTER_VERSION,
        AIBOORU.schema_version,
    ),
    # e621 attribution enumeration resolves a single stable retained artist tag
    # (task 6.1).  The exact canonical artist tag is rendered privately by the
    # service; no count probe is declared (retained-count estimation is task 6.2).
    (E621_PROVIDER_KEY, ExpansionTargetKind.ATTRIBUTION): ExpansionCapability(
        "e621-attribution-posts",
        CAPABILITY_VERSION,
        E621_PROVIDER_KEY,
        ExpansionTargetKind.ATTRIBUTION,
        "list_account_posts",
        E621_ADAPTER_VERSION,
        E621_SCHEMA_VERSION,
    ),
}


def expansion_capability(
    provider: str, target_kind: ExpansionTargetKind
) -> ExpansionCapability | None:
    return _CAPABILITIES.get((provider, target_kind))


def target_capabilities(database: DatabaseSource, target: str) -> dict[str, object]:
    """Offline enumeration-capability view for one stable account or attribution target."""
    with read_connection(database) as connection:
        kind, database_id = _parse_reference(target, label="capabilities target")
        if kind == "post":
            raise ValueError("capabilities target must use account:ID or attribution:ID")
        if kind == "account":
            row = connection.execute(
                """SELECT a.availability, p.platform_key
                     FROM accounts a JOIN platforms p USING(platform_id)
                    WHERE a.account_id = ?""",
                (database_id,),
            ).fetchone()
            if row is None:
                raise ValueError("capabilities target account not found")
        else:
            row = connection.execute(
                """SELECT ae.availability, p.platform_key
                     FROM attribution_entities ae JOIN platforms p USING(platform_id)
                    WHERE ae.attribution_entity_id = ?""",
                (database_id,),
            ).fetchone()
            if row is None:
                raise ValueError("capabilities target attribution not found")
        provider = str(row["platform_key"])
        target_kind = (
            ExpansionTargetKind.ACCOUNT if kind == "account" else ExpansionTargetKind.ATTRIBUTION
        )
        capability = expansion_capability(provider, target_kind)
        view: dict[str, object] = {
            "target": {
                "kind": kind,
                "catalog_id": database_id,
                "provider": provider,
                "availability": str(row["availability"]),
                "reference": f"{kind}:{database_id}",
            },
            "supported": capability is not None,
        }
        if capability is None:
            view["reason"] = f"no enumeration capability for {kind} targets on {provider}"
        else:
            view["capability"] = capability.as_dict()
        return view


def _parse_reference(value: str, *, label: str) -> tuple[str, int]:
    kind, separator, raw_id = value.strip().partition(":")
    if not separator or kind not in {"account", "post", "attribution"} or not raw_id.isdecimal():
        raise ValueError(f"{label} must use account:ID, post:ID, or attribution:ID")
    database_id = int(raw_id)
    if database_id <= 0:
        raise ValueError(f"{label} ID must be positive")
    return kind, database_id


def _account_target(connection: sqlite3.Connection, account_id: int) -> ExpansionTarget:
    row = connection.execute(
        """SELECT a.account_id, a.native_account_id, a.availability, a.last_seen_at,
                  p.platform_key, s.account_snapshot_id, s.observed_at, s.snapshot_digest,
                  s.raw_observation_id
             FROM accounts a JOIN platforms p USING(platform_id)
             LEFT JOIN account_snapshots s ON s.account_snapshot_id = (
                 SELECT latest.account_snapshot_id FROM account_snapshots latest
                  WHERE latest.account_id = a.account_id
                  ORDER BY latest.observed_at DESC, latest.account_snapshot_id DESC LIMIT 1
             )
            WHERE a.account_id = ?""",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError("expansion target account not found")
    capability = expansion_capability(str(row["platform_key"]), ExpansionTargetKind.ACCOUNT)
    if capability is None:
        raise ValueError("unsupported account expansion target")
    revision = stable_digest(
        row["account_id"],
        row["platform_key"],
        row["native_account_id"],
        row["availability"],
        row["last_seen_at"],
        row["account_snapshot_id"],
        row["observed_at"],
        row["snapshot_digest"],
        row["raw_observation_id"],
    )
    return ExpansionTarget(
        ExpansionTargetKind.ACCOUNT,
        int(row["account_id"]),
        str(row["platform_key"]),
        "",
        str(row["native_account_id"]),
        str(row["availability"]),
        revision,
        capability,
    )


def _attribution_target(connection: sqlite3.Connection, attribution_id: int) -> ExpansionTarget:
    row = connection.execute(
        """SELECT ae.attribution_entity_id, ae.instance_host,
                  ae.provider_attribution_id, ae.adapter_version, ae.availability,
                  ae.last_seen_at, p.platform_key,
                  s.attribution_snapshot_id, s.observed_at, s.snapshot_digest,
                  s.raw_observation_id, name.attribution_name_id,
                  name.name AS primary_name, name.observed_at AS name_observed_at,
                  name.raw_observation_id AS name_raw_observation_id
             FROM attribution_entities ae JOIN platforms p USING(platform_id)
             LEFT JOIN attribution_snapshots s ON s.attribution_snapshot_id = (
                 SELECT latest.attribution_snapshot_id FROM attribution_snapshots latest
                  WHERE latest.attribution_entity_id = ae.attribution_entity_id
                  ORDER BY latest.observed_at DESC, latest.attribution_snapshot_id DESC LIMIT 1
             )
             LEFT JOIN attribution_names name ON name.attribution_name_id = (
                 SELECT latest_name.attribution_name_id FROM attribution_names latest_name
                  WHERE latest_name.attribution_entity_id = ae.attribution_entity_id
                    AND latest_name.name_kind = 'primary'
                  ORDER BY latest_name.observed_at DESC,
                           latest_name.attribution_name_id DESC LIMIT 1
             )
            WHERE ae.attribution_entity_id = ?""",
        (attribution_id,),
    ).fetchone()
    if row is None:
        raise ValueError("expansion target attribution not found")
    platform_key = str(row["platform_key"])
    capability = expansion_capability(platform_key, ExpansionTargetKind.ATTRIBUTION)
    if capability is None:
        raise ValueError("unsupported attribution expansion target")
    if platform_key == E621_PROVIDER_KEY:
        return _e621_attribution_target(connection, row, capability)
    if row["primary_name"] is None:
        raise ValueError("attribution expansion target has no current primary name")
    revision = stable_digest(
        row["attribution_entity_id"],
        row["platform_key"],
        row["instance_host"],
        row["provider_attribution_id"],
        row["adapter_version"],
        row["availability"],
        row["last_seen_at"],
        row["attribution_snapshot_id"],
        row["observed_at"],
        row["snapshot_digest"],
        row["raw_observation_id"],
        row["attribution_name_id"],
        row["primary_name"],
        row["name_observed_at"],
        row["name_raw_observation_id"],
    )
    return ExpansionTarget(
        ExpansionTargetKind.ATTRIBUTION,
        int(row["attribution_entity_id"]),
        str(row["platform_key"]),
        str(row["instance_host"]),
        str(row["provider_attribution_id"]),
        str(row["availability"]),
        revision,
        capability,
    )


def e621_tag_provider_id(provider_attribution_id: str) -> str:
    """Return the positive numeric tag id carried by a ``tag:<ID>`` identity.

    Only the exact ``tag:<positive numeric provider tag id>`` form is an
    executable e621 attribution target.  Alias ids (``alias:<ID>``) and direct
    artist-record ids (plain numerics) deliberately fail closed here.
    """

    kind, separator, raw_id = provider_attribution_id.partition(":")
    if kind != "tag" or not separator or not raw_id.isdecimal():
        raise ValueError("e621 attribution target must use a stable tag:<ID> identity")
    if int(raw_id) <= 0:
        raise ValueError("e621 attribution target tag id must be positive")
    return raw_id


def _linked_e621_tag_provider_id(connection: sqlite3.Connection, attribution_entity_id: int) -> str:
    """The provider tag id of exactly one distinct artist-category tag
    linked to the entity: a plain-numeric e621 artist record resolves
    through its retained canonical tag link (attribution_tag_links, any
    basis).  Zero links, several distinct tags, or a linked tag without a
    provider id fail closed (operator review finding 4b)."""
    rows = connection.execute(
        """SELECT DISTINCT tag.provider_tag_id
             FROM attribution_tag_links atl
             JOIN tags tag ON tag.tag_id = atl.tag_id
             JOIN platforms platform ON platform.platform_id = tag.platform_id
            WHERE atl.attribution_entity_id = ?
              AND platform.platform_key = ?
              AND tag.category = 'artist'
            ORDER BY tag.provider_tag_id""",
        (attribution_entity_id, E621_PROVIDER_KEY),
    ).fetchall()
    if not rows:
        raise ValueError("e621 attribution target has no retained artist tag link")
    if len(rows) > 1:
        raise ValueError("e621 attribution target has ambiguous artist tag links")
    provider_tag_id = rows[0]["provider_tag_id"]
    if provider_tag_id is None:
        raise ValueError("e621 attribution target's linked artist tag has no provider tag id")
    return str(provider_tag_id)


def _e621_attribution_target(
    connection: sqlite3.Connection, row: sqlite3.Row, capability: ExpansionCapability
) -> ExpansionTarget:
    """Resolve an e621 attribution target against its retained artist tag only."""

    provider_attribution_id = str(row["provider_attribution_id"])
    native_identity = provider_attribution_id
    try:
        tag_provider_id = e621_tag_provider_id(provider_attribution_id)
    except ValueError:
        if not provider_attribution_id.isdecimal():
            raise
        # A plain-numeric artist record (a promoted lead or an early fetch)
        # resolves through its retained canonical tag link (operator
        # review finding 4b); zero or ambiguous links fail closed.  The
        # resolved enumeration identity is the TAG, so estimates and the
        # render path see the same stable tag:<ID> form as direct targets.
        tag_provider_id = _linked_e621_tag_provider_id(
            connection, int(row["attribution_entity_id"])
        )
        native_identity = f"tag:{tag_provider_id}"
    tag = connection.execute(
        """SELECT tag.tag_id, tag.name, tag.category, tag.native_category,
                  tag.native_category_code, tag.normalization_version, tag.post_count,
                  tag.is_locked, tag.last_observed_at, tag.raw_observation_id,
                  tag.provider_tag_id
             FROM tags tag JOIN platforms platform USING(platform_id)
            WHERE platform.platform_key = ? AND tag.provider_tag_id = ?""",
        (E621_PROVIDER_KEY, tag_provider_id),
    ).fetchone()
    if tag is None:
        raise ValueError("e621 attribution target has no retained artist tag")
    if str(tag["category"]) != "artist" or str(tag["native_category"]) != "artist":
        raise ValueError("e621 attribution target tag is not a current artist tag")
    canonical_name = str(tag["name"])
    if not canonical_name.strip():
        raise ValueError("e621 attribution target tag has no canonical name")
    availability = str(row["availability"])
    if availability != "available":
        raise ValueError("e621 attribution target is not available for enumeration")
    aliases = _e621_tag_alias_state(connection, canonical_name)
    observation = _e621_latest_tag_observation(connection, int(tag["tag_id"]))
    revision = _e621_attribution_revision(
        row, tag, provider_attribution_id, availability, aliases, observation
    )
    return ExpansionTarget(
        ExpansionTargetKind.ATTRIBUTION,
        int(row["attribution_entity_id"]),
        E621_PROVIDER_KEY,
        str(row["instance_host"]),
        native_identity,
        availability,
        revision,
        capability,
    )


def _e621_tag_alias_state(
    connection: sqlite3.Connection, canonical_name: str
) -> tuple[tuple[object, ...], ...]:
    """Retained e621 alias observations involving a canonical artist tag.

    Aliases are directed antecedent->consequent provider facts.  Only the
    latest immutable observation for each provider alias id is current; an old
    active observation must not keep redirecting a later deleted/pending alias.
    The complete latest row is retained in the target revision so every
    material alias fact invalidates a stale plan.  Rows are returned in a
    deterministic provider-id/observation-id order.
    """

    return tuple(
        tuple(item)
        for item in connection.execute(
            """WITH latest AS (
                   SELECT ta.tag_alias_observation_id, ta.provider_alias_id,
                          ta.antecedent_name, ta.consequent_name, ta.status,
                          ta.post_count, ta.creator_id, ta.created_at, ta.updated_at,
                          ta.reason, ta.forum_topic_id, ta.observed_at,
                          ta.raw_observation_id, ta.observation_digest,
                          ROW_NUMBER() OVER (
                              PARTITION BY ta.provider_alias_id
                              ORDER BY ta.observed_at DESC,
                                       ta.tag_alias_observation_id DESC
                          ) AS row_number
                     FROM tag_alias_observations ta
                     JOIN platforms platform USING(platform_id)
                    WHERE platform.platform_key = ?
               )
               SELECT provider_alias_id, antecedent_name, consequent_name, status,
                      post_count, creator_id, created_at, updated_at, reason,
                      forum_topic_id, observed_at, raw_observation_id,
                      observation_digest, tag_alias_observation_id
                 FROM latest
                WHERE row_number = 1
                  AND (antecedent_name = ? OR consequent_name = ?)
                ORDER BY provider_alias_id, tag_alias_observation_id""",
            (E621_PROVIDER_KEY, canonical_name, canonical_name),
        )
    )


def _e621_latest_tag_observation(connection: sqlite3.Connection, tag_id: int) -> sqlite3.Row | None:
    """Return the latest immutable observation for one retained e621 tag."""

    return connection.execute(
        """SELECT tag_observation_id, tag_id, observed_at, provider_tag_id,
                  native_category, native_category_code, post_count, is_locked,
                  created_at, updated_at, raw_observation_id, observation_digest
             FROM tag_observations
            WHERE tag_id = ?
            ORDER BY observed_at DESC, tag_observation_id DESC
            LIMIT 1""",
        (tag_id,),
    ).fetchone()


def _e621_observation_matches_projection(tag: sqlite3.Row, observation: sqlite3.Row) -> bool:
    """Check that mutable tag projection still reflects its latest observation."""

    for projection, retained in (
        ("provider_tag_id", "provider_tag_id"),
        ("native_category", "native_category"),
        ("native_category_code", "native_category_code"),
        ("post_count", "post_count"),
        ("is_locked", "is_locked"),
        ("last_observed_at", "observed_at"),
        ("raw_observation_id", "raw_observation_id"),
    ):
        if tag[projection] != observation[retained]:
            return False
    return True


def _e621_attribution_revision(
    row: sqlite3.Row,
    tag: sqlite3.Row,
    provider_attribution_id: str,
    availability: str,
    aliases: tuple[tuple[object, ...], ...],
    observation: sqlite3.Row | None,
) -> str:
    """Revision for a retained e621 artist tag.

    Binds the retained tag identity (catalog and provider ids), the current
    canonical tag name, the current artist category, the retained ``post_count``
    count observation, and every retained alias observation involving the tag.
    A stable provider tag id is introduced only by ``upsert_tag_record``, which
    also writes its immutable standalone observation. Its observation time/raw id
    provide provenance without allowing later post-tag observations to stale an
    otherwise compatible expansion plan. Any material count, identity, category,
    or alias change still invalidates the plan before execution.
    """

    if observation is None:
        raise ValueError("e621 attribution target has no standalone tag observation")
    return stable_digest(
        "e621-attribution",
        row["attribution_entity_id"],
        E621_PROVIDER_KEY,
        row["instance_host"],
        provider_attribution_id,
        row["adapter_version"],
        availability,
        row["last_seen_at"],
        tag["tag_id"],
        tag["name"],
        tag["category"],
        tag["native_category"],
        tag["native_category_code"],
        tag["normalization_version"],
        tag["is_locked"],
        observation["observed_at"],
        observation["raw_observation_id"],
        tag["post_count"],
        tuple(observation),
        aliases,
    )


def _seed_revision(connection: sqlite3.Connection, kind: str, database_id: int) -> str:
    if kind == "account":
        return _account_seed_revision(connection, database_id)
    if kind == "attribution":
        return _attribution_seed_revision(connection, database_id)
    row = connection.execute(
        """SELECT post.post_id, platform.platform_key, post.native_post_id,
                  post.canonical_url, post.updated_at, post.last_seen_at,
                  post.raw_observation_id
             FROM posts post JOIN platforms platform USING(platform_id)
            WHERE post.post_id = ?""",
        (database_id,),
    ).fetchone()
    if row is None:
        raise ValueError("expansion seed post not found")
    participant_rows = tuple(
        tuple(item)
        for item in connection.execute(
            """SELECT account_id, role, review_state, raw_observation_id
                 FROM post_participants WHERE post_id = ?
                ORDER BY account_id, role""",
            (database_id,),
        )
    )
    reference_rows = tuple(
        tuple(item)
        for item in connection.execute(
            """SELECT per.post_external_reference_id, per.raw_observation_id,
                      pr.platform_reference_id, pr.instance_host, pr.object_kind,
                      pr.identifier_kind, pr.native_identifier
                 FROM post_external_references per
                 LEFT JOIN platform_references pr USING(platform_reference_id)
                WHERE per.post_id = ?
                ORDER BY per.post_external_reference_id""",
            (database_id,),
        )
    )
    return stable_digest(tuple(row), participant_rows, reference_rows)


def _account_seed_revision(connection: sqlite3.Connection, account_id: int) -> str:
    row = connection.execute(
        """SELECT a.account_id, p.platform_key, a.native_account_id, a.availability,
                  a.last_seen_at, s.account_snapshot_id, s.observed_at,
                  s.snapshot_digest, s.raw_observation_id
             FROM accounts a JOIN platforms p USING(platform_id)
             LEFT JOIN account_snapshots s ON s.account_snapshot_id = (
                 SELECT latest.account_snapshot_id FROM account_snapshots latest
                  WHERE latest.account_id = a.account_id
                  ORDER BY latest.observed_at DESC, latest.account_snapshot_id DESC LIMIT 1
             ) WHERE a.account_id = ?""",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError("expansion seed account not found")
    return stable_digest(tuple(row))


def _attribution_seed_revision(connection: sqlite3.Connection, attribution_id: int) -> str:
    """Stable digest over an entity seed: the entity row, its latest
    snapshot, and its latest primary name (the identity-join inputs)."""
    row = connection.execute(
        """SELECT ae.attribution_entity_id, p.platform_key, ae.instance_host,
                  ae.provider_attribution_id, ae.adapter_version, ae.availability,
                  ae.last_seen_at, s.attribution_snapshot_id, s.observed_at,
                  s.snapshot_digest, s.raw_observation_id,
                  name.attribution_name_id, name.name,
                  name.observed_at AS name_observed_at,
                  name.raw_observation_id AS name_raw_observation_id
             FROM attribution_entities ae
             JOIN platforms p ON p.platform_id = ae.platform_id
             LEFT JOIN attribution_snapshots s ON s.attribution_snapshot_id = (
                 SELECT latest.attribution_snapshot_id FROM attribution_snapshots latest
                  WHERE latest.attribution_entity_id = ae.attribution_entity_id
                  ORDER BY latest.observed_at DESC, latest.attribution_snapshot_id DESC
                  LIMIT 1
             )
             LEFT JOIN attribution_names name ON name.attribution_name_id = (
                 SELECT latest_name.attribution_name_id FROM attribution_names latest_name
                  WHERE latest_name.attribution_entity_id = ae.attribution_entity_id
                    AND latest_name.name_kind = 'primary'
                  ORDER BY latest_name.observed_at DESC,
                           latest_name.attribution_name_id DESC LIMIT 1
             ) WHERE ae.attribution_entity_id = ?""",
        (attribution_id,),
    ).fetchone()
    if row is None:
        raise ValueError("expansion seed attribution not found")
    return stable_digest(tuple(row))


def _seed_identity_ids(
    connection: sqlite3.Connection, seed_kind: str, seed_id: int
) -> tuple[int, ...]:
    """Identities holding the seed as a member (account or entity)."""
    if seed_kind == "account":
        rows = connection.execute(
            "SELECT DISTINCT identity_id FROM identity_accounts WHERE account_id = ?",
            (seed_id,),
        )
    else:
        rows = connection.execute(
            """SELECT DISTINCT identity_id FROM identity_attribution_entities
                WHERE attribution_entity_id = ?""",
            (seed_id,),
        )
    return tuple(int(row[0]) for row in rows)


def _identity_account_members(
    connection: sqlite3.Connection, identity_ids: tuple[int, ...]
) -> list[sqlite3.Row]:
    """Every account member of the identities with its REAL provenance: the
    account candidate/decision when the membership came through an account
    candidate, else the CONNECTING attribution candidate/decision — a
    confirmed candidate whose target is this account and whose subject
    entity belongs to the same identity (memberships created by attribution
    confirmations carry NULL account provenance; operator review round 2,
    finding 3 — an unrelated identity decision is never cited)."""
    if not identity_ids:
        return []
    placeholders = ",".join("?" * len(identity_ids))
    return connection.execute(
        f"""SELECT ia.account_id,
                   ia.account_candidate_id AS account_candidate_id,
                   ia.decision_id AS account_decision_id,
                   (SELECT c.attribution_candidate_id
                      FROM attribution_match_candidates c
                      JOIN identity_attribution_entities iae
                        ON iae.attribution_entity_id = c.subject_attribution_id
                       AND iae.identity_id = ia.identity_id
                     WHERE c.target_account_id = ia.account_id
                       AND c.current_state = 'confirmed'
                     ORDER BY c.attribution_candidate_id DESC LIMIT 1)
                       AS attribution_candidate_id,
                   (SELECT d.attribution_decision_id
                      FROM attribution_candidate_decisions d
                     WHERE d.attribution_candidate_id = (
                           SELECT c2.attribution_candidate_id
                             FROM attribution_match_candidates c2
                             JOIN identity_attribution_entities iae2
                               ON iae2.attribution_entity_id = c2.subject_attribution_id
                              AND iae2.identity_id = ia.identity_id
                            WHERE c2.target_account_id = ia.account_id
                              AND c2.current_state = 'confirmed'
                            ORDER BY c2.attribution_candidate_id DESC LIMIT 1)
                       AND d.decision = 'confirmed'
                     ORDER BY d.attribution_decision_id DESC LIMIT 1)
                       AS attribution_decision_id
              FROM identity_accounts ia
             WHERE ia.identity_id IN ({placeholders})
             ORDER BY ia.account_id""",
        identity_ids,
    ).fetchall()


def _identity_entity_members(
    connection: sqlite3.Connection, identity_ids: tuple[int, ...]
) -> list[sqlite3.Row]:
    """Every attribution-entity member of the identities (entity
    memberships always carry their confirming candidate and decision)."""
    if not identity_ids:
        return []
    placeholders = ",".join("?" * len(identity_ids))
    return connection.execute(
        f"""SELECT iae.attribution_entity_id, iae.attribution_candidate_id,
                   iae.decision_id AS attribution_decision_id
              FROM identity_attribution_entities iae
             WHERE iae.identity_id IN ({placeholders})
             ORDER BY iae.attribution_entity_id""",
        identity_ids,
    ).fetchall()


def _account_member_reference(row: sqlite3.Row) -> str | None:
    """The CONFIRMED reference for one account member: whichever candidate
    and decision actually made the membership — account provenance first,
    then the identity's confirming attribution decision.  None when the
    membership carries no provenance on either side (defensive: the rebuild
    never leaves such rows)."""
    if row["account_candidate_id"] is not None:
        return (
            f"account_candidate:{row['account_candidate_id']}/decision:{row['account_decision_id']}"
        )
    if row["attribution_candidate_id"] is not None:
        return (
            f"attribution_candidate:{row['attribution_candidate_id']}"
            f"/decision:{row['attribution_decision_id']}"
        )
    return None


def _entity_member_reference(row: sqlite3.Row) -> str:
    return (
        f"attribution_candidate:{row['attribution_candidate_id']}"
        f"/decision:{row['attribution_decision_id']}"
    )


def _choice(
    target: ExpansionTarget,
    authority: ExpansionAuthority,
    source_kind: str,
    source_reference: str,
) -> ExpansionTargetChoice:
    return ExpansionTargetChoice(target, authority, source_kind, source_reference)


def _candidate_choices(
    connection: sqlite3.Connection, seed_kind: str, seed_id: int
) -> tuple[list[ExpansionTargetChoice], list[dict[str, str]]]:
    choices: list[ExpansionTargetChoice] = []
    exclusions: list[dict[str, str]] = []
    if seed_kind == "account":
        for row in connection.execute(
            """SELECT account_candidate_id, current_state
                 FROM account_match_candidates
                WHERE relation_kind = 'same_identity'
                  AND current_state IN ('pending', 'rejected')
                  AND (subject_account_id = ? OR target_account_id = ?)
                ORDER BY account_candidate_id""",
            (seed_id, seed_id),
        ):
            exclusions.append(
                {
                    "source": f"account_candidate:{row['account_candidate_id']}",
                    "reason": f"review_state_{row['current_state']}",
                }
            )
        try:
            choices.append(
                _choice(
                    _account_target(connection, seed_id),
                    ExpansionAuthority(ExpansionAuthorityMode.EXPLICIT),
                    "seed_account",
                    f"account:{seed_id}",
                )
            )
        except ValueError as error:
            exclusions.append({"source": f"account:{seed_id}", "reason": str(error)})
        identity_ids = _seed_identity_ids(connection, "account", seed_id)
        for row in _identity_account_members(connection, identity_ids):
            account_id = int(row["account_id"])
            if account_id == seed_id:
                continue
            reference = _account_member_reference(row)
            if reference is None:
                exclusions.append(
                    {"source": f"account:{account_id}", "reason": "membership_without_provenance"}
                )
                continue
            try:
                target = _account_target(connection, account_id)
            except ValueError as error:
                exclusions.append({"source": f"account:{account_id}", "reason": str(error)})
                continue
            choices.append(
                _choice(
                    target,
                    ExpansionAuthority(ExpansionAuthorityMode.CONFIRMED, reference),
                    "confirmed_identity",
                    reference,
                )
            )
        for row in _identity_entity_members(connection, identity_ids):
            # "Everything confirmed to be artist X" spans accounts AND
            # attribution entities: confirmed entity members are expansion
            # targets under the same CONFIRMED authority (bead 3ig).
            reference = _entity_member_reference(row)
            try:
                target = _attribution_target(connection, int(row["attribution_entity_id"]))
            except ValueError as error:
                exclusions.append(
                    {
                        "source": f"attribution:{row['attribution_entity_id']}",
                        "reason": str(error),
                    }
                )
                continue
            choices.append(
                _choice(
                    target,
                    ExpansionAuthority(ExpansionAuthorityMode.CONFIRMED, reference),
                    "confirmed_identity",
                    reference,
                )
            )
    elif seed_kind == "attribution":
        # An entity seed anchors the same "everything confirmed to be
        # artist X" composition (operator review finding 4a): the seed
        # resolves as an explicit target and its confirmed identity's
        # members enumerate under CONFIRMED authority.
        try:
            choices.append(
                _choice(
                    _attribution_target(connection, seed_id),
                    ExpansionAuthority(ExpansionAuthorityMode.EXPLICIT),
                    "seed_attribution",
                    f"attribution:{seed_id}",
                )
            )
        except ValueError as error:
            exclusions.append({"source": f"attribution:{seed_id}", "reason": str(error)})
        identity_ids = _seed_identity_ids(connection, "attribution", seed_id)
        for row in _identity_account_members(connection, identity_ids):
            reference = _account_member_reference(row)
            if reference is None:
                exclusions.append(
                    {
                        "source": f"account:{row['account_id']}",
                        "reason": "membership_without_provenance",
                    }
                )
                continue
            try:
                target = _account_target(connection, int(row["account_id"]))
            except ValueError as error:
                exclusions.append({"source": f"account:{row['account_id']}", "reason": str(error)})
                continue
            choices.append(
                _choice(
                    target,
                    ExpansionAuthority(ExpansionAuthorityMode.CONFIRMED, reference),
                    "confirmed_identity",
                    reference,
                )
            )
        for row in _identity_entity_members(connection, identity_ids):
            entity_id = int(row["attribution_entity_id"])
            if entity_id == seed_id:
                continue
            reference = _entity_member_reference(row)
            try:
                target = _attribution_target(connection, entity_id)
            except ValueError as error:
                exclusions.append({"source": f"attribution:{entity_id}", "reason": str(error)})
                continue
            choices.append(
                _choice(
                    target,
                    ExpansionAuthority(ExpansionAuthorityMode.CONFIRMED, reference),
                    "confirmed_identity",
                    reference,
                )
            )
    else:
        for row in connection.execute(
            """SELECT account_candidate_id, current_state
                 FROM account_match_candidates
                WHERE relation_kind = 'same_identity'
                  AND current_state IN ('pending', 'rejected')
                  AND (subject_account_id IN (SELECT account_id FROM post_participants
                                               WHERE post_id = ?)
                    OR target_account_id IN (SELECT account_id FROM post_participants
                                              WHERE post_id = ?))
                ORDER BY account_candidate_id""",
            (seed_id, seed_id),
        ):
            exclusions.append(
                {
                    "source": f"account_candidate:{row['account_candidate_id']}",
                    "reason": f"review_state_{row['current_state']}",
                }
            )
        for row in connection.execute(
            """SELECT post_candidate_id, current_state
                 FROM post_match_candidates
                WHERE current_state IN ('pending', 'rejected')
                  AND (subject_post_id = ? OR target_post_id = ?)
                ORDER BY post_candidate_id""",
            (seed_id, seed_id),
        ):
            exclusions.append(
                {
                    "source": f"post_candidate:{row['post_candidate_id']}",
                    "reason": f"review_state_{row['current_state']}",
                }
            )
        for row in connection.execute(
            """SELECT account_id, role, raw_observation_id
                 FROM post_participants
                WHERE post_id = ? ORDER BY account_id, role""",
            (seed_id,),
        ):
            role = str(row["role"])
            source = f"post_participant:{seed_id}:{row['account_id']}:{role}"
            if role not in {"author", "creator"}:
                exclusions.append({"source": source, "reason": "unsupported_participant_role"})
                continue
            try:
                target = _account_target(connection, int(row["account_id"]))
            except ValueError as error:
                exclusions.append({"source": source, "reason": str(error)})
                continue
            choices.append(
                _choice(
                    target,
                    ExpansionAuthority(ExpansionAuthorityMode.EXPLICIT),
                    "observed_authorship",
                    source,
                )
            )
        for row in connection.execute(
            """SELECT DISTINCT ae.attribution_entity_id,
                      per.post_external_reference_id, per.raw_observation_id
                 FROM post_external_references per
                 JOIN platform_references pr USING(platform_reference_id)
                 JOIN attribution_entities ae
                   ON ae.platform_id = pr.platform_id
                  AND ae.instance_host = pr.instance_host
                  AND ae.provider_attribution_id = pr.native_identifier
                WHERE per.post_id = ? AND pr.object_kind = 'artist'
                  AND pr.identifier_kind = 'stable_id'
                ORDER BY ae.attribution_entity_id, per.post_external_reference_id""",
            (seed_id,),
        ):
            source = f"post_external_reference:{row['post_external_reference_id']}"
            try:
                target = _attribution_target(connection, int(row["attribution_entity_id"]))
            except ValueError as error:
                exclusions.append({"source": source, "reason": str(error)})
                continue
            choices.append(
                _choice(
                    target,
                    ExpansionAuthority(ExpansionAuthorityMode.EXPLICIT),
                    "observed_attribution",
                    source,
                )
            )

        # Resolved artist membership (operator review finding 4d): a
        # participant account's confirmed identity's attribution-entity
        # members join the expansion candidates — the artist resolved
        # through identity membership, not only through observed references.
        seen_membership_entities: set[int] = set()
        for participant in connection.execute(
            """SELECT DISTINCT account_id FROM post_participants
                WHERE post_id = ? AND role IN ('author', 'creator')
                ORDER BY account_id""",
            (seed_id,),
        ):
            participant_id = int(participant["account_id"])
            participant_identities = _seed_identity_ids(connection, "account", participant_id)
            for member in _identity_entity_members(connection, participant_identities):
                entity_id = int(member["attribution_entity_id"])
                if entity_id in seen_membership_entities:
                    continue
                seen_membership_entities.add(entity_id)
                reference = _entity_member_reference(member)
                try:
                    target = _attribution_target(connection, entity_id)
                except ValueError as error:
                    exclusions.append({"source": f"attribution:{entity_id}", "reason": str(error)})
                    continue
                choices.append(
                    _choice(
                        target,
                        ExpansionAuthority(ExpansionAuthorityMode.CONFIRMED, reference),
                        "confirmed_identity",
                        reference,
                    )
                )

        # Tag-implied attribution (operator review round 2, finding 4): the
        # post's artist tags resolve through retained tag links to
        # attribution entities — the entity surfaces as an observed
        # attribution, and its confirmed identity's members join the
        # candidates, like the participant path above.
        for row in connection.execute(
            """SELECT DISTINCT t.tag_id, atl.attribution_entity_id
                 FROM post_tags pt
                 JOIN tags t ON t.tag_id = pt.tag_id
                 JOIN attribution_tag_links atl ON atl.tag_id = t.tag_id
                WHERE pt.post_id = ? AND t.category = 'artist'
                ORDER BY t.tag_id, atl.attribution_entity_id""",
            (seed_id,),
        ):
            entity_id = int(row["attribution_entity_id"])
            tag_source = f"post_tag:{row['tag_id']}"
            try:
                target = _attribution_target(connection, entity_id)
            except ValueError as error:
                exclusions.append({"source": tag_source, "reason": str(error)})
                continue
            choices.append(
                _choice(
                    target,
                    ExpansionAuthority(ExpansionAuthorityMode.EXPLICIT),
                    "observed_attribution",
                    tag_source,
                )
            )
            tag_identities = _seed_identity_ids(connection, "attribution", entity_id)
            for member in _identity_entity_members(connection, tag_identities):
                member_id = int(member["attribution_entity_id"])
                if member_id == entity_id or member_id in seen_membership_entities:
                    continue
                seen_membership_entities.add(member_id)
                reference = _entity_member_reference(member)
                try:
                    member_target = _attribution_target(connection, member_id)
                except ValueError as error:
                    exclusions.append({"source": f"attribution:{member_id}", "reason": str(error)})
                    continue
                choices.append(
                    _choice(
                        member_target,
                        ExpansionAuthority(ExpansionAuthorityMode.CONFIRMED, reference),
                        "confirmed_identity",
                        reference,
                    )
                )
            for member in _identity_account_members(connection, tag_identities):
                account_reference = _account_member_reference(member)
                if account_reference is None:
                    exclusions.append(
                        {
                            "source": f"account:{member['account_id']}",
                            "reason": "membership_without_provenance",
                        }
                    )
                    continue
                try:
                    member_target = _account_target(connection, int(member["account_id"]))
                except ValueError as error:
                    exclusions.append(
                        {"source": f"account:{member['account_id']}", "reason": str(error)}
                    )
                    continue
                choices.append(
                    _choice(
                        member_target,
                        ExpansionAuthority(ExpansionAuthorityMode.CONFIRMED, account_reference),
                        "confirmed_identity",
                        account_reference,
                    )
                )
    return choices, exclusions


def _explicit_choice(
    connection: sqlite3.Connection, target: str, selection_note: str | None
) -> ExpansionTargetChoice:
    kind, database_id = _parse_reference(target, label="expansion target")
    if kind == "post":
        raise ValueError("expansion target must use account:ID or attribution:ID")
    if selection_note is None or not selection_note.strip():
        raise ValueError("explicit expansion target requires a selection note")
    resolved = (
        _account_target(connection, database_id)
        if kind == "account"
        else _attribution_target(connection, database_id)
    )
    return _choice(
        resolved,
        ExpansionAuthority(ExpansionAuthorityMode.EXPLICIT, note=selection_note.strip()),
        "explicit_selection",
        resolved.reference,
    )


def _e621_estimate(connection: sqlite3.Connection, target: ExpansionTarget) -> ExpansionEstimate:
    """Offline retained-count estimate for a stable e621 artist attribution.

    Reports the exact retained ``post_count`` of the canonical artist tag only
    when a current retained observation supplies a count and no active/approved
    alias redirects the canonical name away from this tag.  Missing counts and
    aliased-away targets stay unknown without any probe or listing request.
    """

    tag = connection.execute(
        """SELECT tag.tag_id, tag.name, tag.category, tag.native_category,
                  tag.post_count, tag.last_observed_at, tag.provider_tag_id,
                  tag.native_category_code, tag.is_locked, tag.raw_observation_id
             FROM tags tag JOIN platforms platform USING(platform_id)
            WHERE platform.platform_key = ? AND tag.provider_tag_id = ?""",
        (E621_PROVIDER_KEY, e621_tag_provider_id(target.native_id)),
    ).fetchone()
    if tag is None:
        return ExpansionEstimate("unknown")
    observation = _e621_latest_tag_observation(connection, int(tag["tag_id"]))
    if observation is None or not _e621_observation_matches_projection(tag, observation):
        return ExpansionEstimate("unknown")
    if (
        str(tag["category"]) != "artist"
        or str(tag["native_category"]) != "artist"
        or observation["native_category"] != "artist"
        or observation["post_count"] is None
    ):
        return ExpansionEstimate("unknown")
    aliases = _e621_tag_alias_state(connection, str(tag["name"]))
    if any(alias[1] == tag["name"] and alias[3] in {"active", "approved"} for alias in aliases):
        return ExpansionEstimate("unknown")
    return ExpansionEstimate(
        "count",
        int(observation["post_count"]),
        str(observation["observed_at"]),
        "provider_estimate",
    )


def _pixiv_estimate(connection: sqlite3.Connection, target: ExpansionTarget) -> ExpansionEstimate:
    """Offline retained-count estimate for a Pixiv account from ``pixiv-app-v1``.

    Filters explicitly to ``schema_version = 'pixiv-app-v1'`` and HTTP 200
    captures so neither empty ``pixiv-web-ajax-v1`` payloads nor transient
    403/404/5xx error captures shadow an earlier valid ``total_illusts`` count.
    """
    row = connection.execute(
        """SELECT ro.observed_at, rp.payload
             FROM raw_observations ro
             JOIN platforms p ON p.platform_id = ro.platform_id
             JOIN raw_payloads rp ON rp.raw_payload_id = ro.raw_payload_id
            WHERE p.platform_key = 'pixiv'
              AND ro.object_kind = 'account'
              AND ro.native_id = ?
              AND ro.schema_version = 'pixiv-app-v1'
              AND (ro.status IS NULL OR ro.status = '200')
            ORDER BY ro.observed_at DESC, ro.raw_observation_id DESC
            LIMIT 1""",
        (target.native_id,),
    ).fetchone()
    if row is None:
        return ExpansionEstimate("unknown")
    import json

    try:
        body = json.loads(row["payload"])
    except (TypeError, ValueError):
        return ExpansionEstimate("unknown")
    profile = body.get("profile") if isinstance(body, dict) else None
    raw_count = profile.get("total_illusts") if isinstance(profile, dict) else None
    if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count < 0:
        return ExpansionEstimate("unknown")
    return ExpansionEstimate("count", raw_count, str(row["observed_at"]), "provider_estimate")


def _parse_iso_ts(value: str | None):
    if value is None:
        return None
    from datetime import UTC, datetime

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _estimate(connection: sqlite3.Connection, target: ExpansionTarget | None) -> ExpansionEstimate:
    if target is None:
        return ExpansionEstimate("unknown")
    if target.provider == E621_PROVIDER_KEY and target.kind is ExpansionTargetKind.ATTRIBUTION:
        return _e621_estimate(connection, target)
    target_column = (
        "plan.target_account_id"
        if target.kind is ExpansionTargetKind.ACCOUNT
        else "plan.target_attribution_id"
    )
    row = connection.execute(
        f"""SELECT probe.count_value, probe.observed_at
               FROM library_expansion_probes probe
               JOIN library_expansion_plans plan USING(library_expansion_plan_id)
              WHERE {target_column} = ? AND probe.outcome = 'success'
              ORDER BY probe.observed_at DESC, probe.library_expansion_probe_id DESC LIMIT 1""",
        (target.catalog_id,),
    ).fetchone()
    probe_estimate = (
        ExpansionEstimate(
            "count", int(row["count_value"]), str(row["observed_at"]), "retained_probe"
        )
        if row is not None
        else None
    )
    if target.provider == "pixiv" and target.kind is ExpansionTargetKind.ACCOUNT:
        retained = _pixiv_estimate(connection, target)
        if probe_estimate is not None:
            if retained.state != "count":
                return probe_estimate
            probe_ts = _parse_iso_ts(probe_estimate.observed_at)
            retained_ts = _parse_iso_ts(retained.observed_at)
            if probe_ts is not None and retained_ts is not None and probe_ts >= retained_ts:
                return probe_estimate
        return retained
    return probe_estimate if probe_estimate is not None else ExpansionEstimate("unknown")


def _deduplicate(choices: list[ExpansionTargetChoice]) -> tuple[ExpansionTargetChoice, ...]:
    selected: dict[str, ExpansionTargetChoice] = {}
    for choice in choices:
        current = selected.get(choice.target.reference)
        if current is None or (
            current.authority.mode is ExpansionAuthorityMode.EXPLICIT
            and choice.authority.mode is ExpansionAuthorityMode.CONFIRMED
        ):
            selected[choice.target.reference] = choice
    return tuple(
        sorted(selected.values(), key=lambda item: (item.target.kind.value, item.target.catalog_id))
    )


def plan_library_expansion(
    database: DatabaseSource,
    seed: str,
    *,
    target: str | None = None,
    selection_note: str | None = None,
    limits: ExpansionLimits | None = None,
) -> LibraryExpansionPlan:
    """Resolve a finite expansion plan without writes or provider access."""

    if limits is None:
        limits = ExpansionLimits()
    seed_kind, seed_id = _parse_reference(seed, label="expansion seed")
    with read_connection(database) as connection:
        seed_revision = _seed_revision(connection, seed_kind, seed_id)
        choices, exclusions = _candidate_choices(connection, seed_kind, seed_id)
        explicit = _explicit_choice(connection, target, selection_note) if target else None
        if explicit is not None:
            choices.append(explicit)
        normalized = _deduplicate(choices)
        selected = (
            explicit if explicit is not None else normalized[0] if len(normalized) == 1 else None
        )
        bounded_exclusions = tuple(exclusions[:MAX_EXCLUSIONS])
        source_revision = stable_digest(
            seed_revision,
            *(choice.digest for choice in normalized),
            bounded_exclusions,
        )
        return LibraryExpansionPlan(
            seed,
            seed_revision,
            limits,
            normalized,
            selected,
            _estimate(connection, selected.target if selected else None),
            bounded_exclusions,
            source_revision,
        )


def replan_library_execution(
    database: CatalogDatabase,
    execution_id: int,
) -> LibraryExpansionPlan:
    """Reconstruct and stale-check the immutable plan behind an execution."""

    if execution_id <= 0:
        raise ValueError("library expansion execution id must be positive")
    row = database.connection.execute(
        """SELECT plan.seed_account_id, plan.seed_post_id, plan.target_kind,
                  plan.target_account_id, plan.target_attribution_id,
                  plan.selection_note, plan.request_limit, plan.page_limit,
                  plan.record_limit, plan.time_limit_seconds, plan.plan_digest,
                  plan.estimate_state, plan.estimate_count,
                  plan.estimate_observed_at, plan.estimate_source
             FROM library_expansion_executions execution
             JOIN library_expansion_plans plan USING(library_expansion_plan_id)
            WHERE execution.library_expansion_execution_id = ?""",
        (execution_id,),
    ).fetchone()
    if row is None:
        raise ValueError("library expansion execution not found")
    seed = (
        f"account:{row['seed_account_id']}"
        if row["seed_account_id"] is not None
        else f"post:{row['seed_post_id']}"
    )
    target_id = (
        row["target_account_id"]
        if row["target_kind"] == "account"
        else row["target_attribution_id"]
    )
    target = f"{row['target_kind']}:{target_id}"
    limits = ExpansionLimits(
        int(row["request_limit"]),
        int(row["page_limit"]),
        int(row["record_limit"]),
        int(row["time_limit_seconds"]),
    )

    def stored_snapshot(candidate: LibraryExpansionPlan) -> LibraryExpansionPlan:
        estimate = (
            ExpansionEstimate("unknown")
            if row["estimate_state"] == "unknown"
            else ExpansionEstimate(
                "count",
                int(row["estimate_count"]),
                str(row["estimate_observed_at"]),
                str(row["estimate_source"]),
            )
        )
        return replace(candidate, estimate=estimate)

    automatic = stored_snapshot(plan_library_expansion(database, seed, limits=limits))
    if automatic.digest == row["plan_digest"]:
        return automatic
    note = row["selection_note"]
    if note is not None:
        explicit = stored_snapshot(
            plan_library_expansion(
                database,
                seed,
                target=target,
                selection_note=str(note),
                limits=limits,
            )
        )
        if explicit.digest == row["plan_digest"]:
            return explicit
    raise ValueError("stale library expansion plan; create a new offline plan")
