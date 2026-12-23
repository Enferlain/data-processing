# C — End-to-end workflow assessment

> **Historical snapshot (2026-12-22, schema 54).** Preserved as the audit trace prior to
> `catalog workflow`, `catalog holdings`, `adapters/x/`, and `sankaku` lookup admission. For
> current schema-61 state, see [README.md](README.md) and
> [completion-plan.md](completion-plan.md).

Method: the seven entry points from the audit brief were traced with **real CLI
invocations** — offline paths (fixture catalog under `/tmp`, offline plan modes,
read-only derivations) were executed and their outputs captured; network paths were
traced through source + tests (marked *test-pinned, not demonstrated live*). Live
catalog demonstrations where read-only (`dossier`, `portfolio`, `corpus`, `as-of`,
`review queue`) were executed against `catalog-output/catalog.sqlite3` and timed.

## C.1 Entry-point traces

### W1 — a post URL
`catalog fetch <cat> <url>` resolves any supported-site post URL to
(platform, operation, target) — demonstrated for danbooru and gelbooru-family
grammars (gelbooru's query-string form included). `--resolve-only` is offline;
the full fetch then syncs post metadata through the provider adapter
(*test-pinned*: `test_catalog_cli.py`, fixture suites).
**Stops at:** x.com URLs — `fetch`/`discover` reject them (no X grammar in
`link_resolution.py`; error demonstrated live). X content enters only via
archive import or `x-enrich timeline`. Also note fetch is one URL per invocation
(no batch-URL file input).

### W2 — an artist name
The name→identity chain works but is spread across surfaces:
`discover --search-term` (active mode) → lexical pass + artist-index leads →
`leads promote` (252 live promotions) → artist-record fetches (`metadata
<provider>-artist`, sankaku-artist materialization) → attribution entities →
candidates → `resolve run` (policy) → `review queue` (776 flagged live) →
`artist-dossier <cat> <name>` resolves a bare name or `identity:ID` to the full
view (**demonstrated live**: butterchalk `identity:2` resolved accounts×2,
entities×3, works, labeled pairs, candidates, leads in 32 s).
**Stops at:** nothing structural — but the chain is 5–8 commands the operator
must sequence by hand, and `lookup run --strategy artist_exact_name` (the
direct name→provider-records query) has been used **twice** live.

### W3 — an account identifier
`x-enrich account` (stable-id verified claims, handle binding) and `x-enrich
timeline` (resumable ingestion, 2 providers) work for X — 3,610 live runs.
`metadata pixiv-profile`/`pixiv-account-artworks` for pixiv. `library plan
--target account:ID` then expands holdings (7 pixiv plans live).
**Stops at:** account-candidate review — `matches --kind account` lists 552
evidence-carrying pending propositions, but there is **no account review queue and
zero account decisions** live; account memberships only arise via attribution
candidates/handle bindings.

### W4 — a file or image
`discover --file` (bare-file discovery) hashes the file and starts a session from
its verified md5/sha256 — **demonstrated live on the fixture** (session planned,
hashes searched, file seed persisted). The operator's real local tree is already
hashed: **24,160 discovery file seeds** live (md5+sha256 each).
**Stops at:** `seed create` requires the found-URL to resolve to a supported
platform post (demonstrated refusal for a non-platform URL), and the **adoption
path (operator-held bytes → CAS) has zero live rows** — 24k hashed local files
never became verified assets. `assets adopt` is implemented and test-pinned only.

### W5 — a known hash
`lookup run --provider <p> --strategy declared_md5|verified_md5` — 77,333 live
runs, overwhelmingly crosscheck-driven (74,947 verified_md5 runs). Hash→asset:
`assets list --sha256` (implemented) **but fails on the live catalog** (512 MiB
read-only limit). `discover --file` with a hash-bearing file works (W4).
**Stops at:** the browsing side — finding the retained asset for a hash on the
live catalog requires SQL, because the inspection surface refuses the file size.

### W6 — an existing collection or archive
**Demonstrated live end-to-end on the fixture**: `ingest xarchive` → 1 account,
1 post, 1 occurrence, bookmark observation; re-import reports `reused: true`
(idempotent); `search` finds the imported text; `discover-links` extracts the
in-text danbooru URL and creates a scored candidate (official_link evidence, score
70); `match-show` renders it. The live catalog itself is the proof at scale (3,147
imported bookmark events). x-likes DB import is implemented and test-pinned (legacy
schema reader); **live import_runs show xarchive only** — the x-likes channel has
not been used on this catalog.
**Stops at:** nothing in the import itself.

### W7 — a previously identified artist whose portfolio should expand
The full operator cycle, live-proven pieces:
`metadata sankaku-artist` (207 materialized) → `library plan/execute`
(7 pixiv plans, 630 posts) → `discover-links` (14 passes, 217k scanned)
→ `resolve run` (1,513 policy decisions live) → `review queue` (76 s live;
250 confirmable) → `library portfolio --identity 2` (493 components, coverage
3/341/149 → 244/100/149 after harvest) → `assets download-fresh --identity`
(1,036 acquisition runs live) → `backup` (capability green; **operationally
lapsed** — last backup predates 5 weeks of decisions).
**Stops at:** every arrow above is a separate operator-issued command (10–14 per
cycle), several parameterized by internal IDs (`identity:2`, `attribution:57`);
expansion plans are not executable until an estimate pass fills
`estimate_state` (all 7 live plans sit at `unknown`, `executable: false`).

## C.2 Live-catalog surface map (measured 2026-12-22)

| tier | commands | live behavior |
| --- | --- | --- |
| Live-connection derivations | `corpus report` 13 s · `library portfolio` 3 s · `as-of` 2 s · `review queue` 76 s · `artist-dossier` 32 s | ✅ work, usable |
| Read-only inspection via `persistence/reads.py` (path) | `media list/show` · `assets list/show` · `lookup runs/show` · `metadata runs/run-show` · `export plan/run` | ❌ **fail instantly** — "catalog exceeds the bounded read-only snapshot size" (512 MiB cap vs 5.9 GB) |
| Writes / bounded network | ingest, fetch, discover, resolve, crosscheck, acquisition, enrichment | ✅ operational (10,276 remote runs, honest budgets) |

A full snapshot is feasible (measured 64.9 s, 6.38 GB RSS) — the CLI simply never
takes that path for its inspection surfaces; they were built when the catalog was
small and now refuse it.

## C.3 Manual handoffs and disconnections

1. **Internal-ID coordination everywhere**: identity, account, attribution, post ids
   flow between commands (`library plan --target attribution:57` ← dossier output).
   The dossier mitigates (accepts bare names, outputs refs), but e.g. harvest scoping
   requires `--identity 2` known out-of-band.
2. **Argument-shape inconsistency**: `--catalog` flag (ingest, seed) vs positional
   catalog path (everything else); `media list` uses `--catalog`; subcommand orders
   vary (`artist-dossier <cat> <entry>` vs `as-of <cat> --at`).
3. **The account review queue does not exist** — attribution pairs have one, account
   propositions have none (552 pending, evidence attached).
4. **Search coverage stops at post text and author-role snapshots**: the search
   queries post text plus the author participant's handle/display name/bio
   (`database.py` `search`), but not the attribution name/alias vocabulary or tags —
   most of this catalog's artist universe (booru/sankaku attribution entities;
   sankaku posts have no author participants at all) is unsearchable. The live FTS
   table is empty (no search has ever been run against the live catalog), and the
   fts5 path rebuilds the whole index inside every query.
5. **Duplicated workflows**: URL ingestion has three overlapping paths (`fetch`,
   `discover --url`, `lookup run --strategy source_post_url`) with different provider
   sets; portfolio/harvest scoping exists in both `library` and `assets
   download-fresh --identity`; works views exist as read-time components (portfolio,
   corpus) and persisted `works` rows (export `works` kind) — two models, one
   22.7%-populated.
6. **Outputs nothing consumes**: `metadata` fetches are retained but several
   observation kinds have no consumer surface yet (commentary/notes tables 0 rows;
   pools observed but not connected to works/relationships; 20,848
   `post_relations` parent_of rows retained but never turned into relationships).
7. **`resolve report` does not exist** (the `resolve` family is `run` only) — the
   resolution state must be read from dossier/candidates or SQL.
8. **Stale-run hygiene**: 2 lookup runs stuck `running` since 2026-11-15;
   `remote-reconcile` exists to fix them but nothing flags their existence to the
   operator.

## C.4 Verdict per workflow

| workflow | how far it gets | status |
| --- | --- | --- |
| W1 post URL | resolves + syncs on 8 booru/pixiv-family surfaces; X unsupported; one URL per call | **Operational with limitations** |
| W2 artist name | full chain exists; multi-surface hand-assembly; dossier proves the end state | **Operational with limitations** |
| W3 account id | enrichment + timelines proven; expansion proven for pixiv; account review missing | **Partially integrated** |
| W4 file/image | hashing + seeds proven at scale (24k); seed URL constraint; adoption never run | **Implemented but unvalidated (adoption) / partially integrated** |
| W5 known hash | lookup proven at scale; hash→asset browsing fails on live size | **Partially integrated** |
| W6 archive | import, idempotency, search, link extraction, candidate scoring all demonstrated | **Operational** |
| W7 portfolio expansion | every step proven live at least once; 10–14 command cycle; estimates missing; not one-shot | **Operational with limitations** |
