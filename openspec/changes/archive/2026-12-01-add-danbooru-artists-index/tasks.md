## 1. Importer

- [x] 1.1 `search_index/importers/danbooru_artists_dump.py`: `import_danbooru_artists_dump`
      (tar.xz or extracted dir; artists.json + artist_urls.json JSONL joined by artist_id;
      same ProjectionBuilder artist schema, capability artist_identifier, digest-pinned
      scope semantics)
- [x] 1.2 Tests: builds a serving projection from a small synthetic dump (entries, names,
      active/inactive URLs); tar and dir forms agree; URL canonicalization matches the e621
      exporter's; max_records bounds; deleted artists visible with active flag false

## 2. CLI and registration

- [x] 2.1 `catalog index import --provider danbooru --export artists --artifact <dump>`
      routes to the importer and registers target `danbooru-artists` (posts route unchanged;
      default destination danbooru-artists/lookup.sqlite)
- [x] 2.2 Tests: CLI-level import registers `danbooru-artists` with measurable counts;
      --export artists on danbooru without --artifact fails closed; posts default unchanged

## 3. Coverage measurement

- [x] 3.1 Probe script (throwaway): derive the x.com profile-URL probe set from the live
      catalog (the audit's 2,418-URL class), match against the built index with the lookup
      canonicalization, report unique/ambiguous/unmatched and the delta vs the 0.5% baseline
- [x] 3.2 Build the real index from the downloaded dump; run the measurement; record results

## 4. Verification and close

- [x] 4.1 Full gates: pytest, ruff, format, ty
- [x] 4.2 Live: `danbooru-artists` registered with real entry/URL counts; an account-seeded
      discovery plan probes it (artist_identifier steps); coverage delta recorded
- [x] 4.3 Archive, sync specs, CHANGELOG, close bead bsf, record on epic, commit
