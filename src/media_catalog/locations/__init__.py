"""Append-only location tracking and source revision queries.

Design constraints:
- Ephemeral local pickup folders (e.g. ``/mnt/e/grabber``) are NEVER registered
  in ``managed_roots``; they are recorded only as ``local_pickup`` sightings in
  ``location_checks``.
- Remote locators strip host/family-specific signed-link query parameters before
  storage without modifying query strings on unknown hosts.
- Re-checking a file or URL appends a new observation row instead of mutating
  or deleting prior history.
"""

from media_catalog.locations.checks import (
    CHECK_METHODS,
    HASH_MODES,
    LOCATION_KINDS,
    LOCATION_STATUSES,
    classify_remote_location_kind,
    list_locations,
    record_location_check,
)
from media_catalog.locations.pickup import (
    link_discovery_file_seeds,
    verify_local_locations,
)
from media_catalog.locations.revisions import (
    backfill_source_revisions,
    list_source_revisions,
)

__all__ = [
    "CHECK_METHODS",
    "HASH_MODES",
    "LOCATION_KINDS",
    "LOCATION_STATUSES",
    "backfill_source_revisions",
    "classify_remote_location_kind",
    "link_discovery_file_seeds",
    "list_locations",
    "list_source_revisions",
    "record_location_check",
    "verify_local_locations",
]
