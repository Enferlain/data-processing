## 1. Schema

- [x] 1.1 Migration `0044`: `discovery_lead_promotions` (lead UNIQUE, remote run, entity,
      status, reason, promoted_at) — additive, replay-safe
- [x] 1.2 Test: the association table enforces one promotion per lead

## 2. Promotion service

- [x] 2.1 `remote_sync/lead_promotion.py`: `promote_artist_leads(database, adapter, *,
      provider, limits, max_requests, max_leads)` — per-lead FETCH_ATTRIBUTION run through
      `MetadataSyncService.synchronize` with the promotion origin (bind_run inserts the
      association row pessimistically; record_page no-op), entity resolution by
      (platform, provider_attribution_id), row update to promoted/failed
- [x] 2.2 Pair-level skip: a lead whose (provider, artist id) already promoted skips with the
      prior promotion named; failed pairs retry
- [x] 2.3 Command-level request budget with lead-boundary stops and `stopped_reason`;
      `--max-leads` cap
- [x] 2.4 Tests: promotion persists entity + URLs + names + name-inferred tag link (artist
      tag seeded) and the full provenance chain (promotion row → lead/session/snapshot
      revision → remote run → entity); duplicate-pair skip; failed lead retries on re-run;
      budget stop; re-run is a no-op after full promotion

## 3. Subsequent-stage usability

- [x] 3.1 Test: a promoted entity's URLs flow into the link pass as attribution-subject
      observations (the discover pipeline), matching the vnq bridge shape

## 4. CLI

- [x] 4.1 `catalog leads promote <catalog> [--provider e621|danbooru|aibooru]
      [--instance e621|e926] [--max-requests N] [--max-leads N] --json` in the discovery
      family; other-provider leads reported as skipped
- [x] 4.2 Test: CLI-level invocation shape (registration + execute wiring)

## 5. Verification and close

- [x] 5.1 Full gates: `uv run pytest`, `uv run ruff check .`, `uv run ruff format` (changed
      files), `uv run ty check src`
- [x] 5.2 Live: dry-inventory the 4 live leads (providers/ids) — promotion itself needs a
      live e621 fetch (credentials, 4 requests); run it bounded if credentials resolve,
      else record the operator action needed
- [x] 5.3 Record findings on the epic, archive the change, sync spec deltas, CHANGELOG entry,
      close bead, commit
