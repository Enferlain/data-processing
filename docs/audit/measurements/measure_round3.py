"""Audit round-3 live-catalog measurements (read-only): the LiveBaseline
agent's requested queries not already covered by rounds 1-2.
"""

import sqlite3
import time

conn = sqlite3.connect("file:catalog-output/catalog.sqlite3?mode=ro", uri=True)
conn.row_factory = sqlite3.Row


def show(title, sql, cap=40):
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


# Q1 — platform-less raw observations
show(
    "Q1 raw_observations without platform linkage",
    "SELECT object_kind, media_type, count(*) AS n FROM raw_observations"
    " WHERE platform_id IS NULL OR platform_id NOT IN (SELECT platform_id FROM platforms)"
    " GROUP BY object_kind, media_type",
)
# Q2 — payload-less observations
show(
    "Q2 raw observations with NULL payload",
    "SELECT count(*) AS n FROM raw_observations WHERE raw_payload_id IS NULL",
)
# Q3 — asset location bytes
show(
    "Q3 asset locations by kind + bytes",
    "SELECT location_kind, count(*) AS n, sum(byte_size) AS total_bytes FROM asset_locations GROUP BY location_kind",
)
# Q4 — attribution url kinds
show(
    "Q4 attribution_urls by url_kind",
    "SELECT url_kind, count(*) AS n FROM attribution_urls GROUP BY url_kind",
)
# Q5 — attribution snapshots vs primary names
show(
    "Q5 entities with both snapshot and primary name",
    "SELECT count(*) AS with_both FROM attribution_snapshots s WHERE EXISTS"
    " (SELECT 1 FROM attribution_names n WHERE n.attribution_entity_id = s.attribution_entity_id"
    " AND n.name_kind = 'primary')",
)
show(
    "Q5b entities with snapshot but no primary name",
    "SELECT count(*) AS snapshot_without_primary FROM attribution_snapshots s WHERE NOT EXISTS"
    " (SELECT 1 FROM attribution_names n WHERE n.attribution_entity_id = s.attribution_entity_id"
    " AND n.name_kind = 'primary')",
)
# Q6 — post candidates state x relation
show(
    "Q6 post candidates by state x relation",
    "SELECT current_state, relation_kind, count(*) AS n FROM post_match_candidates"
    " GROUP BY current_state, relation_kind ORDER BY n DESC",
)
# Q7 — pair label verdicts
show(
    "Q7 pair_labels by verdict",
    "SELECT verdict, count(*) AS n FROM pair_labels GROUP BY verdict ORDER BY n DESC",
)
show(
    "Q7b pair_labels auto vs manual",
    "SELECT sum(CASE WHEN relation_note LIKE 'auto:%' THEN 1 ELSE 0 END) AS auto_rows,"
    " sum(CASE WHEN relation_note NOT LIKE 'auto:%' OR relation_note IS NULL THEN 1 ELSE 0 END) AS other"
    " FROM pair_labels",
)
# Q8 — post relations types
show(
    "Q8 post_relations by relation_type",
    "SELECT relation_type, count(*) AS n FROM post_relations GROUP BY relation_type ORDER BY n DESC",
)
# Q9 — post external references kinds
show(
    "Q9 post_external_references by reference_kind",
    "SELECT reference_kind, count(*) AS n FROM post_external_references"
    " GROUP BY reference_kind ORDER BY n DESC",
)
# Q10 — discovery runs per-run
show(
    "Q10 discovery runs detail",
    "SELECT discovery_run_id, status, scanned_count, observed_count, recognized_count,"
    " unresolved_count, existing_count, failed_count, started_at FROM discovery_runs"
    " ORDER BY discovery_run_id",
    cap=20,
)
# Q13 — lead promotions
show(
    "Q13 lead promotions by status x reason",
    "SELECT status, reason, count(*) AS n FROM discovery_lead_promotions GROUP BY status, reason",
)
# Q14 — index hits + leads by provider
show("Q14 index hits (all 14)", "SELECT * FROM discovery_index_hits", cap=20)
show(
    "Q14b artist leads by provider",
    "SELECT provider, count(*) AS n, sum(is_active) AS active FROM discovery_artist_leads"
    " GROUP BY provider",
)
# Q15 — search registrations + config
show("Q15 search index registrations", "SELECT * FROM search_index_registrations")
show("Q15b post_search_config", "SELECT * FROM post_search_config")
# Q19 — lookup runs status x termination
show(
    "Q19 lookup runs by status x termination",
    "SELECT status, termination_outcome, count(*) AS n FROM candidate_lookup_runs"
    " GROUP BY status, termination_outcome ORDER BY n DESC",
)
# Q20 — checkpoints by operation
show(
    "Q20 checkpoints by operation",
    "SELECT operation, count(*) AS n FROM remote_checkpoints GROUP BY operation",
)
show(
    "Q20b timeline checkpoints by adapter",
    "SELECT continuation_adapter, continuation_version, count(*) AS n FROM remote_checkpoints"
    " WHERE operation = 'list_account_posts' GROUP BY continuation_adapter, continuation_version",
)
# Q21 — verifications schema + breakdown
show(
    "Q21 verifications schema",
    "SELECT name, type FROM pragma_table_info('media_acquisition_verifications')",
)
show(
    "Q21b verifications by claim x result",
    "SELECT claim_kind, comparison_result, count(*) AS n FROM media_acquisition_verifications"
    " GROUP BY claim_kind, comparison_result",
)
# Q22 — occurrence_assets breakdown
show(
    "Q22 occurrence_asset links",
    "SELECT count(DISTINCT media_occurrence_id) AS distinct_occ, count(DISTINCT asset_id) AS distinct_assets,"
    " count(*) AS link_rows FROM occurrence_assets",
)
show(
    "Q22b occurrence_assets by relationship x source",
    "SELECT relationship, verification_source, count(*) AS n FROM occurrence_assets"
    " GROUP BY relationship, verification_source",
)
# Q23 — per-post coverage classes by platform
show(
    "Q23 per-platform post coverage classes",
    """SELECT pl.platform_key,
              count(*) AS posts,
              sum(CASE WHEN o.any_occ = 0 THEN 1 ELSE 0 END) AS listed_without_occurrence,
              sum(CASE WHEN o.any_occ > 0 AND o.verified_occ = 0 THEN 1 ELSE 0 END) AS metadata_only,
              sum(CASE WHEN o.verified_occ > 0 THEN 1 ELSE 0 END) AS file_verified
         FROM posts po
         JOIN platforms pl ON pl.platform_id = po.platform_id
         LEFT JOIN (SELECT mo.post_id,
                           count(*) AS any_occ,
                           sum(EXISTS (SELECT 1 FROM occurrence_assets oa
                                        JOIN assets a ON a.asset_id = oa.asset_id
                                       WHERE oa.media_occurrence_id = mo.media_occurrence_id
                                         AND a.verified_md5 IS NOT NULL)) AS verified_occ
                      FROM media_occurrences mo GROUP BY mo.post_id) o ON o.post_id = po.post_id
        GROUP BY pl.platform_key ORDER BY posts DESC""",
)
# Q24 — byte-identical cross-platform md5s (corpus claim: 5)
show(
    "Q24 verified md5s spanning >=2 platforms",
    """SELECT count(*) AS cross_platform_md5s FROM (
           SELECT a.verified_md5
             FROM occurrence_assets oa
             JOIN assets a ON a.asset_id = oa.asset_id
             JOIN media_occurrences mo ON mo.media_occurrence_id = oa.media_occurrence_id
             JOIN posts p ON p.post_id = mo.post_id
            WHERE a.verified_md5 IS NOT NULL
            GROUP BY a.verified_md5
           HAVING count(DISTINCT p.platform_id) >= 2)""",
)
show(
    "Q24b the copies listed",
    """SELECT a.verified_md5, count(DISTINCT p.platform_id) AS platforms,
              group_concat(DISTINCT pl.platform_key) AS plats,
              count(DISTINCT p.post_id) AS posts
         FROM occurrence_assets oa
         JOIN assets a ON a.asset_id = oa.asset_id
         JOIN media_occurrences mo ON mo.media_occurrence_id = oa.media_occurrence_id
         JOIN posts p ON p.post_id = mo.post_id
         JOIN platforms pl ON pl.platform_id = p.platform_id
        WHERE a.verified_md5 IS NOT NULL
        GROUP BY a.verified_md5
       HAVING count(DISTINCT p.platform_id) >= 2""",
)
# Q25 — multi-asset verified posts
show(
    "Q25 verified posts with >1 distinct asset (multi-page)",
    """SELECT count(*) AS multi_asset_posts FROM (
           SELECT mo.post_id
             FROM occurrence_assets oa
             JOIN assets a ON a.asset_id = oa.asset_id
             JOIN media_occurrences mo ON mo.media_occurrence_id = oa.media_occurrence_id
            WHERE a.verified_md5 IS NOT NULL
            GROUP BY mo.post_id
           HAVING count(DISTINCT oa.asset_id) > 1)""",
)
# Q28 — accounts without snapshots
show(
    "Q28 accounts without snapshots by platform",
    "SELECT pl.platform_key, count(*) AS n FROM accounts a JOIN platforms pl USING(platform_id)"
    " WHERE NOT EXISTS (SELECT 1 FROM account_snapshots s WHERE s.account_id = a.account_id)"
    " GROUP BY pl.platform_key ORDER BY n DESC",
)
# Q29 — entities without names
show(
    "Q29 attribution entities without names by platform",
    "SELECT pl.platform_key, count(*) AS n FROM attribution_entities ae JOIN platforms pl USING(platform_id)"
    " WHERE NOT EXISTS (SELECT 1 FROM attribution_names n"
    " WHERE n.attribution_entity_id = ae.attribution_entity_id)"
    " GROUP BY pl.platform_key ORDER BY n DESC",
)
# Q30 — pixiv detail batch
show(
    "Q30 library expansion posts details_required",
    "SELECT details_required, count(*) AS n FROM library_expansion_posts GROUP BY details_required",
)
show(
    "Q30b pixiv remote runs by operation x status",
    "SELECT r.operation, r.status, count(*) AS n FROM remote_runs r JOIN platforms p USING(platform_id)"
    " WHERE p.platform_key = 'pixiv' GROUP BY r.operation, r.status ORDER BY n DESC",
)
# Q33 — participants by platform x role (roles check)
show(
    "Q33 participants by platform x role",
    "SELECT pl.platform_key, pp.role, count(*) AS n FROM post_participants pp"
    " JOIN posts po USING(post_id) JOIN platforms pl ON pl.platform_id = po.platform_id"
    " GROUP BY pl.platform_key, pp.role ORDER BY n DESC",
    cap=25,
)
# Q34 — relationship evidence + decisions
show("Q34 relationship_evidence (all)", "SELECT * FROM relationship_evidence")
show("Q34b relationship_review_decisions (all)", "SELECT * FROM relationship_review_decisions")
# extra: identity labels sample + confirmed identities with accounts
show(
    "identities with label set",
    "SELECT sum(CASE WHEN label IS NOT NULL AND label != '' THEN 1 ELSE 0 END) AS labeled, count(*) AS total"
    " FROM identities",
)
show(
    "pair_labels provenance: decided_by distribution",
    "SELECT * FROM pair_labels LIMIT 3",
)

print("\nROUND 3 COMPLETE")
