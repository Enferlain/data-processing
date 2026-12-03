"""The artist dossier: composed read-only artist views.

``catalog artist-dossier`` resolves one artist (an account, an artist tag, a
provider attribution entity, a resolved identity, a known work, or a name)
and renders the composed view — or the labeled choice list when the entry is
ambiguous.  Read-only; every section cites its source tables.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.database import CatalogDatabase
from media_catalog.output import public_path
from media_catalog.projections.dossier import (
    DEFAULT_SECTION_LIMIT,
    build_artist_dossier,
)

COMMANDS = ("artist-dossier",)


def register(commands: argparse._SubParsersAction) -> None:
    dossier = commands.add_parser(
        "artist-dossier",
        description=(
            "Compose the read-only artist dossier from one entry: account:ID,"
            " attribution:ID, identity:ID, tag:ID, work:ID, name:TEXT, or a"
            " bare name. Ambiguous entries return the labeled choice list"
            " rather than a silent selection"
        ),
    )
    dossier.add_argument("catalog", type=Path)
    dossier.add_argument(
        "entry",
        help=(
            "artist entry point: account:ID, attribution:ID, identity:ID,"
            " tag:ID, work:ID, or name:TEXT"
        ),
    )
    dossier.add_argument(
        "--limit-per-section",
        type=int,
        default=DEFAULT_SECTION_LIMIT,
        help="rows shown per list-valued section (totals stay exact)",
    )
    add_json(dossier)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    with CatalogDatabase(arguments.catalog) as database:
        result = build_artist_dossier(
            database,
            arguments.entry,
            limit_per_section=arguments.limit_per_section,
        )
    return {"catalog": public_path(arguments.catalog), **result}
