# Tasks

## 1. Disagreements projection (D1)

- [x] 1.1 `projections/attribution.py`: scan without the post-kind filter; `_endpoint` resolves work endpoints to member posts with aggregated attribution; every attribution entry carries `source_post_id` (never presented as the anchor's own); unsupported endpoint kinds counted as exclusions

## 2. e621 artist record page (D2)

- [x] 2.1 `adapters/e621/adapter.py`: artist-strategy continuation (`artist-record:<name>` token) → `/artists.json?search[name]` page; record-keyed result with URLs/other names on the entity items, `data` without the `urls` channel (no name-retrieval account-candidate promotion); no-record names complete after page 1; budgets/checkpoints/raw retention through the existing executor contract
- [x] 2.2 Diagnostic message for name-targeted artist fetches (D4)

## 3. Lead plausibility (D3)

- [x] 3.1 `discovery/orchestration.py`: handle-shaped validation for x/twitter matched URLs; implausible rejections reported as exclusions

## 4. Tests and gates

- [x] 4.1 Projection over a materialized work-level pair (member evidence, per-entry provenance, namespaces, post-level unchanged); e621 two-page lookup through the real service stack (URL-bearing entity evidence, no account candidate from name-retrieved URLs, resume at continuation, no-record completion); junk-lead rejection + valid handle pass; diagnostic message
- [x] 4.2 Gates: `uv run pytest` (full), `uv run ruff check .`, `uv run ruff format` on touched files, `uv run ty check src`
- [x] 4.3 Live verification: disagreements projection on the real catalog reports the confirmed work pair; bounded e621 `artist_exact_name` lookup for d-rex retains the record page with URLs and creates no account candidate

## Workflow follow-up

- Archive the change; sync the three deltas
- CHANGELOG.md entry under Fixed
- Close bead `data-processing-r8b`; record findings on the epic; extend the ddw integration suite with the slice-1 workflow cases
