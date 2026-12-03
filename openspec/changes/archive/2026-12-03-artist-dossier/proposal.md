# Proposal: Artist dossier (composed read surface)

## Why

Every artist fact in the catalog lives behind a different surface: identity
membership in the identity tables, names in `attribution_names`, accounts and
provider records as attribution entities, presences as platform references and
tag links, works in `works`/`pair_labels`/`post_relations`/pools, pending
identity decisions as attribution candidates, expansion targets behind
`plan_library_expansion`, and coverage gaps implied by unprobed leads. Answering
"what do we know about this artist?" today means hand-assembling a dozen
queries with no provenance and no single review surface — and the operator's
round-2 direction made the artist dossier the integration point where the
identity workflow (lexical matching, portfolio-overlap corroboration, reviewed
confirmation) becomes observable end to end.

## What Changes

- A new read-only projection: **the artist dossier** — one composed view per
  artist assembling, with per-section provenance (the tables each section
  derives from): resolved identity and review state; known names and
  historical aliases; accounts and provider attribution entities; platform
  presences (URLs by platform); attributed posts and DISTINCT works;
  equivalent versions and related works (labeled pairs, parent relations,
  pools); pending identity candidates and contradictory evidence
  (disagreements); eligible library expansion targets; discovery coverage and
  remaining gaps (which presences are unprobed).
- Six entry points resolve to the same composed view: an account, an artist
  tag, a provider artist record (attribution entity), a name, a resolved
  identity, or a known work. Ambiguous name entries return the CHOICE list
  (the candidate identities/entities the name reaches), never a silent
  selection or merge.
- CLI: `catalog artist-dossier <catalog> <entry> --json`.
- The offline booru-to-booru identity demonstration, recorded live: the
  d-rex pair's pending candidate (lexical agreement plus portfolio-overlap
  corroboration) confirmed through the normal match-review surface → one
  identity with both provider representations as members → the dossier
  renders the merged artist from every entry point. This path is fully
  q71-independent (no X accounts involved).
- Workflow tests pinning the demonstrated path: reviewed confirmation joins
  the two representations; the dossier reflects membership and both sides'
  works; name ambiguity returns choices; the surface stays read-only.

## Capabilities

### artist-dossier (new spec)
- ADD requirements: the composed read surface (sections + per-section
  provenance + the six entry points + identity-merged resolution +
  ambiguity-returns-choices + read-only projection + the unretained-artist
  case).

The confirmation-composition behavior (a reviewed same-identity confirmation
merging entry points) is specified inside the new spec's resolution
requirement; the membership mechanics themselves are already specified in
cross-platform-match-review (0043) and are not restated.

## Impact

- New code: `media_catalog/projections/dossier.py` (composition, read-only),
  `catalog artist-dossier` CLI command; no migrations.
- Live demonstration: `match-review attribution:3 --decision confirm` on the
  operator catalog (operator round-2 authorized, note records the basis:
  lexical exact-rung agreement + 9 shared distinct works across three
  platform pairs); d-rex and butterchalk dossiers render for acceptance.
- Docs/CHANGELOG under 2026-12-02.
