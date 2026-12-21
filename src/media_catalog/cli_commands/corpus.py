"""Similarity-experiment corpus report: corpus."""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.database import CatalogDatabase
from media_catalog.output import public_path
from media_catalog.projections.corpus import DEFAULT_LIST_LIMIT, similarity_corpus_report

COMMANDS = ("corpus",)


def register(commands: argparse._SubParsersAction) -> None:
    corpus = commands.add_parser(
        "corpus",
        help="offline similarity-corpus derivations (no provider requests)",
    )
    corpus_commands = corpus.add_subparsers(dest="corpus_command", required=True)
    report = corpus_commands.add_parser(
        "report",
        help="the similarity-experiment material categories over the verified corpus",
    )
    report.add_argument("catalog", type=Path)
    report.add_argument(
        "--list-limit",
        type=int,
        default=DEFAULT_LIST_LIMIT,
        help="per-category listing cap; totals are always exact (default: %(default)s)",
    )
    add_json(report)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    with CatalogDatabase(arguments.catalog) as database:
        result = similarity_corpus_report(database.connection, list_limit=arguments.list_limit)
    return {"catalog": public_path(arguments.catalog), **result}
