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

### 1. Sankaku transport cap vs 100-post listing pages (live blocker: `demimond23`)

- **Evidence**: two runs failed honestly with `response_too_large` — a
  100-post page with full tag arrays exceeds the 2 MiB `MAX_RESPONSE_BYTES`
  (sankaku/config.py). The run ledger now records it (migration 0052, today);
  the artist (25 held posts) stays unscannable at this page size.
- **Online step**: one bounded probe — listing the same tag at
  `MAX_PAGE_SIZE` 50 (or 25) and measuring response size. Sankaku's API
  takes a `limit` param; the config already has the knob.
- **Candidate solutions**: (a) smaller page size for sankaku listings
  (more requests per name, still bounded); (b) raise the byte cap locally
  (risk: unbounded provider payloads); (c) accept an unscannable set —
  the ledger already fails honestly, so the catalog is correct either way.
- **Owner**: operator decision after the probe; the probe itself is ~2
  requests.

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
- **Candidate solution**: a second-source profile acquisition operation
  (same shape as `check_existence`: new op value, own adapter identity,
  migration 0053+). Until a source is measured, nothing to build.
- **Owner**: I run the survey/measurement once the sweep quota window
  allows (it costs requests); op-value design follows the measured source.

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
- **Candidate solution**: classify the 404 payload as terminal in the post
  path (mirror `fetch_profile`'s explicit `code == 404` handling); the 42
  accounts then settle as dead posts alongside the existing 22, closing the
  x-posts residual to zero retries.  Filed as a bug bead.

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
- **The bake-off itself**: staged (239-file corpus, 15 pair classes,
  thresholds at fixed pair-level FMR 10⁻⁷ on labeled negatives); ~30 min
  of CPU once downloads are permitted.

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
- **Media-harvest bound**: 95,799 new-to-catalog sankaku md5s are
  metadata-only; no media pulled. The number is the decision input.
- **Three stuck `running` rows** (x lock-crash residue 4919, the
  demimond23 crash 5030, batch-2's killed in-flight run): left as crash
  evidence; closing them is a call — a small `catalog remote reconcile`
  command could mark interrupted runs failed if wanted.
- **Sweep batch 2 relaunch (~218 names)**: resumable by design, but the
  catalog is single-writer — while a sweep runs, review decisions cannot
  commit. Sequence it around the operator's review pass, not alongside it.
