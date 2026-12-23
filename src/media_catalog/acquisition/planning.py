from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_catalog.acquisition.policies import PolicyIdentity, policy_identity_for_platform
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.reads import read_connection
from media_catalog.persistence.support import now as _now
from media_catalog.persistence.support import strip_volatile_url_params
from media_catalog.records import (
    AcquisitionPlanItemRecord,
    AcquisitionPlanRecord,
    normalize_timestamp,
)

PLAN_VERSION = "media-acquisition-plan-v2"
MAX_VARIANTS_JSON_BYTES = 1024 * 1024


def _digest(value: object) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class AcquisitionSelection:
    media_occurrence_id: int
    variant_key: str = "primary"

    def __post_init__(self) -> None:
        if self.media_occurrence_id <= 0:
            raise ValueError("media occurrence id must be positive")
        if not self.variant_key or not self.variant_key.strip() or len(self.variant_key) > 500:
            raise ValueError("variant key must be between 1 and 500 characters")


@dataclass(frozen=True, slots=True)
class PlannedAcquisitionItem:
    item_key: str
    media_occurrence_id: int
    variant_key: str
    selected_url: str | None
    material_digest: str
    request_policy: PolicyIdentity | None
    source_raw_observation_id: int | None
    eligibility: str
    exclusion_reason: str | None
    satisfied_asset_id: int | None
    declared_sha256: str | None
    declared_md5: str | None
    declared_file_size: int | None
    declared_mime_type: str | None
    declared_width: int | None
    declared_height: int | None
    source_revision_id: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "item_key": self.item_key,
            "media_occurrence_id": self.media_occurrence_id,
            "variant_key": self.variant_key,
            "material_digest": self.material_digest,
            "request_policy_key": self.request_policy.key if self.request_policy else None,
            "request_policy_version": self.request_policy.version if self.request_policy else None,
            "source_raw_observation_id": self.source_raw_observation_id,
            "source_revision_id": self.source_revision_id,
            "eligibility": self.eligibility,
            "exclusion_reason": self.exclusion_reason,
            "satisfied_asset_id": self.satisfied_asset_id,
            "declared_sha256": self.declared_sha256,
            "declared_md5": self.declared_md5,
            "declared_file_size": self.declared_file_size,
            "declared_mime_type": self.declared_mime_type,
            "declared_width": self.declared_width,
            "declared_height": self.declared_height,
        }

    def to_record(self, acquisition_plan_id: int, created_at: str) -> AcquisitionPlanItemRecord:
        policy = self.request_policy or PolicyIdentity(
            "unsupported-provider", "unsupported-provider-v1"
        )
        return AcquisitionPlanItemRecord(
            acquisition_plan_id=acquisition_plan_id,
            item_key=self.item_key,
            media_occurrence_id=self.media_occurrence_id,
            variant_key=self.variant_key,
            material_digest=self.material_digest,
            request_policy_key=policy.key,
            request_policy_version=policy.version,
            eligibility=self.eligibility,
            created_at=created_at,
            source_raw_observation_id=self.source_raw_observation_id,
            exclusion_reason=self.exclusion_reason,
            satisfied_asset_id=self.satisfied_asset_id,
            declared_sha256=self.declared_sha256,
            declared_md5=self.declared_md5,
            declared_file_size=self.declared_file_size,
            declared_mime_type=self.declared_mime_type,
            declared_width=self.declared_width,
            declared_height=self.declared_height,
        )


@dataclass(frozen=True, slots=True)
class AcquisitionPlanPreview:
    plan_version: str
    selection_digest: str
    created_at: str
    items: tuple[PlannedAcquisitionItem, ...]
    duplicate_count: int = 0

    @property
    def counts(self) -> dict[str, int]:
        return {
            "requested": len(self.items),
            "eligible": sum(item.eligibility == "eligible" for item in self.items),
            "already_satisfied": sum(
                item.eligibility == "already_satisfied" for item in self.items
            ),
            "excluded": sum(item.eligibility == "excluded" for item in self.items),
            "duplicates": self.duplicate_count,
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan_version": self.plan_version,
            "selection_digest": self.selection_digest,
            "created_at": self.created_at,
            "counts": self.counts,
            "items": [item.as_dict() for item in self.items],
        }

    def to_record(self) -> AcquisitionPlanRecord:
        counts = self.counts
        return AcquisitionPlanRecord(
            self.plan_version,
            self.selection_digest,
            counts["requested"],
            counts["eligible"],
            counts["already_satisfied"],
            counts["excluded"],
            self.created_at,
        )


def _occurrence(connection: sqlite3.Connection, occurrence_id: int) -> sqlite3.Row | None:
    return connection.execute(
        """SELECT mo.*, post.native_post_id, platform.platform_key
           FROM media_occurrences mo
           JOIN posts post USING(post_id)
           JOIN platforms platform USING(platform_id)
           WHERE mo.media_occurrence_id = ?""",
        (occurrence_id,),
    ).fetchone()


def resolve_occurrence_variants(row: Mapping[str, Any]) -> tuple[dict[str, str], str | None]:
    """Resolve the named acquisition variants for one occurrence.

    The returned URLs are intentionally an internal planning representation.
    Callers that expose this information must project only the variant names;
    the URL is required by the downloader to build its request, but is never a
    safe browsing value.
    """

    variants: dict[str, str] = {}
    remote_url = row["remote_url"]
    preview_url = row["preview_url"]
    if isinstance(remote_url, str) and remote_url:
        variants["primary"] = remote_url
    if isinstance(preview_url, str) and preview_url:
        variants.setdefault("preview", preview_url)
    raw = row["variants_json"]
    if raw is None:
        return variants, None
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_VARIANTS_JSON_BYTES:
        return variants, "invalid_variants"
    try:
        document = json.loads(raw)
    except (TypeError, ValueError):
        return variants, "invalid_variants"
    if not isinstance(document, dict):
        return variants, "invalid_variants"
    entries = document.get("variants")
    if entries is not None:
        if not isinstance(entries, list):
            return variants, "invalid_variants"
        for entry in entries:
            if not isinstance(entry, dict):
                return variants, "invalid_variants"
            role = entry.get("role")
            url = entry.get("url")
            if not isinstance(role, str) or not role:
                return variants, "invalid_variants"
            if url is None:
                # A well-formed entry with no URL is a role the provider does
                # not offer for this occurrence (e621 samples on originals);
                # it must not poison the variants that do exist.
                continue
            if not isinstance(url, str) or not url:
                return variants, "invalid_variants"
            existing = variants.get(role)
            if existing is not None and existing != url:
                return variants, "ambiguous_variant"
            variants[role] = url
    archive = document.get("archive")
    if isinstance(archive, dict) and isinstance(archive.get("url"), str):
        variants.setdefault("archive", archive["url"])
        variants.setdefault("primary", archive["url"])
    return variants, None


def _latest_occurrence_revision_id(
    connection: sqlite3.Connection, media_occurrence_id: int
) -> int | None:
    row = connection.execute(
        """SELECT media_occurrence_revision_id
             FROM media_occurrence_revision_observations
            WHERE media_occurrence_id = ?
            ORDER BY observed_at DESC, media_occurrence_revision_observation_id DESC
            LIMIT 1""",
        (media_occurrence_id,),
    ).fetchone()
    return int(row[0]) if row is not None else None


def _satisfied_asset(
    connection: sqlite3.Connection,
    row: Mapping[str, Any],
    variant_key: str,
    selected_url: str,
    *,
    material_digest: str,
    declared: Mapping[str, Any],
) -> int | None:
    original = selected_url == row["remote_url"] and variant_key in {"primary", "original"}
    dec_sha = str(declared["sha256"]).lower() if declared.get("sha256") else None
    dec_md5 = str(declared["md5"]).lower() if declared.get("md5") else None
    prior = connection.execute(
        """SELECT ari.asset_id, LOWER(a.verified_sha256) AS ver_sha,
                  LOWER(a.verified_md5) AS ver_md5
             FROM media_acquisition_run_items ari
             JOIN media_acquisition_plan_items api USING(acquisition_plan_item_id)
             JOIN assets a ON a.asset_id = ari.asset_id
            WHERE api.media_occurrence_id = ?
              AND api.variant_key = ?
              AND api.material_digest = ?
              AND ari.state IN ('complete', 'satisfied')
              AND ari.asset_id IS NOT NULL
            ORDER BY ari.acquisition_run_item_id DESC
            LIMIT 1""",
        (row["media_occurrence_id"], variant_key, material_digest),
    ).fetchone()
    if prior is not None:
        if original:
            if dec_sha is not None and prior["ver_sha"] is not None and prior["ver_sha"] != dec_sha:
                return None
            if dec_md5 is not None and prior["ver_md5"] is not None and prior["ver_md5"] != dec_md5:
                return None
        return int(prior["asset_id"])
    if not original:
        return None
    if dec_sha is not None:
        match = connection.execute(
            """SELECT a.asset_id, LOWER(a.verified_md5) AS ver_md5
                 FROM occurrence_assets oa
                 JOIN assets a USING(asset_id)
                WHERE oa.media_occurrence_id = ?
                  AND LOWER(oa.relationship) NOT IN ('sample', 'preview', 'thumbnail', 'derivative')
                  AND LOWER(a.verified_sha256) = ?
                ORDER BY a.asset_id
                LIMIT 1""",
            (row["media_occurrence_id"], dec_sha),
        ).fetchone()
        if match is not None and (
            dec_md5 is None or match["ver_md5"] is None or match["ver_md5"] == dec_md5
        ):
            return int(match["asset_id"])
        return None
    if dec_md5 is not None:
        match = connection.execute(
            """SELECT a.asset_id
                 FROM occurrence_assets oa
                 JOIN assets a USING(asset_id)
                WHERE oa.media_occurrence_id = ?
                  AND LOWER(oa.relationship) NOT IN ('sample', 'preview', 'thumbnail', 'derivative')
                  AND LOWER(a.verified_md5) = ?
                ORDER BY a.asset_id
                LIMIT 1""",
            (row["media_occurrence_id"], dec_md5),
        ).fetchone()
        if match is not None:
            return int(match["asset_id"])
    return None


def _plan_item(
    connection: sqlite3.Connection,
    selection: AcquisitionSelection,
    policy_resolver: Callable[[str], PolicyIdentity | None],
) -> PlannedAcquisitionItem:
    row = _occurrence(connection, selection.media_occurrence_id)
    item_key = _digest([selection.media_occurrence_id, selection.variant_key])
    if row is None:
        return PlannedAcquisitionItem(
            item_key,
            selection.media_occurrence_id,
            selection.variant_key,
            None,
            _digest(["missing", selection.media_occurrence_id, selection.variant_key]),
            None,
            None,
            "excluded",
            "missing_occurrence",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        )
    row_data = dict(row)
    policy = policy_resolver(row["platform_key"])
    variants, variants_error = resolve_occurrence_variants(row_data)
    selected_url = variants.get(selection.variant_key)
    exclusion_reason = None
    if policy is None:
        exclusion_reason = "unsupported_provider"
    elif row["availability"] != "available":
        exclusion_reason = "unavailable_occurrence"
    elif variants_error is not None:
        exclusion_reason = variants_error
    elif row["platform_key"] == "e621" and selection.variant_key not in {
        "original",
        "sample",
        "preview",
    }:
        # e621 exposes explicit representation roles. Do not let the generic
        # default ``primary`` selection defer an unsupported-variant failure to
        # execution after a durable run has already been created.
        exclusion_reason = "unsupported_variant"
    elif selected_url is None:
        exclusion_reason = "missing_variant"
    original = (
        selected_url is not None
        and selected_url == row["remote_url"]
        and selection.variant_key in {"primary", "original"}
    )
    declared = {
        "sha256": row["declared_sha256"] if original else None,
        "md5": row["declared_md5"] if original else None,
        "file_size": row["declared_file_size"] if original else None,
        # e621's occurrence MIME type describes its original file.  Its
        # derivatives carry no original claims; their MIME, dimensions, and
        # byte size are recorded from local inspection.  Keep the existing
        # MIME projection for other providers for compatibility.
        "mime_type": row["mime_type"] if original or row["platform_key"] != "e621" else None,
        "width": row["width"] if original else None,
        "height": row["height"] if original else None,
    }
    material = {
        "occurrence_id": row["media_occurrence_id"],
        "source_key": row["source_key"],
        "variant_key": selection.variant_key,
        "selected_url": strip_volatile_url_params(selected_url, platform=row["platform_key"]),
        "availability": row["availability"],
        "policy": [policy.key, policy.version] if policy else None,
        "declared": declared,
    }
    material_digest = _digest(material)
    source_revision_id = _latest_occurrence_revision_id(connection, selection.media_occurrence_id)
    satisfied_asset_id = (
        _satisfied_asset(
            connection,
            row_data,
            selection.variant_key,
            selected_url,
            material_digest=material_digest,
            declared=declared,
        )
        if selected_url is not None and exclusion_reason is None
        else None
    )
    eligibility = (
        "excluded"
        if exclusion_reason is not None
        else "already_satisfied"
        if satisfied_asset_id is not None
        else "eligible"
    )
    return PlannedAcquisitionItem(
        item_key,
        selection.media_occurrence_id,
        selection.variant_key,
        selected_url,
        material_digest,
        policy,
        row["raw_observation_id"],
        eligibility,
        exclusion_reason,
        satisfied_asset_id,
        declared["sha256"],
        declared["md5"],
        declared["file_size"],
        declared["mime_type"],
        declared["width"],
        declared["height"],
        source_revision_id=source_revision_id,
    )


def evaluate_occurrence_variant(
    connection: sqlite3.Connection,
    selection: AcquisitionSelection,
    *,
    policy_resolver: Callable[[str], PolicyIdentity | None] = policy_identity_for_platform,
) -> PlannedAcquisitionItem:
    """Evaluate one occurrence/variant using the acquisition planner rules.

    This pure, read-only evaluator is shared by media browsing and explicit
    acquisition planning.  It retains the planner's URL-bearing internal
    result so the execution path remains unchanged; browsing must project the
    result without serializing ``selected_url``.
    """

    return _plan_item(connection, selection, policy_resolver)


def plan_acquisition(
    database: CatalogDatabase | Path | str,
    selections: Iterable[AcquisitionSelection],
    *,
    max_items: int,
    allow_wal: bool = True,
    clock: Callable[[], str] = _now,
    policy_resolver: Callable[[str], PolicyIdentity | None] = policy_identity_for_platform,
) -> AcquisitionPlanPreview:
    if max_items <= 0:
        raise ValueError("max items must be positive")
    unique: list[AcquisitionSelection] = []
    seen: set[tuple[int, str]] = set()
    duplicate_count = 0
    for selection in selections:
        key = (selection.media_occurrence_id, selection.variant_key)
        if key in seen:
            duplicate_count += 1
            continue
        if len(unique) >= max_items:
            raise ValueError("selection exceeds acquisition planning item limit")
        seen.add(key)
        unique.append(selection)
    if not unique:
        raise ValueError("at least one acquisition selection is required")
    with read_connection(database, allow_wal=allow_wal) as connection:
        items = tuple(
            evaluate_occurrence_variant(connection, selection, policy_resolver=policy_resolver)
            for selection in unique
        )
    created_at = normalize_timestamp(clock())
    selection_digest = _digest(
        [[item.media_occurrence_id, item.variant_key, item.material_digest] for item in items]
    )
    return AcquisitionPlanPreview(
        PLAN_VERSION,
        selection_digest,
        created_at,
        items,
        duplicate_count,
    )


def check_planned_item_current(
    database: CatalogDatabase | Path | str,
    planned_item: PlannedAcquisitionItem,
    *,
    policy_resolver: Callable[[str], PolicyIdentity | None] = policy_identity_for_platform,
) -> tuple[bool, str | None]:
    preview = plan_acquisition(
        database,
        [AcquisitionSelection(planned_item.media_occurrence_id, planned_item.variant_key)],
        max_items=1,
        clock=lambda: "1970-01-01T00:00:00Z",
        policy_resolver=policy_resolver,
    )
    current = preview.items[0]
    if current.material_digest != planned_item.material_digest:
        return False, "stale_target"
    return True, None


@dataclass(frozen=True, slots=True)
class ExpansionAcquisitionPreview:
    """Expansion-plan-scoped acquisition preview resolved offline from committed associations."""

    library_plan_id: int
    committed_post_count: int
    details_required_post_count: int
    unavailable_occurrence_count: int
    excluded_by_limit: int
    preview: AcquisitionPlanPreview

    def as_dict(self) -> dict[str, Any]:
        return {
            "library_plan_id": self.library_plan_id,
            "committed_posts": self.committed_post_count,
            "details_required_posts": self.details_required_post_count,
            "unavailable_occurrences": self.unavailable_occurrence_count,
            "excluded_by_limit": self.excluded_by_limit,
            **self.preview.as_dict(),
        }


def plan_expansion_acquisition(
    database: CatalogDatabase | Path | str,
    library_plan_id: int,
    *,
    variant: str | None = None,
    availability: str = "available",
    max_items: int,
    allow_wal: bool = True,
    clock: Callable[[], str] = _now,
    policy_resolver: Callable[[str], PolicyIdentity | None] = policy_identity_for_platform,
) -> ExpansionAcquisitionPreview:
    """Resolve acquisition selections from a committed expansion plan's associations.

    The occurrence set comes from the plan's committed expansion-to-post
    associations across all of its executions, deduplicated by post; posts
    whose listings committed no occurrences are counted as requiring detail
    synchronization instead of being selected. The item limit caps the
    selection and reports the remainder as excluded by limit rather than
    raising, and the underlying planner still evaluates per-item eligibility
    and exclusions offline.
    """

    if max_items <= 0:
        raise ValueError("max items must be positive")
    if library_plan_id <= 0:
        raise ValueError("library expansion plan id must be positive")
    if variant is not None and not variant.strip():
        raise ValueError("variant must not be empty")
    with read_connection(database, allow_wal=allow_wal) as connection:
        plan_row = connection.execute(
            """SELECT library_expansion_plan_id FROM library_expansion_plans
                WHERE library_expansion_plan_id = ?""",
            (library_plan_id,),
        ).fetchone()
        if plan_row is None:
            raise ValueError("library expansion plan not found")
        rows = connection.execute(
            """SELECT posts.post_id, mo.media_occurrence_id, mo.availability
                 FROM (SELECT DISTINCT lep.post_id
                         FROM library_expansion_posts lep
                         JOIN library_expansion_executions exe
                           ON exe.library_expansion_execution_id =
                              lep.library_expansion_execution_id
                        WHERE exe.library_expansion_plan_id = ?) posts
                 LEFT JOIN media_occurrences mo ON mo.post_id = posts.post_id
                ORDER BY posts.post_id, mo.media_occurrence_id""",
            (library_plan_id,),
        ).fetchall()
        post_ids = {int(row["post_id"]) for row in rows}
        details_required_post_ids = {
            int(row["post_id"]) for row in rows if row["media_occurrence_id"] is None
        }
        occurrences = [
            (int(row["media_occurrence_id"]), str(row["availability"]))
            for row in rows
            if row["media_occurrence_id"] is not None
        ]
        matching = [
            occurrence_id
            for occurrence_id, occurrence_availability in occurrences
            if occurrence_availability == availability
        ]
        capped = matching[:max_items]
        excluded_by_limit = len(matching) - len(capped)
        items = tuple(
            evaluate_occurrence_variant(
                connection,
                AcquisitionSelection(occurrence_id, variant or "primary"),
                policy_resolver=policy_resolver,
            )
            for occurrence_id in capped
        )
    preview = AcquisitionPlanPreview(
        PLAN_VERSION,
        _digest(
            [[item.media_occurrence_id, item.variant_key, item.material_digest] for item in items]
        ),
        normalize_timestamp(clock()),
        items,
    )
    return ExpansionAcquisitionPreview(
        library_plan_id,
        len(post_ids),
        len(details_required_post_ids),
        len(occurrences) - len(matching),
        excluded_by_limit,
        preview,
    )
