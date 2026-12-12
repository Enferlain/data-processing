# Open investigations: what to look into online (2026-12-11)

Scope: things the catalog itself cannot answer — provider behavior to probe,
third-party tooling to verify, or evidence only findable by hand. Everything
else (sweep coverage, queue machinery, per-artist overlap) is already in hand.
Numbers below are live catalog reads from today.

Current corpus state for context: 1,249 top artist names, 1,031 swept
(698 complete / 331 paused at the 2-page bound), ~218 remain. Sankaku posts
with declared md5: 100,402 — 4,603 known-elsewhere (cross-platform identity
signal), 95,799 new to the catalog (phase-4 harvest candidates).

## A. Provider behavior — probe online, then a small decision

### 1. Sankaku transport cap vs 100-post listing pages — RESOLVED (cap raised to 8 MiB)

- **Probe results (2026-12-12, ledger-recorded)**: 50-post pages for
  `demimond23` still exceed the 2 MiB cap (run 6135, `response_too_large`),
  while the full 100-post page fits an 8 MiB cap: **6.86 MiB**
  (7,191,315 bytes), HTTP 200, 100 records — the heaviest page observed
  across all 1,249 swept names.  `MAX_RESPONSE_BYTES` is now 8 MiB
  (finite, bounds accepted payload size); page size stays 100.
  `demimond23` re-enters the sweep population with batch 2.
- Original evidence: two runs failed honestly with `response_too_large` —
  a 100-post page with full tag arrays exceeded the old 2 MiB
  `MAX_RESPONSE_BYTES` (sankaku/config.py). The run ledger recorded it
  (migration 0052); the artist (25 held posts) was unscannable at that cap.

### 2. FxTwitter profile-lookup misses — ~196 handles that are LIVE (the big one)

- **Evidence**: of 260 standing tombstones, 195 got a LIVE verdict from X's
  own oEmbed while FxTwitter's profile endpoint returned not-found (75%
  lookup-miss rate on this population, measured 2026-12-11). Queue handle
  claims: 196 `live_lookup_miss` / 66 both-sources-dead / 194 resolved /
  12 never-queried. These claims are held open for reciprocal evidence —
  correctly — but 196 live accounts' profile data is one working source
  away from materializing.
- **Online step**: survey public X profile surfaces that need no auth and
  measure a miss rate on a sample of the 195: the syndication timeline
  endpoint (`cdn.syndication.twimg.com`), the oEmbed `author_url` field,
  Nitter-family mirrors, and any FxTwitter variants with a different
  backend. The oEmbed existence pass (bead fjf) is the template: measure
  first, then one bounded acquisition pass.
- **Measured (2026-12-12)**:
  - **Post-first offline join (free)**: 44 of the 195 miss handles have
    retained `x.com/<handle>/status/<id>` URLs in `external_links`
    (12,030 distinct URLs held; e.g. `emmmerald_` 26, `le_thana` 13,
    `benishake` 8) — recoverable through the existing FxTwitter post
    channel with zero new profile-source work
    (`tmp/post_first_join.json`).
  - **Guest-client benchmark**: `twitter-username` 0.1.0 (PyPI) is dead
    at bootstrap — X moved the webpack manifest out of its inlined pages;
    every page-URL variant fails identically.  `rettiwt-api` 7.2.0 (npm)
    guest mode WORKS: resolved 5 of 9 sampled misses to stable IDs
    (`M_tomoyohi` → `96759835`, with bsky + Skeb bio links — reciprocal
    material; `emmmerald_` → `479314673`, `benishake` → `69509776`,
    `ideolo` → `81290793`, `nanasenao` → `1274529210871115776`) and 3 of
    5 stable-ID controls matched.  Some handles fail consistently with a
    silent `undefined` (logging stops at guest-credential acquisition) —
    **never treat that as not-found**; it is an unclassified failure
    needing retry semantics before any acquisition pass counts it.
- **Candidate solution**: rettiwt guest as the measured second source
  (guest auth, no key), with the post-first join as the zero-cost
  prefix for its 44 handles.  Nothing binds or confirms automatically.
- **Implemented + run live (2026-12-12, operator-unlocked window)**:
  - **Post-first** is shipped as `catalog x-enrich post-first` and ran
    its first live pass: 51 requests over 45 eligible handles —
    **32 stable ids recovered** (31 current-handle + 1 renamed-handle
    evidence; `ideolo` → `81290793` agrees with the rettiwt benchmark
    independently), 13 tombstone-exhausted, 0 errors, 28 reciprocal
    links extracted (fanbox/skeb/pixiv) as discovery evidence.
  - **Rettiwt** is shipped as `catalog x-enrich claims --source
    rettiwt` (pinned `rettiwt-api@7.2.0` subprocess, `rettiwt-guest-v1`
    transport identity, no migration needed — `fetch_account` already
    in x's op set).  Honesty rules tested: silent `undefined` failures
    are retryable, NEVER tombstones; `skip_recent_tombstones=False`
    makes the tombstoned population the second source's explicit
    mandate.  Live measurement (2 batches, 17 lookups): **2 stable ids
    recovered** (`RMNRTE` → `968292943588200449`, `kitoside`), 15
    silent-undefined failures honestly recorded as retryable (zero
    glitch-tombstones; `D_rex_art` among the undefined stays eligible,
    correctly NOT recorded dead).  Yield ~12% vs the benchmark's 5/9 —
    rettiwt's per-invocation guest-credential acquisition appears
    throttled under rapid sequential calls (a 2-minute pause did not
    help).  The 299 remaining eligible handles stay resumable;
    space lookouts widely or investigate credential reuse before
    scaling.

### 3. The 42 error-exhausted x-post accounts — RESOLVED as a code bug

- **Evidence**: the residual re-run (2026-12-12, 58 requests) reproduced the
  first run exactly — 42 accounts error-exhausted, 0 newly enriched — so the
  failures are structural, not burst rate-limiting.  Sampling the stuck
  posts against FxTwitter directly returns a clean terminal 404 payload
  (4 of 4 sampled: `{"status":null,"code":404}`) — deleted, suspended, or
  protected posts FxTwitter cannot resolve.
- **Root cause (code, not provider)**: the post-fetch path never checks the
  payload's `code` — `normalize_fxtwitter` raises a generic `ProviderError`
  for the null-status shape, while the profile path (`fetch_profile`)
  handles `code == 404` explicitly as terminal (`user_not_found`).  The
  posts channel therefore files terminal 404s as retryable transient
  errors, burns the per-account attempt budget re-fetching dead posts
  (~116 ledger runs across the two passes), and leaves the accounts
  error-exhausted instead of settled in the `no_live_candidates` class.
- **FIXED and verified (bead `data-processing-4wg`, closed 2026-12-12)**:
  the post path now classifies the null-status terminal shapes —
  404 `post_not_found` AND 401 `post_protected` (the protected-post
  shape surfaced during live verification: the last three accounts'
  posts all answer HTTP 401) — as `ProviderUnavailable`, terminal and
  provider-scoped.  The old test pin asserting the wrong class was
  deleted; three regressions cover both shapes and the stays-retryable
  rest.  Residual passes 3+4 settled all 64 accounts terminal:
  **`remaining_accounts = 0`** (60 no_live_candidates, 4
  tombstone_exhausted).  The x-posts channel is closed.

### 4. Gelbooru original-media fetch policy (bead 3xv)

- **Evidence**: gelbooru's CDN returns the post page HTML for
  default-UA anonymous fetches of originals; browser Referer/UA works
  (measured during the qi7 study downloads, 2026-11).
- **Online step**: check gelbooru's current ToS/api docs for what header
  policy they actually require/permit for automated original fetches —
  before writing any media-harvest code that talks to their CDN.
- **Owner**: operator policy call (it gates the phase-4 harvest for
  gelbooru-hosted md5s specifically; sankaku/danbooru/e621 are unaffected).

## B. Model tooling — deferred by the no-download directive (nothing fetched)

### 5. RDCD ONNX export (phase-2 similarity candidate)

- **Evidence**: RDCD (WACV 2025, EfficientNet-B0) has no ONNX export —
  torch-only repo. `onnxruntime` is installed; torch is not.
- **Online step when unblocked**: search HF/ONNX model zoos for a
  third-party RDCD export; if none exists, RDCD is out unless a one-time
  torch export is allowed (it is a torch-repo by construction).
- **Default**: DINOv2-S (`SpatialHub/dinov2-onnx`, file confirmed present)
  and DINOv3 ViT-S/16 (`aloxaf/dinov3-small-onnx`) are the permissive,
  CPU-runnable field; SSCD stays license-rejected.

### 6. DINOv3-S ONNX preprocessing contract

- **Online step when unblocked**: read the `aloxaf/dinov3-small-onnx` model
  card for the exact input contract (`pixel_values`, normalization, resize
  policy) — the one thing that silently ruins an embedding bake-off if
  guessed. DINOv2-S's contract is already documented in the triage.
- **The bake-off itself**: staged (239-file corpus, 15 pair classes);
  thresholds frozen on a calibration split and evaluated on a holdout
  grouped by original work/artist.  The fixture measures per-transform
  recall, observed false matches, threshold curves, latency, and
  descriptor size — it cannot substantiate a 10⁻⁷ pair-level FMR (the
  operator's findings review, B7: 28,441 max independent pairs bounds
  the zero-false-match upper bound at ~1.05×10⁻⁴); production
  calibration needs a larger representative negative population, and
  any similarity proposal stays reviewable, never an auto-merge
  threshold.  ~30 min of CPU once downloads are permitted.

## C. Evidence only findable by hand (online, human-in-the-loop)

### 7. `d_rex_too` vs `D_rex_art`

- **Evidence**: d-rex attribution entity has the confirmed alias
  `d_rex_too` (X handle, machine-proven alias bridge, 2026-11-05); e621's
  artist record lists `D_rex_art` as its twitter link. Whether the two
  handles are the same person (rename, second account, or different
  artists) is unsettled — and `D_rex_art` is both-sources-dead today, so
  the oEmbed channel cannot answer it.
- **Online step**: wayback captures of twitter.com/D_rex_art; bios/link
  pages on gallery sites naming either handle; any d-rex interview or
  about page. Anything found lands as evidence through the normal review
  flow (discovery scan → claim → reviewed confirm).

## D. Blocked on operator assets/decisions (no online step helps)

- **q71 — legacy `likes.sqlite3`**: the only unblock for historical
  rename evidence; the file is not on this machine (searched `/mnt/*`
  and home). The importer author-fallback path is ready for it.
- **Media-harvest bound**: batch 2 raised the corpus to 123,958
  new-to-catalog sankaku md5s (128,579 swept posts with declared md5,
  4,621 known-elsewhere — the cross-platform identity signal);
  metadata-only, no media pulled.  Byte estimate from retained raw
  payloads: **114–258 GB** (median 1.19 MB / mean 2.69 MB per file).
  The number is the decision input.
- **Stuck `running` rows** (x lock-crash residue 4919, the demimond23
  crash 5030, chubb from the killed retry): left as crash evidence;
  closing them is a call — a small `catalog remote reconcile` command
  could mark interrupted runs failed if wanted.
- **Sweep population drift — scope decision (NEW, measured 2026-12-12)**:
  the sweep's own materialization feeds back into the name ranking
  (sankaku counts toward `held`), so the top-1,249 churns as it sweeps:
  **437 of the current top-1,249 are pure-sankaku names** that exist only
  because the sweep created their posts.  Consequence: 491 of the 1,239
  original danbooru/e621-derived names (held ≥ 3) have been displaced
  below the cutoff — 151 were swept before displacement, **340 were
  never swept**.  Options: (a) declare the swept population final (the
  ledger is honest either way); (b) one targeted bounded pass over the
  340 unswept originals (~680 requests at 2 pages/name); (c) raise
  `--discover-names` — rejected: the ranking keeps churning, so this
  re-authorizes scope on every run.  The margin pass over the current
  top-1,249's unswept entries completed (45 names, 84 requests, zero
  failures): the authorized top-1,249 is fully covered at the 2-page
  bound.
  **DECIDED (operator, 2026-12-12): declare the population final.**  The
  340 displaced originals stay a recorded, queryable gap (resumable
  per-name anytime) — no targeted pass, no limit raise.
