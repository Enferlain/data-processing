-- Covering partial indexes for latest-status location verification and
-- asset-scoped check lookups (audit Phase 3.9 review fixes).
CREATE INDEX IF NOT EXISTS location_checks_local_pickup_latest_idx
    ON location_checks(
        media_occurrence_id, locator, checked_at DESC, location_check_id DESC
    )
    WHERE location_kind = 'local_pickup';

CREATE INDEX IF NOT EXISTS location_checks_asset_time_idx
    ON location_checks(asset_id, checked_at DESC, location_check_id DESC)
    WHERE asset_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS location_checks_kind_status_latest_idx
    ON location_checks(location_kind, status, checked_at DESC, location_check_id DESC);
