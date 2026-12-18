# Tasks

## 1. Interleaved acquisition module

- [x] 1.1 Implement `interleaved.py`: deterministic post selection (image occurrence with remote URL, no linked asset), per-item prior-completion skip before refresh spend, refresh→download interleave via injected sync service, per-item failure containment, batch item/byte/time caps checked between items
- [x] 1.2 Implement the works report: pre-batch snapshot of verified MD5 values, distinct-newly-verified count over the batch's successful items

## 2. CLI surface

- [x] 2.1 Register `catalog assets download-fresh` (catalog, --media-root, --platform, --max-items, --max-total-bytes, --max-seconds, --json) wiring `adapter_construction(platform)` + `MetadataSyncService` + `AcquisitionService`
- [x] 2.2 Document the command in `docs/tools/media-catalog.md`

## 3. Tests

- [x] 3.1 Pin the interleave order with a mock transport: post N's download is requested after post N's refresh and before post N+1's refresh
- [x] 3.2 Pin skip semantics (already-verified post never issues a refresh), failure containment (a dead item continues the batch), and the budget boundary stop
- [x] 3.3 Pin the works report: a mirror of an already-verified work does not inflate the distinct-newly-verified count
- [x] 3.4 CLI dispatch test (command routes to the operation with resolved platform factory)

## 4. Verification

- [x] 4.1 Full gates: pytest, ruff check, ruff format, ty
- [x] 4.2 Bounded live smoke against the catalog (3 items, byte-capped) with the works count reported
