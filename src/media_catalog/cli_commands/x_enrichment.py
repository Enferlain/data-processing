"""Operator-gated X identity acquisition through FxTwitter (bead
data-processing-57g).

Each invocation is the explicit network authorization: a bounded batch of
public FxTwitter requests that records current handles as today-observed
account snapshots — never bindings, never confirmations.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.database import CatalogDatabase
from media_catalog.output import public_path

COMMANDS = ("x-enrich",)


def register(commands: argparse._SubParsersAction) -> None:
    enrich = commands.add_parser(
        "x-enrich",
        description=(
            "Operator-gated X identity acquisition through FxTwitter: each"
            " subcommand makes EXPLICIT, bounded public API requests and"
            " records today-observed account snapshots. Current handle"
            " ownership never claims historical ownership; nothing binds or"
            " confirms without review"
        ),
    )
    subcommands = enrich.add_subparsers(dest="x_enrich_command", required=True)

    posts = subcommands.add_parser(
        "posts",
        description=(
            "Re-enrich existing X posts' authors: one bounded /2/status"
            " fetch per author account lacking handle observations, the"
            " live author's stable id verified against the account before"
            " anything is retained"
        ),
    )
    posts.add_argument("catalog", type=Path)
    posts.add_argument(
        "--max-requests",
        type=int,
        default=100,
        help="bounded request budget for this run (default 100)",
    )
    add_json(posts)

    claims = subcommands.add_parser(
        "claims",
        description=(
            "Resolve retained artist-URL handle claims through"
            " /2/profile/{handle}: 404s keep claims unilateral; resolved"
            " profiles materialize the claimed account and extract"
            " reciprocal links as cross-platform discovery evidence"
        ),
    )
    claims.add_argument("catalog", type=Path)
    claims.add_argument(
        "--max-claims",
        type=int,
        default=100,
        help="bounded distinct-claim budget for this run (default 100)",
    )
    claims.add_argument(
        "--refresh",
        action="store_true",
        help=(
            "explicit re-acquisition: re-observe live handles whose recent"
            " probe already resolved (ordinary runs skip them so bounded"
            " batches advance through the population)"
        ),
    )
    add_json(claims)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    from media_catalog.remote_sync.x_enrichment import (
        enrich_x_accounts,
        resolve_x_profile_claims,
    )
    from x_likes.provider import FxTwitterClient

    with (
        CatalogDatabase(arguments.catalog) as database,
        FxTwitterClient() as client,
    ):
        if arguments.x_enrich_command == "posts":
            result = enrich_x_accounts(database, client, max_requests=arguments.max_requests)
        else:
            result = resolve_x_profile_claims(
                database,
                client,
                max_claims=arguments.max_claims,
                refresh=getattr(arguments, "refresh", False),
            )
    return {"catalog": public_path(arguments.catalog), **result}
