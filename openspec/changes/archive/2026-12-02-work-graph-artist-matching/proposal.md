# Proposal: Work-graph artist matching (portfolio-overlap evidence)

## Why

The audit's W5 wire (bead `data-processing-jmo`, refined 2026-11-25) identified 710
identical-md5 cross-platform pairs carrying artist tags on both sides as completely
unused identity evidence. The live catalog holds exactly this class today: 710 pairs
with artist tags on both sides, aggregating to 283 distinct artist-pair lineages —
94 spanning more than one work (`personal_ami`↔`personalami` over 63 distinct works,
`butterchalk`↔`butterchalk` over 54) — and none of it corroborates any artist identity.
The only two d-rex representations in the catalog (entities 1 and 2, joined as pending
lexical candidate 3) are byte-identically co-attributed over 9 distinct works, yet the
candidate's evidence stops at name agreement.

Artist identity and work identity are different decisions answering different questions
with different vocabularies. Today only work verdicts exist (post pairs,
`same`/`variant`/`different`); there is no surface where cross-platform portfolio
overlap becomes reviewable artist-identity evidence.

## What Changes

- A new offline work-graph pass (`catalog work-graph run`) derives artist-pair
  lineages from the catalog's retained, reviewed work-identity facts: byte-identical
  declared hashes, confirmed `same_work`/`same_bytes` relationships, and reviewed
  `same` pair labels.
- Corroboration counts DISTINCT WORKS per artist pair (kernel lineages-not-
  observations rule): repeated observations, mirror copies, and copied tag rows
  collapse into the works they restate; a pair seen across N distinct works is one
  lineage whose evidence names N. Distinct-work counting stays separate from
  evidence-source dependence (operator review round 2): correlated or copied
  attribution metadata reduces independence, never the distinct-work count.
- Where a lineage's sides resolve to retained attribution entities, the pass produces
  or corroborates `same_identity` attribution candidates through the existing
  candidate/evidence/review contracts with `artist_pair_lineage` evidence — distinct
  works and both raw tag spellings in components, rung-independent. Artist-identity
  verdicts record only through candidate review (`confirm`/`reject`); nothing
  auto-confirms.
- Name-disagreement lineages resolve nothing and verify nothing: they surface as the
  alias-evidence queue (report-only), feeding reviewed name-inferred links.
- `artist_pair_lineage` joins the same correlated evidence group as
  `same_artist_overlap` so the kinds compound rather than sum wherever they co-occur;
  the post-level same-artist negative calibration is untouched.
- Work verdicts and artist verdicts stay separate in both directions: the pass reads
  work-identity facts without writing them, and no work verdict ever decides an
  artist identity.

## Capabilities

### cross-platform-match-review
- ADD requirement: shared-work portfolio overlap produces reviewable artist-identity
  evidence (lineage aggregation, candidate production/corroboration, alias-evidence
  queue, scoring interaction, no auto-confirmation, verdict separation).

### work-relationships
- ADD requirement: artist corroboration reads work identity without asserting it
  (read-time derivation from reviewed facts only; pending candidates never consumed;
  no relationship/verdict writes).

## Impact

- New code: `media_catalog/work_graph.py` (pure derivation), `discovery/work_graph.py`
  (the pass), a `catalog work-graph run` CLI command; no migrations (existing
  candidate/evidence contracts carry everything).
- Scoring: one correlated-group registration in `scoring.py`; no calibration changes.
- Live effect: pending lexical candidate 3 (the two d-rex representations) gains
  `artist_pair_lineage` evidence naming its 9 distinct shared works — the dossier's
  (bead `data-processing-k9i`) booru-to-booru demonstration gets work-graph
  corroboration without waiting for it.
- Docs/CHANGELOG under 2026-12-02.
