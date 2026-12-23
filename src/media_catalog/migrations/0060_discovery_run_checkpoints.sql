-- Resumable keyset checkpoint for chunked discover-links runs (schema 60).
-- Keeps discovery_runs intact without a table rebuild.
CREATE TABLE IF NOT EXISTS discovery_run_checkpoints (
    discovery_run_id INTEGER PRIMARY KEY
        REFERENCES discovery_runs(discovery_run_id) ON DELETE CASCADE,
    source_name TEXT NOT NULL CHECK (
        source_name IN (
            'account_snapshots', 'account_external_links', 'posts', 'attribution_urls'
        )
    ),
    last_source_id INTEGER NOT NULL DEFAULT 0 CHECK (last_source_id >= 0),
    complete INTEGER NOT NULL DEFAULT 0 CHECK (complete IN (0, 1)),
    updated_at TEXT NOT NULL
);
