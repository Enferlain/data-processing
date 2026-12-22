# Tests

The test suite is flat in `tests/` (144 files, ~1700 tests). Names encode the
subsystem they exercise (`test_e621_adapter`, `test_library_expansion_planning`,
`test_media_acquisition_service`, …) — about 90% carry a subsystem prefix, and
pytest's flat discovery is the coverage guarantee this repository relies on, so
tests are intentionally not split into per-subsystem directories.

## Running

```bash
uv run pytest                      # complete suite (CI gate; offline, ~16 min)
uv run pytest tests/test_e621_adapter.py        # one file
uv run pytest tests/test_e621_adapter.py -k lookup   # one test by name
uv run pytest -k "library_expansion"            # focused slice by name
uv run pytest --collect-only -q | tail -1       # discovery smoke (1700 tests)
```

There are no pytest markers. Focus by file name or `-k`; the subsystem map in
`docs/architecture.md` names the test files each subsystem owns.

## Live-provider tests

Everything in the default run is offline (`httpx.MockTransport`, injected
fakes, or fixture replay). Live tests exist but self-skip unless their
environment gate is set:

| Gate | File | What it exercises |
| --- | --- | --- |
| `MEDIA_CATALOG_LIVE_METADATA=1` (+ per-provider vars) | `test_live_metadata.py` | danbooru/pixiv/e621 metadata against real APIs |
| `MEDIA_CATALOG_LIVE_ACQUISITION=1` (+ `*_MEDIA_URL`) | `test_live_media_acquisition.py` | bounded real media-byte downloads |
| `CATALOG_LIVE_LOOKUP=1` | `test_candidate_lookup_live.py` | one danbooru lookup request |
| `GELBOORU_LIVE_SMOKE=acknowledged` (+ credentials) | `test_gelbooru_live_smoke.py` | gelbooru DAPI+HTML with a policy ack |

`tests/conftest.py` isolates operator credential files from every run (autouse).

## Fixtures

- `tests/fixtures/metadata_adapters/` — captured provider responses, organized
  by per-provider filename prefix (`e621.json`, `gelbooru_html.json`, …).
  The manifest format ("fixture format version 1") is documented in that
  directory's README and loaded by `media_catalog.adapters.fixtures`.
- `tests/fixtures/golden_fetch/`, `tests/fixtures/golden_discover/` — recorded
  live-batch replays that drive the real pipeline offline
  (`test_golden_fetch.py`, `test_golden_discover.py`).
- `tests/fixtures/cross_platform_examples.json` — public metadata-only
  examples, hygiene-checked by `test_discovery_fixtures.py`.

## Shared helpers (`tests/support.py`)

Helpers with cross-file consumers live in `tests/support.py` (catalog
construction on a `tmp_path`, the review-queue seed rows, x-enrichment claim
seeds). Import them as `from support import ...` — pytest puts `tests/` on
`sys.path` (prepend import mode; there is no `tests/__init__.py`).

Test modules do **not** import from each other. The one historical exception
(`test_review_queue` as a de-facto helper module) was extracted into
`tests/support.py`; keep new shared fixtures there instead of widening
test-to-test imports.

Known deferred cleanup (intentionally left in this pass): many test files
still define private, single-file seeding helpers with deliberately
situation-specific shapes (`_seed_post`, `_seed`, `_png`, migration-rewind
builders). Their duplication is real but each variant pins its own fixture
intent; collapsing them is per-file mechanical work, not a structural change,
and was not worth the churn here.

## Repair scripts

`tests/test_repair_replay_stamps.py` and `tests/test_repair_anchorless.py`
load `scripts/repair_*.py` by file path (`spec_from_file_location`). Those are
one-off historical data-repair operators pinned against the damaged schema
states they remediated; see `scripts/README.md`.
