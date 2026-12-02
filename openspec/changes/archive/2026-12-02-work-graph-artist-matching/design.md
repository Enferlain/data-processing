# Design: Work-graph artist matching

## Context

The evidence class is live and measured on the operator catalog
(`catalog-output/catalog.sqlite3`, schema 47, 2026-12-02):

- 19,292 cross-platform post pairs share a declared md5; **710 of them carry
  artist-category tags on both sides** (the audit's W5 class, reproduced exactly).
- The 710 pairs aggregate to **283 artist-pair lineages** over 622 distinct works;
  94 lineages span more than one work (`personal_ami`↔`personalami`: 63 distinct
  works; `butterchalk`↔`butterchalk`: 54; `polki`↔`polki`: 34).
- Only one lineage resolves to retained entities on both sides today:
  **`d-rex`↔`d-rex` over 9 distinct works** — the two d-rex representations
  (entities 1 and 2) already joined as pending lexical candidate 3.
- The catalog has 5 attribution entities and 7,166 artist tags; 2 tags link to
  entities (both `name_inferred`). The other 282 lineages retain no entities on
  either side: they are measured, not forced into candidates.

## Decisions

### D1 — The artist-identity verdict surface is the attribution candidate queue

The bead demands "its own queue family and verdict vocabulary; never reuse work
verdicts as artist verdicts." `pair_labels` cannot carry artist verdicts: its rows
are post-pair bound (`CHECK (post_a_id < post_b_id)`), its verdict CHECK pins the
work vocabulary (`same`/`variant`/`different`/`unsure`), and its unit (a post pair)
contradicts the lineage rule — one artist pair across N works is ONE review item,
not N post pairs.

The attribution candidate surface already is the artist-identity queue:
`attribution_match_candidates` (`same_identity`) reviewed through `catalog
match-review` with the vocabulary `pending`/`confirmed`/`rejected` — a distinct
vocabulary, in distinct tables, through a distinct review flow, with append-only
decision history. Work-graph lineages enqueue there as pending candidates, exactly
like the lexical family before them (vqv). No `pair_labels` row, work verdict, or
labeling-queue signal is ever written.

### D2 — Lineage = artist-pair × set of distinct works; work identity at read time

A lineage is keyed by the platform-pair/tag-pair quadruple
(`(platform_a, tag_a, platform_b, tag_b)`, canonically ordered) and its
corroboration is the set of distinct work keys. Work keys come from a union-find
over retained facts only, derived at read time, never stamped:

- post ↔ its declared md5 (byte identity — the dominant channel; the 18,765
  auto-confirmed pairs wrote labels, not relationships, so md5 equality must be
  an explicit edge),
- post ↔ its work anchor (`works.origin_post_id`, `work_representations`),
- work ↔ work for every non-rejected `same_work`/`same_bytes` relationship in a
  conclusion status (reviewed work identity beyond bytes),
- post ↔ post for every reviewed `same` pair label (operator and audit labels;
  auto labels restate md5 and collapse into the same component).

Descent kinds (`variant_of`, `derived_from`, …) are deliberately NOT edges: a
variant is a different work, and collapsing it would undercount the portfolio.
This mirrors `relationships/dependence.py`'s equivalence-only policy without
reusing its full-universe partition (the pass needs roots for a bounded pair set,
not labeled components for 54k objects).

**Distinct works stay separate from evidence-source dependence** (operator review
round 2): a danbooru post mirroring an e621 post carries copied tag rows — one
observation lineage — but it is still a distinct work when its bytes are distinct.
Dependence is reported (mirror and multi-post work counts); it never reduces the
distinct-work count. Copying is an argument about *independence*, portfolio size
is a count of *works*, and the evidence row names both.

### D3 — Complications are aggregation invariants, not special cases

- **Collaborations**: a work with artists {a1, a2} on side A and {b} on side B
  yields two lineages, (a1, b) and (a2, b), each counting the work once. Pairwise
  evidence never asserts artist-set equality: components carry exactly two raw
  spellings.
- **Copied metadata / mirrors**: multiple posts of one work on one platform
  collapse through the work key; the work counts once per lineage.
- **Incorrect tags**: a single mis-tagged work is a one-work lineage — weak
  evidence, surfaced for review, decided by the operator. No special case.
- **Multiple artists per work**: pairwise lineages only; no work-level claims.

### D4 — Entity resolution is set-valued; ambiguity blocks creation, never corroboration

A lineage side (platform, tag) resolves to the SET of entities reachable through:

1. `attribution_tag_links` rows for that tag, and
2. attribution entity names agreeing with the tag name at any ladder rung
   (exact → compact; the same measured ladder the lexical pass uses).

Live d-rex shows why sets, not scalars: the e621 tag `d-rex` links to BOTH
entities (`name_inferred` from each representation's names), and both
entities carry the name `d-rex`; per-side resolution is genuinely ambiguous.

- **Create**: a new candidate is created only when each side resolves to exactly
  one entity and the entities differ. Ambiguous or unresolved sides never create.
- **Corroborate**: an existing `same_identity` candidate for a pair whose subject
  and target both appear in the lineage's side sets (in either orientation) gains
  `artist_pair_lineage` evidence. The pair is already the review question; the
  lineage answers it with works. This is how d-rex's candidate 3 gains evidence
  without any uniqueness assumption.
- **Attach-or-create**: one candidate row per entity pair. The work pass queries
  for an existing candidate on the pair (either orientation) before inserting —
  the same one-row-per-pair precedent the post-candidate interpreter uses across
  evidence kinds (`candidate_lookup/interpretation.py`, MIN/MAX endpoint lookup).
  The operator reviews one item carrying all evidence, not one row per producer.

### D5 — Evidence shape and scoring interaction

One evidence row per (candidate, lineage, observed portfolio state): the
kernel lineages-not-observations rule applied inside the evidence ledger — N
works are one lineage row whose components name N, never N rows — and the
digest keys on the byte-identity md5 set the lineage was derived from, so a
growing portfolio records a new observation of the same lineage (the
append-only ledger keeps the smaller historical row) while the correlated
group's per-kind max ensures repeated observations never stack in scoring.

- kind `artist_pair_lineage`, detector `work-graph`, direction `symmetric`,
  stance `supports`; components: both raw tag spellings, both platforms,
  `distinct_works`, `name_agreement` (strongest rung where the two spellings
  agree, or `null`), example byte-identity md5s (bounded).
- **Strength**: 1 distinct work → `weak`; ≥2 → `moderate`; never `strong` or
  `exact`. Portfolio overlap is corroborative; mirrors can copy tag rows across
  many works, so repetition alone must not approach certainty. Review decides.
- **Scoring**: no `KIND_FAMILY` mapping (no operator label history exists for the
  kind; factor 1.0 — the calibrated-policy default for unmapped kinds).
  `artist_pair_lineage` joins the existing correlated group
  {`provider_source_reference`, `same_artist_overlap`} in `CORRELATED_GROUPS`:
  within a group, per kind only the max contribution counts, positives compound
  as probabilistic OR, negatives discount additively after the compound — never a
  sum. Today the kinds are also structurally separated (`same_artist_overlap` is
  post-candidate evidence; `artist_pair_lineage` attaches only to attribution
  candidates), so the registration is the documented compounding contract plus
  defense against future co-location. The post-level negative calibration
  (same-artist tag overlap → majority-different *works*, 2/52 labels) is
  untouched and answers a different question: it scores WORK identity on post
  candidates, never artist identity.

Expected live score effect: candidate 3 holds `lexical_name` (weak, 10) and gains
`artist_pair_lineage` (moderate, 35) — distinct kinds, no shared correlated
group, so they sum under the policy: 45, still far below any authority threshold,
still pending until reviewed.

### D6 — The alias-evidence queue is report-only

Name-disagreement lineages (live: the alias-shaped majority of the 283) prove two
spellings name one artist but resolve to no retained entities. They are surfaced
in the run report with their distinct-work counts and both spellings — evidence
for future reviewed `name_inferred` links (vnq) and lexical-alias review — and
nothing more: no link rows, no candidates, no alias verification. Re-running the
pass reproduces the queue from retained data (refresh-repeatable without
implementation changes, the vqv standard).

## Risks / trade-offs

- **Per-side ambiguity blocks creation**: lineages whose sides resolve ambiguously
  but have no existing pair candidate produce no candidate. Deliberate: the pass
  never invents a pair from a cross-product of ambiguous sets. Live cost: zero
  (the only both-resolvable lineage is d-rex, which has a candidate).
- **Report-only queue could be called hidden state**: it is fully derived from
  retained tables; persistence would duplicate derivable data without provenance
  (unlike vqv leads, which carry index-snapshot revisions).
- **md5 edges restate auto labels**: the union-find carries both; the redundancy
  is harmless (same component) and keeps each fact source honest.

## Testing strategy

- Pure aggregation tests (`work_graph.py`): N works one lineage; mirror copies
  collapse; collaboration pairwise split without set claims; distinct works vs
  source dependence; canonical ordering.
- Pass tests (`tests/test_work_graph_pass.py`): candidate creation on unique
  per-side resolution; corroboration attaches to an existing pair candidate
  (created first by a lexical-style producer) with score compounding; ambiguity
  blocks creation; single-work weak vs multi-work moderate; name-disagreement
  lineage with resolvable entities still produces rung-independent evidence;
  alias queue without entities; idempotent re-run (no duplicate candidates or
  evidence); separation (no `pair_labels`, relationship, or work writes; nothing
  confirmed).
- Scoring test: `artist_pair_lineage` + `same_artist_overlap` co-located on one
  candidate's evidence compound (per-kind max, OR-compound, additive negative),
  never sum.
- Live run: the 710/283/94 measurement reproduces; candidate 3 gains the
  `artist_pair_lineage` evidence row naming 9 distinct works.
