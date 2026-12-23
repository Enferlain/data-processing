"""Intent-driven workflow CLI across the seven audited input types (P5.1)."""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.output import public_path

COMMANDS = ("workflow",)


def _add_budget(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-requests", type=int, default=3)
    parser.add_argument("--max-pages", type=int, default=3)
    parser.add_argument("--max-records", type=int, default=200)
    parser.add_argument("--max-seconds", type=int, default=60)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--max-batches", type=int, default=10)
    parser.add_argument("--max-candidates", type=int, default=200)


def register(commands: argparse._SubParsersAction) -> None:
    wf = commands.add_parser(
        "workflow",
        description="Intent-driven workflows across archives, files, URLs, hashes, and artists",
    )
    sub = wf.add_subparsers(dest="workflow_command", required=True)

    archive = sub.add_parser("archive")
    archive.add_argument("catalog", type=Path)
    archive.add_argument("--source", type=Path)
    archive.add_argument("--source-kind", choices=("xarchive", "x-likes-db"))
    archive.add_argument("--apply-resolve", action="store_true")
    archive.add_argument("--acknowledge-dry-run")
    archive.add_argument("--auto", action="store_true")
    archive.add_argument("--resume-from", type=int)
    _add_budget(archive)
    add_json(archive)

    file_cmd = sub.add_parser("file")
    file_cmd.add_argument("catalog", type=Path)
    file_cmd.add_argument("path", type=Path)
    file_cmd.add_argument("--apply-links", action="store_true")
    file_cmd.add_argument("--note")
    file_cmd.add_argument("--lookup-provider")
    file_cmd.add_argument("--live", action="store_true")
    _add_budget(file_cmd)
    add_json(file_cmd)

    url_cmd = sub.add_parser("url")
    url_cmd.add_argument("catalog", type=Path)
    url_cmd.add_argument("urls", nargs="+")
    url_cmd.add_argument("--live", action="store_true")
    _add_budget(url_cmd)
    add_json(url_cmd)

    hash_cmd = sub.add_parser("hash")
    hash_cmd.add_argument("catalog", type=Path)
    hash_cmd.add_argument("digest")
    hash_cmd.add_argument("--lookup-provider")
    hash_cmd.add_argument("--live", action="store_true")
    _add_budget(hash_cmd)
    add_json(hash_cmd)

    subject = sub.add_parser("subject")
    subject.add_argument("catalog", type=Path)
    subject.add_argument("entry")
    subject.add_argument("--apply-resolve", action="store_true")
    subject.add_argument("--acknowledge-dry-run")
    subject.add_argument("--auto", action="store_true")
    _add_budget(subject)
    add_json(subject)

    expand = sub.add_parser("expand")
    expand.add_argument("catalog", type=Path)
    expand.add_argument("seed")
    expand.add_argument("--target")
    expand.add_argument("--selection-note")
    expand.add_argument("--live", action="store_true")
    expand.add_argument("--resume-from", type=int)
    _add_budget(expand)
    add_json(expand)

    review = sub.add_parser("review")
    review.add_argument("catalog", type=Path)
    _add_budget(review)
    add_json(review)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    from media_catalog.database import CatalogDatabase
    from media_catalog.workflows import (
        WorkflowBudget,
        run_archive_intake,
        run_expansion_workflow,
        run_file_intake,
        run_hash_intake,
        run_review_summary,
        run_subject_workflow,
        run_url_intake,
    )

    catalog_label = public_path(arguments.catalog)
    budget = WorkflowBudget(
        max_requests=arguments.max_requests,
        max_pages=arguments.max_pages,
        max_records=arguments.max_records,
        max_seconds=arguments.max_seconds,
        batch_size=arguments.batch_size,
        max_batches=arguments.max_batches,
        max_candidates=arguments.max_candidates,
    )
    cmd = arguments.workflow_command

    # Read-only workflows stay sidecar-free via read_connection.
    if cmd == "hash":
        if arguments.lookup_provider and not arguments.live:
            raise ValueError("--lookup-provider requires --live for workflow hash")
        if not arguments.live:
            summary = run_hash_intake(arguments.catalog, arguments.digest, budget=budget)
            return {"catalog": catalog_label, **summary.as_dict()}
    if cmd == "file" and arguments.lookup_provider and not arguments.live:
        raise ValueError("--lookup-provider requires --live for workflow file")
    if cmd == "expand":
        if arguments.resume_from is not None:
            if not arguments.live:
                raise ValueError("--resume-from requires --live for workflow expand")
            if arguments.resume_from <= 0:
                raise ValueError("--resume-from must be positive")
        if not arguments.live:
            summary = run_expansion_workflow(
                arguments.catalog,
                arguments.seed,
                target=arguments.target,
                selection_note=arguments.selection_note,
                budget=budget,
                live=False,
            )
            return {"catalog": catalog_label, **summary.as_dict()}
    if cmd == "review":
        summary = run_review_summary(arguments.catalog, budget=budget)
        return {"catalog": catalog_label, **summary.as_dict()}
    if cmd == "url" and not arguments.live:
        summary = run_url_intake(arguments.catalog, arguments.urls, budget=budget, live=False)
        return {"catalog": catalog_label, **summary.as_dict()}

    if cmd == "archive" and arguments.resume_from is not None and arguments.resume_from <= 0:
        raise ValueError("--resume-from must be positive")

    with CatalogDatabase(arguments.catalog) as database:
        if cmd == "archive":
            summary = run_archive_intake(
                database,
                arguments.source,
                source_kind=arguments.source_kind,
                budget=budget,
                apply_resolve=arguments.apply_resolve,
                acknowledge_dry_run=arguments.acknowledge_dry_run,
                auto_apply=arguments.auto,
                resume_discovery_run_id=arguments.resume_from,
            )
        elif cmd == "file":
            summary = run_file_intake(
                database,
                arguments.path,
                budget=budget,
                apply_links=arguments.apply_links,
                note=arguments.note,
                lookup_provider=arguments.lookup_provider,
                live=arguments.live,
            )
        elif cmd == "hash":
            summary = run_hash_intake(
                database,
                arguments.digest,
                budget=budget,
                lookup_provider=arguments.lookup_provider,
                live=True,
            )
        elif cmd == "url":
            summary = run_url_intake(
                database,
                arguments.urls,
                budget=budget,
                live=True,
            )
        elif cmd == "expand":
            summary = run_expansion_workflow(
                database,
                arguments.seed,
                target=arguments.target,
                selection_note=arguments.selection_note,
                budget=budget,
                live=True,
                resume_execution_id=arguments.resume_from,
            )
        else:
            summary = run_subject_workflow(
                database,
                arguments.entry,
                budget=budget,
                apply_resolve=arguments.apply_resolve,
                acknowledge_dry_run=arguments.acknowledge_dry_run,
                auto_apply=arguments.auto,
            )
    return {"catalog": catalog_label, **summary.as_dict()}
