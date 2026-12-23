"""Read-only inspection commands: observations (collections) and raw payloads."""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.output import public_path
from media_catalog.projections.holdings import catalog_holdings_report
from media_catalog.projections.observations import list_observations
from media_catalog.remote_sync.queries import (
    DEFAULT_RAW_MAX_BYTES,
    get_raw_observation,
    list_raw_observations,
)

COMMANDS = ("observations", "raw", "holdings")


def register(commands: argparse._SubParsersAction) -> None:
    obs = commands.add_parser(
        "observations",
        description="Browse retained collection events (likes, bookmarks, imports) with provenance",
    )
    obs.add_argument("catalog", type=Path)
    obs.add_argument("--event", choices=("liked", "bookmarked"))
    obs.add_argument("--platform")
    obs.add_argument("--source-kind")
    obs.add_argument("--limit", type=int, default=50)
    obs.add_argument("--after", type=int)
    add_json(obs)

    raw = commands.add_parser(
        "raw",
        description="Inspect retained raw observations and redacted payload previews (read-only)",
    )
    raw_commands = raw.add_subparsers(dest="raw_command", required=True)
    raw_list = raw_commands.add_parser("list")
    raw_list.add_argument("catalog", type=Path)
    raw_list.add_argument("--platform")
    raw_list.add_argument("--object-kind")
    raw_list.add_argument("--remote-run-id", type=int)
    raw_list.add_argument("--status")
    raw_list.add_argument("--limit", type=int, default=50)
    raw_list.add_argument("--after", type=int)
    add_json(raw_list)

    raw_show = raw_commands.add_parser("show")
    raw_show.add_argument("catalog", type=Path)
    raw_show.add_argument("raw_observation_id", type=int)
    raw_show.add_argument("--max-bytes", type=int, default=DEFAULT_RAW_MAX_BYTES)
    add_json(raw_show)

    holdings = commands.add_parser(
        "holdings",
        description=(
            "Catalog-wide coverage classes, staleness counters, and optional"
            " changes since DATE (read-only zero-copy)"
        ),
    )
    holdings.add_argument("catalog", type=Path)
    holdings.add_argument("--since", help="YYYY-MM-DD or ISO-8601 UTC instant")
    holdings.add_argument("--platform")
    add_json(holdings)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    catalog_label = public_path(arguments.catalog)
    if arguments.command == "holdings":
        return {
            "catalog": catalog_label,
            **catalog_holdings_report(
                arguments.catalog,
                since=arguments.since,
                platform=arguments.platform,
            ),
        }
    if arguments.command == "observations":
        return {
            "catalog": catalog_label,
            **list_observations(
                arguments.catalog,
                event_type=arguments.event,
                platform=arguments.platform,
                source_kind=arguments.source_kind,
                limit=arguments.limit,
                after=arguments.after,
            ),
        }
    if arguments.raw_command == "list":
        return {
            "catalog": catalog_label,
            **list_raw_observations(
                arguments.catalog,
                platform=arguments.platform,
                object_kind=arguments.object_kind,
                remote_run_id=arguments.remote_run_id,
                status=arguments.status,
                limit=arguments.limit,
                after=arguments.after,
            ),
        }
    result = get_raw_observation(
        arguments.catalog,
        arguments.raw_observation_id,
        max_bytes=arguments.max_bytes,
    )
    if result is None:
        raise ValueError("raw observation not found")
    return {"catalog": catalog_label, **result}
