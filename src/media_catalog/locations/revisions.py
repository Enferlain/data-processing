"""Source-revision timeline queries and idempotent baseline backfill."""

from __future__ import annotations

from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.reads import DatabaseSource, read_connection
from media_catalog.persistence.support import (
    stable_digest,
    strip_volatile_url_params,
    strip_volatile_variants_json,
)

_BACKFILL_BATCH_SIZE = 5000


def list_source_revisions(
    database: DatabaseSource,
    *,
    kind: str,
    subject_id: int,
    limit: int = 100,
) -> dict[str, Any]:
    """Read-only query returning aligned chronological observations and revisions.

    For ``kind='occurrence'``, ``declared_hash_changed`` and
    ``asset_hash_conflict`` are computed in SQL over ALL retained revisions for
    the occurrence (never just the truncated ``limit`` window).
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    with read_connection(database) as connection:
        if kind == "post":
            # Newest ``limit`` observations, returned chronologically ASC, with
            # the exact set of revisions they reference.
            obs_desc = [
                dict(row)
                for row in connection.execute(
                    """SELECT o.post_revision_observation_id, o.post_revision_id,
                              o.observed_at, o.raw_observation_id, r.revision_digest
                         FROM post_revision_observations o
                         JOIN post_revisions r ON r.post_revision_id = o.post_revision_id
                        WHERE o.post_id = ?
                        ORDER BY o.observed_at DESC, o.post_revision_observation_id DESC
                        LIMIT ?""",
                    (subject_id, limit),
                )
            ]
            obs = list(reversed(obs_desc))
            rev_ids = sorted({int(o["post_revision_id"]) for o in obs})
            if rev_ids:
                marks = ",".join("?" for _ in rev_ids)
                revs = [
                    dict(row)
                    for row in connection.execute(
                        f"""SELECT r.*,
                                   MIN(o.observed_at) AS first_observed_at,
                                   MAX(o.observed_at) AS last_observed_at,
                                   MAX(o.post_revision_observation_id) AS last_observation_id
                              FROM post_revisions r
                              JOIN post_revision_observations o
                                ON o.post_revision_id = r.post_revision_id
                             WHERE r.post_id = ? AND r.post_revision_id IN ({marks})
                             GROUP BY r.post_revision_id
                             ORDER BY last_observed_at DESC, last_observation_id DESC""",
                        (subject_id, *rev_ids),
                    )
                ]
            else:
                revs = [
                    dict(row)
                    for row in connection.execute(
                        """SELECT * FROM post_revisions
                            WHERE post_id = ?
                            ORDER BY observed_at DESC, post_revision_id DESC
                            LIMIT ?""",
                        (subject_id, limit),
                    )
                ]
            return {"revisions": revs, "observations": obs}
        if kind == "occurrence":
            obs_desc = [
                dict(row)
                for row in connection.execute(
                    """SELECT o.media_occurrence_revision_observation_id,
                              o.media_occurrence_revision_id,
                              o.observed_at, o.raw_observation_id, r.revision_digest
                         FROM media_occurrence_revision_observations o
                         JOIN media_occurrence_revisions r
                           ON r.media_occurrence_revision_id = o.media_occurrence_revision_id
                        WHERE o.media_occurrence_id = ?
                        ORDER BY o.observed_at DESC,
                                 o.media_occurrence_revision_observation_id DESC
                        LIMIT ?""",
                    (subject_id, limit),
                )
            ]
            obs = list(reversed(obs_desc))
            rev_ids = sorted({int(o["media_occurrence_revision_id"]) for o in obs})
            if rev_ids:
                marks = ",".join("?" for _ in rev_ids)
                revs = [
                    dict(row)
                    for row in connection.execute(
                        f"""SELECT r.*,
                                   MIN(o.observed_at) AS first_observed_at,
                                   MAX(o.observed_at) AS last_observed_at,
                                   MAX(o.media_occurrence_revision_observation_id)
                                       AS last_observation_id
                              FROM media_occurrence_revisions r
                              JOIN media_occurrence_revision_observations o
                                ON o.media_occurrence_revision_id
                                   = r.media_occurrence_revision_id
                             WHERE r.media_occurrence_id = ?
                               AND r.media_occurrence_revision_id IN ({marks})
                             GROUP BY r.media_occurrence_revision_id
                             ORDER BY last_observed_at DESC, last_observation_id DESC""",
                        (subject_id, *rev_ids),
                    )
                ]
            else:
                revs = [
                    dict(row)
                    for row in connection.execute(
                        """SELECT * FROM media_occurrence_revisions
                            WHERE media_occurrence_id = ?
                            ORDER BY observed_at DESC, media_occurrence_revision_id DESC
                            LIMIT ?""",
                        (subject_id, limit),
                    )
                ]
            declared_md5s = {
                str(r[0])
                for r in connection.execute(
                    """SELECT DISTINCT LOWER(declared_md5) FROM media_occurrence_revisions
                        WHERE media_occurrence_id = ?
                          AND declared_md5 IS NOT NULL AND declared_md5 != ''""",
                    (subject_id,),
                )
            }
            declared_shas = {
                str(r[0])
                for r in connection.execute(
                    """SELECT DISTINCT LOWER(declared_sha256) FROM media_occurrence_revisions
                        WHERE media_occurrence_id = ?
                          AND declared_sha256 IS NOT NULL AND declared_sha256 != ''""",
                    (subject_id,),
                )
            }
            current_row = connection.execute(
                """SELECT LOWER(declared_md5) AS declared_md5,
                          LOWER(declared_sha256) AS declared_sha256,
                          LOWER(role) AS role
                     FROM media_occurrences
                    WHERE media_occurrence_id = ?""",
                (subject_id,),
            ).fetchone()
            current_md5 = (
                str(current_row["declared_md5"])
                if current_row is not None and current_row["declared_md5"]
                else None
            )
            current_sha = (
                str(current_row["declared_sha256"])
                if current_row is not None and current_row["declared_sha256"]
                else None
            )
            current_is_derivative = current_row is not None and str(current_row["role"] or "") in {
                "sample",
                "preview",
                "thumbnail",
            }
            linked_assets = connection.execute(
                """SELECT a.asset_id,
                          oa.relationship,
                          LOWER(a.verified_md5) AS verified_md5,
                          LOWER(a.verified_sha256) AS verified_sha256
                     FROM occurrence_assets oa
                     JOIN assets a ON a.asset_id = oa.asset_id
                    WHERE oa.media_occurrence_id = ?""",
                (subject_id,),
            ).fetchall()
            asset_hash_conflict = False
            matched_historical_revision = False
            historical_md5s = declared_md5s - ({current_md5} if current_md5 is not None else set())
            historical_shas = declared_shas - ({current_sha} if current_sha is not None else set())
            if not current_is_derivative:
                for a in linked_assets:
                    rel = str(a["relationship"]).lower() if a["relationship"] is not None else ""
                    if rel in {"sample", "preview", "thumbnail", "derivative"}:
                        continue
                    ver_md5 = str(a["verified_md5"]) if a["verified_md5"] else None
                    ver_sha = str(a["verified_sha256"]) if a["verified_sha256"] else None
                    conflicts_current = (
                        current_md5 is not None and ver_md5 is not None and ver_md5 != current_md5
                    ) or (
                        current_sha is not None and ver_sha is not None and ver_sha != current_sha
                    )
                    if conflicts_current:
                        asset_hash_conflict = True
                        if (ver_md5 is not None and ver_md5 in historical_md5s) or (
                            ver_sha is not None and ver_sha in historical_shas
                        ):
                            matched_historical_revision = True
            asset_revisions = [
                dict(row)
                for row in connection.execute(
                    """SELECT asset_id, relationship, media_occurrence_revision_id,
                              match_status, recorded_at
                         FROM occurrence_asset_revisions
                        WHERE media_occurrence_id = ?
                        ORDER BY recorded_at DESC, media_occurrence_revision_id DESC""",
                    (subject_id,),
                )
            ]
            return {
                "revisions": revs,
                "observations": obs,
                "declared_hash_changed": len(declared_md5s) > 1 or len(declared_shas) > 1,
                "asset_hash_conflict": asset_hash_conflict,
                "matched_historical_revision": matched_historical_revision,
                "asset_revisions": asset_revisions,
            }
        if kind == "source":
            obs_desc = [
                dict(row)
                for row in connection.execute(
                    """SELECT o.occurrence_source_revision_observation_id,
                              o.occurrence_source_revision_id,
                              o.recorded_at, r.revision_digest
                         FROM occurrence_source_revision_observations o
                         JOIN occurrence_source_revisions r
                           ON r.occurrence_source_revision_id = o.occurrence_source_revision_id
                        WHERE o.occurrence_source_id = ?
                        ORDER BY o.recorded_at DESC,
                                 o.occurrence_source_revision_observation_id DESC
                        LIMIT ?""",
                    (subject_id, limit),
                )
            ]
            obs = list(reversed(obs_desc))
            rev_ids = sorted({int(o["occurrence_source_revision_id"]) for o in obs})
            if rev_ids:
                marks = ",".join("?" for _ in rev_ids)
                revs = [
                    dict(row)
                    for row in connection.execute(
                        f"""SELECT r.*,
                                   MIN(o.recorded_at) AS first_recorded_at,
                                   MAX(o.recorded_at) AS last_recorded_at,
                                   MAX(o.occurrence_source_revision_observation_id)
                                       AS last_observation_id
                              FROM occurrence_source_revisions r
                              JOIN occurrence_source_revision_observations o
                                ON o.occurrence_source_revision_id
                                   = r.occurrence_source_revision_id
                             WHERE r.occurrence_source_id = ?
                               AND r.occurrence_source_revision_id IN ({marks})
                             GROUP BY r.occurrence_source_revision_id
                             ORDER BY last_recorded_at DESC, last_observation_id DESC""",
                        (subject_id, *rev_ids),
                    )
                ]
            else:
                revs = [
                    dict(row)
                    for row in connection.execute(
                        """SELECT * FROM occurrence_source_revisions
                            WHERE occurrence_source_id = ?
                            ORDER BY recorded_at DESC, occurrence_source_revision_id DESC
                            LIMIT ?""",
                        (subject_id, limit),
                    )
                ]
            return {"revisions": revs, "observations": obs}
    raise ValueError(f"unsupported revision kind: {kind}")


def backfill_source_revisions(
    database: CatalogDatabase,
    *,
    limit: int | None = None,
    batch_size: int = _BACKFILL_BATCH_SIZE,
) -> dict[str, int]:
    """Snapshot current ``posts``, ``media_occurrences``, and ``occurrence_sources`` rows.

    Commits in bounded PK-cursor batches and uses ``lastrowid`` on insert to
    avoid redundant lookups.  Idempotent on re-run.
    """
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    connection = database.connection
    posts_inserted = 0
    post_obs_inserted = 0
    occurrences_inserted = 0
    occ_obs_inserted = 0
    sources_inserted = 0
    source_obs_inserted = 0

    def _chunk_limit(done: int) -> int:
        if limit is None:
            return batch_size
        return min(batch_size, max(0, limit - done))

    # posts
    cursor_id = 0
    done = 0
    while True:
        take = _chunk_limit(done)
        if take == 0:
            break
        batch = connection.execute(
            """SELECT post_id, canonical_url, text_content, language, created_at, updated_at,
                      rating, availability, status, title, provider_post_type,
                      last_seen_at, raw_observation_id
                 FROM posts
                WHERE post_id > ?
                ORDER BY post_id
                LIMIT ?""",
            (cursor_id, take),
        ).fetchall()
        if not batch:
            break
        with database.transaction():
            for row in batch:
                pid = int(row["post_id"])
                cursor_id = pid
                done += 1
                norm_url = strip_volatile_url_params(row["canonical_url"])
                digest = stable_digest(
                    "post",
                    norm_url,
                    row["text_content"],
                    row["language"],
                    row["created_at"],
                    row["updated_at"],
                    row["rating"],
                    row["availability"],
                    row["status"],
                    row["title"],
                    row["provider_post_type"],
                )
                cur = connection.execute(
                    """INSERT INTO post_revisions (
                           post_id, canonical_url, text_content, language, created_at, updated_at,
                           rating, availability, status, title, provider_post_type,
                           observed_at, raw_observation_id, revision_digest
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(post_id, revision_digest) DO NOTHING""",
                    (
                        pid,
                        norm_url,
                        row["text_content"],
                        row["language"],
                        row["created_at"],
                        row["updated_at"],
                        row["rating"],
                        row["availability"],
                        row["status"],
                        row["title"],
                        row["provider_post_type"],
                        row["last_seen_at"],
                        row["raw_observation_id"],
                        digest,
                    ),
                )
                if cur.rowcount == 1 and cur.lastrowid is not None:
                    posts_inserted += 1
                    rev_id = int(cur.lastrowid)
                else:
                    rev_id = int(
                        connection.execute(
                            """SELECT post_revision_id FROM post_revisions
                                WHERE post_id = ? AND revision_digest = ?""",
                            (pid, digest),
                        ).fetchone()[0]
                    )
                obs_digest = stable_digest(
                    "post_obs", rev_id, row["last_seen_at"], row["raw_observation_id"]
                )
                obs_cur = connection.execute(
                    """INSERT INTO post_revision_observations (
                           post_id, post_revision_id, observed_at, raw_observation_id, event_digest
                       ) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(post_id, event_digest) DO NOTHING""",
                    (pid, rev_id, row["last_seen_at"], row["raw_observation_id"], obs_digest),
                )
                post_obs_inserted += obs_cur.rowcount

    # media_occurrences
    cursor_id = 0
    done = 0
    while True:
        take = _chunk_limit(done)
        if take == 0:
            break
        batch = connection.execute(
            """SELECT media_occurrence_id, media_index, media_type, role, remote_url,
                      preview_url, mime_type, width, height, duration_ms, variants_json,
                      alt_text, availability, declared_md5, declared_sha256,
                      declared_file_size, observed_at, raw_observation_id
                 FROM media_occurrences
                WHERE media_occurrence_id > ?
                ORDER BY media_occurrence_id
                LIMIT ?""",
            (cursor_id, take),
        ).fetchall()
        if not batch:
            break
        with database.transaction():
            for row in batch:
                oid = int(row["media_occurrence_id"])
                cursor_id = oid
                done += 1
                norm_remote = strip_volatile_url_params(row["remote_url"])
                norm_preview = strip_volatile_url_params(row["preview_url"])
                norm_variants = strip_volatile_variants_json(row["variants_json"])
                norm_md5 = (
                    str(row["declared_md5"]).lower() if row["declared_md5"] is not None else None
                )
                norm_sha = (
                    str(row["declared_sha256"]).lower()
                    if row["declared_sha256"] is not None
                    else None
                )
                digest = stable_digest(
                    "media_occurrence",
                    row["media_index"],
                    row["media_type"],
                    row["role"],
                    norm_remote,
                    norm_preview,
                    row["mime_type"],
                    row["width"],
                    row["height"],
                    row["duration_ms"],
                    norm_variants,
                    row["alt_text"],
                    row["availability"],
                    norm_md5,
                    norm_sha,
                    row["declared_file_size"],
                )
                cur = connection.execute(
                    """INSERT INTO media_occurrence_revisions (
                           media_occurrence_id, media_index, media_type, role, remote_url,
                           preview_url, mime_type, width, height, duration_ms, variants_json,
                           alt_text, availability, declared_md5, declared_sha256,
                           declared_file_size, observed_at, raw_observation_id, revision_digest
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(media_occurrence_id, revision_digest) DO NOTHING""",
                    (
                        oid,
                        row["media_index"],
                        row["media_type"],
                        row["role"],
                        norm_remote,
                        norm_preview,
                        row["mime_type"],
                        row["width"],
                        row["height"],
                        row["duration_ms"],
                        norm_variants,
                        row["alt_text"],
                        row["availability"],
                        norm_md5,
                        norm_sha,
                        row["declared_file_size"],
                        row["observed_at"],
                        row["raw_observation_id"],
                        digest,
                    ),
                )
                if cur.rowcount == 1 and cur.lastrowid is not None:
                    occurrences_inserted += 1
                    rev_id = int(cur.lastrowid)
                else:
                    rev_id = int(
                        connection.execute(
                            """SELECT media_occurrence_revision_id
                                 FROM media_occurrence_revisions
                                WHERE media_occurrence_id = ? AND revision_digest = ?""",
                            (oid, digest),
                        ).fetchone()[0]
                    )
                obs_digest = stable_digest(
                    "media_obs", rev_id, row["observed_at"], row["raw_observation_id"]
                )
                obs_cur = connection.execute(
                    """INSERT INTO media_occurrence_revision_observations (
                           media_occurrence_id, media_occurrence_revision_id,
                           observed_at, raw_observation_id, event_digest
                       ) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(media_occurrence_id, event_digest) DO NOTHING""",
                    (oid, rev_id, row["observed_at"], row["raw_observation_id"], obs_digest),
                )
                occ_obs_inserted += obs_cur.rowcount

    # occurrence_sources
    cursor_id = 0
    done = 0
    while True:
        take = _chunk_limit(done)
        if take == 0:
            break
        batch = connection.execute(
            """SELECT occurrence_source_id, source_identity, recorded_at
                 FROM occurrence_sources
                WHERE occurrence_source_id > ?
                ORDER BY occurrence_source_id
                LIMIT ?""",
            (cursor_id, take),
        ).fetchall()
        if not batch:
            break
        with database.transaction():
            for row in batch:
                sid = int(row["occurrence_source_id"])
                cursor_id = sid
                done += 1
                digest = stable_digest("occurrence_source", row["source_identity"])
                cur = connection.execute(
                    """INSERT INTO occurrence_source_revisions (
                           occurrence_source_id, source_identity, recorded_at, revision_digest
                       ) VALUES (?, ?, ?, ?)
                       ON CONFLICT(occurrence_source_id, revision_digest) DO NOTHING""",
                    (sid, row["source_identity"], row["recorded_at"], digest),
                )
                if cur.rowcount == 1 and cur.lastrowid is not None:
                    sources_inserted += 1
                    rev_id = int(cur.lastrowid)
                else:
                    rev_id = int(
                        connection.execute(
                            """SELECT occurrence_source_revision_id
                                 FROM occurrence_source_revisions
                                WHERE occurrence_source_id = ? AND revision_digest = ?""",
                            (sid, digest),
                        ).fetchone()[0]
                    )
                obs_digest = stable_digest("source_obs", rev_id, row["recorded_at"])
                obs_cur = connection.execute(
                    """INSERT INTO occurrence_source_revision_observations (
                           occurrence_source_id, occurrence_source_revision_id,
                           recorded_at, event_digest
                       ) VALUES (?, ?, ?, ?)
                       ON CONFLICT(occurrence_source_id, event_digest) DO NOTHING""",
                    (sid, rev_id, row["recorded_at"], obs_digest),
                )
                source_obs_inserted += obs_cur.rowcount

    return {
        "post_revisions_inserted": posts_inserted,
        "post_revision_observations_inserted": post_obs_inserted,
        "media_occurrence_revisions_inserted": occurrences_inserted,
        "media_occurrence_revision_observations_inserted": occ_obs_inserted,
        "occurrence_source_revisions_inserted": sources_inserted,
        "occurrence_source_revision_observations_inserted": source_obs_inserted,
    }
