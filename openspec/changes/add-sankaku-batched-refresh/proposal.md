# Proposal

## Why

`catalog assets download-fresh` still refreshes Sankaku posts one at a time — one `fetch_post` run per post — although all 148,895 Sankaku occurrences in the live catalog carry `declared_md5` and the 2026-12-23 authenticated probe (`docs/audit/provider-matrix.md` B.4) showed the keyset endpoint answers a comma-separated `tags=md5:<m1>,<m2>` query with every hit in one response (2 hits in 0.17 s), while comma-separated `id_range` and the `~` OR syntax fail. Each per-post refresh also opens its own `remote_runs` row, and occurrences whose bytes already sit in a local pickup folder are still refreshed and downloaded.

## What Changes

- **Windowed refresh (Layer 1).** On platforms that address posts by declared MD5 in one request, the interleaved operation refreshes a bounded window of posts (default 10, capped at the adapter's declared maximum of 12) with one keyset request and then downloads each refreshed post's occurrence before refreshing the next window. The cap is sized against the measured 25–40 minute signed-URL lifetime: 12 × the 90-second per-item transfer budget is 18 minutes. A window whose refresh fails falls back to today's per-post refresh for its posts in the same run. Raw envelopes, revision observations, and `api_refresh` location checks are unchanged. Per-item interleave remains the behavior for other platforms and when windowing is off.
- **Zero-network skip (Layer 0).** An occurrence whose latest `local_pickup` sighting is `present` is skipped and counted, and stays unverified; a later `missing` sighting makes it selectable again. Already-verified MD5s keep their existing default skip.
- **Window ledger (Layer 3).** One remote run per window instead of one per post; each refreshed occurrence links to that run through its revision observations; the summary lists every window's run and outcomes and counts per-post fallbacks.
- **Posts the provider does not return.** A post missing from its window's response is retried once through the single-post refresh; a post no refresh returns, or that is returned as deleted, is never downloaded from its retained URL — a `missing` or `deleted` refresh sighting is recorded and the occurrence is excluded for the terminal-failure cooldown.
- **CLI.** `catalog assets download-fresh --refresh-window N` (`0` = per-post refresh; values above the adapter's declared maximum are refused before selection), updated help and docs, new summary fields, and the stale "batched refresh fails wholesale" statements in the module docstring and acquisition README corrected.
- **Deferred.** Unsigned-mirror preference (Layer 2) moves to a follow-up change. Credential failures keep today's batch semantics (a failed refresh is one window's failure; the batch continues) and now cost one failed run per window instead of one per post.

No migration, no new remote operation, and no new run origin: the window rides the existing keyset listing operation through the standard sync path.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `remote-media-acquisition` — the Signed-URL requirement keeps its full text with "MUST NOT batch-refresh multiple posts" replaced by a 12-post window, a window-bound scenario, and a per-post fallback scenario; adds the zero-network local-present skip, the per-window ledger, and the not-returned/deleted handling as new requirements. The "one dead item never stops the batch" scenario is unchanged.
- `sankaku-metadata-adapter` — adds the bounded multi-MD5 keyset tag query used by window refreshes (validation, declared maximum, determinism, request identity, response contract).

## Impact

- Code: `src/media_catalog/acquisition/interleaved.py` (windowed loop, fallbacks, Layer 0, ledger, summary), `src/media_catalog/adapters/sankaku/adapter.py` and `config.py` (multi-MD5 window target render, declared maximum), `src/media_catalog/remote_sync/service.py` (one window run through the existing synchronize path), `src/media_catalog/cli_commands/media.py` (`--refresh-window`).
- Tests: `tests/test_interleaved_acquisition.py`, `tests/test_sankaku_adapter.py`, `tests/test_metadata_sync.py`; one captured fixture of a real multi-MD5 keyset response registered by the live validation task.
- Docs: `docs/tools/media-catalog.md` (download-fresh section), `src/media_catalog/acquisition/README.md`, the `interleaved.py` module docstring.
- No schema change: `location_checks`, revision observations, and `remote_runs` are used as they exist; no file under `migrations/` changes.
- Live validation (operator-authorized): one metadata-only probe of the multi-MD5 query bounds and one bounded live window run.
