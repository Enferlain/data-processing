# storage

Content-addressed asset storage: the CAS layout, verification of managed bytes, and the
adoption path that imports operator-held files into managed storage.

## What belongs here / what does not

- Belongs: on-disk asset layout and hashing (`cas.py`), filesystem reconciliation
  (`verification.py`), intake planning/execution from a source tree (`adoption.py`),
  read-only inspection (`queries.py`).
- Does not: download-time claim comparison (`acquisition/publication.py`), acquisition
  planning (`acquisition/planning.py`), occurrence/asset row writes (`persistence/`).

The three hash-existence lookups in the codebase are deliberately distinct in scope:
`storage/adoption._existing_location` (same occurrence), `acquisition/planning` (declared
hash against verified hash), `imports/x_likes_db` (global verified SHA-256) — do not merge
them.

## Module organization

- `cas.py` — `AssetStorage`: CAS directory layout, stream hashing, inspection
  (MIME/dimensions), staging; a leaf module (no media_catalog imports).
- `verification.py` — expected-vs-actual on-disk reconciliation with typed
  outcomes (`valid`, `missing`, `corrupt`, `orphaned`, `unsafe`, `stale_staging`).
- `adoption.py` — `AdoptionPlanItem` classification (eligible / unsafe…) and execution;
  planning never creates storage directories.
- `queries.py` — redacted read-only asset/location inspection, including the bounded
  legacy-assertion fields.

## Contracts

- Adoption and verification failures are persisted as bounded isolated outcomes, never
  exceptions past the batch.
- Private paths are redacted in every public shape (`<redacted>`).

## Dependencies

`database`, `records`, `writer`; read-side connection opening via `persistence/reads.py`.

## Associated tests

`tests/test_asset_schema.py`, `test_asset_storage.py`, `test_asset_adoption.py`,
`test_asset_verification.py`, `test_asset_integration.py`, `test_remote_asset_storage.py`,
`test_kernel_storage_enforcement.py` (storage-enforced immutability).
