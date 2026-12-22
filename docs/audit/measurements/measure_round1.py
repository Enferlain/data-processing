"""Audit round-1 live-catalog measurements (read-only).

Schema introspection, all-table row counts, and single-table distributions
whose columns are known from source. Analytical joins follow in round 2
once columns are confirmed.
"""

import sqlite3
import time

conn = sqlite3.connect("file:catalog-output/catalog.sqlite3?mode=ro", uri=True)
conn.row_factory = sqlite3.Row


def show(title, sql, cap=80):
    t0 = time.time()
    print(f"\n=== {title} ===")
    try:
        rows = conn.execute(sql).fetchall()
        for row in rows[:cap]:
            print("  " + " | ".join(f"{k}={v}" for k, v in dict(row).items()))
        if len(rows) > cap:
            print(f"  ... {len(rows) - cap} more rows")
        print(f"  [{len(rows)} rows, {time.time() - t0:.2f}s]")
    except Exception as error:
        print(f"  ERROR: {error}")


# ── 1. every table + row count ─────────────────────────────────────────────
tables = [
    r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
]
print(f"=== TABLE COUNTS ({len(tables)} tables) ===")
total = 0
for name in tables:
    try:
        count = conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        total += count
        print(f"  {name}: {count}")
    except Exception as error:
        print(f"  {name}: ERROR {error}")
print(f"  TOTAL ROWS: {total}")

# ── 2. schema introspection for join planning ─────────────────────────────
INTROSPECT = [
    "works",
    "work_representations",
    "media_occurrences",
    "assets",
    "asset_locations",
    "post_participants",
    "attribution_match_candidates",
    "account_match_candidates",
    "post_match_candidates",
    "attribution_candidate_decisions",
    "account_candidate_decisions",
    "decision_provenance",
    "match_evidence",
    "attribution_candidate_evidence",
    "remote_runs",
    "remote_requests",
    "adoption_items",
    "adoption_attempts",
    "discovery_index_hits",
    "discovery_artist_leads",
    "discovery_artist_lead_origins",
    "discovery_file_seeds",
    "discovery_runs",
    "candidate_lookup_runs",
    "remote_checkpoints",
    "attribution_tag_links",
    "attribution_urls",
    "platform_references",
    "external_links",
    "account_external_links",
    "relationships",
    "crosscheck_batches",
    "crosscheck_items",
    "posts",
    "accounts",
    "account_snapshots",
    "attribution_entities",
    "identities",
    "identity_accounts",
    "identity_attribution_entities",
    "attribution_identity_conflicts",
    "media_acquisition_plans",
    "media_acquisition_runs",
    "media_acquisition_run_items",
    "library_expansion_plans",
    "library_expansion_posts",
    "pool_observations",
    "post_pool_observations",
    "tag_observations",
    "tag_alias_observations",
    "post_commentary_observations",
    "post_note_observations",
    "series_observations",
    "tombstones",
    "raw_observations",
]
for name in INTROSPECT:
    if name in tables:
        cols = conn.execute(f"PRAGMA table_info({name})").fetchall()
        print(f"\n=== SCHEMA {name} ===")
        print("  " + ", ".join(f"{c['name']}:{c['type']}" for c in cols))

# ── 3. platform inventory ──────────────────────────────────────────────────
print("\n=== PLATFORMS ===")
for row in conn.execute("SELECT platform_id, platform_key FROM platforms ORDER BY platform_id"):
    print(f"  {row['platform_id']}: {row['platform_key']}")

# ── 4. single-table distributions (known columns) ───────────────────────────
show(
    "occurrences by availability",
    "SELECT availability, count(*) AS n FROM media_occurrences GROUP BY availability ORDER BY n DESC",
)
show(
    "candidates by state x relation",
    "SELECT current_state, relation_kind, count(*) AS n FROM attribution_match_candidates"
    " GROUP BY current_state, relation_kind ORDER BY n DESC",
)
show(
    "account candidates by state",
    "SELECT current_state, count(*) AS n FROM account_match_candidates GROUP BY current_state",
)
show(
    "post candidates by state",
    "SELECT current_state, count(*) AS n FROM post_match_candidates GROUP BY current_state",
)
show(
    "evidence by kind",
    "SELECT evidence_kind, count(*) AS n FROM match_evidence GROUP BY evidence_kind ORDER BY n DESC",
)
show(
    "evidence by detector",
    "SELECT detector, detector_version, count(*) AS n FROM match_evidence"
    " GROUP BY detector, detector_version ORDER BY n DESC",
)
show(
    "decision provenance by author",
    "SELECT decision_author, count(*) AS n FROM decision_provenance GROUP BY decision_author",
)
show(
    "decision provenance by rule",
    "SELECT rule_id, count(*) AS n FROM decision_provenance GROUP BY rule_id ORDER BY n DESC",
)
show(
    "remote runs by operation",
    "SELECT operation, count(*) AS n FROM remote_runs GROUP BY operation ORDER BY n DESC",
)
show(
    "remote runs by status",
    "SELECT status, count(*) AS n FROM remote_runs GROUP BY status ORDER BY n DESC",
)
show(
    "remote runs by origin",
    "SELECT origin_kind, count(*) AS n FROM remote_runs GROUP BY origin_kind ORDER BY n DESC",
)
show(
    "remote runs by termination",
    "SELECT termination_outcome, budget_boundary, count(*) AS n FROM remote_runs"
    " GROUP BY termination_outcome, budget_boundary ORDER BY n DESC",
)
show(
    "assets by storage kind",
    "SELECT storage_kind, count(*) AS n FROM assets GROUP BY storage_kind",
)
show(
    "assets hash presence",
    "SELECT count(*) AS total,"
    " sum(CASE WHEN verified_sha256 IS NOT NULL THEN 1 ELSE 0 END) AS with_sha,"
    " sum(CASE WHEN verified_md5 IS NOT NULL THEN 1 ELSE 0 END) AS with_md5,"
    " sum(CASE WHEN phash IS NOT NULL THEN 1 ELSE 0 END) AS with_phash"
    " FROM assets",
)
show(
    "asset byte-size buckets",
    "SELECT CASE WHEN byte_size < 1048576 THEN '<1MB' WHEN byte_size < 10485760 THEN '1-10MB'"
    " WHEN byte_size < 52428800 THEN '10-50MB' ELSE '>=50MB' END AS bucket, count(*) AS n"
    " FROM assets GROUP BY bucket",
)
show(
    "external links by resolution state",
    "SELECT resolution_state, count(*) AS n FROM external_links GROUP BY resolution_state",
)
show(
    "platform references by kind",
    "SELECT object_kind, identifier_kind, count(*) AS n FROM platform_references"
    " GROUP BY object_kind, identifier_kind ORDER BY n DESC",
)
show(
    "references resolved vs not",
    "SELECT object_kind,"
    " sum(CASE WHEN resolved_account_id IS NOT NULL OR resolved_post_id IS NOT NULL THEN 1 ELSE 0 END) AS resolved,"
    " count(*) AS total FROM platform_references GROUP BY object_kind",
)
show(
    "relationships rows (all)",
    "SELECT * FROM relationships",
    cap=5,
)
show(
    "attribution names by kind",
    "SELECT name_kind, count(*) AS n FROM attribution_names GROUP BY name_kind",
)
show(
    "identities membership shape",
    "SELECT count(*) AS identities,"
    " sum(CASE WHEN has_account AND has_entity THEN 1 ELSE 0 END) AS both_kinds,"
    " sum(CASE WHEN has_account AND NOT has_entity THEN 1 ELSE 0 END) AS accounts_only,"
    " sum(CASE WHEN has_entity AND NOT has_account THEN 1 ELSE 0 END) AS entities_only"
    " FROM (SELECT i.identity_id,"
    " (SELECT count(*) FROM identity_accounts a WHERE a.identity_id = i.identity_id) > 0 AS has_account,"
    " (SELECT count(*) FROM identity_attribution_entities e WHERE e.identity_id = i.identity_id) > 0 AS has_entity"
    " FROM identities i)",
)
show(
    "discovery runs summary",
    "SELECT count(*) AS runs, sum(scanned_count) AS scanned, sum(observed_count) AS observed,"
    " sum(recognized_count) AS recognized, sum(unresolved_count) AS unresolved,"
    " sum(failed_count) AS failed, min(started_at) AS first, max(started_at) AS last"
    " FROM discovery_runs",
)
show(
    "lookup runs by status",
    "SELECT status, count(*) AS n FROM candidate_lookup_runs GROUP BY status",
)
show(
    "participants by role",
    "SELECT role, review_state, count(*) AS n FROM post_participants"
    " GROUP BY role, review_state ORDER BY n DESC",
)
show(
    "raw observations by operation",
    "SELECT operation, count(*) AS n FROM raw_observations GROUP BY operation ORDER BY n DESC",
)

print("\nROUND 1 COMPLETE")
