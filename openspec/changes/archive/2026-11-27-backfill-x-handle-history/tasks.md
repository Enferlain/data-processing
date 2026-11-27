## 1. Import fix

- [x] 1.1 x-likes account import falls back to the raw author object when a
      structured field is empty (same key mapping as the vendored provider's
      `_normalize_account`), with a test importing a legacy DB whose structured
      columns are empty but whose raw JSON carries the author

## 2. Backfill

- [x] 2.1 `imports/backfill.py`: `backfill_x_account_profiles(database, *,
      dry_run=False)` — raw scan (`source_schema IN ('x-likes-db','xarchive')`),
      per-shape author extraction, per-author chronological state walk with
      in-place repair of all-NULL bound rows, state-sampled inserts bound to
      the evidencing raw, `canonical_url=None` during replay, NULL-only
      canonical URL fill as the final step, count report
- [x] 2.2 `catalog backfill <catalog> [--dry-run]` maintenance subcommand
      (register + execute + `--json`)
- [x] 2.3 Tests: two-state rename history recovered with original observation
      times; repeated identical observations sampled; re-run changes nothing;
      all-NULL import row repaired in place without duplication; populated
      divergent rows untouched; canonical URL populated only when missing;
      unextractable payloads skipped and counted

## 3. Temporal resolution report

- [x] 3.1 `projections/handle_resolution.py` (kind `handle-resolution`):
      reference × candidate rows plus unmatched unilateral rows, casefolded
      handle join, claim provenance, rename flags, first-observed/latest
      handles, report-only docstring
- [x] 3.2 Register in `projections/service.py` `_KINDS` and export CLI
      `_KIND_CHOICES`; platform filter passes through; as-of refused (service
      validation covers non-`field_sources` kinds)
- [x] 3.3 Tests: corroborated candidate row from history; renamed account
      flags the historical handle; unmatched unilateral row; multi-candidate
      handle emits one row per candidate; report writes nothing (assert no
      state changes)

## 4. Account-seeded probes

- [x] 4.1 `_account_materials` fills `SOURCE_POST_URL` materials from the
      account's canonical URL, latest snapshot profile URL, and distinct
      historical handles (x only, recent first, deduped); revision digest
      includes the materials
- [x] 4.2 Tests: account seed with recovered handles plans `artist_identifier`
      steps probing each profile URL; executor `_index_lookup_values` resolves
      the same values; account without profile material still excludes the
      method; search-term artist strategies unchanged

## 5. Verification and close

- [x] 5.1 Full gates: `uv run pytest` (all green), `uv run ruff check .`,
      `uv run ruff format` (changed files), `uv run ty check src` — all pass
- [x] 5.2 Live: backfill scans 3,147 xarchive raws / 1,841 authors and
      correctly no-ops (the xarchive export's author objects carry null
      handles; snapshots already faithful), idempotent across runs;
      `handle-resolution` shows d-rex's two references (`d_rex_art`,
      `d_rex_too`) as UNILATERAL with attribution-claim provenance subject
      d-rex — honest: the corroboration ground truth (FxTwitter author
      payloads) lives in the legacy likes.sqlite3, which is not on this
      machine; bead `data-processing-q71` filed for the operator to provide
      it. Account-seeded discovery on the most-snapshotted X account (61
      snapshots, 0 handles) excludes `artist_identifier` with
      no-query-material, as it should; the index-probe transition is
      verified end-to-end by tests
- [x] 5.3 Record findings on the epic, archive the change, sync spec deltas,
      CHANGELOG entry, close bead, commit
