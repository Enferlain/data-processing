# Design: Review round 3 — matching correctness

## Verified findings (source-anchored)

| # | Finding | Verdict | Anchor |
| --- | --- | --- | --- |
| 1 | Detector-keyed lexical candidates diverge by execution order | Confirmed | `discovery/lexical.py:544` (`digest("lexical", …)` lookup only) vs `discovery/work_graph.py:104` (pair lookup) |
| 2 | Cross-provider name resolution of lineage sides | Confirmed | `discovery/work_graph.py:170-180` (name index over all entities, no platform) |
| 3 | Lead origins not persisted; `bucket[0]`; alias-forced `is_active`; generated URL unmarked | Confirmed | `discovery/lexical.py:201` (`bucket[0]`), `:188` (alias rows `is_active=1`), `:244` (URL), `_record_lead` signature |
| 4 | Alias queue reports a bounded list length; candidate-limit truncates measurement | Confirmed | `discovery/work_graph.py:94` (`< MAX_EXAMPLES*4` cap), `:146` (`"reported": len(alias_queue)`), `:116/:130` (`break`); `discovery/lexical.py` `_record_candidates` early return |
| 5 | Pair enumeration only via shared declared md5 | Confirmed | `work_graph.py` `aggregate_lineages` (md5 self-join) |
| 6a | `_POOL_SQL` `LIMIT 1` tag link hides ambiguity | Confirmed | `discovery/lexical.py:48-49` |
| 6b | Collision/agreement rung consistency | Verified consistent | per-rung key-string metrics; matching takes the strongest rung first |
| 6c | Inactive artists matched via alias record wrong status | Confirmed | `discovery/lexical.py:188` |
| 6d | Candidate-limit partial counting (lexical) | Confirmed | `_record_candidates` immediate `return` |
| 6e | Post-decision evidence never surfaces reconsideration | Confirmed absent | `discovery/queries.py:85-122` (no generation comparison) |

Live reconciliation check: **no duplicate, reversed, or shared-pair candidates
exist** (queried); candidate 3 is the sole pair candidate, confirmed at
evidence_generation 4 with all evidence visible to the decision. Nothing to
reconcile.

## D1 — Convergence: the proposition is the identity

One helper in `discovery/support.py`:

    find_identity_candidate(connection, subject_entity_id, target_kind, target_id)
      -> candidate_id | None

- entity-entity: `same_identity` AND `((s=X AND t=Y) OR (s=Y AND t=X))` —
  orientation-safe.
- entity-account: `same_identity` AND `s=X AND target_account_id=Y` —
  directional (the subject is always the entity).

Both passes consult it before inserting. New creations use canonical
proposition keys (`digest("identity-pair", min, max)` for pairs,
`digest("identity", subject, "account", account)` for entity-account) so the
UNIQUE constraint itself converges any future writer that skips the lookup.
Existing rows keep their keys (candidate 3 keeps its lexical-era key; keys are
uniqueness, not identity). The URL-claim generator is deliberately untouched:
its candidates carry reference provenance and reference-scoped release
semantics (review round 2, finding 1) — convergence onto its rows happens via
the lookup, not by re-keying them.

Order independence matrix (tested): lexical→work-graph, work-graph→lexical,
URL-claim→lexical, URL-claim→work-graph — all attach to one row; evidence from
every detector accumulates; decided/rejected candidates gain evidence without
state resurrection (review remains the only state changer).

## D2 — Provider scoping and the circularity cut

Side resolution becomes two recorded channels:

- **tag_links**: `attribution_tag_links` rows for the side's tag ids —
  retained, reviewable claims (whatever their recorded basis).
- **names**: entity names agreeing with the tag spelling at any rung,
  constrained to entities whose `platform_id` equals the side tag's platform.
  Cross-provider name agreement never resolves a side: that agreement is
  evidence the lexical pass already proposes; using it to map a lineage side
  would make portfolio evidence restate the name signal.

Live consequence (measured, recorded): the three d-rex lineages'
danbooru/sankaku sides resolved only by cross-provider names, so under
scoping they become one-sided and the pass no longer corroborates candidate 3.
The evidence rows already attached remain as append-only history (their
components name the platforms and tags, so a reviewer can see the basis); the
operator's confirmation stands on its recorded note. The non-circular path to
portfolio corroboration is retention first: promote the far-side artist into
an entity, create its tag link, then the lineage resolves through retained
rows. Channels are reported per side and carried in evidence components
(`side_channels`), and the report counts corroboration by channel
combination, so name-channel-based corroboration stays visible to review.

Instance scoping: tags carry platform but not instance; entities carry
`instance_host` — platform-level scoping is what the data supports; noted as
a limitation rather than guessed at.

## D3 — Lead provenance: one lead, every origin

Migration `0048`:

- `discovery_artist_lead_origins`: `(discovery_artist_lead_origin_id PK,
  discovery_artist_lead_id FK ON DELETE CASCADE, origin_kind, origin_reference,
  origin_raw, matched_index_name, matched_rung, matched_name_kind,
  recorded_at)` with `UNIQUE(discovery_artist_lead_id, origin_reference,
  origin_raw, matched_index_name, matched_rung)` — idempotent re-runs add
  origins to existing leads without duplicating.
- `discovery_artist_leads.matched_url_origin TEXT NOT NULL DEFAULT 'generated'
  CHECK (IN ('generated','observed'))` — the artist-page URL is a generated
  profile URL today; the column makes that explicit and leaves room for
  observed URLs.

The pass records one origin row per DISTINCT matching pool item (kind,
`tag:`/`attribution:`/`account:` reference, raw spelling) per matched index
name and rung — `bucket[0]` disappears; every distinct supporting match is
retained on the single lead. `is_active` is read from the artist's
`artist_entries` row (the record's status), never from the alias row that
happened to match. Promotion already references the lead
(`discovery_lead_promotions.discovery_artist_lead_id`), so the chain
promotion → lead → origins is complete.

## D4 — Measurement completeness and the alias queue

Both passes: lead/candidate limits gate CREATION only. The loops continue
measuring (agreement, resolution, ambiguity, queue eligibility) and report
`stopped_reason` alongside COMPLETE population counts. The alias queue
reports `{"total": eligible, "shown": examples[:MAX_EXAMPLES]}` — total is
every name-disagreement lineage reaching no retained entity on both sides,
independent of the display bound.

## D5 — Component-based lineage derivation

`aggregate_lineages` stops enumerating md5 pairs and iterates
work-equivalence components:

1. `derive_work_keys` (unchanged semantics: md5 bytes + equivalence
   relationships in conclusion statuses + reviewed same labels; never descent
   kinds) now also returns per-component **binding kinds** — {md5,
   relationship, label, mixed} — preserving the distinction between declared
   hash agreement, reviewed equivalence, and operator labels.
2. Per component: group member posts by platform; for each unordered
   platform pair, the union of artist tags on each side forms the tag
   cross-product; each tag pair gains the component as ONE distinct work.
   Mirrors collapse inside the component (no pairwise inflation); post-pair
   counts remain a reported measurement, not the unit.
3. Cross-platform components only; single-platform components never form
   lineages (unchanged).
4. The report separates `md5_only` components from relationship/label-bound
   ones, so added coverage is measured against the md5 baseline rather than
   silently merged into it.

The md5 baseline must reproduce: components bound only by shared md5 must
yield the same lineages as the old pair join (verified live).

## D6 — Reconsideration surface

`queries.candidate()` gains a `reconsideration` block:
`{"decided": bool, "last_decision": state|None, "decision_evidence_generation",
"current_evidence_generation", "new_evidence_since_decision": bool}` — the
candidate's current `evidence_generation` against the latest decision's
recorded generation (the decisions ledger already snapshots it).
`queries.candidates()` adds `new_evidence_since_decision` per row (latest
decision subquery). Nothing auto-reopens: the signal informs review; only
review changes state.

## Risks / trade-offs

- Scoping drops the only live portfolio corroborations (3→0 expected): honest
  correctness over a demo-ready number; recorded on the epic.
- Canonical creation keys diverge from the generator's reference-keyed rows:
  intentional; the generator's keys encode claim provenance.
- Origins add rows per lead (N matching identifiers): bounded by the pool
  size per artist key; measurement reports origin counts.
- Component iteration over all posts (54k+) groups in memory: same order as
  before; singletons skipped.

## Testing strategy

- Convergence: all four execution orders land on one candidate row with both
  evidence kinds; reversed-orientation lookup; rejected candidate gains
  evidence without resurrection; listing shows one candidate.
- Scoping: cross-provider same-spelling entity never resolves a side;
  same-platform name match resolves and is reported as the names channel;
  conflicting tag links keep set-valued ambiguity; channels in components.
- Provenance: two pool identifiers matching one artist → one lead, two
  origins with raw spellings/rungs/refs; inactive artist via alias records
  is_active=0; generated URL marked; promotion references the lead.
- Measurement: alias queue total vs shown; candidate-limit run keeps full
  agreement/resolution/queue counts in both passes.
- Coverage: different-byte same_work posts on two platforms with artist tags
  form a lineage; mirror posts in one component count once; binding kinds
  reported; md5-only components reproduce the md5 baseline.
- Reconsideration: decided candidate + new evidence → flag true in
  match-show and listing; undecided or unchanged → false/None.
- Migration: 0048 applies at 47→48; pins bumped (5 assertions).
