"""Append-only location check history, seed linking, and source revision CLI."""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json, utc_now
from media_catalog.database import CatalogDatabase
from media_catalog.locations import (
    HASH_MODES,
    LOCATION_KINDS,
    LOCATION_STATUSES,
    backfill_source_revisions,
    link_discovery_file_seeds,
    list_locations,
    list_source_revisions,
    verify_local_locations,
)
from media_catalog.output import public_path

COMMANDS = ("locations",)


def register(commands: argparse._SubParsersAction) -> None:
    locations = commands.add_parser(
        "locations",
        description=(
            "Track transient local pickup sightings, remote checks, and append-only"
            " source revisions without registering local source roots"
        ),
    )
    sub = locations.add_subparsers(dest="locations_command", required=True)

    link_seeds = sub.add_parser(
        "link-seeds",
        description=(
            "Match discovery_file_seeds to media_occurrences by declared MD5"
            " (dry-run by default; zero bytes copied; no managed_roots registered)"
        ),
    )
    link_seeds.add_argument("catalog", type=Path)
    link_seeds.add_argument("--apply", action="store_true")
    link_seeds.add_argument("--limit", type=int)
    add_json(link_seeds)

    verify = sub.add_parser(
        "verify",
        description="Re-check local_pickup sightings and append check observations",
    )
    verify.add_argument("catalog", type=Path)
    verify.add_argument("--hash-mode", choices=HASH_MODES, default="stat")
    verify.add_argument("--limit", type=int, default=200)
    verify.add_argument("--apply", action="store_true")
    add_json(verify)

    show = sub.add_parser("show")
    show.add_argument("catalog", type=Path)
    target = show.add_mutually_exclusive_group(required=True)
    target.add_argument("--occurrence-id", type=int)
    target.add_argument("--asset-id", type=int)
    show.add_argument("--limit", type=int, default=200)
    add_json(show)

    listing = sub.add_parser("list")
    listing.add_argument("catalog", type=Path)
    listing.add_argument("--kind", dest="location_kind", choices=LOCATION_KINDS)
    listing.add_argument("--status", choices=LOCATION_STATUSES)
    listing.add_argument("--limit", type=int, default=200)
    add_json(listing)

    revisions = sub.add_parser("revisions")
    revisions.add_argument("catalog", type=Path)
    revisions.add_argument("--kind", choices=("post", "occurrence", "source"), required=True)
    revisions.add_argument("--id", dest="subject_id", type=int, required=True)
    revisions.add_argument("--limit", type=int, default=100)
    add_json(revisions)

    backfill = sub.add_parser(
        "backfill-revisions",
        description="Idempotently snapshot current posts, media occurrences, and sources",
    )
    backfill.add_argument("catalog", type=Path)
    backfill.add_argument("--limit", type=int)
    add_json(backfill)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    catalog_label = public_path(arguments.catalog)
    command = arguments.locations_command
    if command == "show":
        rows = list_locations(
            arguments.catalog,
            occurrence_id=arguments.occurrence_id,
            asset_id=arguments.asset_id,
            limit=arguments.limit,
        )
        return {"catalog": catalog_label, "count": len(rows), "results": rows}
    if command == "list":
        rows = list_locations(
            arguments.catalog,
            location_kind=arguments.location_kind,
            status=arguments.status,
            limit=arguments.limit,
        )
        return {"catalog": catalog_label, "count": len(rows), "results": rows}
    if command == "revisions":
        payload = list_source_revisions(
            arguments.catalog,
            kind=arguments.kind,
            subject_id=arguments.subject_id,
            limit=arguments.limit,
        )
        return {
            "catalog": catalog_label,
            "kind": arguments.kind,
            "subject_id": arguments.subject_id,
            "revision_count": len(payload["revisions"]),
            "observation_count": len(payload["observations"]),
            **payload,
        }
    with CatalogDatabase(arguments.catalog) as database:
        if command == "link-seeds":
            return {
                "catalog": catalog_label,
                **link_discovery_file_seeds(
                    database,
                    apply=arguments.apply,
                    limit=arguments.limit,
                    clock=utc_now,
                ),
            }
        if command == "verify":
            return {
                "catalog": catalog_label,
                **verify_local_locations(
                    database,
                    hash_mode=arguments.hash_mode,
                    limit=arguments.limit,
                    apply=arguments.apply,
                    clock=utc_now,
                ),
            }
        return {
            "catalog": catalog_label,
            **backfill_source_revisions(database, limit=arguments.limit),
        }
