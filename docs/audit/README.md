# Foundational capability audit — 2026-12-22 (living baseline updated 2026-12-23)

Audit of the entire repository and the live catalog (`catalog-output/catalog.sqlite3`,
6.36 GiB, schema 60→61 as of 2026-12-23; originally measured at schema 54) against the
eight-area foundational capability brief. Phases 0–6 and the subsequent foundational
integration & validation pass landed on 2026-12-23.

## The fundamental question

> How close are we to having a complete, reliable, usable system for gathering,
> organizing, cross-referencing, verifying and utilizing data across heterogeneous
> sources using conventional software alone?

**Answer: the repository has substantial, proven acquisition, provenance, and
identity-evidence infrastructure, while significant foundational functionality
remains unfinished — especially search and browsing, activation and ongoing
consistency of retained data and relationships, identity correction/undo/split,
remaining retrieval/cross-referencing gaps, and end-to-end workflows across all
seven input types.** (Per maintainer review on 2026-12-23, no approximate overall
percentage estimate is used.)

Concretely (see [live-baseline.md](live-baseline.md) and the 2026-12-23 updates in
[completion-plan.md](completion-plan.md)):

- **Operational & verified**: 10,276 bounded provider runs across 9 live platforms;
  201,710 posts / 196,408 occurrences / 195,315 anchored works (100%, ongoing
  `upsert_media` hook) / 20,850 typed relationships; incremental FTS5 search
  (`post_search`, `attribution_search`, `tag_search`); zero-copy transactional
  `mode=ro` read-only access (concurrent-writer and WAL-transition safe; `immutable=True`
  strictly opt-in for verified offline backups); append-only source revisions &
  chronological `*_revision_observations` (unified keep-latest live rows, A→B→A
  latest-observation ordering, `occurrence_asset_revisions`); transient `local_pickup`
  `location_checks` (47,047 rows, 0 `managed_roots` registered, 0 bytes copied);
  528 `R10_official_account_link` confirmations (`865` identities, stratified validation
  complete, unavailable-target guard added; `cid=507` returned to `pending` via append-only
  undo decision `529`); verified schema-54, schema-60, and schema-61 backups
  (`20261223T085337Z.sqlite3`, `20261223T111150Z.sqlite3`, `20261223T145110Z.sqlite3`);
  `catalog holdings` and `catalog workflow <intent>` drivers across all 7 input types;
  X single-post retrieval wired into `adapters/x/` (`FETCHABLE_PLATFORMS = RESOLVED_PLATFORMS`);
  `location_checks` production writers wired for `managed_cas`, `remote_*`, and `api_refresh`.
- **Still limited / deferred**: Sankaku live lookup/refresh requires
  credentials and awaits multi-ID `md5:` batching (P4.7); `mastodon` is grammar-only;
  `safebooru`/`rule34` are untested live; `commentary`/`notes` hold 0 live rows;
  backup retention schedule (P0.5) remains open; 25 unresolved target-ref account
  candidates and 1,003 pending attribution candidates remain in the review queue.

## Deliverables

| Deliverable | Document |
| --- | --- |
| A — Master capability matrix (+ machine-readable) | [capability-matrix.md](capability-matrix.md) · [capability-matrix.json](capability-matrix.json) |
| B — Provider capability matrix | [provider-matrix.md](provider-matrix.md) |
| C — End-to-end workflow assessment | [workflow-assessment.md](workflow-assessment.md) |
| D — Live catalog baseline | [live-baseline.md](live-baseline.md) |
| E — Gap analysis (8 classes) | [gap-analysis.md](gap-analysis.md) |
| F — Prioritized completion plan + acceptance criteria | [completion-plan.md](completion-plan.md) |

## Headline findings (original 2026-12-22 baseline — see above for 2026-12-23 fixes)

These were the schema-54 findings that drove the Phases 0–6 completion pass; items
1–5 are resolved on schema 61 (see [completion-plan.md](completion-plan.md)):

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
