# Tasks: Review round 3 — matching correctness

## 1. Convergence and scoping (findings 1, 2)

- [x] 1.1 Add `find_identity_candidate` to `discovery/support.py`
      (orientation-safe pair lookup; directional account lookup); switch the
      work-graph pass to it; make lexical `_upsert_candidate` attach-or-create
      on the proposition with canonical creation keys.
- [x] 1.2 Provider-scope the work-graph name channel to the side's platform;
      record and report resolution channels (tag_links vs names); carry
      channels in evidence components.
- [x] 1.3 Tests: all execution orders converge; reversed orientation;
      rejected-state preserved; cross-provider names never resolve a side;
      same-platform names resolve and report the channel.

## 2. Lead provenance and pool fidelity (findings 3, 6a, 6c)

- [x] 2.1 Migration `0048`: `discovery_artist_lead_origins` +
      `matched_url_origin` column; bump the 5 backup schema pins to 48.
- [x] 2.2 Lexical pass: record every distinct matching pool item as an origin
      (kind, stable reference, raw spelling, matched index name, rung,
      primary-vs-alias); read `is_active` from the artist record; keep
      `bucket[0]`-free matching; `_POOL_SQL` carries all tag links
      (GROUP_CONCAT, multi-entity pool items).
- [x] 2.3 Tests: multi-origin lead; inactive-via-alias status; generated URL
      marked; multi-entity tag probes for all linked entities; promotion
      references the lead.

## 3. Measurement completeness and coverage (findings 4, 5, 6d)

- [x] 3.1 Both passes: limits gate creation only; measurement loops run to
      completion; alias queue reports total + shown; work-graph report
      carries channel counts and component binding kinds.
- [x] 3.2 Component-based lineage derivation in `work_graph.py`
      (`aggregate_lineages` over equivalence components with binding kinds;
      md5 baseline reproduces; descent still excluded).
- [x] 3.3 Tests: limit-run keeps full counts; alias totals; different-byte
      equivalence lineages; mirror collapse; binding-kind reporting; md5
      baseline reproduction.

## 4. Reconsideration surface (finding 6e)

- [x] 4.1 `queries.candidate()` `reconsideration` block +
      `queries.candidates()` per-row flag.
- [x] 4.2 Tests: decided + new evidence → flagged; unchanged/undecided → not.

## 5. Gates

- [x] 5.1 Full gates: `uv run pytest`, `uv run ruff check .`, `uv run ruff
      format` changed files, `uv run ty check src`; spec sync 30/30.

## 6. Live validation (finding 7; after correctness)

- [x] 6.1 Re-run lexical + work-graph live; measure: convergence (no
      duplicates), scoping effect (corroborations, one_side counts), alias
      totals, component coverage vs md5 baseline, lead origin counts.
- [x] 6.2 Bounded lead promotion (50-100 high-value artists — the
      portfolio-lineage artists), rerun passes, measure candidate/evidence
      yield and review workload.
- [x] 6.3 Butterchalk end-to-end (dossier, evidence, works); investigate and
      run danbooru works materialization if safe.
- [x] 6.4 Record measurements and limitations on epic 29i.

## 7. Closeout

- [x] 7.1 Archive, sync specs, CHANGELOG, close bead gcz, epic notes, commit.
