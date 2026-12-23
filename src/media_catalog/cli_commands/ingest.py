"""Source importers and link/candidate review: ingest, discover-links, links,
matches, match-show, match-review."""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.database import CatalogDatabase
from media_catalog.discovery import DiscoveryService
from media_catalog.imports.x_likes_db import import_x_likes_database
from media_catalog.imports.xarchive import import_xarchive
from media_catalog.output import public_path

COMMANDS = (
    "ingest",
    "discover-links",
    "links",
    "matches",
    "match-show",
    "match-review",
    "handle-bind",
)


def register(commands: argparse._SubParsersAction) -> None:
    ingest = commands.add_parser("ingest")
    sources = ingest.add_subparsers(dest="source_kind", required=True)
    for source_kind in ("x-likes-db", "xarchive"):
        source = sources.add_parser(source_kind)
        source.add_argument("catalog", type=Path)
        source.add_argument("source", type=Path)
        add_json(source)
    folder = sources.add_parser(
        "folder",
        description=(
            "Bulk-record every media file in a directory (non-recursive) as"
            " idempotent bare-file discovery seeds — hashes are computed from"
            " bytes, filenames are never trusted; no posts or identities are created"
        ),
    )
    folder.add_argument("catalog", type=Path)
    folder.add_argument("source", type=Path, help="directory to scan non-recursively")
    folder.add_argument("--note")
    add_json(folder)
    discover = commands.add_parser("discover-links")
    discover.add_argument("catalog", type=Path)
    discover.add_argument("--batch-size", type=int, default=1000)
    discover.add_argument("--max-batches", type=int)
    discover.add_argument("--resume-from", type=int)
    add_json(discover)
    links = commands.add_parser("links")
    links.add_argument("catalog", type=Path)
    links.add_argument("--subject-kind", choices=("account", "attribution", "post"))
    links.add_argument("--subject-id", type=int)
    links.add_argument("--source-context")
    links.add_argument("--platform")
    links.add_argument("--instance")
    links.add_argument("--object-kind", choices=("account", "post", "artist", "media_asset"))
    links.add_argument(
        "--state", choices=("recognized", "unresolved", "invalid", "redirect_required")
    )
    add_json(links)
    matches = commands.add_parser("matches")
    matches.add_argument("catalog", type=Path)
    matches.add_argument("--kind", choices=("account", "attribution", "post"))
    matches.add_argument("--state", choices=("pending", "confirmed", "rejected"))
    add_json(matches)
    show = commands.add_parser("match-show")
    show.add_argument("catalog", type=Path)
    show.add_argument("match_ref")
    add_json(show)
    review = commands.add_parser("match-review")
    review.add_argument("catalog", type=Path)
    review.add_argument("match_ref")
    review.add_argument("--decision", choices=("confirm", "reject", "pending"), required=True)
    review.add_argument("--note")
    review.add_argument("--expected-generation", type=int)
    review.add_argument("--expected-revision", type=int)
    add_json(review)

    bind = commands.add_parser(
        "handle-bind",
        description=(
            "Bind a handle-kind platform reference to a stable account through a"
            " reviewed decision backed by temporal handle evidence (or release it)"
        ),
    )
    bind.add_argument("catalog", type=Path)
    bind.add_argument("reference_id", type=int)
    bind.add_argument(
        "--account", type=int, help="catalog account id to bind (required unless --release)"
    )
    bind.add_argument("--release", action="store_true", help="release the reference's live binding")
    bind.add_argument("--note")
    add_json(bind)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    if arguments.command == "ingest":
        if arguments.source_kind == "folder":
            from media_catalog.imports.folder import ingest_folder

            if not arguments.source.is_dir():
                raise FileNotFoundError(f"source directory not found: {arguments.source.name}")
            with CatalogDatabase(arguments.catalog) as database:
                return {
                    "catalog": public_path(database.path),
                    **ingest_folder(database, arguments.source, note=arguments.note),
                }
        if not arguments.source.is_file():
            raise FileNotFoundError(f"source file not found: {public_path(arguments.source)}")
        with CatalogDatabase(arguments.catalog) as database:
            importer = (
                import_xarchive if arguments.source_kind == "xarchive" else import_x_likes_database
            )
            return {
                "catalog": public_path(database.path),
                **importer(database, arguments.source).as_dict(),
            }
    with CatalogDatabase(arguments.catalog) as database:
        service = DiscoveryService(database)
        if arguments.command == "discover-links":
            return {
                "catalog": public_path(database.path),
                **service.discover(
                    batch_size=arguments.batch_size,
                    max_batches=arguments.max_batches,
                    resume_from_run_id=arguments.resume_from,
                ).as_dict(),
            }
        if arguments.command == "links":
            return {
                "catalog": public_path(database.path),
                **service.links(
                    subject_kind=arguments.subject_kind,
                    subject_id=arguments.subject_id,
                    source_context=arguments.source_context,
                    platform=arguments.platform,
                    instance=arguments.instance,
                    object_kind=arguments.object_kind,
                    state=arguments.state,
                ),
            }
        if arguments.command == "matches":
            return {
                "catalog": public_path(database.path),
                **service.candidates(kind=arguments.kind, state=arguments.state),
            }
        if arguments.command == "match-show":
            return {
                "catalog": public_path(database.path),
                **service.candidate(arguments.match_ref),
            }
        if arguments.command == "handle-bind":
            if arguments.release and arguments.account is not None:
                raise ValueError("--release and --account are mutually exclusive")
            if not arguments.release and arguments.account is None:
                raise ValueError("handle binding requires --account (or --release)")
            result = (
                service.release_handle_reference(arguments.reference_id, note=arguments.note)
                if arguments.release
                else service.bind_handle_reference(
                    arguments.reference_id, arguments.account, note=arguments.note
                )
            )
            return {"catalog": public_path(database.path), **result}
        decisions = {"confirm": "confirmed", "reject": "rejected", "pending": "pending"}
        return {
            "catalog": public_path(database.path),
            **service.review(
                arguments.match_ref,
                decisions[arguments.decision],
                note=arguments.note,
                expected_generation=arguments.expected_generation,
                expected_revision=arguments.expected_revision,
            ),
        }
