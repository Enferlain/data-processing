"""Operator-gated X identity acquisition (bead data-processing-57g).

Each invocation is the explicit network authorization: a bounded batch of
public requests that records today-observed account snapshots — never
bindings, never confirmations.  ``posts`` and ``claims`` run through the
FxTwitter client; ``existence`` probes X's own anonymous oEmbed endpoint
as a second source for profile-lookup misses (bead data-processing-fjf).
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
    claims.add_argument(
        "--source",
        choices=("fxtwitter", "rettiwt"),
        default="fxtwitter",
        help=(
            "profile-lookup transport: fxtwitter (default) or rettiwt"
            " guest mode — the measured second source for profile-lookup"
            " misses; its silent failures record as retryable transient"
            " errors, never as not-found"
        ),
    )
    add_json(claims)

    post_first = subcommands.add_parser(
        "post-first",
        description=(
            "Recover claimed handles' stable account ids through their own"
            " retained posts (operator findings A2): for each artist-claimed"
            " handle with retained x status URLs, one bounded /2/status fetch"
            " yields the live author — materializing the account with a"
            " today-observed snapshot and reciprocal links.  A renamed"
            " author is recorded as evidence, never a bind"
        ),
    )
    post_first.add_argument("catalog", type=Path)
    post_first.add_argument(
        "--max-handles",
        type=int,
        default=100,
        help="bounded distinct-claim budget for this run (default 100)",
    )
    post_first.add_argument(
        "--posts-per-handle",
        type=int,
        default=2,
        help="fallback post candidates per handle (default 2)",
    )
    post_first.add_argument(
        "--max-requests",
        type=int,
        default=100,
        help="bounded request budget for this run (default 100)",
    )
    post_first.add_argument(
        "--refresh",
        action="store_true",
        help=(
            "re-fetch posts whose author a recent fetch already retained"
            " (ordinary runs skip them so bounded batches advance)"
        ),
    )
    add_json(post_first)

    timeline = subcommands.add_parser(
        "timeline",
        description=(
            "Ingest one stable X account's own timeline posts: cursor-"
            " bounded pages recorded as list_account_posts runs with raw"
            " retention; the page author id is verified against the account"
            " before anything is retained, reposts of foreign authors are"
            " skipped, and a provider miss is a pass tombstone, never an"
            " absence-of-works verdict. --source fxtwitter uses"
            " /2/profile/<account>/statuses (zero auth); --source rettiwt"
            " uses the pinned rettiwt-api guest CLI (measured limitation:"
            " guest credentials do not serve every account)"
        ),
    )
    timeline.add_argument("catalog", type=Path)
    timeline.add_argument("account_native_id")
    timeline.add_argument("--max-pages", type=int, default=2)
    timeline.add_argument("--posts-per-page", type=int, default=20)
    timeline.add_argument("--max-posts", type=int)
    timeline.add_argument("--source", choices=("fxtwitter", "rettiwt"), default="fxtwitter")
    add_json(timeline)

    existence = subcommands.add_parser(
        "existence",
        description=(
            "Second-source account-EXISTENCE checks for FxTwitter"
            " profile-lookup misses: X's own anonymous oEmbed endpoint"
            " renders iff the handle's account exists, so a 200 marks a"
            " live lookup miss (kept open for reciprocal evidence) and a"
            " 404 from both sources is a much stronger dead-today verdict."
            " Bounded, recorded in the run ledger, never a metadata source"
        ),
    )
    existence.add_argument("catalog", type=Path)
    existence.add_argument(
        "--max-checks",
        type=int,
        default=100,
        help="bounded existence-check budget for this run (default 100)",
    )
    existence.add_argument(
        "--refresh",
        action="store_true",
        help="re-check handles a recent completed check already answered",
    )
    existence.add_argument("--no-interval", action="store_true", help=argparse.SUPPRESS)
    add_json(existence)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    from media_catalog.remote_sync.x_enrichment import (
        check_x_handle_existence,
        enrich_x_accounts,
        recover_x_handle_posts,
        resolve_x_profile_claims,
    )

    if arguments.x_enrich_command == "existence":
        with CatalogDatabase(arguments.catalog) as database:
            result = check_x_handle_existence(
                database,
                None,
                max_checks=arguments.max_checks,
                minimum_interval_seconds=(0.0 if arguments.no_interval else 1.0),
                refresh=bool(getattr(arguments, "refresh", False)),
            )
        return {"catalog": public_path(arguments.catalog), **result}

    from x_likes.provider import FxTwitterClient

    with (
        CatalogDatabase(arguments.catalog) as database,
        FxTwitterClient() as client,
    ):
        if arguments.x_enrich_command == "posts":
            result = enrich_x_accounts(database, client, max_requests=arguments.max_requests)
        elif arguments.x_enrich_command == "post-first":
            result = recover_x_handle_posts(
                database,
                client,
                max_handles=arguments.max_handles,
                posts_per_handle=arguments.posts_per_handle,
                max_requests=arguments.max_requests,
                refresh=getattr(arguments, "refresh", False),
            )
        elif arguments.x_enrich_command == "timeline":
            from media_catalog.remote_sync.x_timeline import ingest_account_timeline

            if arguments.source == "rettiwt":
                from media_catalog.remote_sync.rettiwt import RettiwtGuestClient

                timeline_client = RettiwtGuestClient()
            else:
                timeline_client = client
            result = ingest_account_timeline(
                database,
                timeline_client,
                arguments.account_native_id,
                max_pages=arguments.max_pages,
                posts_per_page=arguments.posts_per_page,
                max_posts=arguments.max_posts,
            )
        elif getattr(arguments, "source", "fxtwitter") == "rettiwt":
            from media_catalog.remote_sync.rettiwt import (
                RETTIWT_ADAPTER_VERSION,
                RETTIWT_SCHEMA_VERSION,
                RettiwtGuestClient,
            )

            result = resolve_x_profile_claims(
                database,
                RettiwtGuestClient(),
                max_claims=arguments.max_claims,
                refresh=getattr(arguments, "refresh", False),
                adapter_version=RETTIWT_ADAPTER_VERSION,
                schema_version=RETTIWT_SCHEMA_VERSION,
                skip_recent_tombstones=False,
            )
        else:
            result = resolve_x_profile_claims(
                database,
                client,
                max_claims=arguments.max_claims,
                refresh=getattr(arguments, "refresh", False),
            )
    return {"catalog": public_path(arguments.catalog), **result}
