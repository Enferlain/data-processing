"""Identity inspection, append-only correction/undo/split, conflicts, and URL backfill."""

from __future__ import annotations

import argparse
from pathlib import Path

from media_catalog.cli_commands.support import add_json
from media_catalog.database import CatalogDatabase
from media_catalog.discovery.review import MatchReviewService
from media_catalog.output import public_path
from media_catalog.persistence.metadata import backfill_attribution_url_kinds
from media_catalog.persistence.reads import read_connection

COMMANDS = ("identity",)


def register(commands: argparse._SubParsersAction) -> None:
    identity = commands.add_parser(
        "identity",
        description=(
            "Inspect identity memberships, conflicts, and perform append-only"
            " undo/split corrections"
        ),
    )
    sub = identity.add_subparsers(dest="identity_command", required=True)

    show = sub.add_parser("show")
    show.add_argument("catalog", type=Path)
    show.add_argument("identity_id", type=int)
    add_json(show)

    undo = sub.add_parser(
        "undo",
        description="Append a reversal decision for a prior decision without deleting history",
    )
    undo.add_argument("catalog", type=Path)
    undo.add_argument(
        "--ledger",
        required=True,
        choices=(
            "attribution_candidate_decisions",
            "account_candidate_decisions",
            "handle_binding_decisions",
        ),
    )
    undo.add_argument("--decision-id", type=int, required=True)
    undo.add_argument("--state", choices=("pending", "rejected"), default="pending")
    undo.add_argument("--note", required=True)
    add_json(undo)

    split = sub.add_parser(
        "split",
        description=(
            "Split an identity by reversing confirmed edges crossing the cut and"
            " rebuilding components"
        ),
    )
    split.add_argument("catalog", type=Path)
    split.add_argument("identity_id", type=int)
    split.add_argument("--detach-account", type=int, action="append", default=[])
    split.add_argument("--detach-entity", type=int, action="append", default=[])
    split.add_argument("--note", required=True)
    add_json(split)

    conflicts = sub.add_parser("conflicts")
    conflicts.add_argument("catalog", type=Path)
    conflicts.add_argument("--candidate-id", type=int)
    conflicts.add_argument("--limit", type=int, default=200)
    add_json(conflicts)

    backfill = sub.add_parser(
        "backfill-url-kinds",
        description="Classify NULL attribution_urls.url_kind rows (never emits 'domain')",
    )
    backfill.add_argument("catalog", type=Path)
    backfill.add_argument("--limit", type=int, default=50_000)
    add_json(backfill)


def execute(arguments: argparse.Namespace) -> dict[str, object]:
    catalog_label = public_path(arguments.catalog)
    if arguments.identity_command == "show":
        with read_connection(arguments.catalog) as connection:
            row = connection.execute(
                "SELECT identity_id, label, created_at FROM identities WHERE identity_id = ?",
                (arguments.identity_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"identity {arguments.identity_id} not found")
            accounts = [
                dict(r)
                for r in connection.execute(
                    """SELECT ia.account_id, pl.platform_key AS platform,
                              a.native_account_id, ia.account_candidate_id, ia.decision_id
                         FROM identity_accounts ia
                         JOIN accounts a ON a.account_id = ia.account_id
                         JOIN platforms pl ON pl.platform_id = a.platform_id
                        WHERE ia.identity_id = ?
                        ORDER BY ia.account_id""",
                    (arguments.identity_id,),
                )
            ]
            entities = [
                dict(r)
                for r in connection.execute(
                    """SELECT ie.attribution_entity_id, pl.platform_key AS platform,
                              ae.provider_attribution_id, ie.attribution_candidate_id,
                              ie.decision_id
                         FROM identity_attribution_entities ie
                         JOIN attribution_entities ae
                           ON ae.attribution_entity_id = ie.attribution_entity_id
                         JOIN platforms pl ON pl.platform_id = ae.platform_id
                        WHERE ie.identity_id = ?
                        ORDER BY ie.attribution_entity_id""",
                    (arguments.identity_id,),
                )
            ]
        return {
            "catalog": catalog_label,
            "identity_id": int(row["identity_id"]),
            "label": row["label"],
            "created_at": str(row["created_at"]),
            "accounts": accounts,
            "attribution_entities": entities,
        }
    if arguments.identity_command == "conflicts":
        if arguments.limit <= 0:
            raise ValueError("limit must be positive")
        with read_connection(arguments.catalog) as connection:
            clause = (
                "WHERE attribution_candidate_id = ?" if arguments.candidate_id is not None else ""
            )
            params = (
                (arguments.candidate_id, arguments.limit)
                if arguments.candidate_id is not None
                else (arguments.limit,)
            )
            rows = [
                dict(r)
                for r in connection.execute(
                    f"""SELECT attribution_conflict_id, attribution_candidate_id,
                               conflict_kind, detail, created_at
                          FROM attribution_identity_conflicts
                          {clause}
                         ORDER BY attribution_conflict_id DESC
                         LIMIT ?""",
                    params,
                )
            ]
        return {"catalog": catalog_label, "count": len(rows), "results": rows}
    if arguments.identity_command == "backfill-url-kinds":
        with CatalogDatabase(arguments.catalog) as database:
            return {
                "catalog": catalog_label,
                **backfill_attribution_url_kinds(database, limit=arguments.limit),
            }
    with CatalogDatabase(arguments.catalog) as database:
        service = MatchReviewService(database)
        if arguments.identity_command == "undo":
            return {
                "catalog": catalog_label,
                **service.undo_decision(
                    arguments.ledger,
                    arguments.decision_id,
                    new_state=arguments.state,
                    note=arguments.note,
                ),
            }
        return {
            "catalog": catalog_label,
            **service.split_identity(
                arguments.identity_id,
                detach_accounts=tuple(arguments.detach_account),
                detach_entities=tuple(arguments.detach_entity),
                note=arguments.note,
            ),
        }
