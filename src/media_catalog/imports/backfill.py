"""Recover X account identity observations from retained raw payloads.

The artist-identity audit (a24) measured the live catalog's X account
snapshots at zero handles: the x-likes importer read only the legacy
database's optional structured columns (empty in the live database), while
the author objects survive in the retained raws.  This backfill walks the
retained X raws in observation order and recovers each author's profile
states into ``account_snapshots`` as temporal observations at each payload's
original observation time.

Semantics (change ``backfill-x-handle-history``, design D1/D2):

- the numeric author id is the account's only stable anchor; handle and
  profile URLs are mutable labels recorded as observed;
- a snapshot already bound to the raw with equal content is adopted
  (recorded); the importer's own all-NULL extraction bound to the raw is
  repaired in place; repeated identical recovered states are sampled (no
  new row); populated rows that disagree with the extraction are skipped
  divergent — never rewritten;
- snapshot upserts pass ``canonical_url=None`` so replayed history cannot
  fight the account upsert's recency gate;
- a final NULL-only fill populates ``accounts.canonical_url`` from the
  account's latest profile-bearing or handle-bearing snapshot.

The walk is idempotent: a second run re-derives the same state sequence and
every observation resolves to recorded, repaired-no-op, or sampled.
"""

from __future__ import annotations

from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.imports.x_author import extract_x_author
from media_catalog.persistence.catalog import account_snapshot_digest
from media_catalog.persistence.support import caller_connection, platform_id
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import AccountRecord

_OBSERVATION_SQL = """
    SELECT o.raw_observation_id, o.source_schema, o.object_kind,
           o.observed_at, p.payload
      FROM raw_observations o
      JOIN raw_payloads p ON p.raw_payload_id = o.raw_payload_id
     WHERE o.source_schema IN ('x-likes-db', 'xarchive')
       AND o.object_kind IN ('account', 'post')
     ORDER BY o.observed_at, o.raw_observation_id
"""
_PROFILE_COLUMNS = (
    "handle",
    "display_name",
    "bio",
    "location",
    "website_url",
    "profile_url",
    "avatar_url",
    "banner_url",
    "followers",
    "following",
    "verified",
    "verification_type",
)

_CANONICAL_FILL_SQL = """
    UPDATE accounts
       SET canonical_url = COALESCE(
           (SELECT s.profile_url FROM account_snapshots s
             WHERE s.account_id = accounts.account_id AND s.profile_url IS NOT NULL
             ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1),
           'https://x.com/' || (SELECT s.handle FROM account_snapshots s
             WHERE s.account_id = accounts.account_id AND s.handle IS NOT NULL
             ORDER BY s.observed_at DESC, s.account_snapshot_id DESC LIMIT 1))
     WHERE accounts.platform_id = :x_platform
       AND accounts.canonical_url IS NULL
       AND EXISTS (SELECT 1 FROM account_snapshots s
                    WHERE s.account_id = accounts.account_id
                      AND (s.profile_url IS NOT NULL OR s.handle IS NOT NULL))
"""

_CANONICAL_CANDIDATES_SQL = """
    SELECT COUNT(*) FROM accounts a
     WHERE a.platform_id = :x_platform AND a.canonical_url IS NULL
       AND EXISTS (SELECT 1 FROM account_snapshots s
                    WHERE s.account_id = a.account_id
                      AND (s.profile_url IS NOT NULL OR s.handle IS NOT NULL))
"""


def backfill_x_account_profiles(
    database: CatalogDatabase, *, dry_run: bool = False
) -> dict[str, int | bool]:
    """Walk retained X raws into account snapshots; report what happened.

    One atomic transaction: the walk either lands every recovered
    observation and canonical fill together or changes nothing (the same
    all-or-nothing contract as an import run).  ``dry_run`` reads only.
    """
    if dry_run:
        return _walk(database, dry_run=True)
    with database.transaction():
        return _walk(database, dry_run=False)


def _walk(database: CatalogDatabase, *, dry_run: bool) -> dict[str, int | bool]:
    connection = caller_connection(database)
    writer = CatalogWriter(database)

    observations: dict[str, list[tuple[str, int, dict[str, Any]]]] = {}
    counts: dict[str, int | bool] = {
        "raws_scanned": 0,
        "raws_unextracted": 0,
        "authors_observed": 0,
        "snapshots_inserted": 0,
        "snapshots_repaired": 0,
        "snapshots_recorded": 0,
        "snapshots_sampled": 0,
        "snapshots_divergent": 0,
        "canonical_urls_filled": 0,
        "dry_run": dry_run,
    }
    for row in connection.execute(_OBSERVATION_SQL):
        counts["raws_scanned"] = int(counts["raws_scanned"]) + 1
        author_id, fields = extract_x_author(
            row["payload"], str(row["source_schema"]), str(row["object_kind"])
        )
        if author_id is None or fields is None:
            counts["raws_unextracted"] = int(counts["raws_unextracted"]) + 1
            continue
        observations.setdefault(author_id, []).append(
            (str(row["observed_at"]), int(row["raw_observation_id"]), fields)
        )
    counts["authors_observed"] = len(observations)

    x_platform = platform_id(connection, "x")

    for author_id in sorted(observations):
        account_row = connection.execute(
            """SELECT account_id FROM accounts
                WHERE platform_id = ? AND native_account_id = ?""",
            (x_platform, author_id),
        ).fetchone()
        account_id = int(account_row[0]) if account_row is not None else None
        last_digest: str | None = None
        for observed_at, raw_id, fields in observations[author_id]:
            record = AccountRecord("x", author_id, observed_at, **fields)
            digest = account_snapshot_digest(record)
            bound = (
                connection.execute(
                    """SELECT account_snapshot_id, snapshot_digest
                         FROM account_snapshots
                        WHERE raw_observation_id = ? AND account_id = ?""",
                    (raw_id, account_id),
                ).fetchall()
                if account_id is not None
                else []
            )
            if bound:
                if any(row["snapshot_digest"] == digest for row in bound):
                    counts["snapshots_recorded"] = int(counts["snapshots_recorded"]) + 1
                    last_digest = digest
                    continue
                if len(bound) == 1 and _profile_fields_empty(
                    connection, int(bound[0]["account_snapshot_id"])
                ):
                    if not dry_run:
                        _repair_snapshot(
                            connection, int(bound[0]["account_snapshot_id"]), record, digest
                        )
                    counts["snapshots_repaired"] = int(counts["snapshots_repaired"]) + 1
                    last_digest = digest
                    continue
                counts["snapshots_divergent"] = int(counts["snapshots_divergent"]) + 1
                last_digest = digest
                continue
            if digest == last_digest:
                counts["snapshots_sampled"] = int(counts["snapshots_sampled"]) + 1
                continue
            if not dry_run:
                writer.upsert_account(record, raw_observation_id=raw_id)
            counts["snapshots_inserted"] = int(counts["snapshots_inserted"]) + 1
            last_digest = digest

    if dry_run:
        counts["canonical_urls_filled"] = int(
            connection.execute(_CANONICAL_CANDIDATES_SQL, {"x_platform": x_platform}).fetchone()[0]
        )
    else:
        counts["canonical_urls_filled"] = int(
            connection.execute(_CANONICAL_FILL_SQL, {"x_platform": x_platform}).rowcount
        )
    return counts


def _profile_fields_empty(connection: Any, snapshot_id: int) -> bool:
    row = connection.execute(
        f"""SELECT {", ".join(_PROFILE_COLUMNS)}
              FROM account_snapshots WHERE account_snapshot_id = ?""",
        (snapshot_id,),
    ).fetchone()
    return all(row[column] is None for column in _PROFILE_COLUMNS)


def _repair_snapshot(connection: Any, snapshot_id: int, record: AccountRecord, digest: str) -> None:
    """Fill the importer's own all-NULL extraction for one raw, in place."""
    connection.execute(
        f"""UPDATE account_snapshots
               SET {", ".join(f"{column} = ?" for column in _PROFILE_COLUMNS)},
                   snapshot_digest = ?
             WHERE account_snapshot_id = ?""",
        (
            record.handle,
            record.display_name,
            record.bio,
            record.location,
            record.website_url,
            record.profile_url,
            record.avatar_url,
            record.banner_url,
            record.followers,
            record.following,
            record.verified,
            record.verification_type,
            digest,
            snapshot_id,
        ),
    )
