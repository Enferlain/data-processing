"""Command families for the catalog CLI.

Each family module exposes ``register(commands)`` (parser fragment) and
``execute(arguments)`` (dispatch handler); ``media_catalog.cli`` owns
registration order, argument parsing, rendering, and exit-code policy.
"""

from __future__ import annotations

from media_catalog.cli_commands import (
    admin,
    corpus,
    crosscheck,
    discovery,
    dossier,
    export,
    identity,
    ingest,
    inspect,
    library,
    locations,
    lookup,
    maintenance,
    media,
    metadata,
    relationships,
    resolve,
    review,
    tags,
    workflow,
    x_enrichment,
)

# Registration order is the help-output order; keep it stable.
FAMILIES = (
    admin,
    discovery,
    dossier,
    identity,
    ingest,
    x_enrichment,
    media,
    metadata,
    lookup,
    crosscheck,
    corpus,
    resolve,
    export,
    relationships,
    review,
    tags,
    maintenance,
    inspect,
    library,
    locations,
    workflow,
)

__all__ = [
    "FAMILIES",
    "admin",
    "corpus",
    "crosscheck",
    "discovery",
    "dossier",
    "export",
    "identity",
    "ingest",
    "inspect",
    "library",
    "locations",
    "lookup",
    "maintenance",
    "media",
    "metadata",
    "relationships",
    "resolve",
    "review",
    "tags",
    "workflow",
    "x_enrichment",
]
