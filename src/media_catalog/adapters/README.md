# adapters

Bounded provider adapters and their shared contracts. Each adapter implements the
provider-neutral `Adapter`/`LookupAdapter` protocols against one provider's documented
API: request rendering, typed status outcomes, and strict normalization that preserves
native provider facts without inferring review conclusions. Adapters never make media
requests — returned URLs are occurrence/variant metadata only.

## What belongs here / what does not

- Belongs: per-provider request/normalize logic, wire-shape coercion, credentials,
  instance/config tables, the construction factory, health checking, fixture loading.
- Does not: run orchestration and budgets (`remote_sync/`), raw retention (`remote_sync/
  persistence.py` through `writer`), URL recognition (`links.py` — adapters consume it),
  index building (`search_index/`).

## Module organization

- `contracts.py` — the shared value types: `AdapterRequest`, `ResponseEnvelope`,
  `AdapterFailure`/`AdapterOutcome`, `Continuation`, `NormalizedItem`/`NormalizedPage`,
  lookup plan/material types, plus shared helpers `utc_now()`, `stable_id()`,
  `status_failure()` (plain status→failure mapping; providers with extra semantics keep
  their own branches first).
- `credentials.py` — the shared env-pair resolution (`env_pair`, `optional_env_pair`):
  fully absent is anonymous where the provider allows it, exactly-one-set refuses with
  `configure both X and Y` (message pinned by tests).
- `factory.py` — `adapter_construction(platform)`: the single per-platform real-adapter
  construction plus pacing floors. Every entry point constructs adapters here.
- `doctor.py` — offline fixture replay over every registered surface plus opt-in live
  probes with per-family credential policy (`catalog adapter-doctor`).
- `fixtures.py` — the fixture-suite manifest loader (format version 1).
- `pixiv/`, `e621/`, `gelbooru/`, `danbooru/`, `sankaku/`, `pawchive/`, `x/` — per-provider
  packages: `adapter.py` (transport + normalization), `config.py` (instances, versions,
  limits), `credentials.py` (typed pairs; never persisted or logged). Sankaku/gelbooru
  add `capture.py`/`html_adapter.py`/`redaction.py` for their HTML surfaces; `x/` wraps
  `x_likes.provider.FxTwitterClient` for single-post anonymous retrieval with raw-envelope
  tombstone retention.

## Contracts and invariants

- Fail-closed normalization: unknown wire shapes fail as `MALFORMED_RESPONSE`, never
  invented categories (e.g. e621's flat tags land as `unknown`).
- Wire migrations coerce new shapes onto legacy container fields single-path
  (e.g. e621's `files` object, 2026-12-19); malformed shapes still fail closed.
- `adapters/gelbooru/redaction.py` sanitization and credential `secret_values()` are
  the only sanctioned ways credential material is touched.

## Dependencies

`links` (URL recognition in `e621/shapes.py`) and nothing else in-package.

## Associated tests

Per-provider files (`tests/test_<provider>_adapter.py`, `test_gelbooru_*`,
`test_e621_*`, `test_pixiv_*`, …), `test_adapter_contracts.py`,
`test_adapter_contract_characterization.py`, `test_doctor.py`, plus fixture suites in
`tests/fixtures/metadata_adapters/` (see its README for the manifest format) and the
gelbooru fixture contract in `docs/plans/gelbooru-fixture-contract.md`.
