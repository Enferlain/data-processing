# Open investigations — solution-oriented research findings (revision 2)

**Date:** 2026-12-12  
**Project:** `Enferlain/data-processing`  
**Reviewed checkpoint:** [`336cf616`](https://github.com/Enferlain/data-processing/commit/336cf616)  
**Companion document:** `OPEN-INVESTIGATIONS.md`

This revision prioritizes working implementation paths, upstream downloader precedents, and bounded experiments that remove current technical limitations. It supersedes the earlier policy-gated recommendations. This note records external research, source-code findings, and recommended next actions. Catalog counts are taken from the supplied checkpoint, not independently reproduced. No models or media were downloaded, no paid requests were made, and no live catalog data was changed.

## Executive summary

- Historical evidence explicitly links `d_rex_too` to `D_rex_art` as an alternate account; the latter's stable X ID is still unknown.
- The 195 distinct live X profile lookup misses need a stable-ID acquisition fallback, not another existence-only check. Test guest libraries; inexpensive commercial APIs remain an option.
- Sankaku's response cap is configurable. Probe a smaller page and a larger finite byte cap before selecting a policy; make sweep coverage page-size-aware.
- The 42 residual X post accounts expose a verified FxTwitter parser bug: application-level 404 responses become generic retryable errors.
- Gelbooru original-media acquisition: use gallery-dl and Imgbrd-Grabber as concrete implementation references; test a provider-specific request profile using the post URL as Referer, validated original-file URLs, and bounded streaming. Existing downloader support is a technical precedent, not a blanket authorization for every use.
- RDCD: export the inference-only EfficientNet-B0 student encoder in an isolated conversion environment; the absence of an upstream ONNX artifact is not a technical blocker. The student architecture and GeM pooling are available in source.
- The DINOv3-S ONNX preprocessing contract is documented. The proposed fixture benchmark cannot substantiate a pair-level false-match rate of 10⁻⁷.

## A. Provider behavior

### A1. Sankaku transport cap (`demimond23`)

**Status:** source inspected; live probe outstanding.

The 100-post listing response exceeds the existing 2 MiB limit. `SankakuInstance` already supports configurable `page_size` and `max_response_bytes`; the adapter passes the page size as the API's `limit` parameter.

| Probe | Page size | Response cap | Purpose |
|---|---:|---:|---|
| A | 50 | 2 MiB | Determine whether smaller pages fit the current cap |
| B | 100 | 8 MiB | Preserve listing efficiency with a larger finite cap |

Prefer B if it succeeds without unusual memory or payload behavior. Consider 25-post pages if 50 still fails. Record response bytes, returned records, continuation, request count and termination status. Do not remove the cap.

Two implementation details:

1. The adapter checks `len(response.content)` after the body has been received. This constrains accepted payloads, not peak download memory. Bounded streaming would enforce the cap during retrieval.
2. A two-page run at 25 posts/page is not equivalent to a two-page run at 100 posts/page. Persist the listing configuration or an equivalent coverage measure when deciding whether a previous sweep satisfies the new request. Preserve checkpoint compatibility and resume where possible rather than fetching the same initial pages.

Sources:
- [Sankaku configuration](https://github.com/Enferlain/data-processing/blob/336cf616/src/media_catalog/adapters/sankaku/config.py)
- [Sankaku adapter](https://github.com/Enferlain/data-processing/blob/336cf616/src/media_catalog/adapters/sankaku/adapter.py)
- [Artist sweep](https://github.com/Enferlain/data-processing/blob/336cf616/src/media_catalog/remote_sync/artist_sweep.py)
- [gallery-dl Sankaku extractor](https://github.com/mikf/gallery-dl/blob/master/gallery_dl/extractor/sankaku.py)

#### Production design if the first probe succeeds

Use a configurable 8 MiB metadata cap for normal 100-post listings (subject to the live result). On `response_too_large`, optionally retry **the same continuation** at a smaller page size (50, then 25, then 10), with every attempt charged to the existing request ledger and total budget. First verify that Sankaku cursors remain valid when `limit` changes; if not, restart the listing with the smaller size and deduplicate post IDs. Implement a bounded streaming reader that counts decoded bytes as well as respecting an advertised Content-Length; never rely solely on the header. Record page size and distinct records reached, not only page count, when deciding prior sweep coverage. Deeper sweeps should resume from committed compatible checkpoints (`MetadataSyncService` already exposes `resume_from_run_id`) rather than repeat the initial pages. The existing transport cap is a configurable engineering constraint, not a reason to mark an artist permanently unscannable.

### A2. X profile-lookup misses: stable numeric IDs

**Status:** candidates identified; comparative live test outstanding.

The checkpoint reports 195 distinct handles with positive X oEmbed results out of 260 FxTwitter lookup misses (75%). The review queue contains 196 live-lookup-miss propositions because more than one claim can refer to a handle. oEmbed is an existence signal, not proof of ownership or a stable-ID resolution channel.

| Candidate | Auth | Stable ID potential | Recommendation |
|---|---|---|---|
| [twitter-username](https://github.com/binarykernal/twitter-username) ([PyPI](https://pypi.org/project/twitter-username/)) | Guest | Yes | Test first; Python-native, MIT code license |
| [Rettiwt-API](https://github.com/Rishikant181/Rettiwt-API) | Guest mode documented | Yes | Test second |
| X syndication timeline | Anonymous | Potentially | Probe, but availability/rate limiting is uncertain |
| X oEmbed | Anonymous | Generally no | Already integrated; retain as existence signal |
| [TwitterAPI.io](https://twitterapi.io/) | API key | Yes | Low-cost fallback |
| [Official X API](https://docs.x.com/) | API key | Yes | Supported alternative |

Example isolated test (verify package source and CLI options before execution):

```bash
uvx --from twitter-username==0.1.0 twitter-username M_tomoyohi --raw
```

Syndication surface to probe (not a verified working endpoint):

```text
https://syndication.twitter.com/srv/timeline-profile/screen-name/M_tomoyohi
```

Benchmark 30–50 representative handles, including known live FxTwitter misses (`M_tomoyohi`), known stable-ID controls, historical claims and both-source lookup misses. Measure ID agreement, returned-handle agreement, profile metadata and URL extraction, rate limits, authentication, failure modes, and shared backend dependencies. A successful response must contain the requested account or be explicitly classified as a mismatch; never silently equate usernames with numeric identities.

If free providers fail, the earlier pricing research indicates these illustrative usage costs for 196 successful lookups:

| Service | Unit rate | Total |
|---|---:|---:|
| TwitterAPI.io | $0.00018 | $0.03528 |
| Official X API | $0.01 | $1.96 |

Verify current billing terms, minimum funding, credits, and failed-request charging before spending. TwitterAPI.io advertised free signup credits; eligibility is not independently verified. Obtain operator approval before incurring costs or supplying credentials.

Pricing sources: [TwitterAPI.io detailed pricing](https://twitterapi.io/pricing/details), [X API pricing](https://docs.x.com/x-api/getting-started/pricing).

Integration requirements: bounded/resumable acquisition, independent raw provenance and provider-specific cooldowns; preserve conflicting observations; extract reciprocal links; do not bind or confirm automatically. Reuse the existing `FETCH_ACCOUNT` operation if the adapter contract supports it; a new operation/migration is only necessary if the semantics actually differ. Refresh the review projection after external acquisition.

#### Additional solution paths after source inspection (revision 2)

**Guest GraphQL client, not just another embed.** The actual [twitter-username client source](https://github.com/binarykernal/twitter-username/blob/main/src/twitter_username/client.py) implements `UserByScreenName` and `UserByRestId`; it derives query IDs from the current web bundle and caches bootstrap state per `Client`. This is a direct logged-out profile lookup rather than an FxTwitter wrapper. Pin and inspect the package, benchmark a reused `Client` rather than bootstrapping once per handle, and capture raw results plus transport errors. The source claims single-request lookups after initial setup; measure that in practice. Its public README documents CLI batch arguments and `--raw` output. Rettiwt guest mode may share upstream GraphQL failure modes, so treat it as a different client rather than independent proof.

**Existing authenticated downloader as optional fallback.** gallery-dl's X extractor also resolves screen names to numeric IDs via `UserByScreenName` (see [implementation discussion](https://github.com/mikf/gallery-dl/issues/9566) and [stable ID support discussion](https://github.com/mikf/gallery-dl/issues/980)). Test its current user lookup on a known profile, without downloading media. If the operator already uses it with their own X account, an optional credential-backed connector may be worthwhile. Do not require the user to share credentials or make authenticated access a default requirement.

**Post-first recovery is a separate acquisition path.** The existing FxTwitter post endpoint has proven much higher yield than its profile endpoint in this catalog. Before making more profile requests, join the unresolved handle set against retained Danbooru/e621/Sankaku source URLs, existing X post IDs, and the archived URL indexes. Extract only valid public `/status/{id}` references, dedupe IDs, and submit a small bounded selection of known posts per handle through the existing post acquisition flow. Validate returned post ID, returned author ID and handle. If the author was renamed, retain the old URL and current author separately; the URL's textual handle is not proof of historical ownership. This can recover IDs even when handle lookup fails, and does not depend on profile search working. For historical posts that cannot be fetched, retain the source claims and try another existing tweet-data provider rather than fabricating an ID.

**Batch service fallback.** [Sorsa API](https://docs.sorsa.io/pricing) documents a flat per-request model and `/info-batch` for multiple usernames, while [its endpoint catalog](https://api.sorsa.io/endpoints) advertises up to 400 profiles per call. Some older documentation specifies 100, so use batches of at most 50–100 until the active contract is verified. Full profiles include numeric IDs and bio URLs ([reference](https://github.com/Sorsa-io/sorsa-x-api-skill/blob/main/references/api-reference.md)). The service advertises free initial requests; verify account terms before use. This may resolve the entire outstanding population in only a few calls, without repeated per-user profile probes. TwitterAPI.io remains another option. Do not assume providers return fresh data; compare current username, stable ID, timestamp and profile fields against controls.

**Recommended benchmark sequence:** (1) resolve known post URLs locally; (2) test direct guest client and Rettiwt on 10 known misses + 5 known IDs, then 30–50 representative cases; (3) if needed, test the existing downloader with operator-configured authentication or a small authorized batch API trial; (4) acquire all eligible unresolved handles with the measured winner. Reuse `FETCH_ACCOUNT` with per-transport provenance, and add an optional separate path for existence checks only. Include failed-result cooldowns and new-claim eligibility. No identity auto-confirmation.

### A3. FxTwitter residual post failures

**Status:** bug independently confirmed in pushed source; fix outstanding at reviewed checkpoint.

`normalize_fxtwitter()` extracts `status` or `tweet` before classifying the response code. A payload such as:

```json
{"status": null, "code": 404}
```

therefore raises `ProviderError` rather than `ProviderUnavailable`. The acquisition layer treats it as retryable. The profile path already explicitly handles `code == 404`.

Fix the post parser to recognize application-level 404 before the missing-status error. Retain the raw payload; keep the outcome provider-scoped (post lookup unavailable, not proof of deletion or of a dead author account). Add regression coverage for HTTP 200 carrying an application-level 404, null-status payloads, existing tombstones, malformed responses, and genuine transient errors. Retry the residual batch once fixed and report the terminal versus retryable distribution.

Source: [`src/x_likes/provider.py`, normalize_fxtwitter](https://github.com/Enferlain/data-processing/blob/336cf616/src/x_likes/provider.py#L189).

### A4. Gelbooru original-media acquisition (3xv): concrete implementation paths

**Status:** working downloader precedents and source behavior verified; the project's own original-file smoke test remains to be run. Do not close this investigation on the basis of the previous default-UA HTML response.

#### Existing implementations to study

- [gallery-dl Gelbooru extractor](https://github.com/mikf/gallery-dl/blob/master/gallery_dl/extractor/gelbooru.py): uses the JSON DAPI with `api_key` and `user_id`, obtains the provider's `file_url`, handles single posts and tag listings, and has special video URL fallback logic. In `_file_url`, `.mp4`/`.webm` posts try a WebM path constructed from the preview host and declared MD5 while retaining the API URL as fallback. This is a useful candidate-selection precedent, not evidence that every derived URL is the original byte sequence.
- [gallery-dl configuration](https://gdl-org.github.io/docs/configuration.html): configurable Referer, UA, headers, authentication, rate limiting, partial files, file-size bounds, and HTTP/HTML validation. See also its [default configuration](https://github.com/mikf/gallery-dl/blob/master/docs/gallery-dl.conf).
- [Imgbrd-Grabber commit e36d258](https://github.com/Bionus/imgbrd-grabber/commit/e36d258517d119f2e909101044e8e00bd07c923e): explicitly changes default preview Referer to the listing page and original-image Referer to the details page. The triggering [issue #3660](https://github.com/Bionus/imgbrd-grabber/issues/3660) concerned Realbooru, not Gelbooru; it is a relevant generic booru transport precedent. Grabber's release notes also list Gelbooru parsing and API fixes ([releases](https://github.com/Bionus/imgbrd-grabber/releases)).
- [hydownloader](https://github.com/hyuugi/hydownloader): another catalog/downloader architecture using gallery-dl; Gelbooru is supported. It demonstrates that discovery/downloading can be delegated independently of a catalog's internal data model.

#### First experiment: use an already-known, ordinary public Gelbooru post

Keep the original study's known failed post IDs rather than choosing a new large random population. Start with one previously failed still image, one ordinary JPEG/PNG control, and one video if the existing study contains one. Use the same user-supplied credentials, if necessary, as the existing metadata adapter, never write them to logs. Compare:

| Variant | Request context | What it establishes |
|---|---|---|
| A | Existing native client's exact original `file_url` | Reproduce the baseline failure |
| B | Same URL with the actual originating post/details URL as Referer | Isolate the relevant request context |
| C | B plus the already-tested browser-compatible UA | Reproduce the observed working request combination |
| D | Current pinned gallery-dl on the same post | Independent downloader control and URL selection |
| E | Explicit original link from the public post page, when different from DAPI | Determine whether the URL itself is stale, a sample, or a redirect |

Metadata/URL-only comparison (no media download):

```bash
# Substitute an already known, accessible post URL from the catalog.
POST_URL='https://gelbooru.com/index.php?page=post&s=view&id=POST_ID'
uvx gallery-dl --dump-json "$POST_URL"
uvx gallery-dl --get-urls "$POST_URL"
```

Pin the working version, pass any required Gelbooru API configuration through a private local configuration file, and do not expose credentials in diagnostics. When the operator enables a bounded media probe, run gallery-dl on the same single post into an isolated temporary directory with a file-size ceiling and HTML validation. Record actual final URL (with secret query parameters redacted), redirect chain, status, Content-Type, bytes, declared MD5, computed MD5/SHA-256, elapsed time, and whether the file is a valid original. Do not treat HTTP 200 as success when the payload is HTML.

#### Native implementation (preferred after the control succeeds)

1. Retain the canonical post URL, provider-declared original URL, sample/preview URLs and expected digest as distinct fields. Select the original only; never silently store a thumbnail or video transcode as the original.
2. Add a provider-specific media request context with Referer = actual canonical post URL and configurable UA. Reuse the existing successful request context and normal session/credentials when required. Do not hardcode a personal browser session or secrets. Validate hosts and every redirect; do not forward API credentials to unrelated CDN hosts.
3. Stream into a temporary file with a per-file and total byte limit, timeout, normal provider pacing, and `Retry-After` handling. Reject HTML/challenge responses, invalid media and unexpected redirects. A rejected request is a distinct transport result, not a missing post.
4. Verify the computed MD5 against the declared MD5 where an original is expected; compute SHA-256 for the content-addressed store. Record declared vs verified hashes separately. If a valid file differs, retain the mismatch as evidence, not as the advertised original. Atomic finalize only after validation.
5. If the stored URL is stale, reacquire that post's metadata or its public original link once. Try a documented alternative original URL if present. A valid sample or transformed representation may be useful for similarity, but must be stored as such.
6. Use bounded, resumable attempts and retain provider-specific failure status. Do not repeatedly retry a terminal refusal; leave other sources and manually imported media available.

#### Fallback architecture

If native acquisition is substantially more complex than gallery-dl, support an optional external-downloader adapter: invoke a pinned CLI on one explicit post, capture structured metadata and an isolated output directory, verify and ingest the downloaded file through the normal catalog writer. The catalog retains authority over deduplication, provenance, budgets and identity decisions. No need to reimplement every downstream site's transport quirks. Inspect gallery-dl's GPL terms before copying source code into the project; calling a separately installed tool or independently implementing the observed protocol are different integration choices.

The general website terms and API documentation are operational context, not a reason to stop researching downloader implementations. Existing software does not establish blanket permission for all content or access methods. Support ordinary user-accessible originals and user-supplied credentials, with conservative resource bounds and honest refusal handling.

## B. Model tooling and similarity calibration

No weights or model files were downloaded, respecting the existing no-download directive.

### B5. RDCD ONNX export and licensing

**Status:** no verified third-party ONNX export found; checkpoint licensing unresolved.

The official [RDCD repository](https://github.com/juntae9926/RDCD) provides EfficientNet-B0-based checkpoints:

| Descriptor dimension | Parameters | Published µAPsn |
|---:|---:|---:|
| 64 | 4.7M | 53.5 |
| 128 | 4.7M | 61.1 |
| 256 | 4.7M | 65.7 |

These are the authors' benchmark results, not results from our artwork fixture corpus. The repository code is MIT-licensed. Do not infer the checkpoint license or downstream rights from that alone: separately check weight terms and SSCD teacher/training dependencies. `TRIAGE.md` currently groups RDCD with noncommercially licensed descriptors; revisit that conclusion based on actual weight terms.

If licensing is suitable and downloads are authorized, a one-time isolated PyTorch export is reasonable. Validate ONNX output numerically against the original model and document exact preprocessing, descriptor dimensions, normalization, checkpoint hash, opset, and conversion tool versions. PyTorch need not become a permanent catalog dependency.

Sources: [RDCD repository](https://github.com/juntae9926/RDCD), [project triage](https://github.com/Enferlain/data-processing/blob/336cf616/docs/research/TRIAGE.md).

#### Concrete ONNX conversion path (revision 2)

The upstream source makes an inference-only export feasible without porting the training pipeline or installing the full research dependency set. Inspected files:

- [`rdcd/models/model.py`](https://github.com/juntae9926/RDCD/blob/main/rdcd/models/model.py): `get_encoder` constructs the CNN student from torchvision EfficientNet-B0, with its classifier output set to `kd_dim` (default 512), replaces average pooling with `GlobalGeMPool2d`, then applies a linear `projector` from `kd_dim` to `dim`. Forward returns normalized backbone features and normalized compact embeddings.
- [`rdcd/models/gem_pooling.py`](https://github.com/juntae9926/RDCD/blob/main/rdcd/models/gem_pooling.py): GeM clamps spatial features to 1e-6, raises to `p`, averages spatial dimensions, then raises to 1/p (`p=3` default).
- [`rdcd/models/moco.py`](https://github.com/juntae9926/RDCD/blob/main/rdcd/models/moco.py): the evaluation branch returns the query encoder's compact descriptor, not the teacher, momentum encoder or training queue.
- [`ndec_eval.sh`](https://github.com/juntae9926/RDCD/blob/main/ndec_eval.sh): published evaluation example uses 224 input and `preserve_aspect_ratio=false`. The script contains stale module/argument names; use it as intent, not a guaranteed runnable script. Confirm the exact evaluation preprocessing separately, including resize, interpolation, RGB and normalization. Training settings use ImageNet mean/std; do not silently assume all evaluation variants are identical.

**Implementation sketch** (not a tested converter; checkpoint state dict and exact hparams must be inspected first):

```python
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import efficientnet_b0


class GeM(nn.Module):
    def __init__(self, p=3.0):
        super().__init__()
        self.p = p

    def forward(self, x):
        return x.clamp_min(1e-6).pow(self.p).mean((-2, -1)).pow(1 / self.p)


class RDCDInference(nn.Module):
    def __init__(self, kd_dim=512, dim=256, p=3.0):
        super().__init__()
        self.backbone = efficientnet_b0(weights=None, num_classes=kd_dim)
        self.backbone.avgpool = GeM(p)
        self.projector = nn.Linear(kd_dim, dim)

    def forward(self, pixel_values):
        return F.normalize(self.projector(self.backbone(pixel_values)), dim=1)
```

The exporter must inspect checkpoint keys and hyperparameters, explicitly select the **query student** `encoder_q` state (actual prefix may vary), map only `backbone.*` and `projector.*` to this module, and load strictly. Do not silently drop missing keys or take the momentum encoder. Use a safe weights-only load when possible; don't blindly execute serialized research checkpoints. Verify shape and normalization against the original evaluation model on the same tensors. Then export `eval()` on CPU with `pixel_values` and `embedding` names, opset 17/18 and dynamic batch only, or an explicitly fixed batch-1 graph if simpler; validate with ONNX checker and ONNX Runtime. Compare cosine agreement and pair ordering across representative fixtures, not only one random tensor. For the 256-dimensional model the raw float32 descriptor is 1,024 bytes/image (512 bytes at float16, subject to accuracy checks).

Use a temporary conversion environment with CPU torch/torchvision, ONNX and ONNX Runtime. No need for PyTorch Lightning, CUDA, teachers, Faiss or full training dependencies in the production catalog. Record source checkpoint digest, model version, exact preprocessing, export command and output hash. If upstream weight redistribution terms are unclear, distribute the converter and let users obtain their own weights; do not bundle the checkpoints until terms are confirmed. If this particular checkpoint cannot be loaded reproducibly, the compact CNN student can still be investigated as a separate model path, not a reason to discard the entire ONNX approach.

### B6. DINOv3-S ONNX preprocessing contract

**Status:** documented model-card contract identified; runtime validation outstanding.

Model: [aloxaf/dinov3-small-onnx](https://huggingface.co/aloxaf/dinov3-small-onnx).

| Property | Contract |
|---|---|
| Input | `pixel_values` |
| Type | float32 |
| Shape | `[B, 3, 224, 224]` |
| Color | RGB |
| Resize | Shortest edge to 256, bicubic |
| Crop | Center crop, 224 × 224 |
| Mean | `[0.485, 0.456, 0.406]` |
| Standard deviation | `[0.229, 0.224, 0.225]` |
| Output | `patch_tokens` |
| Shape | `[B, 196, 384]` |
| ONNX opset | 18 |

Rescale RGB values to [0,1] before normalization and convert to NCHW. The output is a 14 × 14 grid of 384-dimensional patch descriptors (CLS and four register tokens excluded). The model card describes spatial pooling to 4 × 4 region descriptors with L2 normalization outside the ONNX graph. Confirm actual tensor signatures and batch support once the file is acquired.

Compare global pooling, spatial pooling, and regional matching separately. Include aspect-ratio-preserving padded input as a distinct experimental variant: center crop may discard useful image content. Record preprocessing in the fingerprint/model version, and do not mix descriptors generated by incompatible variants.

DINOv3 uses Meta's custom [DINOv3 license](https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md), not Apache 2.0. DINOv2-S ([SpatialHub/dinov2-onnx](https://huggingface.co/SpatialHub/dinov2-onnx)) remains a separate baseline. Verify upstream model and export licenses independently.

### B7. Statistical limitation of the similarity bake-off

The proposed 239-file fixture and 15 pair classes are useful for measuring relative robustness and selecting candidate methods. They cannot establish a production pair-level false-match rate (FMR) of 10⁻⁷.

Even if every possible unordered pair were a negative:

- Maximum pairs: 239 × 238 / 2 = 28,441.
- With zero observed false matches, approximate one-sided 95% upper bound (rule of three): 3 / 28,441 ≈ 1.05 × 10⁻⁴.
- To support an FMR of 10⁻⁷ with zero observed false matches at that confidence requires approximately 30 million **independent** negative comparisons.

Actual negatives are fewer and correlated (same source images, transformations, artists and motifs). Simply generating 30 million correlated pairs does not establish that confidence either.

Recommended evaluation:

1. Use the existing fixture for positive recall per transformation class, observed negatives, threshold curves, latency, descriptor/storage size, and failure analysis.
2. Freeze thresholds on calibration data and evaluate on separate holdout sets grouped by original work/artist to reduce leakage.
3. Build a larger representative negative population, including visually similar hard negatives, before production calibration. Distinguish representative-population estimates from deliberately enriched hard-negative tests.
4. Report uncertainty and empirical false matches; do not claim a validated 10⁻⁷ FMR from the small fixture.
5. Keep similarity proposals reviewable rather than using an unvalidated threshold to merge works automatically.

## C. Historical artist evidence

### C1. `d_rex_too` vs `D_rex_art`

**Status:** historical self-attribution evidence located; stable-ID resolution remains open.

The third-party historical Twitter analytics record [SPEAKRJ — d_rex_too](https://www.speakrj.com/audit/report/d_rex_too/twitter), dated January 26, 2023, preserves the biography containing the text `Alt - @D_rex_art`.

Interpretation:

- Strong historical evidence that the artist identified `D_rex_art` as an alternate account.
- Separate accounts are plausible given the wording, but this is not proof of distinct stable IDs, nor proof that the handles are a rename of one account.
- The numeric ID of `D_rex_art` remains unknown. Its current lookup status does not invalidate the historical attribution.
- This is third-party retention of an apparent self-declaration, not an original authenticated X snapshot. Preserve the source and uncertainty explicitly.

Retain source URL, historical record date, retrieval date, exact excerpt, declaring handle and claimed alternate handle, and source class. Use the existing evidence/review workflow. Do not manufacture a numeric ID, bind a handle solely because of the biography, or automatically merge accounts. A reviewed historical handle/alias claim should remain distinct from stable-account membership.

#### Further historical-ID recovery

The alternate-account declaration resolves a meaningful artist attribution question without requiring the account to still exist. To pursue the numeric ID, search the existing offline booru source URLs and legacy public post archive for exact `D_rex_art/status/` URLs or explicit `twitter.com/i/user/<numeric-id>` links. Resolve a bounded set of surviving public post IDs with the post-first path described above; inspect retained original-author objects or independently archived historical profile/post metadata. Archive snapshots can preserve the handle and ID together, but a tweet snowflake is a post ID, not an author ID. If this evidence cannot be recovered, add or use a reviewed historical handle claim attached to the artist, with source date and no fabricated stable ID. A separate judgment about historical attribution is useful even without identity membership of a stable account.

## D. Operator assets and decisions

| Item | Recommendation |
|---|---|
| Legacy `likes.sqlite3` (q71) | Still blocked on the original asset; no online substitute established |
| Remaining ~218 artist names | Complete bounded metadata sweep; keep initial artist population stable |
| 95,799 unmatched Sankaku posts | Count distinct declared hashes and estimate bytes; don't equate posts/new hashes with new artworks |
| Media harvest | After deduplication and overlap analysis, start with a bounded representative pilot (previous suggestion: 500 unique files, 2 GiB ceiling); require operator approval |
| Stuck runs | Verify no live owner, then reconcile as interrupted/failed with diagnostic history and checkpoints intact; do not delete records |
| Single-writer constraint | Sequence review writes and acquisition safely; restart/refresh UI after schema and external acquisition changes |

The existing work graph already consumes declared MD5 values. Run cross-platform overlap/identity discovery over the expanded metadata corpus before spending bandwidth downloading media. Provider-declared matching hashes are evidence, not locally verified file hashes. Deduplicate work components and keep attribution provenance distinct from identity membership.

## Suggested execution order

1. Fix FxTwitter's terminal-post parser bug and finish the residual batch.
2. Probe Sankaku response limits and complete the remaining metadata sweep.
3. Benchmark stable-ID X fallbacks; if free sources fail, consider an explicitly approved low-cost API.
4. Retain d-rex's historical alternate-account evidence.
5. Integrate and measure the metadata-only work-graph/artist overlap, deduplicate harvest candidates, and estimate storage.
6. Resolve RDCD/DINOv3 licensing and authorize model downloads if appropriate; run the fixture bake-off with honest statistical limits.
7. Run a small operator-approved media pilot, including a Gelbooru original-file transport control; scale based on measured genuinely new content and provider-specific runtime outcomes.

**Open constraints:** the public source implementations were inspected, but no live provider/media/model probe was executed in the user's environment, no model weights or media were downloaded, no payment was made, and no catalog data was changed. The new paths are implementation-ready investigations, not claims that they already succeeded. Ordinary user-accessible content, safe credential handling, validation, bounded requests and honest failures are design requirements rather than reasons to abandon provider support.
