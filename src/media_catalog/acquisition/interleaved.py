"""Interleaved refresh-and-download for signed-URL channels.

Sankaku's media URLs are per-request signed, and the tokens die within
roughly 25-40 minutes of issuance regardless of their ``e=``/``expires=``
parameters (measured live; plan doc section 11).  Batched refresh-then-
download therefore fails wholesale, while interleaved per-item refresh ->
download verified 494/500 files in the content pilot.

This module is that working shape as a supported operation, with deliberate
harvest selection: for one platform's posts with unverified image
occurrences, posts of work components with no file-verified occurrence
anywhere in the catalog (uncovered works) are attempted before new
representations of covered works; optional identity scoping restricts the
harvest to confirmed identities' members' posts; occurrences whose declared
MD5 is already file-verified are skipped by default (downloading
known-identical bytes adds no work).  Each post's metadata refreshes
through the standard sync service and its download plans and executes from
those fresh URLs before the next post refreshes.  Posts already fully
verified are skipped without spending a refresh request; one dead item
never stops the batch; item, byte, and time budgets stop the operation
between items.

An explicit experiment selection mode (``selection="experiment"``, change
``extend-matching-spike-corpus``) runs the same loop over a different,
offline derivation: posts whose acquisition would COMPLETE a
similarity-experiment pair class — cross-platform mirrors (unverified posts
whose component holds a file-verified member on another platform),
corroborated versions (components bound by reviewed equivalence evidence),
and provider-scale pairs (sample variants of file-verified originals).  The
normal harvest is untouched when the mode is not requested; the completed
pairs are CANDIDATE material for the deferred experiments, never verdicts.

The summary reports files, hashes, and works separately: downloaded
occurrence counts, ``new_verified_md5s`` (distinct MD5 values newly
file-verified by this operation), and ``new_work_components`` (distinct
work components that gained their FIRST file-verified occurrence through
this operation) — mirrors never inflate the work count.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from media_catalog.acquisition import AcquisitionSelection, plan_acquisition
from media_catalog.acquisition.service import AcquisitionService
from media_catalog.adapters import AdapterOperation
from media_catalog.records import AcquisitionLimits
from media_catalog.remote_sync import SyncLimits
from media_catalog.work_graph import (
    LABEL_BINDING,
    RELATIONSHIP_BINDING,
    WorkComponentIndex,
)

#: One post's refresh: two requests, one page, forty records, thirty seconds
#: (the budgets the content pilot used per item).
REFRESH_LIMITS = SyncLimits(2, 1, 40, 30)

#: One item's download: the per-item ceiling, two attempts, ninety seconds,
#: four redirects, no quarantine bytes (a failed item is contained, not
#: retained for retry inside this operation).
_ITEM_MAX_BYTES = 128 * 1024 * 1024
_ITEM_SECONDS = 90
_ITEM_ATTEMPTS = 2
_ITEM_REDIRECTS = 4

#: How long a non-retryable acquisition failure keeps a post out of harvest
#: selection (the tombstone-cooldown convention): a repeated run inside
#: the window advances instead of re-spending budgets on the same dead
#: occurrence; a later run re-tests provider-side recovery.
_DEAD_COOLDOWN_DAYS = 7

#: The image predicate: provider image/* mime spellings plus the X
#: vocabulary (photo, animated_gif) — the timeline and bookmark imports
#: store provider-declared kinds, and both are downloadable images under
#: the media policies.
_IMAGE_MEDIA_SQL = "(mo.media_type LIKE 'image%' OR mo.media_type IN ('photo', 'animated_gif'))"

_UNVERIFIED_IMAGE_OCCURRENCES = f"""SELECT mo.media_occurrence_id, mo.declared_md5,
       mo.variants_json
  FROM media_occurrences mo
 WHERE mo.post_id = ?
   AND mo.remote_url IS NOT NULL
   AND {_IMAGE_MEDIA_SQL}
   AND NOT EXISTS (SELECT 1 FROM occurrence_assets oa
                    JOIN assets a ON a.asset_id = oa.asset_id
                   WHERE oa.media_occurrence_id = mo.media_occurrence_id)
 ORDER BY mo.media_occurrence_id"""


class MetadataRefresher(Protocol):
    """The refresh surface the operation needs: one bounded FETCH_POST run
    per post through the platform's standard sync service."""

    def synchronize(
        self,
        operation: AdapterOperation,
        target: str,
        *,
        limits: SyncLimits,
    ) -> Any: ...


def acquire_fresh(
    database: Any,
    sync: MetadataRefresher,
    downloader: AcquisitionService,
    platform: str,
    *,
    max_items: int,
    max_total_bytes: int,
    max_seconds: int,
    identity_ids: list[int] | None = None,
    include_known_md5: bool = False,
    selection: str = "missing_work",
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Interleave per-post refresh with immediate download for one platform.

    ``sync`` and ``downloader`` are supplied by the caller (the CLI wires the
    platform's adapter factory through ``adapter_construction`` so pacing
    floors and credentials never drift from the metadata commands).
    Selection is offline and deliberate (see module docstring); ``identity_ids``
    restricts the harvest to confirmed identities' members' posts.
    ``selection`` picks the mode: ``"missing_work"`` (the normal harvest,
    default) or ``"experiment"`` (pair-completing representations — see
    ``_select_experiment_posts``).
    """

    if max_items <= 0:
        raise ValueError("max items must be positive")
    if max_total_bytes <= 0:
        raise ValueError("max total bytes must be positive")
    if max_seconds <= 0:
        raise ValueError("max seconds must be positive")
    if selection not in ("missing_work", "experiment"):
        raise ValueError(f"unknown selection mode: {selection!r}")

    connection = database.connection
    known_md5s = _verified_md5s(connection)
    verified_posts = _verified_posts(connection)
    dead_occurrences = _permanently_dead_occurrences(connection)
    if selection == "experiment":
        selected = _select_experiment_posts(connection, platform, identity_ids, dead_occurrences)
        selection_block = {
            "experiment_cross_platform": selected["tiers"]["cross_platform"],
            "experiment_corroborated_version": selected["tiers"]["corroborated_version"],
            "experiment_sample_variant": selected["tiers"]["sample_variant"],
            "out_of_scope": selected["out_of_scope"],
            "permanently_dead_skipped": selected["permanently_dead_skipped"],
        }
    else:
        selected = _select_posts(
            connection,
            platform,
            identity_ids,
            known_md5s,
            verified_posts,
            include_known_md5,
            dead_occurrences,
        )
        selection_block = {
            "uncovered_tier": selected["uncovered_tier"],
            "covered_tier": selected["covered_tier"],
            "out_of_scope": selected["out_of_scope"],
            "permanently_dead_skipped": selected["permanently_dead_skipped"],
        }
    results: dict[str, Any] = {
        "platform": platform,
        "attempted": 0,
        "downloaded": 0,
        "failed": 0,
        "skipped": 0,
        "known_identical_skipped": selected["known_identical_skipped"],
        "received_bytes": 0,
        "stopped_reason": "items",
        "selection": selection_block,
        "experiment_tiers_attempted": {
            "cross_platform": 0,
            "corroborated_version": 0,
            "sample_variant": 0,
        },
        "downloaded_occurrence_ids": [],
        "downloaded_post_ids": [],
        "failure_examples": [],
    }
    deadline = monotonic() + max_seconds
    bytes_remaining = max_total_bytes
    running_known = set(known_md5s)

    for post_row in selected["posts"]:
        if results["attempted"] >= max_items:
            break
        if results["received_bytes"] >= max_total_bytes:
            results["stopped_reason"] = "bytes"
            break
        if monotonic() >= deadline:
            results["stopped_reason"] = "time"
            break

        post_id = int(post_row["post_id"])
        sample_tier = post_row.get("experiment_tier") == "sample_variant"
        # Prior-completion skip: a post completed between selection and
        # processing is skipped without spending a refresh request.  The
        # sample tier targets variant completions of ALREADY-verified
        # occurrences, so its occurrence query is the sample-eligible one.
        occurrences = (
            _sample_eligible_occurrences(connection, post_id, platform, dead_occurrences)
            if sample_tier
            else _live_occurrences(connection, post_id, dead_occurrences)
        )
        if not occurrences:
            results["skipped"] += 1
            continue
        occurrence = (
            occurrences[0]
            if sample_tier
            else _pick_occurrence(occurrences, running_known, include_known_md5)
        )
        if occurrence is None:
            results["known_identical_skipped"] += 1
            continue

        results["attempted"] += 1
        experiment_tier = post_row.get("experiment_tier")
        if experiment_tier is not None:
            results["experiment_tiers_attempted"][experiment_tier] = (
                results["experiment_tiers_attempted"].get(experiment_tier, 0) + 1
            )
        native_post_id = str(post_row["native_post_id"])
        try:
            refreshed = sync.synchronize(
                AdapterOperation.FETCH_POST, native_post_id, limits=REFRESH_LIMITS
            )
            if refreshed.status != "complete":
                results["failed"] += 1
                continue
            # Fresh metadata may carry new declared MD5s or new occurrences.
            occurrences = (
                _sample_eligible_occurrences(connection, post_id, platform, dead_occurrences)
                if sample_tier
                else _live_occurrences(connection, post_id, dead_occurrences)
            )
            occurrence = (
                occurrences[0]
                if sample_tier
                else _pick_occurrence(occurrences, running_known, include_known_md5)
            )
            if occurrence is None:
                results["skipped"] += 1
                continue
            occurrence_id = int(occurrence["media_occurrence_id"])

            preview = plan_acquisition(
                database,
                # The sample tier names its variant explicitly — the
                # original is already file-verified and must not be
                # re-downloaded.
                [
                    AcquisitionSelection(
                        occurrence_id, "sample" if sample_tier else _variant_key(occurrence)
                    )
                ],
                max_items=1,
            )
            summary = downloader.execute(
                preview,
                AcquisitionLimits(
                    max_items=1,
                    max_item_bytes=_ITEM_MAX_BYTES,
                    max_total_bytes=bytes_remaining,
                    max_attempts_per_item=_ITEM_ATTEMPTS,
                    max_seconds=_ITEM_SECONDS,
                    max_redirects=_ITEM_REDIRECTS,
                    max_quarantine_bytes=0,
                ),
            )
            payload = summary.as_dict()
            received = min(int(payload.get("received_bytes") or 0), bytes_remaining)
            bytes_remaining -= received
            results["received_bytes"] += received
            if (payload.get("counts") or {}).get("downloaded"):
                results["downloaded"] += 1
                results["downloaded_occurrence_ids"].append(occurrence_id)
                results["downloaded_post_ids"].append(post_id)
                _note_verified_md5(connection, occurrence_id, running_known)
            else:
                results["failed"] += 1
        except Exception as error:  # one dead item never stops the batch
            # The item's own ledgers (remote run, acquisition run) already
            # record the failure where they can; the batch contract continues.
            results["failed"] += 1
            if len(results["failure_examples"]) < 8:
                results["failure_examples"].append(
                    {"native_post_id": native_post_id, "error": str(error)[:200]}
                )

    downloaded_occurrence_ids = results["downloaded_occurrence_ids"]
    downloaded_post_ids = results["downloaded_post_ids"]
    del results["downloaded_occurrence_ids"]
    del results["downloaded_post_ids"]
    results["new_verified_md5s"] = _new_verified_md5s(
        connection, downloaded_occurrence_ids, known_md5s
    )
    results["new_work_components"] = _new_work_components(
        connection, downloaded_post_ids, verified_posts
    )
    return results


def _pick_occurrence(
    occurrences: list[sqlite3.Row], known_md5s: set[str], include_known_md5: bool
) -> sqlite3.Row | None:
    """The first unverified image occurrence whose declared MD5 is not
    already file-verified (a NULL declared MD5 is never known-identical).
    With ``include_known_md5`` the first occurrence wins regardless."""

    for occurrence in occurrences:
        if include_known_md5:
            return occurrence
        declared = occurrence["declared_md5"]
        if declared is None or str(declared) not in known_md5s:
            return occurrence
    return None


def _variant_key(occurrence: sqlite3.Row) -> str:
    """The explicit variant the occurrence names, for platforms whose
    policy refuses the generic default (e621 exposes role-named
    original/sample/preview variants and reports ``primary`` as an
    unsupported-variant exclusion).  Prefers the ``original`` role, then
    ``sample``, then ``preview``; the generic ``primary`` otherwise (the
    planner treats primary and original equivalently where both are
    admitted)."""

    raw = occurrence["variants_json"]
    if not raw:
        return "primary"
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return "primary"
    variants = parsed.get("variants") if isinstance(parsed, dict) else None
    if not isinstance(variants, list):
        return "primary"
    roles = {
        str(entry.get("role"))
        for entry in variants
        if isinstance(entry, dict) and entry.get("role")
    }
    for role in ("original", "sample", "preview"):
        if role in roles:
            return role
    return "primary"


def _note_verified_md5(
    connection: sqlite3.Connection, occurrence_id: int, known_md5s: set[str]
) -> None:
    """Fold a just-verified occurrence's MD5(s) into the running known set
    so later picks in the same batch see them."""

    for row in connection.execute(
        """SELECT a.verified_md5
             FROM occurrence_assets oa
             JOIN assets a ON a.asset_id = oa.asset_id
            WHERE oa.media_occurrence_id = ? AND a.verified_md5 IS NOT NULL""",
        (occurrence_id,),
    ):
        known_md5s.add(str(row[0]))


def _select_posts(
    connection: sqlite3.Connection,
    platform: str,
    identity_ids: list[int] | None,
    known_md5s: set[str],
    verified_posts: set[int],
    include_known_md5: bool,
    dead_occurrences: set[int],
) -> dict[str, Any]:
    """Offline, deterministic harvest selection.

    Two tiers — posts whose unverified occurrences belong to work components
    with no file-verified occurrence anywhere (uncovered works) first, then
    new representations of covered works — each ordered by post id.
    Identity scope restricts to the named confirmed identities' members'
    posts; posts whose every unverified occurrence declares an
    already-verified MD5 are excluded as known-identical (unless explicitly
    included); occurrences with a recent non-retryable acquisition failure
    are excluded so repeated runs advance past permanently dead occurrences
    instead of re-spending their budgets.  The cooldown is occurrence-level,
    never post-level: one dead representation does not condemn a post's
    other occurrences (a mirror on another channel stays harvestable); a
    post leaves selection only when ALL of its occurrences are dead.  No
    provider request is issued.
    """

    scope = _identity_member_posts(connection, identity_ids) if identity_ids else None
    index = WorkComponentIndex(connection)
    rows = connection.execute(
        f"""SELECT p.post_id, p.native_post_id,
                  mo.media_occurrence_id, mo.declared_md5
             FROM posts p
             JOIN platforms pl ON pl.platform_id = p.platform_id
             JOIN media_occurrences mo ON mo.post_id = p.post_id
            WHERE pl.platform_key = ?
              AND mo.remote_url IS NOT NULL
              AND {_IMAGE_MEDIA_SQL}
              AND NOT EXISTS (SELECT 1 FROM occurrence_assets oa
                                JOIN assets a ON a.asset_id = oa.asset_id
                               WHERE oa.media_occurrence_id = mo.media_occurrence_id)
            ORDER BY p.post_id, mo.media_occurrence_id""",
        (platform,),
    ).fetchall()

    occurrences_by_post: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        occurrences_by_post.setdefault(int(row["post_id"]), []).append(row)

    uncovered: list[dict[str, Any]] = []
    covered: list[dict[str, Any]] = []
    known_identical_skipped = 0
    out_of_scope = 0
    permanently_dead_skipped = 0
    for post_id in sorted(occurrences_by_post):
        post_rows = occurrences_by_post[post_id]
        if scope is not None and post_id not in scope:
            out_of_scope += 1
            continue
        # Occurrence-level cooldown: only the dead representations are
        # skipped — the post's other occurrences stay harvestable, and a
        # post leaves selection only when every occurrence is dead.  The
        # metric counts skipped occurrences, not posts.
        live_rows = [
            row for row in post_rows if int(row["media_occurrence_id"]) not in dead_occurrences
        ]
        permanently_dead_skipped += len(post_rows) - len(live_rows)
        if not live_rows:
            continue
        if _pick_occurrence(live_rows, known_md5s, include_known_md5) is None:
            known_identical_skipped += 1
            continue
        component = index.component_for_post(post_id)
        post = {"post_id": post_id, "native_post_id": live_rows[0]["native_post_id"]}
        if component is not None and any(
            member in verified_posts for member in index.posts_of(component.key)
        ):
            covered.append(post)
        else:
            uncovered.append(post)
    return {
        "posts": uncovered + covered,
        "uncovered_tier": len(uncovered),
        "covered_tier": len(covered),
        "known_identical_skipped": known_identical_skipped,
        "permanently_dead_skipped": permanently_dead_skipped,
        "out_of_scope": out_of_scope,
    }


def _identity_member_posts(connection: sqlite3.Connection, identity_ids: list[int]) -> set[int]:
    """Posts attributed to the identities' member entities (retained tag
    links) or AUTHORED by their member accounts — authorship roles only
    (author, creator): a booru uploader's participation is involvement,
    not authorship, and must never attribute a post to the identity."""

    posts: set[int] = set()
    for identity_id in identity_ids:
        for (post_id,) in connection.execute(
            """SELECT DISTINCT pt.post_id
                 FROM post_tags pt
                 JOIN attribution_tag_links atl ON atl.tag_id = pt.tag_id
                 JOIN identity_attribution_entities i
                   ON i.attribution_entity_id = atl.attribution_entity_id
                WHERE i.identity_id = ?""",
            (identity_id,),
        ):
            posts.add(int(post_id))
        for (post_id,) in connection.execute(
            """SELECT DISTINCT pp.post_id
                 FROM post_participants pp
                 JOIN identity_accounts i ON i.account_id = pp.account_id
                WHERE i.identity_id = ?
                  AND pp.role IN ('author', 'creator')""",
            (identity_id,),
        ):
            posts.add(int(post_id))
    return posts


def _permanently_dead_occurrences(connection: sqlite3.Connection) -> set[int]:
    """Occurrences that recently failed acquisition NON-retryably (the
    terminal vocabulary carries ``retryable = 0``): a dead signed URL, a
    policy-refused destination, an over-limit response.  Repeated runs
    must advance past these — re-spending refresh and download budgets on
    the same inaccessible occurrence is waste, not persistence.  The
    cooldown bounds the exclusion so a later provider-side recovery can be
    re-tested.  The set is occurrence-level, never post-level: the failed
    occurrence's post keeps its other representations."""

    cutoff = (
        (datetime.now(UTC) - timedelta(days=_DEAD_COOLDOWN_DAYS)).isoformat().replace("+00:00", "Z")
    )
    return {
        int(row[0])
        for row in connection.execute(
            """SELECT pi.media_occurrence_id
                 FROM media_acquisition_run_items i
                 JOIN media_acquisition_plan_items pi
                   ON pi.acquisition_plan_item_id = i.acquisition_plan_item_id
                WHERE i.state = 'failed'
                  AND i.retryable = 0
                  AND i.updated_at >= ?""",
            (cutoff,),
        )
    }


def _live_occurrences(
    connection: sqlite3.Connection, post_id: int, dead_occurrences: set[int]
) -> list[sqlite3.Row]:
    """The post's unverified image occurrences outside the terminal-failure
    cooldown — dead occurrences never spend refresh or download budgets in
    the batch loop, mirroring the selection's occurrence-level filter."""

    return [
        row
        for row in connection.execute(_UNVERIFIED_IMAGE_OCCURRENCES, (post_id,)).fetchall()
        if int(row["media_occurrence_id"]) not in dead_occurrences
    ]


_SAMPLE_ELIGIBLE_OCCURRENCES = f"""SELECT mo.media_occurrence_id, mo.declared_md5,
       mo.variants_json
  FROM media_occurrences mo
  JOIN posts p ON p.post_id = mo.post_id
  JOIN platforms pl ON pl.platform_id = p.platform_id
 WHERE p.post_id = ?
   AND pl.platform_key = ?
   AND mo.availability = 'available'
   AND {_IMAGE_MEDIA_SQL}
   AND EXISTS (SELECT 1 FROM occurrence_assets oa
                JOIN assets a ON a.asset_id = oa.asset_id
               WHERE oa.media_occurrence_id = mo.media_occurrence_id
                 AND a.verified_md5 IS NOT NULL)
 ORDER BY mo.media_occurrence_id"""


def _sample_variant_url(variants_json: Any) -> str | None:
    """The occurrence's sample-variant URL, or None when the provider offers
    no sample bytes (mirrors the planner's variant resolution: a role
    entry with no URL means the variant is not offered)."""

    if not variants_json:
        return None
    try:
        parsed = json.loads(variants_json)
    except (TypeError, ValueError):
        return None
    variants = parsed.get("variants") if isinstance(parsed, dict) else None
    if not isinstance(variants, list):
        return None
    for entry in variants:
        if not isinstance(entry, dict) or entry.get("role") != "sample":
            continue
        url = entry.get("url")
        if isinstance(url, str) and url:
            return url
    return None


def _sample_eligible_occurrences(
    connection: sqlite3.Connection,
    post_id: int,
    platform: str,
    dead_occurrences: set[int],
) -> list[sqlite3.Row]:
    """The post's provider-scale pair targets: occurrences whose original
    bytes are file-verified, that expose a sample variant the provider
    actually serves, and whose sample acquisition has not completed — the
    original is never re-downloaded, and terminal-failure cooldowns apply
    at the occurrence level like the normal harvest."""

    eligible: list[sqlite3.Row] = []
    for row in connection.execute(_SAMPLE_ELIGIBLE_OCCURRENCES, (post_id, platform)).fetchall():
        occurrence_id = int(row["media_occurrence_id"])
        if occurrence_id in dead_occurrences:
            continue
        if _sample_variant_url(row["variants_json"]) is None:
            continue
        satisfied = connection.execute(
            """SELECT 1
                 FROM media_acquisition_plan_items api
                 JOIN media_acquisition_run_items ari
                   ON ari.acquisition_plan_item_id = api.acquisition_plan_item_id
                WHERE api.media_occurrence_id = ? AND api.variant_key = 'sample'
                  AND ari.state IN ('complete', 'satisfied')
                LIMIT 1""",
            (occurrence_id,),
        ).fetchone()
        if satisfied is not None:
            continue
        eligible.append(row)
    return eligible


def _select_experiment_posts(
    connection: sqlite3.Connection,
    platform: str,
    identity_ids: list[int] | None,
    dead_occurrences: set[int],
) -> dict[str, Any]:
    """Offline experiment selection: posts whose acquisition would COMPLETE
    a similarity-experiment pair class (change extend-matching-spike-corpus).

    Three deterministic tiers, in order: cross-platform mirrors (unverified
    posts whose component holds a file-verified member post on another
    platform), corroborated versions (unverified posts whose component is
    bound by reviewed equivalence evidence — an operator label or a retained
    relationship — and holds a file-verified member anywhere), and
    provider-scale pairs (posts with a file-verified original whose sample
    variant has no completed acquisition).  A post lands in the first tier
    it matches, never two.  Identity scope and terminal-failure cooldowns
    apply exactly as in the normal harvest; posts that complete no pair
    class stay for the normal missing-work harvest.  No provider request is
    issued."""

    scope = _identity_member_posts(connection, identity_ids) if identity_ids else None
    index = WorkComponentIndex(connection)
    verified_posts = _verified_posts(connection)
    platform_of_post = {
        int(row[0]): str(row[1])
        for row in connection.execute(
            """SELECT p.post_id, pl.platform_key
                 FROM posts p JOIN platforms pl ON pl.platform_id = p.platform_id"""
        )
    }
    out_of_scope = 0
    dead_skipped = 0
    tier_posts: dict[str, list[dict[str, Any]]] = {
        "cross_platform": [],
        "corroborated_version": [],
        "sample_variant": [],
    }

    # Tiers 1-2: unverified posts (the same base population the normal
    # harvest selects from), tiered by the pairing their completion creates.
    rows = connection.execute(
        f"""SELECT p.post_id, p.native_post_id, mo.media_occurrence_id
              FROM posts p
              JOIN platforms pl ON pl.platform_id = p.platform_id
              JOIN media_occurrences mo ON mo.post_id = p.post_id
             WHERE pl.platform_key = ?
               AND mo.remote_url IS NOT NULL
               AND {_IMAGE_MEDIA_SQL}
               AND NOT EXISTS (SELECT 1 FROM occurrence_assets oa
                                JOIN assets a ON a.asset_id = oa.asset_id
                               WHERE oa.media_occurrence_id = mo.media_occurrence_id)
             ORDER BY p.post_id, mo.media_occurrence_id""",
        (platform,),
    ).fetchall()
    occurrences_by_post: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        occurrences_by_post.setdefault(int(row["post_id"]), []).append(row)
    for post_id in sorted(occurrences_by_post):
        post_rows = occurrences_by_post[post_id]
        if scope is not None and post_id not in scope:
            out_of_scope += 1
            continue
        live_rows = [
            row for row in post_rows if int(row["media_occurrence_id"]) not in dead_occurrences
        ]
        dead_skipped += len(post_rows) - len(live_rows)
        if not live_rows:
            continue
        component = index.component_for_post(post_id)
        if component is None:
            continue
        verified_members = [m for m in index.posts_of(component.key) if m in verified_posts]
        if not verified_members:
            continue
        first = live_rows[0]
        if any(platform_of_post.get(m) != platform for m in verified_members):
            tier_posts["cross_platform"].append(
                {
                    "post_id": post_id,
                    "native_post_id": first["native_post_id"],
                    "experiment_tier": "cross_platform",
                }
            )
        elif {LABEL_BINDING, RELATIONSHIP_BINDING} & set(component.bindings):
            tier_posts["corroborated_version"].append(
                {
                    "post_id": post_id,
                    "native_post_id": first["native_post_id"],
                    "experiment_tier": "corroborated_version",
                }
            )

    # Tier 3: sample variants of file-verified originals — posts the first
    # two tiers did not claim.
    claimed = {post["post_id"] for tier in tier_posts.values() for post in tier}
    for row in connection.execute(
        f"""SELECT DISTINCT p.post_id, p.native_post_id
              FROM posts p
              JOIN platforms pl ON pl.platform_id = p.platform_id
              JOIN media_occurrences mo ON mo.post_id = p.post_id
             WHERE pl.platform_key = ?
               AND mo.availability = 'available'
               AND {_IMAGE_MEDIA_SQL}
               AND mo.variants_json LIKE '%"sample"%'
               AND EXISTS (SELECT 1 FROM occurrence_assets oa
                            JOIN assets a ON a.asset_id = oa.asset_id
                           WHERE oa.media_occurrence_id = mo.media_occurrence_id
                             AND a.verified_md5 IS NOT NULL)
             ORDER BY p.post_id""",
        (platform,),
    ).fetchall():
        post_id = int(row["post_id"])
        if post_id in claimed:
            continue
        if scope is not None and post_id not in scope:
            out_of_scope += 1
            continue
        if not _sample_eligible_occurrences(connection, post_id, platform, dead_occurrences):
            continue
        tier_posts["sample_variant"].append(
            {
                "post_id": post_id,
                "native_post_id": row["native_post_id"],
                "experiment_tier": "sample_variant",
            }
        )

    posts: list[dict[str, Any]] = []
    for tier in ("cross_platform", "corroborated_version", "sample_variant"):
        posts.extend(tier_posts[tier])
    return {
        "posts": posts,
        "tiers": {tier: len(entries) for tier, entries in tier_posts.items()},
        "out_of_scope": out_of_scope,
        "permanently_dead_skipped": dead_skipped,
        "known_identical_skipped": 0,
    }


def _verified_md5s(connection: sqlite3.Connection) -> set[str]:
    """Every MD5 already file-verified in the catalog (any asset, linked or
    not: the bytes exist)."""

    return {
        str(row[0])
        for row in connection.execute(
            "SELECT verified_md5 FROM assets WHERE verified_md5 IS NOT NULL"
        )
    }


def _verified_posts(connection: sqlite3.Connection) -> set[int]:
    """Posts holding an occurrence linked to a file-verified asset."""

    return {
        int(row[0])
        for row in connection.execute(
            """SELECT DISTINCT mo.post_id
                 FROM media_occurrences mo
                 JOIN occurrence_assets oa USING(media_occurrence_id)
                 JOIN assets a ON a.asset_id = oa.asset_id
                WHERE a.verified_md5 IS NOT NULL"""
        )
    }


def _new_verified_md5s(
    connection: sqlite3.Connection, occurrence_ids: list[int], known_md5s: set[str]
) -> int:
    """Distinct MD5 values this operation newly file-verified."""

    if not occurrence_ids:
        return 0
    placeholders = ",".join("?" * len(occurrence_ids))
    verified = {
        str(row[0])
        for row in connection.execute(
            f"""SELECT DISTINCT a.verified_md5
                  FROM assets a
                  JOIN occurrence_assets oa ON oa.asset_id = a.asset_id
                 WHERE a.verified_md5 IS NOT NULL
                   AND oa.media_occurrence_id IN ({placeholders})""",
            occurrence_ids,
        )
    }
    return len(verified - known_md5s)


def _new_work_components(
    connection: sqlite3.Connection, post_ids: list[int], before_verified_posts: set[int]
) -> int:
    """Distinct work components that gained their FIRST file-verified
    occurrence through this operation: a downloaded post's after-batch
    component counts when NONE of its posts held a verified occurrence
    before the batch.  Mirrors of already-verified works never count."""

    if not post_ids:
        return 0
    index = WorkComponentIndex(connection)
    fresh_keys: set[int] = set()
    for post_id in post_ids:
        component = index.component_for_post(post_id)
        if component is None:
            # A post outside the index (should not happen: the index covers
            # every post) is conservatively its own new component.
            fresh_keys.add(-post_id)
            continue
        if component.key in fresh_keys:
            continue
        members = index.posts_of(component.key)
        if not any(member in before_verified_posts for member in members):
            fresh_keys.add(component.key)
    return len(fresh_keys)
