## Context

- `match_evidence` (0002:140-154): `link_observation_id`/`platform_reference_id` nullable,
  `evidence_kind` free text, `strength` CHECK includes `weak`; `score_candidate_evidence`
  (scoring.py:170) reads kind+strength only — lexical evidence rows flow through calibrated
  scoring unchanged.
- Artist-index projections: `artist_entries.name` (primary) + `artist_names(kind='other')`
  (aliases); `idx_artist_names_name` on the alias table; no primary-name index — the pass streams
  both tables once.
- `discovery_artist_leads` (0033): provider/artist_native_id/artist_name/other_names/
  matched_url NOT NULL/is_active/snapshot_revision; writer = orchestration's index-step INSERT
  (leads stay leads until yaa promotion). The plausibility filter guards URL-matched leads;
  name-matched leads carry the provider artist-page URL (`https://e621.net/artists/<id>`,
  `https://danbooru.donmai.us/artists/<id>`) — real profile pages, never `x.com/i`-class junk.
- The audit's baseline (710/417/293): identical-md5 cross-platform pairs with artist tags both
  sides — re-derivable by joining the e621 and danbooru posts-index projections on md5.
- butterchalk live: 285 identical-md5 pairs, tags on both sides, index entry present — a real
  measurement subject.

## Decisions

### D1: One pass, two phases, three outputs

`lexical.py` (the ladder, pure) + `discovery/lexical.py` (the pass). The pass:
**Phase A — pool**: stream the catalog's identifier pool into memory (small: artist-category
tags, entity primary+alias names, every account snapshot's handle/display_name — each with
(provenance kind, platform, native id, raw spelling)). **Phase B — probe**: stream each index's
primary+alias names once, computing all four rung keys per name, checking membership in the
pool's per-rung key sets. Outputs:
1. **Leads** — every (pool identifier, index artist) hit at a rung inserts a
   `discovery_artist_leads` row (provider, artist id, name, other names, artist-page URL,
   snapshot revision) with a `lexical:<rung>` marker in a lead-note column... (the table has no
   note column — the rung lives in the pass report and the evidence provenance, not the row).
2. **Candidates** — where the pool identifier belongs to a retained attribution entity and the
   agreement is with another retained entity or an account identifier, an attribution candidate
   through the existing generator-adjacent upsert with a `match_evidence` row
   (`evidence_kind='lexical_name'`, stance `supports`, strength `weak`, detector
   `lexical-rung-v1`, components carrying rung + raw spellings). Entity↔entity pairs use eiw's
   `target_attribution_id`; entity↔account use the account target.
3. **The measurement report** — per rung: pool keys, hits, lead yield, collisions, ambiguity
   distribution, cross-provider agreement sets (one pool key hitting BOTH indexes), and
   representative examples (bounded).

### D2: Rungs are evidence strength, not truth

The rung of a hit is recorded in the evidence `components_json` (`{"rung": "separator", ...}`)
and the report; the ladder never rewrites any name. `exact` rung hits are still weak evidence
(name equality is the weakest identity signal — the spec's names-stay-weak-leads rule); nothing
auto-confirms.

### D3: The baseline measurement joins the posts indexes

Offline SQL over ATTACHed posts projections (md5 join, artist tags both sides) reproduces the
pair class; per-rung agreement computed over the tag-pair names; results land in the change's
tasks closeout + changelog. The pairs are evidence — no alias rows are written from them.

### D4: CLI + budgets

`catalog lexical run <catalog> [--limit N] [--rung all|exact|nfkc|separator|compact]
[--json]` in the discovery family (offline, read-only except leads/candidates/evidence,
bounded by pool size and an optional lead cap; prior-run freshness is NOT skipped — lexical
re-runs re-record leads idempotently by (provider, artist) and candidates by content digest).
