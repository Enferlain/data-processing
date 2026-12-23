from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.support import (
    WriteResult,
    caller_connection,
    now,
    platform_id,
    stable_digest,
    strip_volatile_url_params,
    strip_volatile_variants_json,
)
from media_catalog.records import (
    AccountRecord,
    AssetRecord,
    MediaOccurrenceRecord,
    PostRecord,
    normalize_timestamp,
    validate_event_type,
    validate_role,
)


def account_snapshot_digest(record: AccountRecord) -> str:
    """Content digest over an account snapshot's profile fields.

    Exactly the fields the snapshot rows carry: identity anchors and
    observation time are excluded, so two observations of the same profile
    state at different times share the digest.  The raw-observation backfill
    reuses this to repair its own empty import extractions in place.
    """
    snapshot = asdict(record)
    for key in ("platform", "native_id", "observed_at", "canonical_url", "availability"):
        snapshot.pop(key)
    return hashlib.sha256(
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class CatalogWrites:
    def __init__(self, database: CatalogDatabase) -> None:
        self.connection = caller_connection(database)

    def upsert_account(
        self, record: AccountRecord, *, raw_observation_id: int | None = None
    ) -> WriteResult:
        record_platform_id = platform_id(self.connection, record.platform)
        prior = self.connection.execute(
            """SELECT account_id, canonical_url, availability, last_seen_at FROM accounts
               WHERE platform_id = ? AND native_account_id = ?""",
            (record_platform_id, record.native_id),
        ).fetchone()
        self.connection.execute(
            """INSERT INTO accounts (
                   platform_id, native_account_id, canonical_url, availability,
                   first_seen_at, last_seen_at
               ) VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(platform_id, native_account_id) DO UPDATE SET
                   canonical_url = CASE WHEN excluded.last_seen_at >= accounts.last_seen_at
                       THEN COALESCE(excluded.canonical_url, accounts.canonical_url)
                       ELSE accounts.canonical_url END,
                   availability = CASE WHEN excluded.last_seen_at >= accounts.last_seen_at
                       THEN excluded.availability ELSE accounts.availability END,
                   first_seen_at = MIN(accounts.first_seen_at, excluded.first_seen_at),
                   last_seen_at = MAX(accounts.last_seen_at, excluded.last_seen_at)""",
            (
                record_platform_id,
                record.native_id,
                record.canonical_url,
                record.availability,
                record.observed_at,
                record.observed_at,
            ),
        )
        account_id = int(
            self.connection.execute(
                "SELECT account_id FROM accounts WHERE platform_id = ? AND native_account_id = ?",
                (record_platform_id, record.native_id),
            ).fetchone()[0]
        )
        snapshot_digest = account_snapshot_digest(record)
        existing = self.connection.execute(
            """SELECT account_snapshot_id FROM account_snapshots
               WHERE account_id = ? AND snapshot_digest = ? AND raw_observation_id IS ?""",
            (account_id, snapshot_digest, raw_observation_id),
        ).fetchone()
        normalized_existing = self.connection.execute(
            """SELECT 1 FROM account_snapshots
               WHERE account_id = ? AND snapshot_digest = ? LIMIT 1""",
            (account_id, snapshot_digest),
        ).fetchone()
        if existing is None:
            self.connection.execute(
                """INSERT INTO account_snapshots (
                       account_id, observed_at, handle, display_name, bio, location, website_url,
                       profile_url, avatar_url, banner_url, followers, following, verified,
                       verification_type, snapshot_digest, raw_observation_id
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    account_id,
                    record.observed_at,
                    record.handle,
                    record.display_name,
                    record.bio,
                    record.location,
                    record.website_url,
                    record.profile_url,
                    record.avatar_url,
                    record.banner_url,
                    record.followers,
                    record.following,
                    record.verified,
                    record.verification_type,
                    snapshot_digest,
                    raw_observation_id,
                ),
            )
        outcome = "inserted" if prior is None else "existing"
        if prior is not None and normalized_existing is None:
            outcome = "updated"
        if prior is not None and record.observed_at >= prior["last_seen_at"]:
            desired_url = record.canonical_url or prior["canonical_url"]
            if (
                desired_url != prior["canonical_url"]
                or record.availability != prior["availability"]
            ):
                outcome = "updated"
        return WriteResult(account_id, outcome)

    def upsert_post(
        self, record: PostRecord, *, raw_observation_id: int | None = None
    ) -> WriteResult:
        record_platform_id = platform_id(self.connection, record.platform)
        prior = self.connection.execute(
            """SELECT * FROM posts WHERE platform_id = ? AND native_post_id = ?""",
            (record_platform_id, record.native_id),
        ).fetchone()
        self.connection.execute(
            """INSERT INTO posts (
                   platform_id, native_post_id, canonical_url, text_content, language, created_at,
                   updated_at, rating, availability, status, title, provider_post_type,
                   first_seen_at, last_seen_at, raw_observation_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(platform_id, native_post_id) DO UPDATE SET
                   canonical_url = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.canonical_url, posts.canonical_url)
                       ELSE posts.canonical_url END,
                   text_content = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.text_content, posts.text_content)
                       ELSE posts.text_content END,
                   language = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.language, posts.language) ELSE posts.language END,
                   created_at = COALESCE(posts.created_at, excluded.created_at),
                   updated_at = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.updated_at, posts.updated_at)
                       ELSE posts.updated_at END,
                   rating = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.rating, posts.rating) ELSE posts.rating END,
                   availability = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN excluded.availability ELSE posts.availability END,
                   status = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.status, posts.status) ELSE posts.status END,
                   title = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.title, posts.title) ELSE posts.title END,
                   provider_post_type = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.provider_post_type, posts.provider_post_type)
                       ELSE posts.provider_post_type END,
                   first_seen_at = MIN(posts.first_seen_at, excluded.first_seen_at),
                   last_seen_at = MAX(posts.last_seen_at, excluded.last_seen_at),
                   raw_observation_id = CASE WHEN excluded.last_seen_at >= posts.last_seen_at
                       THEN COALESCE(excluded.raw_observation_id, posts.raw_observation_id)
                       ELSE posts.raw_observation_id END""",
            (
                record_platform_id,
                record.native_id,
                record.canonical_url,
                record.text,
                record.language,
                record.created_at,
                record.updated_at,
                record.rating,
                record.availability,
                record.status,
                record.title,
                record.provider_post_type,
                record.observed_at,
                record.observed_at,
                raw_observation_id,
            ),
        )
        post_id = int(
            self.connection.execute(
                "SELECT post_id FROM posts WHERE platform_id = ? AND native_post_id = ?",
                (record_platform_id, record.native_id),
            ).fetchone()[0]
        )
        # Note: PostRecord currently treats ``None`` as omitted/preserve
        # existing (COALESCE); explicit field-clearing requires a future
        # sentinel/mask outside the pinned ``records`` dataclass surface.
        # Resolve the coalescing base as the latest observation at or before
        # ``record.observed_at`` so replay order never changes revision digests.
        post_base = prior
        if prior is not None and record.observed_at < prior["last_seen_at"]:
            post_base = self.connection.execute(
                """SELECT r.canonical_url, r.text_content, r.language, r.created_at,
                          r.updated_at, r.rating, r.status, r.title, r.provider_post_type
                     FROM post_revision_observations o
                     JOIN post_revisions r ON r.post_revision_id = o.post_revision_id
                    WHERE o.post_id = ? AND o.observed_at <= ?
                    ORDER BY o.observed_at DESC, o.post_revision_observation_id DESC
                    LIMIT 1""",
                (post_id, record.observed_at),
            ).fetchone()
        rev_canonical_url = strip_volatile_url_params(
            record.canonical_url
            if record.canonical_url is not None
            else (post_base["canonical_url"] if post_base is not None else None),
            platform=record.platform,
        )
        rev_text = (
            record.text
            if record.text is not None
            else (post_base["text_content"] if post_base is not None else None)
        )
        rev_language = (
            record.language
            if record.language is not None
            else (post_base["language"] if post_base is not None else None)
        )
        rev_created_at = (
            post_base["created_at"]
            if post_base is not None and post_base["created_at"] is not None
            else record.created_at
        )
        rev_updated_at = (
            record.updated_at
            if record.updated_at is not None
            else (post_base["updated_at"] if post_base is not None else None)
        )
        rev_rating = (
            record.rating
            if record.rating is not None
            else (post_base["rating"] if post_base is not None else None)
        )
        rev_status = (
            record.status
            if record.status is not None
            else (post_base["status"] if post_base is not None else None)
        )
        rev_title = (
            record.title
            if record.title is not None
            else (post_base["title"] if post_base is not None else None)
        )
        rev_post_type = (
            record.provider_post_type
            if record.provider_post_type is not None
            else (post_base["provider_post_type"] if post_base is not None else None)
        )
        post_rev_digest = stable_digest(
            "post",
            rev_canonical_url,
            rev_text,
            rev_language,
            rev_created_at,
            rev_updated_at,
            rev_rating,
            record.availability,
            rev_status,
            rev_title,
            rev_post_type,
        )
        post_rev_cur = self.connection.execute(
            """INSERT INTO post_revisions (
                   post_id, canonical_url, text_content, language, created_at, updated_at,
                   rating, availability, status, title, provider_post_type,
                   observed_at, raw_observation_id, revision_digest
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(post_id, revision_digest) DO NOTHING""",
            (
                post_id,
                rev_canonical_url,
                rev_text,
                rev_language,
                rev_created_at,
                rev_updated_at,
                rev_rating,
                record.availability,
                rev_status,
                rev_title,
                rev_post_type,
                record.observed_at,
                raw_observation_id,
                post_rev_digest,
            ),
        )
        if post_rev_cur.rowcount == 1 and post_rev_cur.lastrowid is not None:
            post_revision_id = int(post_rev_cur.lastrowid)
        else:
            post_revision_id = int(
                self.connection.execute(
                    """SELECT post_revision_id FROM post_revisions
                       WHERE post_id = ? AND revision_digest = ?""",
                    (post_id, post_rev_digest),
                ).fetchone()[0]
            )
        post_obs_digest = stable_digest(
            "post_obs", post_revision_id, record.observed_at, raw_observation_id
        )
        self.connection.execute(
            """INSERT INTO post_revision_observations (
                   post_id, post_revision_id, observed_at, raw_observation_id, event_digest
               ) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(post_id, event_digest) DO NOTHING""",
            (post_id, post_revision_id, record.observed_at, raw_observation_id, post_obs_digest),
        )
        if prior is None:
            return WriteResult(post_id, "inserted")
        comparable = {
            "canonical_url": (
                record.canonical_url if record.canonical_url is not None else prior["canonical_url"]
            ),
            "text_content": record.text if record.text is not None else prior["text_content"],
            "language": record.language if record.language is not None else prior["language"],
            "updated_at": (
                record.updated_at if record.updated_at is not None else prior["updated_at"]
            ),
            "rating": record.rating if record.rating is not None else prior["rating"],
            "availability": record.availability,
            "status": record.status if record.status is not None else prior["status"],
            "title": record.title if record.title is not None else prior["title"],
            "provider_post_type": (
                record.provider_post_type
                if record.provider_post_type is not None
                else prior["provider_post_type"]
            ),
        }
        changed = record.observed_at >= prior["last_seen_at"] and any(
            comparable[key] != prior[key] for key in comparable
        )
        return WriteResult(post_id, "updated" if changed else "existing")

    def add_participant(
        self, post_id: int, account_id: int, role: str, *, raw_observation_id: int | None = None
    ) -> None:
        validate_role(role)
        self.connection.execute(
            """INSERT INTO post_participants (post_id, account_id, role, raw_observation_id)
               VALUES (?, ?, ?, ?) ON CONFLICT(post_id, account_id, role) DO UPDATE SET
               raw_observation_id = COALESCE(excluded.raw_observation_id,
                                             post_participants.raw_observation_id)""",
            (post_id, account_id, role, raw_observation_id),
        )

    def add_observation(
        self,
        post_id: int,
        event_type: str,
        source_kind: str,
        source_event_key: str,
        observed_at: str,
        *,
        import_run_id: int | None = None,
        raw_observation_id: int | None = None,
        collection_data: str | None = None,
    ) -> WriteResult:
        validate_event_type(event_type)
        if not source_kind or not source_event_key:
            raise ValueError("observation source kind and event key must not be empty")

        observed_at = normalize_timestamp(observed_at)
        existing = self.connection.execute(
            """SELECT observation_id, subject_id, observed_at, collection_data,
                      import_run_id, raw_observation_id FROM observations
               WHERE source_kind = ? AND source_event_key = ? AND event_type = ?""",
            (source_kind, source_event_key, event_type),
        ).fetchone()
        if existing is not None and int(existing["subject_id"]) != post_id:
            key = f"{source_kind}:{source_event_key}:{event_type}"
            raise ValueError(f"observation key {key} belongs to another post")
        self.connection.execute(
            """INSERT INTO observations (
                   subject_kind, subject_id, event_type, source_kind, source_event_key,
                   observed_at, collection_data, import_run_id, raw_observation_id
               ) VALUES ('post', ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(source_kind, source_event_key, event_type) DO UPDATE SET
                   observed_at = MAX(observations.observed_at, excluded.observed_at),
                   collection_data = CASE WHEN excluded.observed_at >= observations.observed_at
                       THEN excluded.collection_data ELSE observations.collection_data END,
                   import_run_id = CASE WHEN excluded.observed_at >= observations.observed_at
                       THEN excluded.import_run_id ELSE observations.import_run_id END,
                   raw_observation_id = CASE WHEN excluded.observed_at >= observations.observed_at
                       THEN excluded.raw_observation_id ELSE observations.raw_observation_id END""",
            (
                post_id,
                event_type,
                source_kind,
                source_event_key,
                observed_at,
                collection_data,
                import_run_id,
                raw_observation_id,
            ),
        )
        observation_id = int(
            self.connection.execute(
                """SELECT observation_id FROM observations
                   WHERE source_kind = ? AND source_event_key = ? AND event_type = ?""",
                (source_kind, source_event_key, event_type),
            ).fetchone()[0]
        )
        self.connection.execute(
            """INSERT INTO observation_revisions (
                   observation_id, observed_at, collection_data, import_run_id, raw_observation_id
               ) VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (observation_id, observed_at, collection_data, import_run_id, raw_observation_id),
        )
        if existing is None:
            outcome = "inserted"
        elif (
            collection_data != existing["collection_data"]
            or raw_observation_id != existing["raw_observation_id"]
        ):
            outcome = "updated"
        else:
            outcome = "existing"
        return WriteResult(observation_id, outcome)

    def add_relation(
        self,
        source_post_id: int,
        target_post_id: int,
        relation_type: str,
        *,
        raw_observation_id: int | None = None,
    ) -> None:
        self.connection.execute(
            """INSERT INTO post_relations (
                   source_post_id, target_post_id, relation_type, raw_observation_id
               ) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (source_post_id, target_post_id, relation_type, raw_observation_id),
        )

    def upsert_media(
        self,
        post_id: int,
        record: MediaOccurrenceRecord,
        *,
        raw_observation_id: int | None = None,
    ) -> WriteResult:
        if record.observed_at is None:
            raise ValueError("media occurrence observed_at is required for persistence")
        prior = self.connection.execute(
            """SELECT * FROM media_occurrences WHERE post_id = ? AND source_key = ?""",
            (post_id, record.source_key),
        ).fetchone()
        self.connection.execute(
            """INSERT INTO media_occurrences (
                   post_id, source_key, media_index, media_type, role, remote_url, preview_url,
                   mime_type, width, height, duration_ms, variants_json, alt_text, availability,
                   declared_md5, declared_sha256, declared_file_size, raw_observation_id,
                   observed_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(post_id, source_key) DO UPDATE SET
                   media_index = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN excluded.media_index ELSE media_occurrences.media_index END,
                   media_type = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN excluded.media_type ELSE media_occurrences.media_type END,
                   role = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.role, media_occurrences.role)
                       ELSE media_occurrences.role END,
                   remote_url = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.remote_url, media_occurrences.remote_url)
                       ELSE media_occurrences.remote_url END,
                   preview_url = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.preview_url, media_occurrences.preview_url)
                       ELSE media_occurrences.preview_url END,
                   mime_type = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.mime_type, media_occurrences.mime_type)
                       ELSE media_occurrences.mime_type END,
                   width = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.width, media_occurrences.width)
                       ELSE media_occurrences.width END,
                   height = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.height, media_occurrences.height)
                       ELSE media_occurrences.height END,
                   duration_ms = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.duration_ms, media_occurrences.duration_ms)
                       ELSE media_occurrences.duration_ms END,
                   variants_json = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.variants_json, media_occurrences.variants_json)
                       ELSE media_occurrences.variants_json END,
                   alt_text = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.alt_text, media_occurrences.alt_text)
                       ELSE media_occurrences.alt_text END,
                   availability = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN excluded.availability ELSE media_occurrences.availability END,
                   declared_md5 = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(LOWER(excluded.declared_md5), media_occurrences.declared_md5)
                       ELSE media_occurrences.declared_md5 END,
                   declared_sha256 = CASE WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(LOWER(excluded.declared_sha256),
                                     media_occurrences.declared_sha256)
                       ELSE media_occurrences.declared_sha256 END,
                   declared_file_size = CASE
                       WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.declared_file_size,
                                     media_occurrences.declared_file_size)
                       ELSE media_occurrences.declared_file_size END,
                   raw_observation_id = CASE
                       WHEN excluded.observed_at >= media_occurrences.observed_at
                       THEN COALESCE(excluded.raw_observation_id,
                                     media_occurrences.raw_observation_id)
                       ELSE media_occurrences.raw_observation_id END,
                   observed_at = MAX(media_occurrences.observed_at, excluded.observed_at)""",
            (
                post_id,
                record.source_key,
                record.index,
                record.media_type,
                record.role,
                record.remote_url,
                record.preview_url,
                record.mime_type,
                record.width,
                record.height,
                record.duration_ms,
                record.variants_json,
                record.alt_text,
                record.availability,
                record.declared_md5.lower() if record.declared_md5 is not None else None,
                record.declared_sha256.lower() if record.declared_sha256 is not None else None,
                record.declared_file_size,
                raw_observation_id,
                record.observed_at,
            ),
        )
        occurrence_id = int(
            self.connection.execute(
                """SELECT media_occurrence_id FROM media_occurrences
                   WHERE post_id = ? AND source_key = ?""",
                (post_id, record.source_key),
            ).fetchone()[0]
        )
        media_base = prior
        if prior is not None and record.observed_at < prior["observed_at"]:
            media_base = self.connection.execute(
                """SELECT r.role, r.remote_url, r.preview_url, r.mime_type,
                          r.width, r.height, r.duration_ms, r.variants_json, r.alt_text,
                          r.declared_md5, r.declared_sha256, r.declared_file_size
                     FROM media_occurrence_revision_observations o
                     JOIN media_occurrence_revisions r
                       ON r.media_occurrence_revision_id = o.media_occurrence_revision_id
                    WHERE o.media_occurrence_id = ? AND o.observed_at <= ?
                    ORDER BY o.observed_at DESC, o.media_occurrence_revision_observation_id DESC
                    LIMIT 1""",
                (occurrence_id, record.observed_at),
            ).fetchone()
        raw_remote = (
            record.remote_url
            if record.remote_url is not None
            else (media_base["remote_url"] if media_base is not None else None)
        )
        raw_preview = (
            record.preview_url
            if record.preview_url is not None
            else (media_base["preview_url"] if media_base is not None else None)
        )
        raw_variants = (
            record.variants_json
            if record.variants_json is not None
            else (media_base["variants_json"] if media_base is not None else None)
        )
        norm_remote_url = strip_volatile_url_params(raw_remote)
        norm_preview_url = strip_volatile_url_params(raw_preview)
        norm_variants_json = strip_volatile_variants_json(raw_variants)
        rev_role = (
            record.role
            if record.role is not None
            else (media_base["role"] if media_base is not None else None)
        )
        rev_mime = (
            record.mime_type
            if record.mime_type is not None
            else (media_base["mime_type"] if media_base is not None else None)
        )
        rev_width = (
            record.width
            if record.width is not None
            else (media_base["width"] if media_base is not None else None)
        )
        rev_height = (
            record.height
            if record.height is not None
            else (media_base["height"] if media_base is not None else None)
        )
        rev_duration = (
            record.duration_ms
            if record.duration_ms is not None
            else (media_base["duration_ms"] if media_base is not None else None)
        )
        rev_alt = (
            record.alt_text
            if record.alt_text is not None
            else (media_base["alt_text"] if media_base is not None else None)
        )
        rev_size = (
            record.declared_file_size
            if record.declared_file_size is not None
            else (media_base["declared_file_size"] if media_base is not None else None)
        )
        rev_md5 = (
            record.declared_md5.lower()
            if record.declared_md5 is not None
            else (
                str(media_base["declared_md5"]).lower()
                if media_base is not None and media_base["declared_md5"] is not None
                else None
            )
        )
        rev_sha256 = (
            record.declared_sha256.lower()
            if record.declared_sha256 is not None
            else (
                str(media_base["declared_sha256"]).lower()
                if media_base is not None and media_base["declared_sha256"] is not None
                else None
            )
        )
        media_rev_digest = stable_digest(
            "media_occurrence",
            record.index,
            record.media_type,
            rev_role,
            norm_remote_url,
            norm_preview_url,
            rev_mime,
            rev_width,
            rev_height,
            rev_duration,
            norm_variants_json,
            rev_alt,
            record.availability,
            rev_md5,
            rev_sha256,
            rev_size,
        )
        media_rev_cur = self.connection.execute(
            """INSERT INTO media_occurrence_revisions (
                   media_occurrence_id, media_index, media_type, role, remote_url, preview_url,
                   mime_type, width, height, duration_ms, variants_json, alt_text, availability,
                   declared_md5, declared_sha256, declared_file_size,
                   observed_at, raw_observation_id, revision_digest
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(media_occurrence_id, revision_digest) DO NOTHING""",
            (
                occurrence_id,
                record.index,
                record.media_type,
                rev_role,
                norm_remote_url,
                norm_preview_url,
                rev_mime,
                rev_width,
                rev_height,
                rev_duration,
                norm_variants_json,
                rev_alt,
                record.availability,
                rev_md5,
                rev_sha256,
                rev_size,
                record.observed_at,
                raw_observation_id,
                media_rev_digest,
            ),
        )
        if media_rev_cur.rowcount == 1 and media_rev_cur.lastrowid is not None:
            media_revision_id = int(media_rev_cur.lastrowid)
        else:
            media_revision_id = int(
                self.connection.execute(
                    """SELECT media_occurrence_revision_id FROM media_occurrence_revisions
                       WHERE media_occurrence_id = ? AND revision_digest = ?""",
                    (occurrence_id, media_rev_digest),
                ).fetchone()[0]
            )
        media_obs_digest = stable_digest(
            "media_obs", media_revision_id, record.observed_at, raw_observation_id
        )
        self.connection.execute(
            """INSERT INTO media_occurrence_revision_observations (
                   media_occurrence_id, media_occurrence_revision_id,
                   observed_at, raw_observation_id, event_digest
               ) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(media_occurrence_id, event_digest) DO NOTHING""",
            (
                occurrence_id,
                media_revision_id,
                record.observed_at,
                raw_observation_id,
                media_obs_digest,
            ),
        )
        if prior is None:
            self._ensure_work_anchor(post_id, occurrence_id, record.observed_at)
            return WriteResult(occurrence_id, "inserted")
        comparable = {
            "media_index": record.index,
            "media_type": record.media_type,
            "role": record.role if record.role is not None else prior["role"],
            "remote_url": (
                record.remote_url if record.remote_url is not None else prior["remote_url"]
            ),
            "preview_url": (
                record.preview_url if record.preview_url is not None else prior["preview_url"]
            ),
            "mime_type": record.mime_type if record.mime_type is not None else prior["mime_type"],
            "width": record.width if record.width is not None else prior["width"],
            "height": record.height if record.height is not None else prior["height"],
            "duration_ms": (
                record.duration_ms if record.duration_ms is not None else prior["duration_ms"]
            ),
            "variants_json": (
                record.variants_json if record.variants_json is not None else prior["variants_json"]
            ),
            "alt_text": record.alt_text if record.alt_text is not None else prior["alt_text"],
            "availability": record.availability,
            "declared_md5": (
                record.declared_md5.lower()
                if record.declared_md5 is not None
                else prior["declared_md5"]
            ),
            "declared_sha256": (
                record.declared_sha256.lower()
                if record.declared_sha256 is not None
                else prior["declared_sha256"]
            ),
            "declared_file_size": (
                record.declared_file_size
                if record.declared_file_size is not None
                else prior["declared_file_size"]
            ),
        }
        changed = record.observed_at >= prior["observed_at"] and any(
            comparable[key] != prior[key] for key in comparable
        )
        self._ensure_work_anchor(post_id, occurrence_id, record.observed_at)
        return WriteResult(occurrence_id, "updated" if changed else "existing")

    def _ensure_work_anchor(self, post_id: int, occurrence_id: int, observed_at: str) -> None:
        """Keep ``works`` and ``work_representations`` anchored on every occurrence write."""
        existing = self.connection.execute(
            "SELECT work_id FROM works WHERE origin_post_id = ?",
            (post_id,),
        ).fetchone()
        if existing is None:
            occurrence_count = int(
                self.connection.execute(
                    "SELECT COUNT(*) FROM media_occurrences WHERE post_id = ?",
                    (post_id,),
                ).fetchone()[0]
            )
            work_kind = "multi_page" if occurrence_count > 1 else "single"
            self.connection.execute(
                """INSERT INTO works (origin_post_id, work_kind, created_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(origin_post_id) DO NOTHING""",
                (post_id, work_kind, observed_at),
            )
            work_id = int(
                self.connection.execute(
                    "SELECT work_id FROM works WHERE origin_post_id = ?",
                    (post_id,),
                ).fetchone()[0]
            )
        else:
            work_id = int(existing[0])
        self.connection.execute(
            """INSERT INTO work_representations (work_id, media_occurrence_id, added_at)
               VALUES (?, ?, ?)
               ON CONFLICT(work_id, media_occurrence_id) DO NOTHING""",
            (work_id, occurrence_id, observed_at),
        )

    def link_asset(
        self,
        occurrence_id: int,
        record: AssetRecord,
        *,
        relationship: str = "reference",
        media_occurrence_revision_id: int | None = None,
        variant_key: str | None = None,
        declared_md5: str | None = None,
        declared_sha256: str | None = None,
    ) -> int:
        self.connection.execute(
            """INSERT INTO assets (
                   verified_sha256, verified_md5, phash, byte_size, storage_kind, storage_path,
                   verified_at, verification_method, detected_mime_type, detected_width,
                   detected_height, detected_frame_count
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(verified_sha256) DO UPDATE SET
                   -- A legacy assertion must not downgrade a managed asset
                   -- whose bytes have already been verified from storage.
                   verified_md5 = CASE
                       WHEN assets.storage_kind = 'managed'
                            AND excluded.storage_kind <> 'managed'
                       THEN assets.verified_md5
                       ELSE COALESCE(excluded.verified_md5, assets.verified_md5)
                   END,
                   phash = CASE
                       WHEN assets.storage_kind = 'managed'
                            AND excluded.storage_kind <> 'managed'
                       THEN assets.phash
                       ELSE COALESCE(excluded.phash, assets.phash)
                   END,
                   byte_size = CASE
                       WHEN assets.storage_kind = 'managed'
                            AND excluded.storage_kind <> 'managed'
                       THEN assets.byte_size
                       ELSE COALESCE(excluded.byte_size, assets.byte_size)
                   END,
                   storage_kind = CASE
                       WHEN assets.storage_kind = 'managed'
                            AND excluded.storage_kind <> 'managed'
                       THEN assets.storage_kind
                       ELSE excluded.storage_kind
                   END,
                   storage_path = CASE
                       WHEN assets.storage_kind = 'managed'
                            AND excluded.storage_kind <> 'managed'
                       THEN assets.storage_path
                       ELSE COALESCE(excluded.storage_path, assets.storage_path)
                   END,
                   verified_at = CASE
                       WHEN assets.storage_kind = 'managed'
                            AND excluded.storage_kind <> 'managed'
                       THEN assets.verified_at
                       ELSE COALESCE(excluded.verified_at, assets.verified_at)
                   END,
                   verification_method = CASE
                       WHEN assets.storage_kind = 'managed'
                            AND excluded.storage_kind <> 'managed'
                       THEN assets.verification_method
                       ELSE excluded.verification_method
                   END,
                   detected_mime_type = COALESCE(excluded.detected_mime_type,
                                                 assets.detected_mime_type),
                   detected_width = COALESCE(excluded.detected_width, assets.detected_width),
                   detected_height = COALESCE(excluded.detected_height, assets.detected_height),
                   detected_frame_count = COALESCE(excluded.detected_frame_count,
                                                   assets.detected_frame_count)""",
            (
                record.sha256,
                record.md5,
                record.phash,
                record.byte_size,
                record.storage_kind,
                record.storage_path,
                record.verified_at,
                record.verification_method,
                record.detected_mime_type,
                record.detected_width,
                record.detected_height,
                record.detected_frame_count,
            ),
        )
        asset_id = int(
            self.connection.execute(
                "SELECT asset_id FROM assets WHERE verified_sha256 = ?", (record.sha256,)
            ).fetchone()[0]
        )
        self.connection.execute(
            """INSERT INTO occurrence_assets (
                   media_occurrence_id, asset_id, relationship, verification_source
               ) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (occurrence_id, asset_id, relationship, record.verification_method),
        )
        # Associate the verified asset with the EXACT revision acquired when
        # provided; otherwise fall back to the latest observed revision.
        if media_occurrence_revision_id is not None:
            target_rev = self.connection.execute(
                """SELECT media_occurrence_revision_id, role, declared_md5, declared_sha256
                     FROM media_occurrence_revisions
                    WHERE media_occurrence_revision_id = ? AND media_occurrence_id = ?""",
                (media_occurrence_revision_id, occurrence_id),
            ).fetchone()
        else:
            target_rev = self.connection.execute(
                """SELECT r.media_occurrence_revision_id, r.role, r.declared_md5, r.declared_sha256
                     FROM media_occurrence_revision_observations o
                     JOIN media_occurrence_revisions r
                       ON r.media_occurrence_revision_id = o.media_occurrence_revision_id
                    WHERE o.media_occurrence_id = ?
                    ORDER BY o.observed_at DESC, o.media_occurrence_revision_observation_id DESC
                    LIMIT 1""",
                (occurrence_id,),
            ).fetchone()
        if target_rev is not None:
            role = str(target_rev["role"]).lower() if target_rev["role"] is not None else None
            if media_occurrence_revision_id is not None:
                dec_md5_raw = target_rev["declared_md5"]
                dec_sha_raw = target_rev["declared_sha256"]
            else:
                dec_md5_raw = target_rev["declared_md5"] or declared_md5
                dec_sha_raw = target_rev["declared_sha256"] or declared_sha256
            dec_md5 = str(dec_md5_raw).lower() if dec_md5_raw else None
            dec_sha = str(dec_sha_raw).lower() if dec_sha_raw else None
            ver_md5 = record.md5.lower() if record.md5 is not None else None
            ver_sha = record.sha256.lower() if record.sha256 is not None else None
            is_derivative = (
                role in {"sample", "preview", "thumbnail"}
                or relationship.lower() in {"sample", "preview", "thumbnail", "derivative"}
                or (variant_key or "").lower() in {"sample", "preview", "thumbnail", "derivative"}
            )
            if is_derivative:
                match_status = "derivative"
            elif (dec_md5 is not None and ver_md5 is not None and dec_md5 != ver_md5) or (
                dec_sha is not None and ver_sha is not None and dec_sha != ver_sha
            ):
                match_status = "hash_mismatch"
            elif (dec_md5 is not None and ver_md5 is not None and dec_md5 == ver_md5) or (
                dec_sha is not None and ver_sha is not None and dec_sha == ver_sha
            ):
                match_status = "matches_declared"
            else:
                match_status = "no_declared_hash"
            self.connection.execute(
                """INSERT INTO occurrence_asset_revisions (
                       media_occurrence_id, asset_id, relationship,
                       media_occurrence_revision_id, match_status, recorded_at
                   ) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT DO NOTHING""",
                (
                    occurrence_id,
                    asset_id,
                    relationship,
                    int(target_rev["media_occurrence_revision_id"]),
                    match_status,
                    record.verified_at or now(),
                ),
            )
        return asset_id
