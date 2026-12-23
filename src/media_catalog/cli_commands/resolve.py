"""The automated identity-resolution run (add-automated-identity-resolution).

`catalog resolve run --dry-run` evaluates the policy over the pending
population and reports; `--apply` requires the dry-run report's digest
(the operator's stratified-sample sign-off) and records the decisions
through the reviewed machinery with author `policy`.  `--auto` is the
integrated-workflow mode for after the policy's initial validation:
evaluate and apply in one run.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.database import CatalogDatabase
from media_catalog.output import public_path

COMMANDS = ("resolve",)


def register(commands: argparse._SubParsersAction) -> None:
    resolve = commands.add_parser(
        "resolve",
        description=(
            "Automated identity resolution: materialize the policy's evidence,"
            " evaluate the resolution rules over the pending population, and"
            " report (dry-run) or record (apply) machine decisions with full"
            " provenance.  Human review stays for what the policy abstains on"
        ),
    )
    resolve_commands = resolve.add_subparsers(dest="resolve_command", required=True)
    run = resolve_commands.add_parser(
        "run",
        description=(
            "One resolution run: evidence materialization + rule evaluation."
            " Dry-run writes only evidence (idempotent) and reports what apply"
            " would decide; apply records the decisions through the reviewed"
            " confirm/bind machinery"
        ),
    )
    run.add_argument("catalog", type=Path)
    mode = run.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="simulate: report per-rule resolutions with evidence, write no decisions",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help=(
            "record the decisions the dry-run shape describes (requires"
            " --acknowledge-dry-run with the validated report's digest)"
        ),
    )
    mode.add_argument(
        "--auto",
        action="store_true",
        help=(
            "integrated workflow mode: evaluate and apply in one run without"
            " the per-batch acknowledgement (for use AFTER the operator's"
            " initial validation of the policy)"
        ),
    )
    run.add_argument(
        "--acknowledge-dry-run",
        metavar="DIGEST",
        help="the dry-run report digest you validated (required with --apply)",
    )
    run.add_argument(
        "--max-candidates",
        type=int,
        default=500,
        help="bound on confirmations per apply run (default 500)",
    )
    run.add_argument(
        "--identity-id",
        type=int,
        help="scope evaluation and decisions to pending candidates touching this identity",
    )
    add_json(run)
    report = resolve_commands.add_parser(
        "report",
        description=(
            "Read-only summary of identities, candidate lanes, policy rule reach,"
            " and retained match evidence"
        ),
    )
    report.add_argument("catalog", type=Path)
    add_json(report)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    from media_catalog.persistence.reads import read_connection
    from media_catalog.resolution.report import resolution_state_report, run_resolution

    if arguments.resolve_command == "report":
        with read_connection(arguments.catalog) as connection:
            return {
                "catalog": public_path(arguments.catalog),
                **resolution_state_report(connection),
            }
    if arguments.resolve_command != "run":
        raise ValueError(f"unsupported resolve command: {arguments.resolve_command}")
    with CatalogDatabase(arguments.catalog) as database:
        if arguments.identity_id is not None:
            result = run_resolution(
                database,
                apply=bool(arguments.apply or arguments.auto),
                acknowledge_dry_run=arguments.acknowledge_dry_run,
                max_candidates=arguments.max_candidates,
                auto_apply=bool(arguments.auto),
                identity_id=arguments.identity_id,
            )
        else:
            result = run_resolution(
                database,
                apply=bool(arguments.apply or arguments.auto),
                acknowledge_dry_run=arguments.acknowledge_dry_run,
                max_candidates=arguments.max_candidates,
                auto_apply=bool(arguments.auto),
            )
    return {"catalog": public_path(arguments.catalog), **result}
