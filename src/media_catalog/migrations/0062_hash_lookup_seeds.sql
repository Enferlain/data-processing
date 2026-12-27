-- Schema 62: Hash lookup anchors.
--
-- A bare operator-supplied MD5 with no retained post or file seed could not
-- seed an external candidate lookup: candidate_lookup_runs requires exactly
-- one of an account, post, or file seed.  A hash anchor is neither a local
-- file (no verified bytes, size, or path) nor a platform object, so it gets
-- its own seed table and a fourth mutually-exclusive seed column.  The hash
-- is DECLARED material: no service hashed bytes for it.
--
-- Every statement is replay-safe (a catalog created at this schema and
-- rewound below it must migrate cleanly again, per the repair-fixture
-- convention in 0024): the table and indexes use IF NOT EXISTS and the
-- altered table is rebuilt with copy/drop/rename.  As in 0026, the copy
-- carries no hash seeds: the pre-62 table has no seed_hash_id column, so a
-- repair replay over a catalog that already holds hash-seeded runs is not
-- supported.

CREATE TABLE IF NOT EXISTS discovery_hash_seeds (
    discovery_hash_seed_id INTEGER PRIMARY KEY AUTOINCREMENT,
    md5 TEXT NOT NULL COLLATE NOCASE CHECK (length(md5) = 32),
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS discovery_hash_seeds_md5_idx
    ON discovery_hash_seeds(md5);

-- A lookup run seeded by a bare hash carries the hash seed id.  The
-- exactly-one-seed CHECK cannot be ALTERed, so the table is rebuilt with the
-- constraint widened to four seed kinds (0026 precedent).
CREATE TABLE IF NOT EXISTS candidate_lookup_runs_rebuilt (
    candidate_lookup_run_id INTEGER PRIMARY KEY,
    platform_id INTEGER NOT NULL REFERENCES platforms(platform_id),
    instance_host TEXT NOT NULL DEFAULT '',
    strategy TEXT NOT NULL CHECK (strategy IN (
        'source_post_url', 'external_post_id', 'declared_md5', 'verified_md5',
        'artist_exact_name', 'artist_alias', 'artist_text'
    )),
    strategy_version TEXT NOT NULL CHECK (length(strategy_version) BETWEEN 1 AND 200),
    adapter_version TEXT NOT NULL CHECK (length(adapter_version) BETWEEN 1 AND 200),
    schema_version TEXT NOT NULL CHECK (length(schema_version) BETWEEN 1 AND 200),
    seed_account_id INTEGER REFERENCES accounts(account_id),
    seed_post_id INTEGER REFERENCES posts(post_id),
    seed_file_id INTEGER REFERENCES discovery_file_seeds(discovery_file_seed_id),
    seed_hash_id INTEGER REFERENCES discovery_hash_seeds(discovery_hash_seed_id),
    seed_revision TEXT NOT NULL CHECK (length(seed_revision) BETWEEN 1 AND 200),
    plan_digest TEXT NOT NULL COLLATE NOCASE CHECK (length(plan_digest) = 64),
    query_kind TEXT NOT NULL CHECK (length(query_kind) BETWEEN 1 AND 200),
    material_digest TEXT NOT NULL COLLATE NOCASE CHECK (length(material_digest) = 64),
    private_query_json TEXT NOT NULL,
    predecessor_run_id INTEGER REFERENCES candidate_lookup_runs_rebuilt(candidate_lookup_run_id),
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN (
        'running', 'complete', 'paused', 'failed'
    )),
    request_limit INTEGER NOT NULL CHECK (request_limit > 0),
    page_limit INTEGER NOT NULL CHECK (page_limit > 0),
    result_limit INTEGER NOT NULL CHECK (result_limit > 0),
    time_limit_seconds INTEGER NOT NULL CHECK (time_limit_seconds > 0),
    request_count INTEGER NOT NULL DEFAULT 0 CHECK (request_count >= 0),
    page_count INTEGER NOT NULL DEFAULT 0 CHECK (page_count >= 0),
    result_count INTEGER NOT NULL DEFAULT 0 CHECK (result_count >= 0),
    termination_outcome TEXT CHECK (
        termination_outcome IS NULL OR termination_outcome IN (
            'success', 'unavailable', 'deleted', 'authentication_required',
            'authorization_denied', 'rate_limited', 'transient_provider',
            'malformed_response', 'budget_exhausted', 'local_persistence'
        )
    ),
    budget_boundary TEXT CHECK (
        budget_boundary IS NULL OR budget_boundary IN ('request', 'page', 'result', 'time')
    ),
    retry_after TEXT,
    diagnostic_summary TEXT CHECK (
        diagnostic_summary IS NULL OR length(diagnostic_summary) <= 1000
    ),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    -- exactly one subject endpoint seeds a lookup run: an account, a post,
    -- a bare local file, or a bare operator-supplied hash (no account, post,
    -- file, or platform identity)
    CHECK (
        (seed_account_id IS NOT NULL AND seed_post_id IS NULL
         AND seed_file_id IS NULL AND seed_hash_id IS NULL)
        OR (seed_account_id IS NULL AND seed_post_id IS NOT NULL
            AND seed_file_id IS NULL AND seed_hash_id IS NULL)
        OR (seed_account_id IS NULL AND seed_post_id IS NULL
            AND seed_file_id IS NOT NULL AND seed_hash_id IS NULL)
        OR (seed_account_id IS NULL AND seed_post_id IS NULL
            AND seed_file_id IS NULL AND seed_hash_id IS NOT NULL)
    ),
    CHECK (
        budget_boundary IS NULL OR termination_outcome IS NOT NULL
    ),
    CHECK (
        termination_outcome IS NULL OR status IN ('complete', 'paused', 'failed')
    ),
    CHECK (
        (status = 'running' AND finished_at IS NULL)
        OR (status != 'running' AND finished_at IS NOT NULL)
    )
);

-- The pre-62 table has no seed_hash_id; real catalogs apply this exactly
-- once (user_version), and the replay fixtures carry no hash-seed data.
INSERT INTO candidate_lookup_runs_rebuilt
    SELECT candidate_lookup_run_id, platform_id, instance_host, strategy,
           strategy_version, adapter_version, schema_version, seed_account_id,
           seed_post_id, seed_file_id, NULL, seed_revision, plan_digest, query_kind,
           material_digest, private_query_json, predecessor_run_id, status,
           request_limit, page_limit, result_limit, time_limit_seconds,
           request_count, page_count, result_count, termination_outcome,
           budget_boundary, retry_after, diagnostic_summary, started_at,
           finished_at
      FROM candidate_lookup_runs;

DROP TRIGGER IF EXISTS candidate_lookup_runs_immutable_inputs;
DROP TABLE candidate_lookup_runs;
ALTER TABLE candidate_lookup_runs_rebuilt RENAME TO candidate_lookup_runs;

CREATE TRIGGER candidate_lookup_runs_immutable_inputs
BEFORE UPDATE ON candidate_lookup_runs
WHEN NEW.candidate_lookup_run_id IS NOT OLD.candidate_lookup_run_id
  OR NEW.platform_id IS NOT OLD.platform_id
  OR NEW.instance_host IS NOT OLD.instance_host
  OR NEW.strategy IS NOT OLD.strategy
  OR NEW.strategy_version IS NOT OLD.strategy_version
  OR NEW.adapter_version IS NOT OLD.adapter_version
  OR NEW.schema_version IS NOT OLD.schema_version
  OR NEW.seed_account_id IS NOT OLD.seed_account_id
  OR NEW.seed_post_id IS NOT OLD.seed_post_id
  OR NEW.seed_file_id IS NOT OLD.seed_file_id
  OR NEW.seed_hash_id IS NOT OLD.seed_hash_id
  OR NEW.seed_revision IS NOT OLD.seed_revision
  OR NEW.plan_digest IS NOT OLD.plan_digest
  OR NEW.query_kind IS NOT OLD.query_kind
  OR NEW.material_digest IS NOT OLD.material_digest
  OR NEW.private_query_json IS NOT OLD.private_query_json
  OR NEW.predecessor_run_id IS NOT OLD.predecessor_run_id
  OR NEW.request_limit IS NOT OLD.request_limit
  OR NEW.page_limit IS NOT OLD.page_limit
  OR NEW.result_limit IS NOT OLD.result_limit
  OR NEW.time_limit_seconds IS NOT OLD.time_limit_seconds
  OR NEW.started_at IS NOT OLD.started_at
BEGIN
    SELECT RAISE(ABORT, 'candidate lookup run inputs are immutable');
END;

CREATE INDEX IF NOT EXISTS candidate_lookup_runs_provider_idx
    ON candidate_lookup_runs(platform_id, instance_host, strategy, status);
CREATE INDEX IF NOT EXISTS candidate_lookup_runs_predecessor_idx
    ON candidate_lookup_runs(predecessor_run_id);
CREATE INDEX IF NOT EXISTS candidate_lookup_runs_status_idx
    ON candidate_lookup_runs(status, started_at, candidate_lookup_run_id);
CREATE INDEX IF NOT EXISTS candidate_lookup_runs_seed_account_idx
    ON candidate_lookup_runs(seed_account_id)
    WHERE seed_account_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS candidate_lookup_runs_seed_post_idx
    ON candidate_lookup_runs(seed_post_id)
    WHERE seed_post_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS candidate_lookup_runs_seed_file_idx
    ON candidate_lookup_runs(seed_file_id)
    WHERE seed_file_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS candidate_lookup_runs_seed_hash_idx
    ON candidate_lookup_runs(seed_hash_id)
    WHERE seed_hash_id IS NOT NULL;
