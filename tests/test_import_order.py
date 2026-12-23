"""Import-order smoke tests guarding documented lazy-import placements (P5.3)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

_HARD_CYCLE_SMOKE_MODULES = (
    "media_catalog",
    "media_catalog.cli",
    "media_catalog.cli_commands.maintenance",
    "media_catalog.acquisition",
    "media_catalog.acquisition.interleaved",
    "media_catalog.adapters",
    "media_catalog.adapters.e621.shapes",
    "media_catalog.candidate_lookup",
    "media_catalog.discovery",
    "media_catalog.discovery.orchestration",
    "media_catalog.discovery.review",
    "media_catalog.labeling",
    "media_catalog.labeling.identity_review",
    "media_catalog.labeling.server",
    "media_catalog.library",
    "media_catalog.persistence",
    "media_catalog.projections",
    "media_catalog.projections.dossier",
    "media_catalog.records",
    "media_catalog.relationships",
    "media_catalog.remote_sync",
    "media_catalog.remote_sync.persistence",
    "media_catalog.resolution",
    "media_catalog.resolution.evidence",
    "media_catalog.storage",
    "media_catalog.storage.adoption",
)

# Each entry asserts that importing ``entry_module`` in a clean interpreter does
# NOT eagerly import any module in ``forbidden`` (preserving the lazy edges
# documented in each subpackage README).
_LAZY_EDGE_GUARDS = (
    (
        "media_catalog.acquisition",
        (
            "media_catalog.remote_sync",
            "media_catalog.relationships",
            "media_catalog.acquisition.interleaved",
        ),
    ),
    (
        "media_catalog.labeling.identity_review",
        (
            "media_catalog.projections.dossier",
            "media_catalog.discovery.review",
        ),
    ),
    (
        "media_catalog.labeling.server",
        ("media_catalog.labeling.identity_review",),
    ),
    (
        "media_catalog.projections.dossier",
        (
            "media_catalog.library",
            "media_catalog.library.planning",
        ),
    ),
    (
        "media_catalog.discovery.review",
        ("media_catalog.relationships.materialize_candidates",),
    ),
    (
        "media_catalog.remote_sync.persistence",
        ("media_catalog.relationships",),
    ),
    (
        "media_catalog.storage.adoption",
        ("media_catalog.relationships",),
    ),
    (
        "media_catalog.cli_commands.maintenance",
        (
            "media_catalog.labeling.server",
            "media_catalog.search_index.importers",
        ),
    ),
)


def _probe_import(module_name: str, check_forbidden: tuple[str, ...] = ()) -> list[str]:
    script = (
        f"import importlib, json, sys; "
        f"importlib.import_module({module_name!r}); "
        f"print(json.dumps([m for m in {list(check_forbidden)!r} if m in sys.modules]))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return list(json.loads(completed.stdout))


@pytest.mark.parametrize("module_name", _HARD_CYCLE_SMOKE_MODULES)
def test_module_imports_cleanly_in_isolation(module_name: str) -> None:
    assert _probe_import(module_name) == []


@pytest.mark.parametrize(("entry_module", "forbidden"), _LAZY_EDGE_GUARDS)
def test_documented_lazy_edges_stay_lazy(entry_module: str, forbidden: tuple[str, ...]) -> None:
    eagerly_loaded = _probe_import(entry_module, forbidden)
    assert eagerly_loaded == [], (
        f"importing {entry_module} eagerly loaded {eagerly_loaded}; keep these edges lazy"
    )
