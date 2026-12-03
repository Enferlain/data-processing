# Tasks: Artist dossier

## 1. Resolution core

- [x] 1.1 Implement `media_catalog/projections/dossier.py`: entry parsing for
      the six entry points, artist clusters via confirmed-identity expansion,
      choices/not-found responses, and the ladder-based name resolution.
- [x] 1.2 Tests: each entry kind resolves; identity expansion merges member
      anchors; name/tag/work ambiguity returns labeled choices with selecting
      refs; not-found entries report cleanly.

## 2. Composed sections

- [x] 2.1 Implement the sections with per-section `sources`: identity and
      membership, names and historical account names, entities/accounts,
      presences, attributed posts and distinct works, related works
      (labeled pairs, parent relations, pools), candidates and disagreements,
      expansion plans per member, coverage and unprobed presences; bounded
      with exact totals.
- [x] 2.2 Tests: every section populated from seeded rows with sources
      cited; totals exact under the cap; read-only (all-table counts
      unchanged).

## 3. CLI and live verification

- [x] 3.1 Add `catalog artist-dossier <catalog> <entry>
      [--limit-per-section N] --json` following the match-show wiring.
- [x] 3.2 Workflow demonstration, live on the operator catalog: confirm the
      d-rex candidate through `match-review` with a recorded operator note;
      verify `match-show` reports the identity members; render the d-rex
      dossier from `attribution:1`, `attribution:2`, `name:d-rex`, the e621
      tag entry, and the identity; render the butterchalk dossier (the
      unretained-artist case); record the demonstration and remaining
      limitations on the epic.

## 4. Closeout

- [x] 4.1 Full gates (`uv run pytest`, `uv run ruff check .`, `uv run ruff
      format` changed files, `uv run ty check src`).
- [x] 4.2 Archive, sync specs, CHANGELOG, close bead k9i, record on epic,
      commit.
