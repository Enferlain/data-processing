"""Explicit bounded metadata synchronization and enrichment: metadata."""

from __future__ import annotations

import argparse
from pathlib import Path

import httpx

from media_catalog.adapters import AdapterOperation
from media_catalog.adapters.danbooru import AIBOORU, DANBOORU
from media_catalog.adapters.e621 import E621_INSTANCES
from media_catalog.adapters.factory import adapter_construction
from media_catalog.adapters.gelbooru import GELBOORU, GELBOORU_INSTANCES, GelbooruHtmlAdapter
from media_catalog.adapters.pixiv import PixivAdapter
from media_catalog.cli_commands.support import (
    E621_CREDENTIAL_GUIDANCE,
    GELBOORU_DAPI_CREDENTIAL_GUIDANCE,
    GELBOORU_HTML_GUIDANCE,
    SANKAKU_CREDENTIAL_GUIDANCE,
    add_json,
    add_sync_limits,
    utc_now,
)
from media_catalog.database import CatalogDatabase
from media_catalog.output import public_path
from media_catalog.remote_sync import MetadataSyncService, SyncLimits
from media_catalog.remote_sync.artist_sweep import DEFAULT_PAGES_PER_ARTIST
from media_catalog.remote_sync.enrichment import fetch_commentary, fetch_notes
from media_catalog.remote_sync.pools import fetch_pool
from media_catalog.remote_sync.queries import get_remote_run, list_remote_runs

OPERATIONS = {
    "pixiv-profile": False,
    "pixiv-artwork": False,
    "pixiv-account-artworks": True,
    "pixiv-related": True,
    "danbooru-post": False,
    "danbooru-artist": False,
    "danbooru-pool": False,
    "danbooru-commentary": False,
    "danbooru-list": True,
    "aibooru-post": False,
    "aibooru-artist": False,
    "aibooru-pool": False,
    "aibooru-commentary": False,
    "aibooru-list": True,
    "e621-post": False,
    "e621-artist": False,
    "e621-tag": False,
    "e621-alias": False,
    "e621-list": True,
    "gelbooru-dapi-post": False,
    "gelbooru-dapi-tag": False,
    "gelbooru-dapi-notes": False,
    "gelbooru-dapi-list": True,
    "e621-notes": False,
    "gelbooru-html-post": False,
    "sankaku-post": False,
    "sankaku-artist": False,
    "sankaku-list": True,
    "pawchive-profile": False,
    "pawchive-post": False,
    "pawchive-list": True,
}


COMMANDS = ("metadata",)


def register(commands: argparse._SubParsersAction) -> None:
    metadata = commands.add_parser(
        "metadata",
        description=(f"Explicit bounded metadata synchronization. {E621_CREDENTIAL_GUIDANCE}"),
    )
    metadata_commands = metadata.add_subparsers(dest="metadata_command", required=True)

    def _metadata_description(name: str) -> str | None:
        if name.startswith("e621-"):
            return E621_CREDENTIAL_GUIDANCE
        if name.startswith("gelbooru-dapi-"):
            return GELBOORU_DAPI_CREDENTIAL_GUIDANCE
        if name == "gelbooru-html-post":
            return GELBOORU_HTML_GUIDANCE
        if name.startswith("sankaku-"):
            return SANKAKU_CREDENTIAL_GUIDANCE
        return None

    for name, listing in OPERATIONS.items():
        command = metadata_commands.add_parser(name, description=_metadata_description(name))
        command.add_argument("catalog", type=Path)
        command.add_argument("target")
        add_sync_limits(command, listing=listing)
        if name.startswith("gelbooru-dapi-"):
            # Instance selection is explicit on every gelbooru-engine DAPI
            # surface; the HTML transport stays canonical-gelbooru only.
            command.add_argument(
                "--instance", choices=tuple(GELBOORU_INSTANCES), default="gelbooru"
            )
        if name.startswith("e621-"):
            # Instance selection is explicit on every e621-engine surface.
            command.add_argument("--instance", choices=tuple(E621_INSTANCES), default="e621")
    remote_runs = metadata_commands.add_parser("runs")
    remote_runs.add_argument("catalog", type=Path)
    remote_runs.add_argument("--limit", type=int, default=100)
    add_json(remote_runs)
    remote_show = metadata_commands.add_parser("run-show")
    remote_show.add_argument("catalog", type=Path)
    remote_show.add_argument("run_id", type=int)
    add_json(remote_show)

    pool_search = metadata_commands.add_parser(
        "danbooru-pool-search",
        description=(
            "Search danbooru pools by name; the response carries full ordered"
            " membership, so one request per name records every matching pool."
            " --discover drives the catalog's top artist names instead."
        ),
    )
    pool_search.add_argument("catalog", type=Path)
    pool_search.add_argument("target", nargs="?", help="pool-name search term")
    pool_search.add_argument(
        "--discover",
        action="store_true",
        help="search the catalog's top artist names instead of one name",
    )
    pool_search.add_argument("--discover-names", type=int, default=50)
    pool_search.add_argument("--discover-requests", type=int, default=50)
    add_sync_limits(pool_search, listing=False)

    artist_sweep = metadata_commands.add_parser(
        "sankaku-sweep",
        description=(
            "Bulk-list sankaku posts for the catalog's top artist names"
            " (bounded keyset listing per name, prior-run skipping, request"
            " budget), then report the md5 overlap against every other"
            " platform — the compare half of the sankaku expansion plan."
        ),
    )
    artist_sweep.add_argument("catalog", type=Path)
    artist_sweep.add_argument("--discover-names", type=int, default=50)
    artist_sweep.add_argument("--discover-requests", type=int, default=50)
    artist_sweep.add_argument("--pages-per-artist", type=int, default=DEFAULT_PAGES_PER_ARTIST)
    artist_sweep.add_argument(
        "--no-interval", action="store_true", help=argparse.SUPPRESS
    )  # tests only
    add_json(artist_sweep)

    profile_sweep = metadata_commands.add_parser(
        "pixiv-profile-sweep",
        description=(
            "Bulk-fetch the pixiv profiles of claimed stable-id accounts"
            " through the authenticated app API (bounded, one standard"
            " sync run per not-yet-held profile, prior-run skipping,"
            " request budget): materializes handle/display-name/bio"
            " snapshots the review queue can name the confirmed account by."
        ),
    )
    profile_sweep.add_argument("catalog", type=Path)
    profile_sweep.add_argument(
        "--max-accounts", type=int, default=100, help="bounded profile budget for this run"
    )
    profile_sweep.add_argument(
        "--refresh",
        action="store_true",
        help="re-observe profiles a completed probe already holds",
    )
    profile_sweep.add_argument("--no-interval", action="store_true", help=argparse.SUPPRESS)
    add_json(profile_sweep)

    web_sweep = metadata_commands.add_parser(
        "pixiv-web-sweep",
        description=(
            "Bulk-fetch pixiv profiles through the anonymous web AJAX API"
            " (bounded, one standard sync run per claimed account, prior-run"
            " skipping per dialect): extracts the explicit external links the"
            " app API does not serve — social destinations (twitter, bluesky,"
            " ...), the webpage field, and URLs in the profile comment, with"
            " service-authentication URLs (Pawoo OAuth) filtered out —"
            " retained as account link evidence for discovery."
        ),
    )
    web_sweep.add_argument("catalog", type=Path)
    web_sweep.add_argument(
        "--max-accounts", type=int, default=100, help="bounded profile budget for this run"
    )
    web_sweep.add_argument(
        "--refresh",
        action="store_true",
        help="re-observe profiles this dialect already probed to completion",
    )
    web_sweep.add_argument("--no-interval", action="store_true", help=argparse.SUPPRESS)
    add_json(web_sweep)


def _factory_sync(
    arguments: argparse.Namespace,
    catalog_label: str,
    limits: SyncLimits,
    operation: AdapterOperation,
    platform: str,
) -> dict[str, object]:
    factory, interval = adapter_construction(platform)
    with httpx.Client() as client, CatalogDatabase(arguments.catalog) as database:
        adapter = factory(client)
        result = MetadataSyncService(
            database,
            adapter,
            minimum_interval_seconds=interval,
        ).synchronize(
            operation,
            arguments.target,
            limits=limits,
            resume_from_run_id=arguments.resume_from,
        )
    return {"catalog": catalog_label, **result.as_dict()}


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    catalog_label = public_path(arguments.catalog)
    if arguments.metadata_command == "runs":
        results = list_remote_runs(arguments.catalog, limit=arguments.limit)
        return {"catalog": catalog_label, "count": len(results), "results": results}
    if arguments.metadata_command == "run-show":
        result = get_remote_run(arguments.catalog, arguments.run_id)
        if result is None:
            raise ValueError("remote run not found")
        return {"catalog": catalog_label, **result}
    if arguments.metadata_command == "sankaku-sweep":
        from media_catalog.remote_sync.artist_sweep import (
            sweep_artists,
        )

        factory, interval = adapter_construction("sankaku")
        with CatalogDatabase(arguments.catalog) as database:
            return {
                "catalog": catalog_label,
                **sweep_artists(
                    database,
                    factory,
                    "sankaku",
                    names_limit=int(arguments.discover_names),
                    request_budget=int(arguments.discover_requests),
                    pages_per_artist=int(arguments.pages_per_artist),
                    minimum_interval_seconds=(0.0 if arguments.no_interval else interval),
                ),
            }

    if arguments.metadata_command == "pixiv-profile-sweep":
        from media_catalog.remote_sync.pixiv_enrichment import sweep_pixiv_profiles

        with (
            CatalogDatabase(arguments.catalog) as database,
            PixivAdapter(require_auth=True) as adapter,
        ):
            return {
                "catalog": catalog_label,
                **sweep_pixiv_profiles(
                    database,
                    adapter,
                    max_accounts=int(arguments.max_accounts),
                    minimum_interval_seconds=(0.0 if arguments.no_interval else 1.0),
                    refresh=bool(arguments.refresh),
                ),
            }

    if arguments.metadata_command == "pixiv-web-sweep":
        from media_catalog.adapters.pixiv.web import PixivWebAdapter
        from media_catalog.remote_sync.pixiv_enrichment import sweep_pixiv_profiles

        with (
            CatalogDatabase(arguments.catalog) as database,
            PixivWebAdapter() as adapter,
        ):
            return {
                "catalog": catalog_label,
                **sweep_pixiv_profiles(
                    database,
                    adapter,
                    max_accounts=int(arguments.max_accounts),
                    minimum_interval_seconds=(0.0 if arguments.no_interval else 1.0),
                    refresh=bool(arguments.refresh),
                    observe_held=True,
                ),
            }
    limits = SyncLimits(
        arguments.max_requests,
        arguments.max_pages,
        arguments.max_records,
        arguments.max_seconds,
    )
    command = arguments.metadata_command
    if command.startswith("pixiv-"):
        operation = {
            "pixiv-profile": AdapterOperation.FETCH_ACCOUNT,
            "pixiv-artwork": AdapterOperation.FETCH_POST,
            "pixiv-account-artworks": AdapterOperation.LIST_ACCOUNT_POSTS,
            "pixiv-related": AdapterOperation.LIST_RELATED_POSTS,
        }[command]
        with (
            CatalogDatabase(arguments.catalog) as database,
            PixivAdapter(require_auth=True) as adapter,
        ):
            result = MetadataSyncService(database, adapter).synchronize(
                operation,
                arguments.target,
                limits=limits,
                resume_from_run_id=arguments.resume_from,
            )
        return {"catalog": catalog_label, **result.as_dict()}
    if command == "gelbooru-dapi-notes" or command == "e621-notes":
        if arguments.resume_from is not None:
            raise ValueError("--resume-from is not supported for enrichment fetches")
        with httpx.Client() as client, CatalogDatabase(arguments.catalog) as database:
            notes_factory, _interval = adapter_construction(arguments.instance)
            adapter = notes_factory(client)
            return {
                "catalog": catalog_label,
                **fetch_notes(
                    database,
                    adapter,
                    arguments.target,
                    clock=utc_now,
                    time_budget_seconds=int(limits.elapsed_seconds),
                ),
            }
    if command.startswith("gelbooru-"):
        # The transport is part of the command name; there is never a
        # silent fallback between the credentialed DAPI and anonymous
        # HTML transports.
        resume_from = arguments.resume_from
        if resume_from is not None and command != "gelbooru-dapi-list":
            raise ValueError("--resume-from is only supported for gelbooru-dapi-list")
        if command == "gelbooru-html-post":
            with httpx.Client() as client, CatalogDatabase(arguments.catalog) as database:
                adapter = GelbooruHtmlAdapter(GELBOORU, client=client)
                result = MetadataSyncService(
                    database,
                    adapter,
                    minimum_interval_seconds=GELBOORU.minimum_interval_seconds,
                ).synchronize(
                    AdapterOperation.FETCH_POST,
                    arguments.target,
                    limits=limits,
                    resume_from_run_id=resume_from,
                )
            return {"catalog": catalog_label, **result.as_dict()}
        return _factory_sync(
            arguments,
            catalog_label,
            limits,
            {
                "gelbooru-dapi-post": AdapterOperation.FETCH_POST,
                "gelbooru-dapi-tag": AdapterOperation.FETCH_TAG,
                "gelbooru-dapi-list": AdapterOperation.LIST_ACCOUNT_POSTS,
            }[command],
            arguments.instance,
        )
    if command.startswith("sankaku-"):
        return _factory_sync(
            arguments,
            catalog_label,
            limits,
            {
                "sankaku-post": AdapterOperation.FETCH_POST,
                "sankaku-artist": AdapterOperation.FETCH_ATTRIBUTION,
                "sankaku-list": AdapterOperation.LIST_ACCOUNT_POSTS,
            }[command],
            "sankaku",
        )
    if command.startswith("pawchive-"):
        return _factory_sync(
            arguments,
            catalog_label,
            limits,
            {
                "pawchive-profile": AdapterOperation.FETCH_ACCOUNT,
                "pawchive-post": AdapterOperation.FETCH_POST,
                "pawchive-list": AdapterOperation.LIST_ACCOUNT_POSTS,
            }[command],
            "pawchive",
        )
    if command.startswith("e621-"):
        return _factory_sync(
            arguments,
            catalog_label,
            limits,
            {
                "e621-post": AdapterOperation.FETCH_POST,
                "e621-artist": AdapterOperation.FETCH_ATTRIBUTION,
                "e621-tag": AdapterOperation.FETCH_TAG,
                "e621-alias": AdapterOperation.FETCH_TAG_ALIAS,
                "e621-list": AdapterOperation.LIST_ACCOUNT_POSTS,
            }[command],
            arguments.instance,
        )
    instance = AIBOORU if command.startswith("aibooru-") else DANBOORU
    if command.endswith("-commentary"):
        # Opt-in enrichment: never part of default post sync.
        if arguments.resume_from is not None:
            raise ValueError("--resume-from is not supported for enrichment fetches")
        danbooru_factory, _ = adapter_construction(instance.platform_key)
        with httpx.Client() as client, CatalogDatabase(arguments.catalog) as database:
            adapter = danbooru_factory(client)
            return {
                "catalog": catalog_label,
                **fetch_commentary(
                    database,
                    adapter,
                    arguments.target,
                    clock=utc_now,
                    time_budget_seconds=int(limits.elapsed_seconds),
                ),
            }
    if command.endswith("-pool"):
        # One request, one pool: the endpoint does not paginate, so only
        # the time budget is operator-tunable; there is nothing to resume.
        if arguments.resume_from is not None:
            raise ValueError("--resume-from is not supported for pool fetches")
        danbooru_factory, _ = adapter_construction(instance.platform_key)
        with httpx.Client() as client, CatalogDatabase(arguments.catalog) as database:
            adapter = danbooru_factory(client)
            return {
                "catalog": catalog_label,
                **fetch_pool(
                    database,
                    adapter,
                    int(arguments.target),
                    clock=utc_now,
                    time_budget_seconds=int(limits.elapsed_seconds),
                ),
            }
    if command.endswith("-pool-search"):
        # One request per name: discovery plus full membership, because the
        # search response carries complete ordered post_ids.
        if arguments.resume_from is not None:
            raise ValueError("--resume-from is not supported for pool searches")
        danbooru_factory, interval = adapter_construction(instance.platform_key)
        if arguments.discover:
            from media_catalog.remote_sync.pool_discovery import discover_pools

            with CatalogDatabase(arguments.catalog) as database:
                return {
                    "catalog": catalog_label,
                    **discover_pools(
                        database,
                        danbooru_factory,
                        instance.platform_key,
                        clock=utc_now,
                        names_limit=int(arguments.discover_names),
                        request_budget=int(arguments.discover_requests),
                        minimum_interval_seconds=interval,
                    ),
                }
        if arguments.target is None:
            raise ValueError("pool name is required without --discover")
        from media_catalog.remote_sync.pool_discovery import search_pools

        with httpx.Client() as client, CatalogDatabase(arguments.catalog) as database:
            adapter = danbooru_factory(client)
            return {
                "catalog": catalog_label,
                **search_pools(
                    database,
                    adapter,
                    arguments.target,
                    clock=utc_now,
                    time_budget_seconds=int(limits.elapsed_seconds),
                ),
            }
    return _factory_sync(
        arguments,
        catalog_label,
        limits,
        (
            AdapterOperation.FETCH_POST
            if command.endswith("-post")
            else (
                AdapterOperation.FETCH_ATTRIBUTION
                if command.endswith("-artist")
                else AdapterOperation.LIST_ACCOUNT_POSTS
            )
        ),
        instance.platform_key,
    )
