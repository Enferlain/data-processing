# Design

## Context

Sankaku media URLs are per-request signed and the tokens die within ~25-40
minutes of issuance regardless of their `e=`/`expires=` parameters (measured
live; plan doc §11). Batched refresh-then-download fails wholesale; the
interleaved per-item shape verified 494/500 in the content pilot. The pilot
lives in `tmp/pilot_interleaved.py`; this change makes that shape a supported
command.

## Decisions

- **Module**: `src/media_catalog/acquisition/interleaved.py`. Acquisition owns
  the operation (its yield is verified assets); the metadata refresh is an
  injected `MetadataSyncService` built by the CLI through
  `adapter_construction(platform)` — the same factory every metadata command
  uses, so credentials and pacing floors cannot drift.
- **Selection**: the platform's posts with at least one image occurrence that
  has a remote URL and no linked asset, in ascending `post_id` order. The skip
  check re-runs per item right before the refresh (a post completed by a
  concurrent or previous invocation is skipped without spending a request —
  the sweep contract).
- **Per-item budgets**: refresh `SyncLimits(2, 1, 40, 30)` (the pilot's);
  download `AcquisitionLimits(max_items=1, max_item_bytes=128 MiB,
  max_total_bytes=<batch remainder>, max_attempts_per_item=2, max_seconds=90,
  max_redirects=4, max_quarantine_bytes=0)`. Item caps stay constants; the
  batch caps are flags.
- **Batch caps**: `--max-items` (attempts, default 100), `--max-total-bytes`
  (received bytes, default 2 GiB), `--max-seconds` (default 300). All three are
  checked between items; a boundary stops the batch with completed items
  durable.
- **Works report**: the batch snapshots the set of already-verified MD5 values
  (assets joined through occurrence links) at start; the summary reports the
  distinct MD5 values among this batch's successful items that were not in
  that snapshot. Mirror copies of an already-verified work do not inflate the
  count.
- **No new policy or wire shapes**: refreshes ride the metadata adapter
  contract (FETCH_POST through the sync service, full remote-run ledger and
  raw retention); downloads ride the existing `plan_acquisition` +
  `AcquisitionService` path with the current media request policies. No new
  fixtures, no host admission changes.

## Risks / Trade-offs

- The refresh spend (one metadata request per item) is wasted when the fresh
  URL is already dead server-side; accepted — the alternative (batch refresh)
  wastes the whole batch, measured.
- Selection is per-post, not per-occurrence: a post with several unverified
  image variants advances one occurrence per invocation. Accepted — repeated
  invocations advance (the pilot's shape, and variants of one post usually
  share the token window anyway).

## Open Questions

None.
