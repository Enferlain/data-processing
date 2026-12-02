## 1. Ladder

- [x] 1.1 `media_catalog/lexical.py`: the four rungs (exact, NFKC-casefold,
      separator-equivalence, compact); raw spellings preserved; key derivation pure and
      deterministic
- [x] 1.2 Tests: rung behavior on the audit's alias shapes
      (`knoxisnotdead`↔`knox_is_not_dead`, `kagure` vs `kagure_(karaguren)`), qualifiers
      preserved, idempotence

## 2. Retrieval pass

- [x] 2.1 `discovery/lexical.py`: pool assembly (tags, entity names, historical account
      identifiers) + one streaming probe per artist index (primary + alias names, all rungs)
- [x] 2.2 Leads: name-matched `discovery_artist_leads` (artist-page matched_url, snapshot
      revision, idempotent per provider/artist)
- [x] 2.3 Candidates: entity↔entity (eiw target) and entity↔account agreement through the
      existing candidate/evidence contracts (`lexical_name`, weak, rung + raw spellings in
      components); conflicts/generation flow through scoring unchanged; nothing auto-confirms
- [x] 2.4 `catalog lexical run` CLI (discovery family)
- [x] 2.5 Tests: hit → lead with artist-page URL; cross-provider agreement reported and
      distinguished from same-provider ambiguity; entity-pair candidate via lexical evidence;
      re-run idempotence (refresh-repeatable: registration revision carried)

## 3. Measurement

- [x] 3.1 Per-rung report: pool keys, hits, collisions, ambiguity distribution, yield,
      representative examples
- [x] 3.2 Baseline: the identical-md5 cross-platform tag pairs re-derived (710/417/293 class)
      and per-rung agreement measured over the disagreeing pairs
- [x] 3.3 Live: run the pass on the operator catalog (both current indexes); report measured
      rungs + the butterchalk example end to end

## 4. Verification and close

- [x] 4.1 Full gates: pytest, ruff, format, ty
- [x] 4.2 Archive, sync specs, CHANGELOG, close bead vqv, record on epic, commit
