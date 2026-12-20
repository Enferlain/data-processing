# Design

## Context

The deferred similarity experiments need three material categories over the
verified corpus: copies (the same work on two platforms), versions (distinct
bytes of one work), and hard negatives (distinct works sharing an artist).
Every input fact is already retained and derived today: work components come
from `work_graph` (the same read-time derivation the resolution policy counts
through), byte verification from `occurrence_assets` → `assets.verified_md5`,
and identity attribution from the two authorship channels the portfolio report
uses. The 2026-12-20 throwaway measurement (`tmp/corpus_measurement.py`)
established the shapes: 899 verified components, 5 cross-platform components,
2 multi-hash components, 1 multi-page post, and identity pools up to 157
components (12,246 pairs) — enough to demand a durable, re-runnable surface
instead of a scratch script.

## Goals / Non-Goals

Goals: one offline, deterministic CLI derivation of every category with stable
ids and exact totals; re-runnable after each acquisition batch; reads only
retained catalog state.

Non-Goals: no model downloads or GPU inference (deferred experiments run on
this material later, elsewhere); no pair labeling or verdicts (the report
derives candidates, the operator labels through `pair_labels` as today); no
new catalog state or migrations; no similarity computation of any kind.

## Decisions

- **Single module `src/media_catalog/corpus.py`** (not a new package, not an
  extension of `library/portfolio.py`): the report shares portfolio's contract
  shape (offline, read-only, `--identity`-free whole-corpus scope) but not its
  data model; a single file keeps it discoverable next to `work_graph.py`,
  which it consumes. A package would be ceremony for one report function.
- **Reuse `work_components(connection)`** rather than re-deriving groupings:
  the experiments must be evaluated over exactly the components the
  resolution policy trusts; a second grouping would drift the moment either
  side changes.
- **Asset-keyed category pass, component-anchored**: one linear pass over
  components builds per-component asset facts (hash → assets → platforms →
  posts) and emits every category from that pass — the scratch measurement's
  quadratic mistake (occurrences × components) is not repeated; occurrences
  are grouped by post once up front.
- **Identity attribution = portfolio's two channels** (authorship roles
  `author`/`creator` via `identity_accounts`, plus attribution entities via
  `attribution_tag_links`): reusing the harvest-scope definition keeps "the
  artist's works" meaning identical across the portfolio and corpus reports.
- **Hard negatives count components, never raw hashes**: two pages of one
  multi-page work are one work; the pair count is C(n,2) over distinct
  components of one identity — the same anti-inflation rule the operator set
  for acceptance thresholds (2026-12-15 feedback).
- **Listing caps with exact totals** (`--list-limit`, default 25): every
  category reports its full population count; listings are deterministic
  (sorted by key) and the cap is stated in the output. The identity pair pools
  reach five digits — listing them unbounded is noise.
- **CLI family `catalog corpus`** with the one subcommand `report`:
  the family leaves room for later derivations (e.g., an export projection of
  the same material) without inventing flags now.

## Risks / Trade-offs

- **Component identity is review-sensitive**: a later operator `same` label
  can merge two components and shrink the negative pools; that is correct —
  the report is re-runnable and the corpus state is dated in the output's
  provenance, not pinned.
- **Cross-platform copy candidates include re-encodes** (differing hashes
  across platforms of one component): they are candidates for the matching
  experiments, not verdicts; the report never asserts same-work identity
  beyond what the component derivation already retained.
- **Multi-page detection needs occurrence→asset links per post**: only
  file-verified pages count; posts whose pages were never downloaded stay
  invisible to this category until acquisition covers them — acceptable, the
  report is a coverage-anchored view.
