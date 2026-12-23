# Local file seeds assessment (P3.3) — 2026-12-23

Read-only investigation of the **24,160** rows in `discovery_file_seeds` inside
`catalog-output/catalog.sqlite3` before any adoption or CAS copy decision.

## Measured facts

| Metric | Value |
| --- | --- |
| Total `discovery_file_seeds` rows | 24,160 |
| Distinct `verified_sha256` / `verified_md5` | 24,145 (15 exact duplicates) |
| Total byte size | **61.94 GiB** |
| Format breakdown | `image/jpeg` 16,210 (29.63 GiB) · `image/png` 7,926 (32.19 GiB) · `image/gif` 10 (56 MiB) · `image/webp` 2 (3 MiB) · `NULL` 12 (59 MiB) |
| Storage location | `/mnt/e/grabber` (24,142) and `/mnt/e/Grabber` (18) — Windows NTFS mount (`E:\`, 1.9 TB total, 529 GB free) |
| Current disk availability (stratified sample) | **504 / 504 (100%)** files exist on disk |
| Already in `assets` (by `verified_sha256`) | **245** (1.0%) |
| Matching `media_occurrences.declared_md5` | **24,059** (99.6%, **61.77 GiB**) |
| Existing `occurrence_sources` rows (catalog-wide) | **1,142** (all from remote acquisition; **0** referencing `/mnt/e/grabber`) |
| Registered `managed_roots` | 2 rows (`media` on `/home/imi/Projects/data-processing/catalog-output/media`, reflecting historical device-ID change) |

## Why blind `catalog assets adopt` does not work today

`storage/adoption.py:plan_adoption()` discovers candidates by joining
`occurrence_sources` to `media_occurrences`. Because **zero** `occurrence_sources`
rows point at `/mnt/e/grabber`, running `catalog assets adopt` today sees **0**
eligible files.

## Eligibility & decision options (no 61.94 GiB copy performed)

1. **Recommended before copying: explicit `occurrence_sources` linker + decision gate**
   - Build a bounded, dry-run-first linker that proposes `occurrence_sources`
     rows matching `discovery_file_seeds.verified_md5` →
     `media_occurrences.declared_md5` (covering 24,059 files / 61.77 GiB),
     keeping filename/source provenance and skipping the 101 unmatched seeds for
     separate review.
   - Skip re-copying the **245** seeds already verified in `assets` (link them
     directly via `occurrence_assets` once provenance is confirmed).
2. **Storage policy choice (operator decision required)**
   - **Option A — Non-owning verified references** (keep bytes on `/mnt/e/grabber`):
     saves **~61.9 GiB** of duplicate disk usage and avoids slow WSL↔NTFS copying,
     at the cost of depending on `/mnt/e` remaining mounted and unmodified.
   - **Option B — Managed CAS copies** (copy into `catalog-output/media`):
     gives full content-addressed immutability independent of `/mnt/e`, at the
     cost of **+61.9 GiB** on `/dev/sdd` (~490 GB currently free) and significant
     copy/hash runtime.
   - **Option C — Selective CAS copy**: keep `/mnt/e/grabber` as non-owning
     references and copy into managed CAS only for active/confirmed identities
     or experiment-selected works.

No bytes were copied and no `occurrence_sources` or `assets` rows were mutated
during this investigation.
