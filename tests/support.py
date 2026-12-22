"""Shared test fixtures for the catalog test suite.

The helpers here are the ones with cross-file consumers: catalog
construction on a tmp path, migration-agnostic seed rows, and the
x-enrichment claim seeds. They were extracted verbatim from
test_review_queue.py and test_x_enrichment.py; import them as
``from support import ...`` (pytest puts tests/ on sys.path).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from media_catalog.database import CatalogDatabase
from media_catalog.discovery.support import digest
from media_catalog.persistence.support import inserted_id

NOW = "2026-01-01T00:00:00Z"


LATER = "2026-06-01T00:00:00Z"


JAN = "2026-01-01T00:00:00Z"


JUN = "2026-06-01T00:00:00Z"


AUG = "2026-08-01T00:00:00Z"


def _catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.sqlite3"
    with CatalogDatabase(path):
        pass
    return path


def _platform_id(connection: sqlite3.Connection, key: str) -> int:
    return int(
        connection.execute(
            "SELECT platform_id FROM platforms WHERE platform_key = ?", (key,)
        ).fetchone()[0]
    )


def _seed_entity(
    connection: sqlite3.Connection, platform: str, native_id: str, primary: str, aliases: list[str]
) -> int:
    cursor = connection.execute(
        """INSERT INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version, availability,
                first_seen_at, last_seen_at)
           VALUES (?, ?, 'adapter-v1', 'available', ?, ?)""",
        (_platform_id(connection, platform), native_id, NOW, NOW),
    )
    entity_id = inserted_id(cursor)
    connection.execute(
        "INSERT INTO attribution_names (attribution_entity_id, name, name_kind, observed_at)"
        " VALUES (?, ?, 'primary', ?)",
        (entity_id, primary, NOW),
    )
    for alias in aliases:
        connection.execute(
            "INSERT INTO attribution_names (attribution_entity_id, name, name_kind, observed_at)"
            " VALUES (?, ?, 'alias', ?)",
            (entity_id, alias, NOW),
        )
    return entity_id


def _seed_identity(connection: sqlite3.Connection, members: list[int]) -> int:
    cursor = connection.execute("INSERT INTO identities (created_at) VALUES (?)", (NOW,))
    identity = inserted_id(cursor)
    for member in members:
        connection.execute(
            """INSERT INTO identity_attribution_entities
                   (identity_id, attribution_entity_id, added_at) VALUES (?, ?, ?)""",
            (identity, member, NOW),
        )
    return identity


def _seed_account(connection: sqlite3.Connection, platform: str, native_id: str) -> int:
    cursor = connection.execute(
        """INSERT INTO accounts (platform_id, native_account_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, platform), native_id, NOW, NOW),
    )
    return inserted_id(cursor)


def _seed_snapshot(
    connection: sqlite3.Connection,
    account_id: int,
    *,
    observed_at: str,
    handle: str | None = None,
    display_name: str | None = None,
    bio: str | None = None,
    website_url: str | None = None,
) -> int:
    cursor = connection.execute(
        """INSERT INTO account_snapshots
               (account_id, observed_at, handle, display_name, bio, website_url, snapshot_digest)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            account_id,
            observed_at,
            handle,
            display_name,
            bio,
            website_url,
            digest("snapshot", account_id, observed_at, handle),
        ),
    )
    return inserted_id(cursor)


def _seed_post(
    connection: sqlite3.Connection, platform: str, native_id: str, account_id: int
) -> int:
    cursor = connection.execute(
        """INSERT INTO posts (platform_id, native_post_id, first_seen_at, last_seen_at)
           VALUES (?, ?, ?, ?)""",
        (_platform_id(connection, platform), native_id, NOW, NOW),
    )
    post_id = inserted_id(cursor)
    connection.execute(
        "INSERT INTO post_participants (post_id, account_id, role, review_state)"
        " VALUES (?, ?, 'author', 'observed')",
        (post_id, account_id),
    )
    return post_id


def _seed_discovery_run(connection: sqlite3.Connection) -> int:
    cursor = connection.execute(
        """INSERT INTO discovery_runs
               (extractor_version, canonicalizer_version, recognizer_version, scoring_version,
                started_at, status, scanned_count, observed_count, recognized_count,
                unresolved_count, existing_count, failed_count)
           VALUES ('catalog-links-v1', 'url-canonicalizer-v2', 'platform-recognizers-v1',
                   'link-evidence-v2', ?, 'complete', 0, 0, 0, 0, 0, 0)""",
        (NOW,),
    )
    return inserted_id(cursor)


def _seed_link_observation(
    connection: sqlite3.Connection,
    run_id: int,
    *,
    source_context: str,
    original_url: str,
    observed_at: str = NOW,
    subject_attribution_id: int | None = None,
    subject_account_id: int | None = None,
) -> tuple[int, int]:
    """Seed one external link + one observation of it; returns
    (link_observation_id, external_link_id)."""
    cursor = connection.execute(
        """INSERT INTO external_links (canonical_url, canonicalization_version, resolution_state)
           VALUES (?, 'url-canonicalizer-v2', 'unresolved')""",
        (original_url,),
    )
    external_link_id = inserted_id(cursor)
    cursor = connection.execute(
        """INSERT INTO link_observations
               (external_link_id, discovery_run_id, subject_kind, subject_account_id,
                subject_attribution_id, source_context, original_url, observed_at,
                extractor_version, occurrence_digest)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'catalog-links-v1', ?)""",
        (
            external_link_id,
            run_id,
            "account" if subject_account_id is not None else "attribution",
            subject_account_id,
            subject_attribution_id,
            source_context,
            original_url,
            observed_at,
            f"obs-{external_link_id}-{source_context}",
        ),
    )
    return inserted_id(cursor), external_link_id


def _seed_handle_reference(
    connection: sqlite3.Connection,
    handle: str,
    *,
    resolved_account_id: int | None = None,
    identifier_kind: str = "handle",
) -> int:
    cursor = connection.execute(
        """INSERT INTO platform_references
               (platform_id, object_kind, identifier_kind, native_identifier,
                canonical_target_url, recognizer_name, recognizer_version, resolved_account_id)
           VALUES (?, 'account', ?, ?, ?, 'platform-recognizers-v1', 'x-ref-v1', ?)""",
        (
            _platform_id(connection, "x"),
            identifier_kind,
            handle,
            f"https://x.com/{handle}",
            resolved_account_id,
        ),
    )
    return inserted_id(cursor)


def _reference_observation(
    connection: sqlite3.Connection,
    run_id: int,
    reference_id: int,
    external_link_id: int,
    *,
    source_context: str,
    observed_at: str = NOW,
    subject_attribution_id: int | None = None,
) -> int:
    """Observation of an existing external link that a platform reference
    recognized — the directory-claim path (attribution url → reference)."""
    connection.execute(
        "INSERT OR IGNORE INTO external_link_references (external_link_id, platform_reference_id)"
        " VALUES (?, ?)",
        (external_link_id, reference_id),
    )
    cursor = connection.execute(
        """INSERT INTO link_observations
               (external_link_id, discovery_run_id, subject_kind, subject_attribution_id,
                source_context, original_url, observed_at, extractor_version, occurrence_digest)
           VALUES (?, ?, 'attribution', ?, ?, ?, ?, 'catalog-links-v1', ?)""",
        (
            external_link_id,
            run_id,
            subject_attribution_id,
            source_context,
            f"https://x.com/claim-{reference_id}",
            observed_at,
            f"obs-ref-{external_link_id}-{reference_id}-{observed_at}",
        ),
    )
    return inserted_id(cursor)


def _seed_candidate(
    connection: sqlite3.Connection,
    subject_id: int,
    *,
    target_account_id: int | None = None,
    target_reference_id: int | None = None,
    target_attribution_id: int | None = None,
    score: int = 70,
    state: str = "pending",
    evidence_observations: list[tuple[int, int]] | None = None,
) -> int:
    """One candidate row; evidence_observations is a list of
    (link_observation_id, external_link_id) the candidate's evidence rows
    attach to."""
    from media_catalog.discovery.support import digest

    key = digest(
        "attribution",
        subject_id,
        target_attribution_id or 0,
        target_account_id or 0,
        target_reference_id or 0,
    )
    cursor = connection.execute(
        """INSERT INTO attribution_match_candidates
               (candidate_key, subject_attribution_id, target_attribution_id,
                target_account_id, target_reference_id, relation_kind, current_state,
                score, score_version, evidence_generation, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, 'same_identity', ?, ?, 'calibrated-evidence-v3', 1, ?, ?)""",
        (
            key,
            subject_id,
            target_attribution_id,
            target_account_id,
            target_reference_id,
            state,
            score,
            NOW,
            NOW,
        ),
    )
    candidate_id = inserted_id(cursor)
    for observation_id, external_link_id in evidence_observations or []:
        evidence_digest = digest("official", candidate_id, observation_id)
        cursor = connection.execute(
            """INSERT INTO match_evidence
                   (evidence_digest, stance, evidence_kind, direction, strength, detector,
                    detector_version, link_observation_id, observed_at, explanation)
               VALUES (?, 'supports', 'official_link', 'subject_to_target', 'strong',
                       'link-discovery', 'catalog-links-v1', ?, ?, 'test evidence')""",
            (evidence_digest, observation_id, NOW),
        )
        evidence_id = inserted_id(cursor)
        connection.execute(
            "INSERT INTO attribution_candidate_evidence (attribution_candidate_id, evidence_id)"
            " VALUES (?, ?)",
            (candidate_id, evidence_id),
        )
        del external_link_id
    return candidate_id


def _seed_fetch_account_run(
    connection: sqlite3.Connection,
    handle: str,
    *,
    status: str,
    outcome: str | None,
    operation: str = "fetch_account",
) -> int:
    """One recorded X acquisition probe (remote_runs, x_enrichment origin)
    — the ledger the acquisition status reads.  ``operation`` selects the
    profile-lookup probe (fetch_account) or the oEmbed existence check
    (check_existence)."""
    cursor = connection.execute(
        """INSERT INTO remote_runs
               (platform_id, operation, target, adapter_version, schema_version,
                status, termination_outcome, origin_kind, origin_reference,
                started_at, finished_at,
                request_budget, page_budget, record_budget, time_budget_seconds)
           VALUES (?, ?, ?, 'fxtwitter-client-v1', 'fxtwitter-v2',
                   ?, ?, 'x_enrichment', ?, ?, ?,
                   1, 1, 1, 60)""",
        (
            _platform_id(connection, "x"),
            operation,
            handle,
            status,
            outcome,
            digest("x-enrichment-claim", handle.casefold()),
            NOW,
            NOW,
        ),
    )
    return inserted_id(cursor)


def _seed_claim(connection: sqlite3.Connection, url: str, entity_id: int = 1) -> None:
    connection.execute(
        """INSERT OR IGNORE INTO attribution_entities
               (platform_id, provider_attribution_id, adapter_version,
                availability, first_seen_at, last_seen_at)
           VALUES ((SELECT platform_id FROM platforms WHERE platform_key = 'e621'),
                   ?, 'adapter-v1', 'available', ?, ?)""",
        (f"e:{entity_id}", NOW, NOW),
    )
    # The URL references the catalog entity id (a fresh catalog assigns 1..N
    # in insertion order, so the requested ids are the real ones).
    connection.execute(
        "INSERT INTO attribution_urls (attribution_entity_id, url, observed_at) VALUES (?, ?, ?)",
        (entity_id, url, NOW),
    )


def _no_sleep(_seconds: float) -> None:
    return None
