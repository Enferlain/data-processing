# E — Gap analysis

Findings separated per the audit brief. Each names the affected matrix rows and
carries evidence. Ordered by severity inside each class.

## E.1 Missing foundational functionality

1. **Catalog-wide staleness/completeness report** (1.11, 7.4): nothing answers
   "which records are missing metadata / which holdings are unverified / what
   changed since date" at catalog scope. Per-identity coverage classes exist
   (portfolio) but no global view; the operator navigates by knowing where to look.
2. **Account-candidate review surface** (6.3): 552 evidence-carrying propositions
   pending forever; attribution pairs have a queue, accounts have none.
3. **End-to-end cycle drivers** (6.1): no command sequences the
   enrich→discover→resolve→review→harvest loop; every step is a separate invocation
   with internal-ID handoffs.
4. **Identity undo/split** (5.6): reversals exist in the pair-label channel and
   handle release exists, but there is no surface to un-confirm a bad identity
   decision (the append-only model supports it — no decision path implements it).
5. **`resolve report`** (C.3): resolution state is not readable as a report;
   state must be assembled from dossier/matches/SQL.

## E.2 Existing functionality that is disconnected or underutilized

1. **Inspection/export surfaces refuse the live catalog** (6.2, 7.2, 7.8): `media`,
   `assets`, `lookup runs`, `metadata runs`, `export plan/run` all fail instantly on
   5.9 GB (512 MiB read-only deserialization cap in `database.py`); built when the
   catalog was <512 MB, never revisited. A full snapshot is feasible (64.9 s /
   6.38 GB RSS measured) and live-connection derivations (corpus/portfolio/as-of/
   review/dossier) already prove the pattern.
2. **Typed relationship graph + seeder + materializer** (4.2): implemented, tested,
   1 pilot row. The pair-label channel and read-time components carry the real load.
3. **Works anchoring** (2.9): `materialize_works` never run to completion — 77.3% of
   posts unanchored; `works`-based exports undercount ~4.4×.
4. **Adoption of operator-held files** (1.2, 5.9): 24,160 local files already hashed
   as seeds; the adopt-to-CAS path has zero runs. The single cheapest large coverage
   win available (thousands of the operator's own files → verified assets without a
   single network request).
5. **Provider-declared relation layers** (3.10, 4.7): `post_relations.parent_of`
   (20,784 rows), pools (433 + 8,991 members), commentary/notes tables (0 rows) —
   retained, never consumed by discovery/acquisition/relationship materialization.
6. **`artist_exact_name` lookup and index-hits discovery** (3.4, 2.8): both live but
   nearly unused (2 runs / 14 hits); name→identity flows through leads instead.
7. **Dormant credential mechanisms** (8.4): `EnvironmentCredentialResolver` and the
   acquisition `CredentialResolver` callable are implemented and test-pinned with no
   production consumer.
8. **x-likes DB import channel** (1.1): implemented, unused on this catalog.

## E.3 Correctness and reliability defects

1. **~~Confirmed-but-unmembered propositions~~ (Erratum 2026-12-23)** (D.2): verified via
   `catalog resolve report` that all 772/772 confirmed `attribution_match_candidates`
   have every endpoint present in `identity_attribution_entities` / `identity_accounts`
   (`0` unmembered); the earlier 302 figure came from counting single-column FKs (470).
2. **Platform-less raw observations** (D.1): 3,148 (3.5%) raw observations with NULL
   platform from the seed channel — every per-platform denominator silently misses
   them.
3. **`attribution_urls.url_kind` uniformly NULL** (D.2): the kind vocabulary exists,
   is never written — handle-resolution claims can't be classified by kind.
4. **Stale run hygiene is manual** (1.8): 2 lookup runs `running` since 2026-11-15;
   nothing surfaces them; `remote-reconcile` exists but must be remembered.
5. **Backup operational lapse** (5.8): newest backup 2026-11-14 (23 MB) vs 5.9 GB —
   a five-week decision-irreversibility window. Not a code defect; a standing
   operational risk.
6. **Single-transaction discovery scan** (6.6): `discover-links` parses every raw
   payload in one transaction; interruption rolls back the whole pass.

## E.4 Provider coverage limitations

1. x.com URLs unresolvable by `fetch`/`discover` (X is import/timeline-only) (B.2).
2. Sankaku lookup adapter not admitted by the `lookup` CLI (B.2).
3. Pixiv has no lookup adapter (hash/name reverse lookup impossible against pixiv).
4. mastodon/safebooru/rule34 registered but zero-use (recognized URLs work the day
   content is pointed at them) (B.2).
5. Attribution (artist-entity) facts exist on only 3 of 13 platforms (D.1) — pixiv
   users have accounts but no artist records; gelbooru family has none either.

## E.5 Usability deficiencies

1. Search coverage excludes most of the artist universe: post text and author-role
   snapshots are searched, attribution names/aliases and tags are not (sankaku posts
   have no author participants at all); the live FTS table is empty (search never
   exercised on live) and the fts5 path rebuilds the index per query (7.1).
2. Internal-ID coordination (identity:2, attribution:57, account:4188) and 10–14
   command cycles (7.5, C.3).
3. Argument-shape inconsistency across families (`--catalog` vs positional;
   subcommand ordering) (C.3).
4. No browsing surface for the operator's own likes/bookmarks collections (7.6).
5. Expansion plans unexecutable until an estimate step is run — and the estimate is
   itself a separate command the workflow docs don't chain (C.1 W7).

## E.6 Maintainability and organizational problems

1. Read-path scaling cluster (8.8): per-item full-catalog snapshots in the harvest
   loop; FTS rebuild per search; reads.py materialize-per-open + 512 MiB cap; no
   `media_occurrences(post_id)` index on 196k rows; unbounded 6 GB×N backups.
2. Lazy-import discipline is prose-protected (no import-graph test) — one package
   `__init__` edit from a hard cycle (8.2).
3. Residual duplication from the reorg pass: 3 read-open copies, `_IMAGE_MEDIA_SQL`
   ×2 (8.3); two README dependency omissions + one layering-exception undocumented
   (8.1/8.7).
4. No automated enforcement of documented boundaries (dependency claims, digest
   discipline) beyond the records-surface pin (5.10).

## E.7 Scaling concerns

1. The inspection/read-path design multiplies full-catalog copies (per open, per
   harvest item) — measured 64.9 s / 6.38 GB per copy at 5.9 GB; growth is linear in
   catalog size per operation (E.6.1, 8.8).
2. `media_occurrences` per-post queries scan 196k rows per lookup (no index) — felt
   in every harvest/labeling/portfolio call (8.8).
3. Discovery pass cost scales with raw-payload mass (217k subjects re-scanned per
   pass; ~13 min per pass at current size by run timestamps) (8.8).
4. Backup storage grows ~6 GB per backup with no default retention (8.8).
5. `x_enrichment` LIKE scans over 250k external links per recovery pass (8.8).

## E.8 Explicitly deferred advanced functionality (out of scope by the brief)

1. Visual/perceptual similarity beyond exact bytes (crop-resistant hashing, pHash
   thresholds as evidence, embeddings) — beads `ry2`/`hvs`; matching-spike findings
   stand as the record; the corpus report's pair categories exist precisely to feed
   this later without new retention.
2. ML-assisted anything (semantic search, model scoring) — not begun, not needed for
   the foundational scope.
3. General web UI beyond the localhost review surface (7.9).
4. Mastodon-family and further kemono-family providers (recorded investigations,
   `docs/archive/`).
5. A second (non-media) data family — the kernel's generalization triggers remain
   unmet (no second consumer yet).
