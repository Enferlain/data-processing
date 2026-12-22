"""Kernel Phase D services: work materialization, deterministic seeding, review, queries."""

from media_catalog.relationships.dependence import lineage_components
from media_catalog.relationships.materialize import materialize_works
from media_catalog.relationships.materialize_candidates import materialize_candidates
from media_catalog.relationships.queries import (
    get_relationship,
    list_relationships,
)
from media_catalog.relationships.review import (
    review_relationship,
)
from media_catalog.relationships.seed import seed_relationships

__all__ = [
    "get_relationship",
    "lineage_components",
    "list_relationships",
    "materialize_candidates",
    "materialize_works",
    "review_relationship",
    "seed_relationships",
]
