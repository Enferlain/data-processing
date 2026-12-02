## Why

The a24 audit's original objective included artist-name matching; the eight follow-up beads built the
machinery but not the matcher (bead `data-processing-vqv`). The corpus's artist names live in five
surfaces — provider artist tags, account handles/display names, artist-record names and aliases,
historical identifiers, and the two external artist indexes — with no lexical retrieval joining them.

## What Changes

- **Normalization ladder** (`media_catalog/lexical.py`): exact → NFKC-casefolded →
  separator-normalized (underscore/hyphen/space equivalence) → compact (separators stripped),
  measured per rung. Raw spellings and qualifiers (`kagure_(karaguren)`) are preserved —
  normalized keys are always derived alongside, never replacing.
- **Lexical retrieval pass** (`catalog lexical run`): one offline, read-only pass that probes the
  catalog's retained identifier pool (artist tags, attribution entity names/aliases, current AND
  historical account handles/display names) against both artist indexes' primary names and
  aliases, per rung. Index hits record as **`discovery_artist_leads`** (matched_url = the
  provider artist page) — leads, never bulk-copied directories — with snapshot revision and
  per-rung evidence provenance preserved. Cross-provider agreement (the same key hitting both
  indexes) is reported as agreement evidence, distinct from same-provider competition.
- **Identity candidates from lexical agreement**: retained attribution entities whose names match
  account identifiers or other entities at a rung produce candidates through the EXISTING
  contracts (`match_evidence` with `evidence_kind='lexical_name'`, stance, weak strength — the
  nullable link/reference columns admit it; calibrated scoring unchanged). Nothing
  auto-confirms.
- **Measurement**: per rung — catalog-name yield, index hits, collisions (distinct catalog
  identifiers collapsing to one key), ambiguity (one key → N index artists), representative
  examples; and the audit's baseline class — the name-disagreeing identical-md5 cross-platform
  work pairs — re-derived and measured per rung (evidence, not verified aliases).
- **Refresh-repeatable**: retrieval reads the registered projections through their snapshot
  revisions at run time; an index refresh re-runs the pass unchanged.

## Capabilities

### cross-platform-match-review
- Added: Lexical name agreement produces reviewable evidence

### local-search-indexes
- Added: Lexical retrieval probes the artist indexes as leads
