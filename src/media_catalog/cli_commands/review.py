"""Operator review surfaces for artist identity propositions (change
``add-artist-identity-review``).

The ``review`` command group exposes the shared review-queue projection.
``queue`` renders it for terminal/JSON consumption — the same projection,
grouping, and ordering the browser review mode consumes.  Nothing here
records decisions: the queue is evidence for reviewed decisions made
elsewhere.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.database import CatalogDatabase
from media_catalog.output import public_path

COMMANDS = ("review",)


def register(commands: argparse._SubParsersAction) -> None:
    review = commands.add_parser(
        "review",
        description=(
            "Operator review of artist identity propositions: the shared"
            " review-queue projection — nothing auto-confirms"
        ),
    )
    subcommands = review.add_subparsers(dest="review_command", required=True)
    queue = subcommands.add_parser(
        "queue",
        description=(
            "The artist-grouped review queue as JSON: propositions with"
            " classified evidence, conflict and temporal-uncertainty"
            " flags, and the representative ordering"
        ),
    )
    queue.add_argument("catalog", type=Path)
    queue.add_argument(
        "--state",
        choices=("pending", "confirmed", "rejected"),
        default="pending",
        help="candidate state to queue (default pending)",
    )
    queue.add_argument(
        "--artist",
        help="filter to propositions of one artist group (group label, e.g. 'name@platform')",
    )
    queue.add_argument("--limit", type=int, help="bound the number of propositions rendered")
    add_json(queue)
    ui = subcommands.add_parser(
        "ui",
        description=(
            "Serve the artist identity review interface on localhost: the"
            " shared review queue with side-by-side profiles, evidence"
            " provenance, representative artworks, dossier access, and"
            " keyboard shortcuts. Confirm/reject/defer go through the"
            " existing reviewed candidate contracts"
        ),
    )
    ui.add_argument("catalog", type=Path)
    ui.add_argument("--media-root", type=Path, required=True)
    ui.add_argument("--port", type=int, default=8791)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    if arguments.review_command == "ui":
        from media_catalog.labeling.server import serve_identity_review

        serve_identity_review(
            arguments.catalog,
            arguments.media_root,
            port=arguments.port,
        )
        return {"catalog": public_path(arguments.catalog), "status": "stopped"}

    from media_catalog.projections.review_queue import build_review_queue

    with CatalogDatabase(arguments.catalog) as database:
        queue = build_review_queue(database.connection, state=arguments.state)
    propositions = queue["propositions"]
    # Filters narrow the rendered set only; the projection's ordering and
    # grouping are never re-sorted or re-grouped here (same queue as the
    # browser interface).
    if arguments.artist is not None:
        propositions = [p for p in propositions if p["subject"]["label"] == arguments.artist]
    if arguments.limit is not None:
        propositions = propositions[: max(0, arguments.limit)]
    return {
        "catalog": public_path(arguments.catalog),
        "state": queue["state"],
        "totals": queue["totals"],
        "artists": queue["artists"],
        "propositions": propositions,
    }
