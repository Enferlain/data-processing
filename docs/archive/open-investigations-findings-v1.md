# Open investigations — research findings

**Date:** 2026-12-12  
**Superseded:** by [`OPEN-INVESTIGATIONS-FINDINGS-v2`](../research/OPEN-INVESTIGATIONS-FINDINGS-v2.md)
  (2026-12-12), which replaced the earlier policy-gated recommendations; kept verbatim.

**Project:** `Enferlain/data-processing`  
**Reviewed checkpoint:** [`336cf616`](https://github.com/Enferlain/data-processing/commit/336cf616)  
**Companion document:** `OPEN-INVESTIGATIONS.md`

This note records external research, source-code findings, and recommended next actions. Catalog counts are taken from the supplied checkpoint, not independently reproduced. No models or media were downloaded, no paid requests were made, and no live catalog data was changed.

## Executive summary

- Historical evidence explicitly links `d_rex_too` to `D_rex_art` as an alternate account; the latter's stable X ID is still unknown.
- The 195 distinct live X profile lookup misses need a stable-ID acquisition fallback, not another existence-only check. Test guest libraries; inexpensive commercial APIs remain an option.
- Sankaku's response cap is configurable. Probe a smaller page and a larger finite byte cap before selecting a policy; make sweep coverage page-size-aware.
- The 42 residual X post accounts expose a verified FxTwitter parser bug: application-level 404 responses become generic retryable errors.
- Gelbooru's general ToS and API documentation do not establish permission for automated original-media harvesting. Keep this channel disabled pending clarification.
- RDCD has no verified third-party ONNX export; revisit the distinction between its MIT code license and checkpoint licensing.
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

### A3. FxTwitter residual post failures

**Status:** bug independently confirmed in pushed source; fix outstanding at reviewed checkpoint.

`normalize_fxtwitter()` extracts `status` or `tweet` before classifying the response code. A payload such as:

```json
{"status": null, "code": 404}
```

therefore raises `ProviderError` rather than `ProviderUnavailable`. The acquisition layer treats it as retryable. The profile path already explicitly handles `code == 404`.

Fix the post parser to recognize application-level 404 before the missing-status error. Retain the raw payload; keep the outcome provider-scoped (post lookup unavailable, not proof of deletion or of a dead author account). Add regression coverage for HTTP 200 carrying an application-level 404, null-status payloads, existing tombstones, malformed responses, and genuine transient errors. Retry the residual batch once fixed and report the terminal versus retryable distribution.

Source: [`src/x_likes/provider.py`, normalize_fxtwitter](https://github.com/Enferlain/data-processing/blob/336cf616/src/x_likes/provider.py#L189).

### A4. Gelbooru original-media fetch policy (3xv)

**Status:** explicit authorization for automated original-media downloads not established.

The general ToS restrict automated retrieval/indexing, while the API documentation explicitly describes automated API access. API access does not necessarily authorize bulk CDN/original downloads. The observed difference between default-UA requests and browser Referer/UA requests establishes technical behavior only, not permission.

Keep automated original-media harvesting disabled for this provider until the applicable policy or permission is clarified. Do not interpret the header workaround as permission. Other providers require their own policy review.

Sources: [Gelbooru ToS](https://gelbooru.com/tos.php), [Gelbooru API documentation](https://gelbooru.com/index.php?page=wiki&s=view&id=18780).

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
7. Run a small media pilot only after explicit approval and provider-policy checks; scale based on measured genuinely new content.

**Open constraints:** live provider probes, local catalog execution, model-file validation, paid API funding and Gelbooru permission were not completed by this research. The note records recommendations rather than authorizing any of those actions.
