## Context

Verified facts (audit a24 + this change's investigation):

- `account_snapshots` has carried `handle`/`display_name`/profile columns since
  migration 0001 with indexes; the writer (`CatalogWrites.upsert_account`,
  persistence/catalog.py:24) fills all 16 columns. Nothing is dropped at the
  schema or writer layer.
- The drop is in the x-likes import layer: the legacy `accounts` table's handle
  columns are optional and empty in the live database, so `AccountRecord` lands
  all-NULL while the author object survives in retained raws — account raws store
  the FxTwitter author dict verbatim (`_store_legacy_raw`, imports/x_likes_db.py:296),
  post raws store the full FxTwitter response (author at `tweet.author`), and
  xarchive bookmark raws carry `author` with `user_id`/`screen_name`
  (imports/xarchive.py:86). The xarchive import already parses authors into
  snapshots; the x-likes path does not fall back to the raw.
- `accounts.canonical_url` updates only under a recency gate
  (`excluded.last_seen_at >= accounts.last_seen_at`) in `upsert_account`, so
  replaying historical raws never refreshes it; `confirm_identity` is the only
  other writer.
- Handle references (`recognize_url`, links.py:154) persist in
  `platform_references` with `identifier_kind='handle'` and never resolve: the
  resolution join is numeric native-id only (persistence/discovery.py:152).
- Account-seeded discovery requests only weak `artist_*` strategies from an
  operator `--search-term` (`_account_materials`, candidate_lookup/planning.py:288);
  the `artist_identifier` index step drains `SOURCE_POST_URL` materials, which
  account seeds never have, so it excludes with "no query material".

## Goals / Non-Goals

**Goals:** X account identity becomes queryable — snapshots carry handle history
recovered from raws with original observation times; canonical URLs populate;
handle references report their temporal evidence with corroboration semantics;
account seeds probe the artist identifier index. Idempotent, reviewed-only.

**Non-Goals:** resolving handle references, confirming identity candidates, or
writing any review state (bead `nw9`, slice 2's confirmation work); touching
platform-agnostic resolution machinery; the danbooru artists index (B1); lead
promotion (W1); any UI.

## Decisions

### D1: Recovery is a temporal-observation walk over retained raws

`backfill_x_account_profiles` (new `imports/backfill.py`) scans
`raw_observations` for `source_schema IN ('x-likes-db', 'xarchive')` joined to
`raw_payloads`, extracts the author object per payload shape
(account raw = the author dict itself; x-likes post raw = `tweet.author`
FxTwitter v2; xarchive raw = `author` with `user_id`/`screen_name` keys), and
walks per author in `(observed_at, raw_observation_id)` order. The numeric
author id is the account anchor (platform `x`); handle and profile URLs are
mutable labels carried as observed.

Per observation, in walk order:

1. A snapshot row already bound to this raw id with equal profile content →
   skip (recorded), adopt as the author's last state.
2. A snapshot row bound to this raw id whose profile fields are all NULL
   (the importer's dropped-field shape) → repair that row in place with the
   recovered content; never duplicate a second row for the same observation.
3. Content equals the author's last recorded state → skip (state sampling:
   repeated identical observations add no temporal information).
4. Otherwise → `upsert_account` a new snapshot at the raw's original
   `observed_at`, bound to the raw id.

Idempotent by construction: a second walk re-derives the same state sequence
and every observation hits case 1, 2, or 3. `snapshot_digest` covers exactly
the profile fields, so case-2 repair rewrites the digest of the bound row with
no unique conflict (the triple is `(account_id, snapshot_digest,
raw_observation_id)`; one row per raw id). Populated bound rows that differ
from the extraction are left untouched and counted as skipped-divergent —
the backfill repairs only its own empty-extraction shape, never another
writer's populated observation.

### D2: Canonical URLs are a separate NULL-only fill, not replay

Because the recency gate blocks historical replays, canonical URL population
is a final step: for platform-x accounts with `canonical_url IS NULL`, take the
latest snapshot (by `observed_at`, then id) carrying `profile_url` or `handle`
and set `canonical_url` to that `profile_url`, else `https://x.com/<handle>`.
Existing canonical URLs are never overwritten; `last_seen_at` is untouched.
The backfill's snapshot upserts pass `canonical_url=None` deliberately so the
replay cannot fight the gate — snapshots are observations, the fill is a
repair of the account surface.

### D3: The report grain is reference × candidate, plus unmatched references

`projections/handle_resolution.py` (kind `handle-resolution`, registered like
`attribution-disagreements`) selects `platform_references` rows with
`object_kind='account' AND identifier_kind='handle'`, joins case-insensitively
(`LOWER(handle) = LOWER(native_identifier)`; `recognize_url` stores handles
lowercased but snapshot handles keep source case) against all snapshots
carrying a handle, and emits one row per (reference, candidate account) pair
plus one row per reference with no candidate. Corroboration semantics per the
entity-resolution direction: a directory listing the handle is a **unilateral**
claim; an account observed under that handle in its own snapshot history is
corroboration. Rows carry: reference identity and URL, claim provenance
(attribution candidate ids, claiming entity names, attribution-claim and
post-claim observation counts), candidate account anchor (numeric native id),
first-observed timestamp of the claimed handle, the candidate's latest handle
and its time, distinct-handle count, and a rename flag (claimed handle differs
from the candidate's latest — a temporal discontinuity for review, never a
merge). `resolved_account_id` is surfaced for continuity with future
confirmation work. Platform filter supported; ordering platform, handle,
candidate; limit-capped with exclusions; report writes nothing.

### D4: Account seeds wire through `_account_materials` only

`_account_materials` fills `SOURCE_POST_URL` materials from the account's
canonical URL, its latest snapshot's `profile_url`, and one profile URL per
distinct historical handle (`https://x.com/<handle>`, platform x only, most
recent first, deduped, source-cased as observed). Both consumers — the
planner's `artist_identifier` step (discovery/planning.py:426 drains
`materials[SOURCE_POST_URL]`) and the executor's `_index_lookup_values`
(orchestration.py:670 re-resolves through the same function) — pick the
materials up with no other change, so planner and executor cannot drift.
The revision digest gains the materials so re-planning after recovery
supersedes. Weak artist strategies from the operator search term are
unchanged; `plan_candidate_lookup` behavior is unchanged for strategies the
operator did not request.

### D5: Handle matching is case-insensitive; nothing auto-confirms

X handles are ASCII-case-insensitive; the join casefolds both sides. The
report and the probe URLs are the only outputs. No reference resolution, no
candidate state change, no identity confirmation happens in this change —
confirmation remains the reviewed action that `nw9` wires.

## Risks

- Payload-shape drift: the extractor handles the two known source shapes and
  their key variants (`screen_name|handle|username`, `id|user_id`, …);
  unextractable payloads are counted and skipped, never fatal.
- Walk volume: post raws outnumber account raws; state sampling keeps row
  growth proportional to actual profile changes, not raw count.
- The `x.com/i` intent-URL junk handle survives in `platform_references` as an
  unmatched unilateral row — visible in the report as evidence, harmless.
