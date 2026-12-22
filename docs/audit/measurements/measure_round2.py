"""Audit round-2 live-catalog measurements (read-only): per-platform joins,
verified coverage, ledgers, and the anomalies round 1 surfaced.
"""

import sqlite3
import time

conn = sqlite3.connect("file:catalog-output/catalog.sqlite3?mode=ro", uri=True)
conn.row_factory = sqlite3.Row


def show(title, sql, cap=60):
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


# ── per-platform population ────────────────────────────────────────────────
show(
    "population by platform",
    """SELECT p.platform_key,
              (SELECT count(*) FROM accounts a WHERE a.platform_id = p.platform_id) AS accounts,
              (SELECT count(*) FROM account_snapshots s JOIN accounts a USING(account_id)
                 WHERE a.platform_id = p.platform_id) AS snapshots,
              (SELECT count(*) FROM posts po WHERE po.platform_id = p.platform_id) AS posts,
              (SELECT count(*) FROM media_occurrences o JOIN posts po USING(post_id)
                 WHERE po.platform_id = p.platform_id) AS occurrences,
              (SELECT count(*) FROM raw_observations r WHERE r.platform_id = p.platform_id) AS raw_obs,
              (SELECT count(*) FROM remote_runs rr WHERE rr.platform_id = p.platform_id) AS remote_runs
         FROM platforms p ORDER BY posts DESC""",
)

# ── verified coverage (the key denominators) ───────────────────────────────
show(
    "file-verified coverage by platform",
    """SELECT p.platform_key,
              count(DISTINCT o.media_occurrence_id) AS verified_occurrences,
              count(DISTINCT po.post_id) AS posts_with_verified_bytes,
              count(DISTINCT a.verified_sha256) AS distinct_hashes
         FROM occurrence_assets oa
         JOIN assets a USING(asset_id)
         JOIN media_occurrences o USING(media_occurrence_id)
         JOIN posts po USING(post_id)
         JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key ORDER BY verified_occurrences DESC""",
)
show(
    "posts: with occurrences / without / with verified bytes",
    """SELECT count(*) AS posts_total,
              (SELECT count(DISTINCT post_id) FROM media_occurrences) AS posts_with_occ,
              (SELECT count(DISTINCT po.post_id) FROM posts po
                 JOIN media_occurrences o USING(post_id)
                 JOIN occurrence_assets oa USING(media_occurrence_id)) AS posts_verified
         FROM posts""",
)
show(
    "byte-identical hashes across platforms",
    """SELECT a.verified_sha256, count(DISTINCT p.platform_key) AS platforms,
              count(DISTINCT o.media_occurrence_id) AS occurrences
         FROM assets a
         JOIN occurrence_assets oa USING(asset_id)
         JOIN media_occurrences o USING(media_occurrence_id)
         JOIN posts po USING(post_id)
         JOIN platforms p USING(platform_id)
        GROUP BY a.verified_sha256
       HAVING count(DISTINCT p.platform_key) > 1
        ORDER BY platforms DESC, occurrences DESC""",
)

# ── occurrence field completeness by platform ─────────────────────────────
show(
    "occurrence field completeness by platform",
    """SELECT p.platform_key, count(*) AS n,
              sum(CASE WHEN o.remote_url IS NULL THEN 1 ELSE 0 END) AS no_remote_url,
              sum(CASE WHEN o.mime_type IS NULL THEN 1 ELSE 0 END) AS no_mime,
              sum(CASE WHEN o.width IS NULL OR o.height IS NULL THEN 1 ELSE 0 END) AS no_dims,
              sum(CASE WHEN o.declared_md5 IS NULL THEN 1 ELSE 0 END) AS no_declared_md5,
              sum(CASE WHEN o.declared_sha256 IS NULL THEN 1 ELSE 0 END) AS no_declared_sha,
              sum(CASE WHEN o.duration_ms IS NULL THEN 1 ELSE 0 END) AS no_duration
         FROM media_occurrences o
         JOIN posts po USING(post_id)
         JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key ORDER BY n DESC""",
)

# ── participants and attribution per platform ──────────────────────────────
show(
    "participants by platform x role",
    """SELECT p.platform_key, pp.role, count(*) AS n
         FROM post_participants pp
         JOIN posts po USING(post_id)
         JOIN platforms p ON p.platform_id = po.platform_id
        GROUP BY p.platform_key, pp.role ORDER BY n DESC""",
    cap=25,
)
show(
    "posts without participants by platform",
    """SELECT p.platform_key, count(*) AS posts_without_participants
         FROM posts po JOIN platforms p USING(platform_id)
        WHERE NOT EXISTS (SELECT 1 FROM post_participants pp WHERE pp.post_id = po.post_id)
        GROUP BY p.platform_key ORDER BY posts_without_participants DESC""",
)
show(
    "attribution entities by platform",
    """SELECT p.platform_key, count(*) AS entities
         FROM attribution_entities e JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key ORDER BY entities DESC""",
)
show(
    "tag links by platform",
    """SELECT p.platform_key, count(*) AS tag_links
         FROM attribution_tag_links t
         JOIN attribution_entities e USING(attribution_entity_id)
         JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key ORDER BY tag_links DESC""",
)

# ── raw observations ──────────────────────────────────────────────────────
show(
    "raw observations by object_kind x platform",
    """SELECT p.platform_key, r.object_kind, count(*) AS n
         FROM raw_observations r JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key, r.object_kind ORDER BY n DESC""",
    cap=25,
)
show(
    "raw observation statuses",
    "SELECT status, count(*) AS n FROM raw_observations GROUP BY status",
)
show(
    "raw payloads vs observations",
    "SELECT count(DISTINCT raw_payload_id) AS distinct_payloads, count(*) AS observations"
    " FROM raw_observations",
)

# ── decisions and provenance ───────────────────────────────────────────────
show(
    "decision provenance by ledger x author",
    "SELECT ledger, decision_author, count(*) AS n FROM decision_provenance"
    " GROUP BY ledger, decision_author",
)
show(
    "attribution decisions vs provenance",
    """SELECT count(*) AS decision_rows,
              sum(CASE WHEN EXISTS (SELECT 1 FROM decision_provenance dp
                     WHERE dp.ledger = 'attribution' AND dp.decision_id = ad.attribution_decision_id)
                   THEN 1 ELSE 0 END) AS with_provenance
         FROM attribution_candidate_decisions ad""",
)
show(
    "pair label decisions sample",
    "SELECT * FROM pair_label_decisions ORDER BY pair_label_decision_id DESC LIMIT 3",
)
show(
    "identity labels sample",
    "SELECT identity_id, label FROM identities ORDER BY identity_id DESC LIMIT 8",
)
show(
    "confirmed attribution candidates vs identity membership",
    """SELECT count(*) AS confirmed_candidates,
              sum(CASE WHEN EXISTS (SELECT 1 FROM identity_attribution_entities m
                     WHERE m.attribution_candidate_id = c.attribution_candidate_id) THEN 1 ELSE 0 END)
                   AS in_identity
         FROM attribution_match_candidates c WHERE c.current_state = 'confirmed'""",
)
show(
    "account candidates: pending with evidence",
    """SELECT count(*) AS pending,
              sum(CASE WHEN EXISTS (SELECT 1 FROM account_candidate_evidence e
                     WHERE e.account_candidate_id = c.account_candidate_id) THEN 1 ELSE 0 END) AS with_evidence
         FROM account_match_candidates c WHERE c.current_state = 'pending'""",
)

# ── crosscheck / lookup ────────────────────────────────────────────────────
show(
    "crosscheck items by provider x strategy x state",
    """SELECT provider, strategy, state, count(*) AS n
         FROM crosscheck_items GROUP BY provider, strategy, state ORDER BY n DESC""",
    cap=30,
)
show(
    "crosscheck batches",
    "SELECT crosscheck_batch_id, corpus, providers, stopped_reason, started_at, stopped_at"
    " FROM crosscheck_batches ORDER BY crosscheck_batch_id",
)
show(
    "lookup runs by strategy",
    """SELECT p.platform_key, l.strategy, count(*) AS n, sum(l.result_count) AS results
         FROM candidate_lookup_runs l JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key, l.strategy ORDER BY n DESC""",
    cap=25,
)
show(
    "stale running lookup runs",
    "SELECT candidate_lookup_run_id, platform_id, strategy, started_at FROM candidate_lookup_runs"
    " WHERE status = 'running'",
)

# ── acquisition ledgers ────────────────────────────────────────────────────
show(
    "acquisition runs by status x outcome",
    "SELECT status, termination_outcome, count(*) AS n, sum(received_bytes) AS bytes"
    " FROM media_acquisition_runs GROUP BY status, termination_outcome ORDER BY n DESC",
)
show(
    "acquisition attempts by outcome",
    show(
        "acquisition verifications shape",
        "SELECT * FROM media_acquisition_verifications LIMIT 3",
    )
    if False
    else "SELECT * FROM media_acquisition_verifications LIMIT 3",
)
show(
    "run items by state x outcome",
    "SELECT state, outcome, retryable, count(*) AS n FROM media_acquisition_run_items"
    " GROUP BY state, outcome, retryable ORDER BY n DESC",
)
show(
    "library expansion plans",
    """SELECT l.library_expansion_plan_id, p.platform_key, l.target_kind, l.estimate_state,
              l.estimate_count, l.authority_mode, l.created_at
         FROM library_expansion_plans l JOIN platforms p USING(platform_id)
        ORDER BY l.library_expansion_plan_id""",
)
show(
    "expansion posts by provider",
    """SELECT p.platform_key, count(*) AS posts
         FROM library_expansion_posts le
         JOIN posts po USING(post_id) JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key""",
)

# ── search / index state ───────────────────────────────────────────────────
show(
    "search index registrations",
    "SELECT * FROM search_index_registrations",
)
show(
    "index hits detail",
    "SELECT provider, count(*) AS n FROM discovery_index_hits GROUP BY provider",
)
show(
    "tags per post stats",
    "SELECT count(*) AS post_tag_rows, count(DISTINCT post_id) AS posts_with_tags FROM post_tags",
)
show(
    "tag observations (metadata) sample",
    "SELECT * FROM tag_observations LIMIT 3",
)
show(
    "post_relations sample",
    "SELECT * FROM post_relations LIMIT 5",
)
show(
    "post flag observations by platform",
    """SELECT p.platform_key, count(*) AS n
         FROM post_flag_observations f JOIN posts po USING(post_id) JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key ORDER BY n DESC""",
)

# ── discovery file seeds (what are the 24k?) ───────────────────────────────
show(
    "file seeds by source_path pattern",
    """SELECT substr(source_path, 1, 40) AS path_prefix, count(*) AS n
         FROM discovery_file_seeds GROUP BY path_prefix ORDER BY n DESC""",
    cap=15,
)
show(
    "file seeds with sha vs md5",
    "SELECT sum(CASE WHEN verified_sha256 IS NOT NULL THEN 1 ELSE 0 END) AS with_sha,"
    " sum(CASE WHEN verified_md5 IS NOT NULL THEN 1 ELSE 0 END) AS with_md5, count(*) AS total"
    " FROM discovery_file_seeds",
)

# ── provider-declared pools / series ────────────────────────────────────────
show(
    "pool observations by platform",
    """SELECT p.platform_key, count(*) AS pools
         FROM pool_observations o JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key""",
)
show(
    "post pool observations by platform",
    """SELECT p.platform_key, count(*) AS post_pool_links
         FROM post_pool_observations o JOIN posts po USING(post_id) JOIN platforms p USING(platform_id)
        GROUP BY p.platform_key""",
)
show(
    "account external links by source context",
    "SELECT source_context, count(*) AS n FROM account_external_links GROUP BY source_context",
)

# ── identity conflicts / observation revisions ─────────────────────────────
show(
    "observations (provenance events) by kind",
    "SELECT * FROM observations LIMIT 5",
)
show(
    "observation revisions sample",
    "SELECT * FROM observation_revisions LIMIT 3",
)
show(
    "handle binding decisions sample",
    "SELECT * FROM handle_binding_decisions ORDER BY handle_binding_decision_id DESC LIMIT 3",
)

# ── remote runs reliability by provider ─────────────────────────────────────
show(
    "remote run failures by platform x operation",
    """SELECT p.platform_key, rr.operation, rr.status, count(*) AS n
         FROM remote_runs rr JOIN platforms p USING(platform_id)
        WHERE rr.status != 'complete'
        GROUP BY p.platform_key, rr.operation, rr.status ORDER BY n DESC""",
    cap=25,
)

print("\nROUND 2 COMPLETE")
