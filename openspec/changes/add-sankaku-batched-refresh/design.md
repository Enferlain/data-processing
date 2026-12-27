# Design

## Context

- `acquire_fresh` (`acquisition/interleaved.py`) refreshes every selected post with
  `synchronize(FETCH_POST, native_post_id, limits=REFRESH_LIMITS)`; Sankaku renders
  `FETCH_POST` as `/v2/posts?tags=id_range:<id>`, and `MetadataSyncService.synchronize`
  opens one `remote_runs` row per call — one row per post today.
- The Sankaku keyset path (`LIST_ACCOUNT_POSTS` → `/v2/posts/keyset?tags=<query>&limit=100`)
  already normalizes multi-post `{data, meta}` pages. Its listing target is capped at 200
  characters (five MD5s); `remote_runs.target` and `remote_requests.target` at 500; request
  identities at 1000. `normalize` for `FETCH_POST` admits at most one post.
- Persistence is provider-neutral and stays that way: the page writer upserts the
  occurrence with the fresh signed URL, appends a token-stripped revision plus a revision
  observation pointing at the raw observation, and records an `api_refresh` location check
  whose kind comes from `classify_remote_location_kind`. `posts.availability` follows the
  latest observation (`status: "deleted"` → deleted). The adapter's occurrence item carries
  no availability, so the writer defaults an occurrence to `available` even for a deleted
  post.
- `location_checks` is append-only: kinds `managed_cas | local_pickup | remote_direct |
  remote_refresh_handle`, methods incl. `api_refresh`, statuses incl. `present | missing |
  deleted | available`. The latest-row idiom (`locations/pickup.py`
  `verify_local_locations`) ranks per (occurrence, locator) by `checked_at DESC,
  location_check_id DESC` under the partial index `location_checks_local_pickup_latest_idx`.
- The per-item time budget `_ITEM_SECONDS` (90 s) bounds a transfer; verification and
  publication are local work after it. A signed URL only has to be valid until its bytes
  are received.
- `adapter_construction("sankaku")` resolves credentials optionally; absence surfaces as
  `AUTHENTICATION_REQUIRED` at the first request, and today the loop records that as one
  failed run per selected post.
- The Signed-URL requirement forbids batching refreshes because measured
  refresh-everything-then-download failed wholesale under the 25–40 minute token TTL; it
  protected yield, not a provider limit. The 2026-12-23 probe showed the provider answers
  `tags=md5:<m1>,<m2>` with every hit in one response.
- Raw payloads are stored verbatim and replayed by reprocessing; only locators, revisions,
  diagnostics, and plan URLs strip signing parameters.
- The remote operation vocabulary (SQL CHECK) and `origin_kind` (trigger) are constrained;
  extending either needs a migration.

## Goals / Non-Goals

**Goals:**

- Many posts refreshed per provider request while every transfer still starts from a URL
  issued in the same operation, inside the token lifetime.
- One ledger row per window instead of one per post, with per-item provenance intact and
  yield never below today's per-item path.
- Zero-network skips for bytes that already exist locally; honest, bounded handling of
  posts the provider does not return.
- No provider-specific column, kind, method, or status anywhere in `locations/`.

**Non-Goals:**

- No new table, migration, remote operation, or origin kind.
- No unsigned-mirror preference (D10), no new batch-stop semantics (D11), no redaction of
  retained raw payloads (D12).
- No change to the single-MD5 lookup path, media request policies, CAS publication, or
  similarity work; no UI; no pickup adoption into CAS.

## Decisions

- **D1 — Window size: default 10, hard cap 12, declared by the adapter.** Each transfer is
  bounded by `_ITEM_SECONDS` (90 s) and the local verification and publication of the
  preceding items add their own time, so the last transfer of a window is requested within
  N × 90 s plus that local time of the window's refresh: 15 min at the default, 18 min at
  the cap, leaving at least 7 minutes before the 25-minute floor of the measured 25–40
  minute TTL. Twelve keeps the rendered target at ≤ 399 characters (33 per MD5 + 3) inside
  the 500-character run-ledger columns. The adapter declares the maximum and the default is
  `min(10, maximum)`. *Alternatives:* cap 5 (no adapter change, 168 chars under the current
  200-char listing cap) — 2.0× the keyset requests over 148,895 occurrences (29,779 vs
  14,890 at the default) and below the window the live validation must exercise; cap 15
  (498 chars, the ledger maximum) — 22.5 min leaves only 2.5 minutes for local work; a
  wall-clock window deadline — redundant with the enforced per-item deadline.
- **D2 — The window rides the existing keyset listing through the existing sync path.**
  `LIST_ACCOUNT_POSTS` with target `md5:<m1>,<m2>,...` via `MetadataSyncService.synchronize`:
  one `remote_runs` row per window, raw observation retained, revisions and `api_refresh`
  checks written by the unchanged page writer. *Alternatives:* a new operation such as
  `refresh_posts_by_md5` — the vocabulary is a SQL CHECK and a migration collides with
  in-flight migration numbering; a new `origin_kind` — trigger-constrained, same problem;
  `FETCH_POST` on `/v2/posts` — its normalizer admits one post and the bare-array endpoint
  is not the probed path.
- **D3 — Ledger: no new table; one `remote_runs` row per window is the refresh ledger.**
  Per-item provenance resolves through `post_revision_observations` /
  `media_occurrence_revision_observations` → `raw_observations.remote_run_id` (indexed) =
  the window's run; downloads stay in `media_acquisition_runs`. Per-post fallback runs
  (D7, D8) are ordinary per-post runs and are counted (`refresh_runs`, `per_post_fallback`).
  The summary's `window_ledger` lists each window's run with counts. *Alternatives:* a
  `harvest_runs`/`harvest_items` table linking window run ↔ acquisition run — needs a
  migration and duplicates resolvable provenance; a digest instead of the query as run
  target — the target must stay the readable query (≤ 500 chars).
- **D4 — The window seam and its cap.** `acquire_fresh` gains `refresh_window: int` and
  `window_refresher: WindowRefresher | None`. The protocol has two members: `maximum_window`
  (the adapter's declared cap) and `refresh_window(md5s, *, limits)`, implemented by
  `MetadataSyncService.synchronize_window`, which renders the target through a
  runtime-checkable adapter capability (`md5_window_target`) and refuses — before opening a
  run — an adapter without the capability or a window larger than `maximum_window`.
  `acquire_fresh` raises `ValueError` for `refresh_window > maximum_window` before
  selection and forms windows no larger than `min(refresh_window, maximum_window, remaining
  item budget)`. `window_refresher=None` or window 0 keeps the per-post refresh path in
  both selection modes (normal harvest and experiment); Layer 0 applies regardless.
  *Alternatives:* clamping oversized values silently — an explicit operator value is
  honored or rejected, never rewritten; building `md5:…` inside
  `acquisition/interleaved.py` — Sankaku syntax in the provider-neutral loop; a CLI lambda
  closing over the adapter — the capability check and its error belong to the service.
- **D5 — Window run limits.** `SyncLimits(requests=2, pages=1, records=window × 200,
  elapsed_seconds=60)`. One page holds the window; a `next` cursor leaves the run paused
  with its page committed. 200 records per post is five times today's per-post allowance
  (40) so one tag-heavy post cannot pause a whole window. The 8 MiB transport cap is
  unchanged.
- **D6 — Refreshed-set resolution and the download gate.** In windowed mode a post is
  downloaded only when the run that refreshed it actually returned it: a post or occurrence
  revision observation of that post points at a raw observation of that run (the window's
  or the per-post fallback's). The run status alone is not trusted — a paused run still
  committed its page, a complete window may carry fewer posts than requested, and a
  complete single-post run may carry an empty array. Per-post mode (window 0) keeps today's
  behavior, where a retained URL may still be valid on unsigned platforms.
- **D7 — A failed window falls back to per-post refresh in the same run.** When a window
  run fails before committing a page (transient, malformed, response-too-large, budget,
  local persistence), each of its posts takes the per-item path — today's refresh — so
  yield never regresses and a persistent window failure cannot park up to 12 posts at the
  head of the deterministic order. Two outcomes are not retried per post, because every
  retry would fail identically: `authentication_required` / `authorization_denied` (D11)
  and `rate_limited` (N per-post requests into a rate-limited provider). Those windows
  count their posts failed and the batch continues. *Alternative:* halving the window
  after a failure — adaptive state for the same yield.
- **D8 — A post the window does not return gets one id-addressed refresh; only then
  `missing`.** The catalog's `declared_md5` may be stale, and an MD5-addressed window can
  never recover such a post by itself. Each post absent from the window's returned set gets
  one per-post `FETCH_POST` (id-range) refresh in the same run: returned → the gated
  download as usual, and the upsert carries the current declared MD5 so later windows
  address the post correctly; returned with provider status `deleted` → a `deleted`
  sighting; nothing returned → a `missing` sighting. Both sightings are
  `remote_refresh_handle` / `api_refresh` rows with the token-stripped retained URL as
  locator, written after the refresh's page commit with a `checked_at` later than the
  response's `observed_at`; the latest-row ranking (`checked_at DESC, location_check_id
  DESC`) therefore makes the operation's row outrank the `api_refresh` / `available` row
  the page writer records for a deleted post's occurrence (see Context). Selection excludes
  occurrences whose latest `remote_refresh_handle` row within `_DEAD_COOLDOWN_DAYS` (7) is
  `missing` or `deleted` (`refresh_benched_skipped`); the `api_refresh` / `available` row
  every successful refresh writes re-enables them. *Alternatives:* `missing` without the
  id-addressed refresh — a stale-MD5 post would be re-selected weekly and missed forever;
  no cooldown — dead posts consume an item slot in every run; recording the loss as an
  operator decision — needs the miss composition the live probe does not have yet, so the
  probe records it (tasks 6.1).
- **D9 — Layer 0: a `present` local pickup sighting skips without network.** An occurrence
  whose latest `local_pickup` sighting for any locator is `present` (the
  `verify_local_locations` ranking) is excluded, counted `local_present_skipped`, and left
  unverified; no override flag; a later `missing` row re-enables it. No staleness window: a
  sighting is positive evidence of local bytes and costs nothing to trust, whereas D8's
  `missing`/`deleted` refresh sighting is negative evidence that must expire so recovery
  is re-tested. The sample-variant tier is untouched — a sighting of the original says
  nothing about the sample. *Alternatives:* a 7-day window on sightings — resumes
  downloading files that still sit in the pickup folder whenever verification is not
  re-run; `--include-local-present` — no operator need.
- **D10 — Layer 2 (unsigned-mirror preference) moves to a follow-up change.** It is absent
  from the issue's acceptance criteria, saves one signed-CDN GET per mirror, contradicts
  "each download is planned from refreshed metadata" unless the interleaved requirement
  carves it out, and a dead mirror URL would fail a good item with no same-run fallback.
  Notes for the follow-up: exact-byte mirror only (equal declared MD5, `remote_direct` URL,
  in scope, lowest occurrence id); `_note_verified_md5`, `_new_verified_md5s`, and
  `_new_work_components` read the selected occurrence's and post's links, so a mirror
  download must feed the mirror's occurrence id and the selected post id into those lists
  or the hash and work counts undercount; decide the same-run fallback. *Alternative kept
  open:* pull it back into this change (Open Questions).
- **D11 — Credentials: existing fail-closed timing, no new batch stop.** Credentials still
  fail closed at the first refresh that needs the channel — the adapter exchanges the
  token at the first request, and absence is `AUTHENTICATION_REQUIRED` with no network.
  Batch semantics are unchanged: a failed refresh is one item's or window's failure and
  the batch continues, but a credential or authorization outcome is never retried per post
  (D7), so it costs one failed run per window instead of today's one per post, and the
  summary's failure examples carry the configuration guidance. *Alternatives:* stopping
  the operation after the first failed run — cleaner for the operator but not in the issue
  and it alters the "one dead item never stops the batch" contract (Open Questions); a
  pre-flight credential check — needs a credential-presence API on the generic sync surface.
- **D12 — Raw payloads keep carrying signed media URLs; the deferral is the operator's
  decision.** Two main-spec requirements pull against each other here:
  `remote-media-acquisition` "Provider request policies are explicit and secret-safe"
  (MUST NOT persist signed query values in database records) and `remote-metadata-sync`
  "Retained raw observations reprocess offline under newer normalizers" (MUST NOT modify
  the retained raw payload). Today's per-post refresh already stores three signed URLs per
  raw row verbatim; a window row stores up to 36 (three per post × 12) — the same URLs in
  denser rows, and the tokens expire within 25–40 minutes; locators, revisions,
  diagnostics, and plan URLs strip them. This change adds no redaction; the operator
  decides whether to accept the deferral and file the follow-up or to require redaction of
  signing parameters in retained window payloads here (Open Questions). *Alternative:*
  redact before retention — changes what reprocessing replays and belongs in its own
  change.
- **D13 — Multi-hit tests use captured post records, not synthetic committed fixtures.**
  Offline tests assemble response bodies test-locally from the committed captured post
  records under the captured keyset envelope (the Sankaku spec forbids synthetic shapes).
  The live probe captures a real multi-MD5 response and registers it as a fixture suite
  with its provenance test before the surface counts as landed.
- **D14 — Stale statements.** The `interleaved.py` module docstring and
  `acquisition/README.md` still say batched refresh fails wholesale; a task rewrites both
  to the windowed contract (no change names or issue ids in docstrings, per `AGENTS.md`).

## Risks / Trade-offs

- [Provider caps the tag length or serves only the first MD5s] → the live probe precedes
  closure and lowers the declared maximum and default; `--refresh-window 0` is the escape
  hatch; if multi-MD5 is not honored the default stays per-post, and D7 keeps yield intact
  in the meantime.
- [A window plus its per-post fallback doubles refresh spend while windows keep failing] →
  visible as `refresh_windows_failed` and `per_post_fallback` in the summary; bounded by
  the item budget.
- [A `missing` sighting benches a post for 7 days] → only after both the window and the
  id-addressed refresh missed it; the cooldown is the existing constant.
- [A stale `present` sighting hides a removed pickup file] → `verify_local_locations`
  writes `missing`; no network is spent either way.
- [Experiment selection under windows] → same loop; the tier pins re-run on the default
  path and the windowed path gets its own order pins.
- [Pickup sighting query cost on large sighting tables] → restricted to the platform's
  unverified occurrences; served by the partial index.
- [Denser raw rows with signed URLs] → D12; operator decision.

## Migration Plan

No schema change. The windowed default lands after the live probe; rollback is
`--refresh-window 0` or a revert.

## Open Questions

- Layer 2: split into a follow-up change by default (D10) — accept, or pull it back into
  this change?
- Layer 0: sign off on the permanent skip for a `present` sighting (no staleness window,
  no override flag).
- Bench: sign off on the 7-day exclusion after both the window and the id-addressed
  refresh miss a post (the id-addressed fallback is taken).
- Credentials: confirm the unchanged batch semantics (one failed run per window, batch
  continues), or ask for a stop after the first failed run.
- Raw payloads: accept the deferral against the secret-safe MUST NOT and file the
  follow-up, or require redaction of signing parameters in this change?
- Operator authorization for the two live tasks in tasks.md (credentials, provider-policy
  acknowledgment, and — for the live window — writes to the live catalog and managed media
  root plus Sankaku CDN media requests).
- The provider's real maximum tag length: it sets the declared maximum (≤ 12) and the
  default; nothing else in the specs, approach, or tasks depends on it.
