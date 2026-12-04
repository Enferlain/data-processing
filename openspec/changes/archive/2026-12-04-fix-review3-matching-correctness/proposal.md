# Proposal: Review round 3 — matching correctness before scaling

## Why

Operator review of `main` at `7f9d0fd`, ahead of substantially scaling artist
entity retention and candidate generation. Six correctness findings verified
against the source (all confirmed except one, verified consistent):

1. **Candidate convergence** (`discovery/lexical.py`): lexical candidates are
   keyed `digest("lexical", …)` and looked up by that key only, while the
   work-graph pass searches for existing pair candidates. Execution order
   decides whether equivalent identity propositions converge or duplicate:
   work-graph → lexical, and URL-claim → lexical, both create a second row for
   a proposition already under review. Live today no duplicates exist
   (verified: one pair candidate, zero reversed or shared-pair duplicates) —
   but the next passes at scale would have produced them.
2. **Provider-scoped resolution** (`discovery/work_graph.py`):
   `_resolve_side()` consults a name index built over ALL attribution entity
   names with no platform constraint, so a danbooru tag can resolve to an
   unrelated e621-registered entity with the same spelling. The three live
   d-rex corroborations were produced exactly this way — the danbooru and
   sankaku lineage sides resolved by cross-provider name matching, which
   restates the lexical signal rather than independently supporting it
   (circular corroboration).
3. **Lead provenance** (`discovery/lexical.py`): `_record_lead()` persists
   provider, native id, index names, generated URL, active flag, and revision
   — but not the originating pool identifier (kind + stable reference), its
   raw spelling, the matched rung, or which index name matched; `bucket[0]`
   records one arbitrary pool match and discards the rest; alias rows force
   `is_active=1`, so an inactive artist matched through an alias records the
   wrong status; and the artist-page URL is generated without being marked as
   such.
4. **Bounded reporting** (`discovery/work_graph.py`): the alias queue collects
   at most 20 entries and reports that bounded list's length as the count; the
   candidate-limit `break` truncates population-wide measurement mid-loop.
   The lexical pass has the same early-return on its candidate limit.
5. **Coverage beyond shared md5** (`work_graph.py`): `derive_work_keys()`
   merges same-work relationships and reviewed same labels into components,
   but `aggregate_lineages()` enumerates cross-platform pairs only through
   shared declared md5 — equivalent works with different bytes produce no
   portfolio evidence.
6. **Additional checks**: `_POOL_SQL` picks `LIMIT 1` tag link per artist tag,
   arbitrarily hiding multi-entity ambiguity from the pool (confirmed);
   collision/agreement rung measurements are consistent (verified, documented);
   no surface reports evidence arriving after a decision (confirmed absent).

## What Changes

- **Convergence**: a shared proposition lookup in `discovery/support.py`
  (`find_identity_candidate`) used by both passes; lexical attach-or-creates
  on the proposition instead of its detector key; new creations use canonical
  proposition keys; evidence from every detector accumulates on one row;
  decided/rejected states are never resurrected by convergence.
- **Scoping**: work-graph side resolution splits into channels — retained tag
  links (authoritative) and same-platform name agreement (weaker, recorded as
  such); cross-provider name matching never resolves a side; channels are
  reported and carried in evidence components. Live consequence, recorded
  honestly: the three d-rex lineage corroborations no longer re-attach (their
  far sides resolved only by cross-provider name); the retained evidence rows
  stay as append-only history; retention (promotion + tag links) is the path
  to non-circular portfolio corroboration.
- **Lead provenance**: migration `0048` adds
  `discovery_artist_lead_origins` (one row per matching pool identifier:
  origin kind, stable reference, raw spelling, matched index name, matched
  rung, primary-vs-alias) and `matched_url_origin` ('generated'/'observed');
  the pass records every distinct matching pool item and reads `is_active`
  from the artist record; promotion keeps referencing the lead row.
- **Measurement**: both passes measure the full population regardless of
  candidate/lead limits (limits gate creation only); the alias queue reports
  the eligible total with shown/truncated distinguished; the work-graph report
  carries resolution channels and component binding kinds.
- **Coverage**: lineages derive from work-equivalence components (md5 bytes,
  same-work/same-byte relationships, reviewed same labels — never descent
  kinds), so different-byte equivalent works produce portfolio evidence;
  mirrors still collapse per component; the md5 baseline is re-measured
  separately from the added coverage.
- **Reconsideration**: `match-show` reports a `reconsideration` block
  (last decision, its evidence generation, current generation, and
  `new_evidence_since_decision`), and the `matches` listing flags decided
  candidates whose evidence grew after the decision.
- Pool fix: `_POOL_SQL` carries ALL tag links per artist tag (GROUP_CONCAT),
  preserving multi-entity ambiguity in the pool.

## Capabilities

### cross-platform-match-review
- MODIFY "Lexical name agreement produces reviewable evidence" (multi-entity
  tag pool items; inactive status from the artist record).
- ADD "Equivalent identity propositions converge on one reviewable candidate".
- ADD "Post-decision evidence surfaces reconsideration".
- ADD "Matching measurements cover the full population".
- MODIFY "Shared-work portfolio overlap produces reviewable artist-identity
  evidence" (provider-scoped channels; component-based derivation; alias-queue
  totals).

### local-search-indexes
- MODIFY "Lexical retrieval probes the artist indexes as leads" (origin
  provenance, multi-match retention, generated-URL distinction).

## Impact

- Migrations: `0048` (lead origins + URL-origin column); backup schema pins
  47→48 in `tests/test_catalog_backup.py` (5 assertions).
- Live re-measurement after fixes: lexical (pool/lead/candidate yield
  unchanged in shape, plus origins), work-graph (corroborations 3→0 under
  scoping — recorded; alias queue total; component coverage delta vs the md5
  baseline).
- No auto-confirmations; no bulk imports; decided candidates keep their
  decisions; existing evidence rows are append-only history.
