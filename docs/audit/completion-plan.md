# F — Prioritized completion plan

Dependency-aware; "make existing functionality work together" first, then defects,
then gaps, then infrastructure. The dedicated organization pass already completed
(2026-12-22, `docs/archive/repository-reorganization.md`); its small residuals are
folded in at their natural slots (marked **[org-residual]**). Nothing here was
implemented during the audit — this is the plan. Bead candidates are marked `bd`.

## P0 — Operator actions and correctness decisions (no code)

| # | task | why first | acceptance |
| --- | --- | --- | --- |
| F0.1 | **Take a backup now** (`catalog backup --keep N`) and adopt a schedule | five weeks of irreversible decisions are unbacked (E.3.5) | backup exists, dated 2026-12-2x, manifest verified |
| F0.2 | Run `remote-reconcile` on the 2 stale `running` lookup runs | 30-second hygiene fix with an existing command | 0 rows in `candidate_lookup_runs WHERE status='running'` older than a day |
| F0.3 | Decide the single-member-confirmation semantics (302 confirmed-but-unmembered propositions, E.3.1) | blocks honest identity reporting; either materialize single-entity identities or label the propositions explicitly | decision recorded; counts reconcile (`confirmed == members + explicit singletons`) |

## P1 — Make the read path work on the real catalog (the top defect cluster)

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| F1.1 | Give the inspection queries a live-connection (or single-snapshot-per-process) path: `media list/show`, `assets *`, `lookup runs/show`, `metadata runs/run-show`, `export plan/run` — the same pattern corpus/portfolio/as-of already use (proven 2–32 s live) | F0.1 (safety net) | every inspection command completes <10 s on the 5.9 GB catalog; export plan/run produce output |
| F1.2 | Add the `media_occurrences(post_id)` index (one migration) | — | EXPLAIN shows index use; harvest item planning no longer scans 196k rows |
| F1.3 | Fix search: stop rebuilding FTS per query; populate the index event-driven; extend coverage to attribution names/aliases and tag spellings (author handles/names are already covered) | F1.1 | `catalog search <name>` finds a danbooru/sankaku attribution artist, not only account-authors; search <2 s live |
| F1.4 | Kill per-item full-catalog snapshots in acquisition (`acquisition/service.py:524`, `interleaved.py:259` → pass the live connection into the currency check) | F1.2 | a 100-item harvest performs 0 full-catalog copies; wall time per item drops measurably |
| F1.5 | Backup retention default + doctor warning when backups lag the catalog (age/size) | F0.1 | `catalog backup` defaults to bounded retention; doctor flags stale backup state |
| F1.6 | **[org-residual]** Finish the reads.py consolidation (3 remaining copies) and hoist `_IMAGE_MEDIA_SQL`; fix the two README dependency omissions | — | no duplicate open-rule outside reads.py; docs accurate |

## P2 — Activate dormant capabilities (all implemented, all tested)

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| F2.1 | Run `materialize_works` to completion (works anchoring: 77.3% → ~100% of posts-with-occurrences) | F1.2 | `works` covers ≥99% of posts with occurrences; works-based export matches component-derived totals |
| F2.2 | Run the relationship seeder: `same_bytes` from the 58 cross-platform hash groups (at minimum), then `reposted_from`/`parent_of` from retained `post_relations` | F2.1 | `relationships` holds ≥58 same_bytes rows + provider-declared edges; corpus report's copy groups each have a materialized relationship |
| F2.3 | **Adopt the operator's 24,160 hashed local files into CAS** (the `assets adopt` path; zero network) | F0.1, F1.1 | adoption ledger non-empty; verified-asset count rises by the number of distinct local files; occurrence→asset links materialized for matches |
| F2.4 | Account-candidate review: add accounts to the review queue (or a parallel lane) and decide the 552 pending | review-queue projection extension | `account_match_candidates` pending count reaches a reviewed steady state; first account decisions recorded with provenance |
| F2.5 | Admit sankaku to the `lookup` CLI (adapter exists; 148 runs already prove the lane) | — | `lookup run --provider sankaku` executes |
| F2.6 | Materialize confirmed candidate→relationship edges (`materialize_candidates`) after F2.2 so the typed graph reflects decided work identity | F2.2 | confirmed `same_work` labels appear as relationships; dossier related-works section reads from one source |
| F2.7 | Classify `attribution_urls.url_kind` on write (and backfill once) — the vocabulary exists unused | — | zero NULL url_kind on new writes; backfill recorded as a bounded run |

## P3 — Usability and workflow integration

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| F3.1 | Catalog-wide holdings/staleness report: coverage classes (file_verified / metadata_only / listed) per platform and per identity, plus "changed since DATE" (as-of already exists per subject; extend to scope) | F2.1, F2.3 | one command answers "what do I have / what's missing / what changed since 2026-12-01" |
| F3.2 | A cycle driver for the operator loop (e.g. `catalog harvest --identity N` sequencing refresh→discover→resolve→review-queue-report→download-fresh with per-step budgets and a single summary) | F1.1, F1.4, F2.4 | one command completes a bounded cycle end to end; each step's ledger rows carry the driver's run linkage |
| F3.3 | `resolve report` (resolution state: identities, propositions by lane, rule reach) — the queue totals already compute it | — | command exists; totals match live-baseline D.2 numbers |
| F3.4 | Uniform argument shapes (`catalog` positional everywhere; consistent subcommand ordering) | — | no family uses the `--catalog` flag; help text consistent |
| F3.5 | x.com URL grammar in `link_resolution` (map status URLs to the x platform + native id; fetch still goes through the timeline/enrichment channels, but resolution stops failing) | — | `fetch --resolve-only` on an x.com status URL resolves |
| F3.6 | Collection browsing (`catalog observations` / likes-bookmarks view over the retained evidence) | — | the operator can list what they bookmarked/liked with provenance |

## P4 — Reliability and scaling hardening

| # | task | depends on | acceptance |
| --- | --- | --- | --- |
| F4.1 | Import-order smoke test guarding the lazy-import placements (import every module in isolation; assert no cycle) — one `__init__` edit is currently one mistake from a hard cycle | — | test in suite; fails if a documented lazy edge is hoisted into a cycle |
| F4.2 | Chunk the `discover-links` scan (per-batch commits) or extract link observations at retention time so passes stop re-parsing every payload | F1.2 | an interrupted pass resumes; a pass observes new rows without full re-scan cost |
| F4.3 | Bind raw observations of the seed channel to a platform row (or an explicit `operator` pseudo-platform) so per-platform denominators stop missing 3.5% | — | zero platform-less raw observations on new writes; backfill bounded and recorded |
| F4.4 | Wire or archive the two dormant credential mechanisms (EnvironmentCredentialResolver, acquisition CredentialResolver) | — | either a production consumer or a README note marking them contract-only |
| F4.5 | Identity-conflict surface: populate `attribution_identity_conflicts` from the disagreement projection lanes it was built for | F2.4 | conflict table non-empty for genuinely conflicting confirmations; queue shows the conflict lane |

## Deferred (explicitly out of foundational scope)

Visual/perceptual similarity (beads `ry2`/`hvs`; the corpus-report pair categories
are the prepared feeding ground), ML-assisted anything, general web UI,
mastodon/kemono provider expansion, second data family. All have recorded decisions
or open beads; none block foundational completeness.

## Acceptance criteria — "the foundational system is sufficiently complete"

The system is foundational-complete when, on the live-scale catalog:

1. **Every CLI surface executes** — no command fails on catalog size; inspection
   commands <10 s (F1.1), harvest performs no per-item copies (F1.4).
2. **Findability**: an artist reachable by name via search/dossier; an asset by
   hash; a post by URL — each in <5 s (F1.3, F3.5).
3. **No dormant data-model layer**: works anchored ≥99%, relationship graph seeded
   and reflecting confirmed decisions, adoption path exercised (F2.1–F2.3, F2.6).
4. **Every generated proposition has a review path**: attribution (exists), pair
   labels (exists), accounts (F2.4) — no evidence-carrying queue starving anywhere.
5. **Operator safety**: backups current (schedule + doctor check), stale runs
   surfaced, single-writer assumptions enforced or documented per surface (F0/F1.5/F4).
6. **One command per operator intent** for the two core cycles (harvest, identity
   review), even if internally multi-step (F3.2).

Estimated ordering dependencies: F0 → F1.1–F1.3 → (F2.*, F3.3) parallel → F3.1/F3.2
→ F4 hardening interleaved. F2.3 (adoption) is the highest value-per-effort item in
the plan: no network, existing code, thousands of files.
