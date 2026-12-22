# Foundational capability audit — 2026-12-22

Audit of the entire repository and the live catalog (`catalog-output/catalog.sqlite3`,
5.9 GB, schema 54) against the eight-area foundational capability brief. Scope was
assessment only: no refactors, no remote acquisition, no model downloads; the live
catalog was preserved (all queries read-only; the audit's CLI demonstrations ran
against a throwaway fixture or as read-only derivations).

## The fundamental question

> How close are we to having a complete, reliable, usable system for gathering,
> organizing, cross-referencing, verifying and utilizing data across heterogeneous
> sources using conventional software alone?

**Answer: the gather/organize/cross-reference/verify core is complete, reliable, and
proven at real scale — roughly 80% of the foundational system exists. The utilize
half is where it breaks: at the current 5.9 GB the system's own inspection, search,
and export surfaces fail or crawl, two data-model layers were never activated, and
every workflow is a hand-sequenced 10–14 command loop. The gaps are overwhelmingly
integration and activation gaps in already-built machinery, not missing capability.**

Concretely (all measured, [live-baseline.md](live-baseline.md)):

- **Works**: 10,276 bounded provider runs across 9 live platforms with honest
  terminal outcomes; 201,710 posts / 196,408 occurrences / 26.3M rows organized;
  1,074 verified assets with total byte dedup; every decision provenance-recorded
  (1,513 policy decisions, zero manual bindings, 40 provider-claim mismatches caught
  by verification).
- **Reliability**: idempotent re-runs (a 217k-subject discovery pass yields 534 new
  rows), resumable checkpoints (772), budget pauses that actually resume, honest
  failure taxonomies. The identity chain (candidate → evidence → policy → review →
  identity) is the strongest subsystem in the repository.
- **Usability — where it fails**: `media`, `assets`, `lookup runs`, `metadata runs`
  and `export` refuse the live catalog outright (a 512 MiB read-only cap built for a
  280×-smaller database); `search` cannot find an artist by name (post-text only,
  empty FTS); browsing requires SQL. Works anchoring sits at 22.7% and the typed
  relationship graph holds 1 pilot row while read-time substitutes carry the load.
  The newest backup predates five weeks of decisions.

If P1–P2 of the [completion plan](completion-plan.md) land — re-point the inspection
queries at live connections (the pattern three projections already use), one index,
activate the dormant materializers, adopt the operator's 24,160 already-hashed local
files — the system crosses from "reliable pipeline with an unusable read surface" to
a genuinely usable local-first catalog. That is weeks of integration work, not new
infrastructure.

## Deliverables

| Deliverable | Document |
| --- | --- |
| A — Master capability matrix (+ machine-readable) | [capability-matrix.md](capability-matrix.md) · [capability-matrix.json](capability-matrix.json) |
| B — Provider capability matrix | [provider-matrix.md](provider-matrix.md) |
| C — End-to-end workflow assessment | [workflow-assessment.md](workflow-assessment.md) |
| D — Live catalog baseline | [live-baseline.md](live-baseline.md) |
| E — Gap analysis (8 classes) | [gap-analysis.md](gap-analysis.md) |
| F — Prioritized completion plan + acceptance criteria | [completion-plan.md](completion-plan.md) |

## Headline findings

1. **The read path refuses the catalog it built** — every reads.py-path inspection
   surface (media/assets/lookup-runs/metadata-runs/exports) fails instantly on the
   live 5.9 GB file; a full snapshot is feasible (64.9 s / 6.38 GB, measured) and
   three projections (corpus 13 s, portfolio 3 s, as-of 2 s) already run on live
   connections. One integration pattern fixes a dozen surfaces. (E.2.1)
2. **Dormant capability, not missing capability**: typed relationships (1 row),
   works anchoring (22.7%), file adoption (0 runs against 24,160 hashed local files),
   account review (552 pending, no queue), sankaku lookup (adapter exists, CLI
   omits it). (E.2)
3. **The identity core is the model subsystem**: 1,513 provenance-recorded policy
   decisions across six rules, byte-identical autoconfirm with recorded reversals,
   append-only everything, claim verification catching provider lies. (A §3, §5)
4. **Search has never run on the live catalog and cannot see most artists** —
   coverage stops at post text and author-role snapshots; the attribution
   name/alias vocabulary (where most of this catalog's artists live) and tags are
   unsearched; the live FTS index is empty precisely because no search has ever been
   exercised, and each fts5 query rebuilds the whole index. (E.5.1, plan F1.3)
5. **Backup lapse**: last backup 2026-11-14 at 23 MB vs today's 5.9 GB — the
   operator's own decision history is the most valuable unbacked asset. (E.3.5,
   plan F0.1)

## Method and evidence standard

Documentation and prior completion reports were treated as claims and verified:
source-cited (`file:line`), measured against the live catalog (exact SQL, read-only),
or demonstrated by real CLI runs (fixture traces + live read-only derivations, all
timed). Changelog operational claims that could be re-measured held exactly (D.8) —
the historical record is trustworthy. Union-find derivations that cannot be
expressed in bounded SQL were executed through the catalog's own offline projection
commands rather than approximated. Ten parallel audit agents were planned; eight
died to a provider rate-limit mid-run, and their areas were covered by direct
measurement and source reads instead (the two completed agent reports —
live-baseline and maintainability — are folded in here). Known unknowns are marked
in each deliverable, not papered over.
