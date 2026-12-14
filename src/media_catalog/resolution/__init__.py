"""Automated identity resolution (change add-automated-identity-resolution).

Evidence materialization, the resolution policy engine, and the run
orchestration that turns acquired signals into resolved identities with
full machine-decision provenance.  See docs/plans/automated-resolution.md.
"""

from media_catalog.resolution.evidence import (
    materialize_alias_agreement,
    materialize_reciprocal_links,
    materialize_temporal_windows,
)
from media_catalog.resolution.policy import (
    R1_DECLARED_LINK_ALIAS,
    R2_RECIPROCAL_LINK,
    R3_CURRENT_HANDLE_BIND,
    R4_HISTORICAL_WINDOW,
    evaluate_r1,
    evaluate_r2,
    evaluate_r3_bind,
    evaluate_r4,
    materialize_portfolio_overlap,
)

__all__ = [
    "R1_DECLARED_LINK_ALIAS",
    "R2_RECIPROCAL_LINK",
    "R3_CURRENT_HANDLE_BIND",
    "R4_HISTORICAL_WINDOW",
    "evaluate_r1",
    "evaluate_r2",
    "evaluate_r3_bind",
    "evaluate_r4",
    "materialize_alias_agreement",
    "materialize_portfolio_overlap",
    "materialize_reciprocal_links",
    "materialize_temporal_windows",
]
