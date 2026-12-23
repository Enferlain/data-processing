"""Intent-driven workflow drivers composing existing services in-process."""

from __future__ import annotations

import hashlib
import mimetypes
import sqlite3
from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService
from media_catalog.link_resolution import FETCHABLE_PLATFORMS, LinkResolutionError, resolve_link
from media_catalog.locations import link_discovery_file_seeds
from media_catalog.output import public_path
from media_catalog.persistence.reads import DatabaseSource, read_connection
from media_catalog.persistence.support import now as _now
from media_catalog.projections.dossier import build_artist_dossier
from media_catalog.projections.holdings import catalog_holdings_report
from media_catalog.projections.review_queue import build_review_queue
from media_catalog.resolution.report import resolution_state_report, run_resolution
from media_catalog.workflows.contracts import (
    WorkflowBudget,
    WorkflowStepResult,
    WorkflowSummary,
)


def _mode(live: bool) -> str:
    return "live" if live else "offline"


def _hash_single_file(path: Path) -> tuple[str, str, int]:
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            md5.update(chunk)
            sha256.update(chunk)
            size += len(chunk)
    return md5.hexdigest(), sha256.hexdigest(), size


def run_archive_intake(
    database: CatalogDatabase,
    source: Path | None,
    *,
    source_kind: str | None,
    budget: WorkflowBudget | None = None,
    apply_resolve: bool = False,
    acknowledge_dry_run: str | None = None,
    auto_apply: bool = False,
    resume_discovery_run_id: int | None = None,
) -> WorkflowSummary:
    """Import an archive/likes DB, run chunked link discovery, optionally report/resolve."""
    from media_catalog.imports.x_likes_db import import_x_likes_database
    from media_catalog.imports.xarchive import import_xarchive

    limits = budget or WorkflowBudget()
    input_ref = (
        public_path(source) if source is not None else f"discovery:{resume_discovery_run_id}"
    )
    steps: list[WorkflowStepResult] = []
    provenance: dict[str, Any] = {}
    resume_hints: dict[str, Any] = {}
    next_actions: list[str] = []

    if resume_discovery_run_id is None:
        if source is None or source_kind not in {"xarchive", "x-likes-db"}:
            raise ValueError("source path and --source-kind are required when not resuming")
        if not source.is_file():
            raise FileNotFoundError(f"source file not found: {public_path(source)}")
        importer = import_xarchive if source_kind == "xarchive" else import_x_likes_database
        try:
            imported = importer(database, source).as_dict()
        except (ValueError, OSError, sqlite3.Error) as error:
            steps.append(WorkflowStepResult("import", "failed", reason=str(error)))
            return WorkflowSummary(
                workflow="archive",
                input_ref=input_ref,
                mode="offline",
                status="failed",
                budget=limits,
                steps=tuple(steps),
                provenance=provenance,
            )
        import_run_id = imported.get("import_run_id") or imported.get("run_id")
        if import_run_id is not None:
            provenance["import_run_id"] = import_run_id
        steps.append(WorkflowStepResult("import", "complete", counts=imported))
    else:
        steps.append(
            WorkflowStepResult(
                "import",
                "skipped",
                reason=f"resuming discovery run {resume_discovery_run_id}",
            )
        )

    discovery = DiscoveryService(database).discover(
        batch_size=limits.batch_size,
        max_batches=limits.max_batches,
        resume_from_run_id=resume_discovery_run_id,
    )
    provenance["discovery_run_id"] = discovery.run_id
    steps.append(
        WorkflowStepResult(
            "discover_links",
            discovery.status,
            counts=discovery.counts,
            refs={"discovery_run_id": discovery.run_id},
        )
    )
    if discovery.status == "running":
        resume_hints["resume_discovery_run_id"] = discovery.run_id
        next_actions.append(f"resume chunked discovery with --resume-from {discovery.run_id}")
        return WorkflowSummary(
            workflow="archive",
            input_ref=input_ref,
            mode="offline",
            status="paused",
            budget=limits,
            steps=tuple(steps),
            provenance=provenance,
            resume_hints=resume_hints,
            next_actions=tuple(next_actions),
        )

    res = run_resolution(
        database,
        apply=apply_resolve,
        acknowledge_dry_run=acknowledge_dry_run,
        auto_apply=auto_apply,
        max_candidates=limits.max_candidates,
    )
    provenance["resolution_report_digest"] = res.get("report_digest")
    acct_res = res.get("account_candidates") or {}
    steps.append(
        WorkflowStepResult(
            "resolve",
            "applied" if apply_resolve else "dry_run",
            counts={
                "applied_binds": len(res.get("applied_binds", ())),
                "applied_confirms": len(res.get("applied_confirms", ())),
                "applied_account_confirms": int(acct_res.get("applied_confirms", 0)),
            },
            refs={"report_digest": res.get("report_digest")},
        )
    )
    if not apply_resolve:
        digest = res.get("report_digest")
        next_actions.append(
            f"re-run with --apply-resolve --acknowledge-dry-run {digest} (or --auto)"
        )
    return WorkflowSummary(
        workflow="archive",
        input_ref=input_ref,
        mode="offline",
        status="complete",
        budget=limits,
        steps=tuple(steps),
        provenance=provenance,
        resume_hints=resume_hints,
        next_actions=tuple(next_actions),
    )


def run_file_intake(
    database: CatalogDatabase,
    path: Path,
    *,
    budget: WorkflowBudget | None = None,
    apply_links: bool = False,
    note: str | None = None,
) -> WorkflowSummary:
    """Ingest a single bare file OR a folder into transient seeds (no CAS copy, no parent sweep)."""
    from media_catalog.imports.folder import ingest_folder

    limits = budget or WorkflowBudget()
    steps: list[WorkflowStepResult] = []
    provenance: dict[str, Any] = {}
    next_actions: list[str] = []

    if path.is_dir():
        folder_result = ingest_folder(database, path, note=note)
        provenance["discovery_session_id"] = folder_result.get("session_id")
        steps.append(WorkflowStepResult("ingest_folder", "complete", counts=folder_result))
    elif path.is_file():
        # Never sweep path.parent — hash and record ONLY the requested file.
        md5, sha256, size = _hash_single_file(path)
        mime_type, _ = mimetypes.guess_type(path.name)
        observed_at = _now()
        with database.transaction():
            session_id = int(
                database.connection.execute(
                    """INSERT INTO discovery_sessions (input_kind, status, started_at)
                       VALUES ('file_seed', 'complete', ?)""",
                    (observed_at,),
                ).lastrowid
                or 0
            )
            seed_id = int(
                database.connection.execute(
                    """INSERT INTO discovery_file_seeds (
                           discovery_session_id, verified_md5, verified_sha256,
                           mime_type, byte_size, source_path, note, observed_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (session_id, md5, sha256, mime_type, size, str(path), note, observed_at),
                ).lastrowid
                or 0
            )
        provenance["discovery_session_id"] = session_id
        provenance["discovery_file_seed_id"] = seed_id
        steps.append(
            WorkflowStepResult(
                "seed_single_file",
                "complete",
                counts={"files_seeded": 1, "byte_size": size},
                refs={"discovery_session_id": session_id, "discovery_file_seed_id": seed_id},
            )
        )
    else:
        raise FileNotFoundError(f"local path not found: {public_path(path)}")

    linked = link_discovery_file_seeds(database, apply=apply_links)
    steps.append(
        WorkflowStepResult(
            "link_seeds",
            "applied" if apply_links else "dry_run",
            counts={
                "matched_sightings": linked["matched_sightings"],
                "ambiguous_sightings": linked["ambiguous_sightings"],
                "unmatched_sightings": linked["unmatched_sightings"],
                "checks_inserted": linked["checks_inserted"],
                "bytes_copied": 0,
                "registered_source_roots": 0,
            },
        )
    )
    if not apply_links:
        next_actions.append("re-run with --apply-links to persist local_pickup location checks")
    if linked["unmatched_sightings"]:
        next_actions.append("run bounded provider lookup/crosscheck for unmatched local file seeds")
    return WorkflowSummary(
        workflow="file",
        input_ref=public_path(path),
        mode="offline",
        status="complete",
        budget=limits,
        steps=tuple(steps),
        provenance=provenance,
        next_actions=tuple(next_actions),
    )


def run_url_intake(
    database: DatabaseSource,
    urls: tuple[str, ...] | list[str],
    *,
    budget: WorkflowBudget | None = None,
    live: bool = False,
) -> WorkflowSummary:
    """Resolve URLs, separate fetchable vs grammar-only targets, optionally run discovery."""
    limits = budget or WorkflowBudget()
    fetchable_urls: list[str] = []
    seen_fetchable: set[str] = set()
    unfetchable: list[dict[str, str]] = []
    invalid: list[dict[str, str]] = []

    for url in urls:
        try:
            resolved = resolve_link(url)
        except LinkResolutionError as error:
            invalid.append({"url": url, "reason": str(error)})
            continue
        entry = {
            "url": url,
            "platform": resolved.platform,
            "operation": resolved.operation.value,
            "target": resolved.target,
            "canonical_url": resolved.canonical_url,
        }
        if resolved.platform in FETCHABLE_PLATFORMS:
            if resolved.canonical_url not in seen_fetchable:
                seen_fetchable.add(resolved.canonical_url)
                fetchable_urls.append(resolved.canonical_url)
        else:
            unfetchable.append(
                {
                    **entry,
                    "reason": (
                        f"no catalog FETCH_POST adapter for {resolved.platform}; "
                        "use archive/likes-db or timeline sync instead"
                    ),
                }
            )

    steps: list[WorkflowStepResult] = [
        WorkflowStepResult(
            "resolve_urls",
            "complete",
            counts={
                "total": len(urls),
                "fetchable": len(fetchable_urls),
                "resolved_unfetchable": len(unfetchable),
                "invalid": len(invalid),
            },
            refs={
                "fetchable": fetchable_urls,
                "resolved_unfetchable": unfetchable,
                "invalid": invalid,
            },
        )
    ]
    next_actions: list[str] = []
    provenance: dict[str, Any] = {}
    if unfetchable:
        next_actions.append("ingest unfetchable X/Twitter URLs via archive or timeline sync")
    if live:
        if not fetchable_urls:
            return WorkflowSummary(
                workflow="url",
                input_ref=",".join(urls[:3]) + (f"...(+{len(urls) - 3})" if len(urls) > 3 else ""),
                mode="live",
                status="blocked",
                budget=limits,
                steps=tuple(steps),
                provenance=provenance,
                next_actions=tuple(next_actions) or ("supply at least one fetchable URL",),
            )
        if not isinstance(database, CatalogDatabase):
            raise ValueError("live URL workflow requires a writable CatalogDatabase")
        from media_catalog.discovery.policy import SearchPolicy
        from media_catalog.discovery.run import DiscoveryRunService, SubjectInput

        run_result = DiscoveryRunService(database).run(
            [SubjectInput(url=url) for url in fetchable_urls],
            policy=SearchPolicy(),
            live=True,
            request_budget=limits.max_requests,
            time_budget_seconds=limits.max_seconds,
        )
        sessions = run_result.get("sessions", [])
        session_ids = [s.get("session_id") for s in sessions if s.get("session_id") is not None]
        statuses = {str(s.get("status", "complete")) for s in sessions}
        status = (
            "failed" if "failed" in statuses else "paused" if "paused" in statuses else "complete"
        )
        provenance["discovery_session_ids"] = session_ids
        steps.append(
            WorkflowStepResult(
                "discover_live",
                status,
                counts={
                    "requests_used": int(run_result.get("requests_used", 0)),
                    "step_totals": run_result.get("step_totals", {}),
                },
                refs={"session_ids": session_ids},
            )
        )
    else:
        status = (
            "planned"
            if fetchable_urls
            else "invalid"
            if invalid and not unfetchable
            else "complete"
        )
        if fetchable_urls:
            next_actions.append("re-run with --live to fetch and discover the resolved URLs")
    return WorkflowSummary(
        workflow="url",
        input_ref=",".join(urls[:3]) + (f"...(+{len(urls) - 3})" if len(urls) > 3 else ""),
        mode=_mode(live),
        status=status,
        budget=limits,
        steps=tuple(steps),
        provenance=provenance,
        next_actions=tuple(next_actions),
    )


def run_hash_intake(
    database: DatabaseSource,
    digest: str,
    *,
    budget: WorkflowBudget | None = None,
) -> WorkflowSummary:
    """Look up a known MD5 (32 hex) or SHA-256 (64 hex) across assets, occurrences, and seeds."""
    limits = budget or WorkflowBudget()
    value = digest.strip().lower()
    if len(value) not in {32, 64} or not all(ch in "0123456789abcdef" for ch in value):
        raise ValueError("hash must be a 32-char MD5 or 64-char SHA-256 hex string")
    kind = "md5" if len(value) == 32 else "sha256"
    with read_connection(database) as conn:
        if kind == "md5":
            assets = [
                dict(r)
                for r in conn.execute(
                    "SELECT asset_id, verified_sha256, verified_md5, byte_size, storage_kind "
                    "FROM assets WHERE verified_md5 = ? LIMIT ?",
                    (value, limits.max_records),
                )
            ]
            occurrences = [
                dict(r)
                for r in conn.execute(
                    "SELECT media_occurrence_id, post_id, source_key, declared_md5, availability "
                    "FROM media_occurrences WHERE declared_md5 = ? LIMIT ?",
                    (value, limits.max_records),
                )
            ]
            seeds = [
                dict(r)
                for r in conn.execute(
                    "SELECT discovery_file_seed_id, source_path, verified_md5, verified_sha256, "
                    "byte_size, observed_at FROM discovery_file_seeds "
                    "WHERE verified_md5 IN (?, ?) LIMIT ?",
                    (value, value.upper(), limits.max_records),
                )
            ]
            checks = [
                dict(r)
                for r in conn.execute(
                    "SELECT location_check_id, media_occurrence_id, location_kind, locator, "
                    "status, checked_at FROM location_checks WHERE observed_md5 = ? "
                    "ORDER BY checked_at DESC LIMIT ?",
                    (value, limits.max_records),
                )
            ]
        else:
            assets = [
                dict(r)
                for r in conn.execute(
                    "SELECT asset_id, verified_sha256, verified_md5, byte_size, storage_kind "
                    "FROM assets WHERE verified_sha256 = ? LIMIT ?",
                    (value, limits.max_records),
                )
            ]
            occurrences = [
                dict(r)
                for r in conn.execute(
                    "SELECT media_occurrence_id, post_id, source_key, declared_sha256, "
                    "availability FROM media_occurrences WHERE declared_sha256 = ? LIMIT ?",
                    (value, limits.max_records),
                )
            ]
            seeds = [
                dict(r)
                for r in conn.execute(
                    "SELECT discovery_file_seed_id, source_path, verified_md5, verified_sha256, "
                    "byte_size, observed_at FROM discovery_file_seeds "
                    "WHERE LOWER(verified_sha256) = ? LIMIT ?",
                    (value, limits.max_records),
                )
            ]
            checks = [
                dict(r)
                for r in conn.execute(
                    "SELECT location_check_id, media_occurrence_id, location_kind, locator, "
                    "status, checked_at FROM location_checks WHERE observed_sha256 = ? "
                    "ORDER BY checked_at DESC LIMIT ?",
                    (value, limits.max_records),
                )
            ]
    steps = (
        WorkflowStepResult(
            "hash_lookup",
            "complete",
            counts={
                "assets": len(assets),
                "occurrences": len(occurrences),
                "file_seeds": len(seeds),
                "location_checks": len(checks),
            },
            refs={
                "assets": assets,
                "occurrences": occurrences,
                "file_seeds": seeds,
                "location_checks": checks,
            },
        ),
    )
    next_actions: list[str] = []
    if occurrences and not assets:
        post_id = occurrences[0]["post_id"]
        next_actions.append(
            f"run `catalog lookup plan <catalog> post:{post_id} --provider <p> "
            "--strategy declared_md5` to find mirrors"
        )
    if not assets and not occurrences and not seeds and not checks:
        next_actions.append("hash not retained locally; ingest source file or run provider lookup")
    return WorkflowSummary(
        workflow="hash",
        input_ref=f"{kind}:{value}",
        mode="offline",
        status="complete",
        budget=limits,
        steps=steps,
        next_actions=tuple(next_actions),
    )


def run_subject_workflow(
    database: CatalogDatabase,
    entry: str,
    *,
    budget: WorkflowBudget | None = None,
    apply_resolve: bool = False,
    acknowledge_dry_run: str | None = None,
    auto_apply: bool = False,
) -> WorkflowSummary:
    """Resolve an artist name or catalog ref into dossier + resolution state."""
    limits = budget or WorkflowBudget()
    dossier = build_artist_dossier(database, entry, limit_per_section=min(25, limits.max_records))
    accounts_total = int(dossier.get("accounts", {}).get("accounts", {}).get("total", 0))
    entities_total = int(dossier.get("entities", {}).get("total", 0))
    steps: list[WorkflowStepResult] = [
        WorkflowStepResult(
            "dossier",
            str(dossier["status"]),
            counts=(
                {"accounts": accounts_total, "entities": entities_total}
                if dossier["status"] == "resolved"
                else {"choices": len(dossier.get("choices", ()))}
            ),
            refs=(
                {"identity": dossier.get("identity")}
                if dossier["status"] == "resolved"
                else {"choices": dossier.get("choices", ())}
            ),
        )
    ]
    if dossier["status"] != "resolved":
        return WorkflowSummary(
            workflow="subject",
            input_ref=entry,
            mode="offline",
            status=str(dossier["status"]),
            budget=limits,
            steps=tuple(steps),
            next_actions=(
                ("re-run with one of the returned select_with references",)
                if dossier["status"] == "ambiguous"
                else ("run `catalog search` or `catalog discover` to locate this artist",)
            ),
        )
    res_report = resolution_state_report(database.connection)
    steps.append(
        WorkflowStepResult(
            "resolution_state",
            "complete",
            counts={
                "identities": res_report["identities"]["total"],
                "pending_attribution": res_report["candidates"]["attribution"].get("pending", 0),
                "pending_account": res_report["candidates"]["account"].get("pending", 0),
            },
        )
    )
    next_actions: list[str] = []
    if apply_resolve:
        applied = run_resolution(
            database,
            apply=True,
            acknowledge_dry_run=acknowledge_dry_run,
            auto_apply=auto_apply,
            max_candidates=limits.max_candidates,
        )
        acct_res = applied.get("account_candidates") or {}
        steps.append(
            WorkflowStepResult(
                "resolve_apply",
                "applied",
                counts={
                    "applied_binds": len(applied.get("applied_binds", ())),
                    "applied_confirms": len(applied.get("applied_confirms", ())),
                    "applied_account_confirms": int(acct_res.get("applied_confirms", 0)),
                },
                refs={"report_digest": applied.get("report_digest")},
            )
        )
    else:
        next_actions.append(
            "review candidates in `catalog review queue` or pass --apply-resolve with"
            " --acknowledge-dry-run DIGEST"
        )
    return WorkflowSummary(
        workflow="subject",
        input_ref=entry,
        mode="offline",
        status="complete",
        budget=limits,
        steps=tuple(steps),
        next_actions=tuple(next_actions),
    )


def run_expansion_workflow(
    database: DatabaseSource,
    seed: str,
    *,
    target: str | None = None,
    selection_note: str | None = None,
    budget: WorkflowBudget | None = None,
) -> WorkflowSummary:
    """Inspect holdings before planning a bounded library expansion (offline plan)."""
    from media_catalog.library.contracts import ExpansionLimits
    from media_catalog.library.planning import plan_library_expansion

    limits = budget or WorkflowBudget()
    before = catalog_holdings_report(database)
    plan = plan_library_expansion(
        database,
        seed,
        target=target,
        selection_note=selection_note,
        limits=ExpansionLimits(
            requests=min(limits.max_requests, 100),
            pages=min(limits.max_pages, 100),
            records=min(limits.max_records, 10_000),
            seconds=min(limits.max_seconds, 3_600),
        ),
    )
    plan_dict = plan.as_dict()
    executable = bool(plan_dict.get("executable"))
    choice_count = len(plan.choices)
    status = "planned" if executable else ("ambiguous" if choice_count > 1 else "unsupported")
    steps = (
        WorkflowStepResult("holdings_before", "complete", counts=before["summary"]),
        WorkflowStepResult(
            "library_plan",
            status,
            counts={"choice_count": choice_count},
            refs={
                "digest": plan_dict.get("digest"),
                "estimate": plan_dict.get("estimate"),
                "executable": executable,
            },
        ),
    )
    next_actions: tuple[str, ...] = (
        ("run `catalog library run` with the planned target to execute within budget",)
        if executable
        else (
            ("pass --target and --selection-note to select an unambiguous expansion target",)
            if choice_count > 1
            else ("no supported expansion capability for this seed",)
        )
    )
    return WorkflowSummary(
        workflow="expand",
        input_ref=seed,
        mode="offline",
        status=status,
        budget=limits,
        steps=steps,
        provenance={"plan_digest": plan_dict.get("digest")},
        next_actions=next_actions,
    )


def run_review_summary(
    database: DatabaseSource,
    *,
    budget: WorkflowBudget | None = None,
) -> WorkflowSummary:
    """Consolidate resolution state, review queue, conflicts, and staleness counters."""
    limits = budget or WorkflowBudget()
    with read_connection(database) as conn:
        res = resolution_state_report(conn)
        queue = build_review_queue(conn)
    holdings = catalog_holdings_report(database)
    totals = queue.get("totals", {})
    running = holdings["staleness"]["running_runs"]
    steps = (
        WorkflowStepResult(
            "resolution_report",
            "complete",
            counts={
                "identities": res["identities"]["total"],
                "pending_attribution": res["candidates"]["attribution"].get("pending", 0),
                "pending_account": res["candidates"]["account"].get("pending", 0),
                "conflicts": res["attribution_identity_conflicts"]["total"],
            },
        ),
        WorkflowStepResult(
            "review_queue",
            "complete",
            counts={
                "candidates": int(totals.get("candidates", 0)),
                "propositions": int(totals.get("propositions", 0)),
                "artists": int(totals.get("artists", 0)),
                "deferred": int(totals.get("deferred", 0)),
                "flagged": int(totals.get("flagged", 0)),
            },
        ),
        WorkflowStepResult(
            "staleness",
            "complete",
            counts={
                "unanchored_posts": holdings["staleness"]["unanchored_posts_with_occurrences"],
                "unmatched_local_seeds": holdings["staleness"]["unmatched_local_seed_sightings"],
                "running_runs_total": sum(running.values()),
            },
            refs={"running_runs": running},
        ),
    )
    return WorkflowSummary(
        workflow="review",
        input_ref="catalog",
        mode="offline",
        status="complete",
        budget=limits,
        steps=steps,
        next_actions=(
            "use `catalog match-review`, `catalog identity undo|split`, or "
            "`catalog resolve run` for specific corrections",
        ),
    )
