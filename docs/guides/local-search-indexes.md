# Local search indexes (lookup-v1 projections)

Discovery can search registered local indexes before touching the network: one disposable SQLite
lookup database per provider, built from raw provider artifacts, treated as search infrastructure
and never as truth. An index hit means "this provider probably has this post at this snapshot" —
only the normal fetch pipeline creates catalog records.

```bash
uv run catalog index import catalog-output/catalog.sqlite3 \
   --provider e621 --download --json
uv run catalog index list catalog-output/catalog.sqlite3 --json
```

`--download` is the explicit network path: one request to e621's public db_exports listing,
one **complete** streamed artifact download (identifying User-Agent; the transfer is never
bounded by `--max-records`, which limits only how many rows are imported), SHA-256 verified
against the listing before the import reads it, retained under
`<catalog-stem>-indexes/e621/downloads/posts.csv.gz`. A matching existing artifact is
reused without a second download — so for e621, re-running `import --download` **is** the
refresh: a newer export is a new checksum, a new snapshot revision, and every subject's
index searches replan. Prefer `--artifact` with your own file when you already downloaded
it (optionally with `--checksum`). Both phases report progress on stderr (download: every
64 MiB; import: every 500k rows) — stdout stays machine-readable for `--json`.

`import` verifies the published SHA-256 when supplied (always, with `--download`), streams
the artifact with bounded memory into `<catalog-stem>-indexes/<provider>/lookup.sqlite`
(md5 / normalized source URL / artist-tag indexes), records the snapshot identity
(artifact path and digest, revision, scope, record counts, builder version) in the
projection, and swaps it into place atomically. Source-array elements that pack several
URLs (newline-separated or jammed together — 37% of source-bearing rows in the real
2026-11-09 export) are split into one lookup key per embedded URL. Optional columns absent
from the export are reported in `columns_absent` instead of silently degrading: the real
posts export has **no `tag_string_artist`** (artist tags are not separable in this
artifact), so artist rows come only from teach material until the artist exports land in a
later slice. The raw artifact is retained untouched — the projection is always rebuildable
from it, never the reverse. `register` binds an existing projection to a target name (the
identity — moving the file and re-pointing the registration preserves search history and
freshness); `list` shows registrations and any file problems; `prune` reports (and with
`--apply`, deletes) download artifacts no registered projection references — stale
`.part` temp files and superseded exports. Referenced artifacts are never pruned; `--apply`
skips files modified within the last hour (an import registers its artifact only after the
build finishes) and refuses to run while any registration of the provider is broken or
records no artifact path. e621's export filename is constant, so daily
refreshes replace the artifact in place rather than accumulating; prune covers killed
downloads and any future renamed exports.

Registered indexes then appear in `catalog discover` as ordinary `index`-kind targets with the
same policy filters, freshness skips, and `--dry-run`/`--search-state` explanations as every
other target. Index steps run offline (no `--live`, no request budget) and are ordered before
provider steps: catalog, then indexes, then the network. A refreshed snapshot is a new strategy
version (`lookup-v1.<revision>.g<generation>`) — the revision encodes the artifact digest,
builder, and actual import scope (`full`, or the bounded prefix when `--max-records` stopped
early, so a bounded shakeout and a full import are different snapshots), and the generation
counts teach mutations — so an expanded import, a refresh, or newly taught content replans
every affected subject. In
live sessions, index hits feed the same bounded `fetch_post` follow-up generation as provider
lookup hits.

## artist_identifier (artists export)

```bash
uv run catalog index import catalog-output/catalog.sqlite3 \
   --provider e621 --export artists --download --json
```

The e621 **artists** export (~7.7 MB daily) builds a second projection
registered as its own target, `e621-artists`, serving exactly one method:
`artist_identifier`. Probes are the seed's account identities — participating
accounts' canonical profile URLs, and profiles derived from x/twitter status
URLs (`…/<handle>/status/…` → `https://x.com/<handle>`; the handle is the
stable identity) — plus the recorded source URLs. Hits are artist entries
(name, other names, matched URL, active flag) recorded as session-scoped
leads in `discovery_artist_leads`: leads only, never facts, never a fetch
bridge (artist entries are not posts). Each projection declares its methods
(`index_meta.capabilities`); the posts projection excludes
`artist_identifier` by capability and the artists projection excludes the
post methods. Refreshing artists is its own revision and never invalidates
posts-index attempts. Export URLs are canonicalized with scheme repair —
the exports mix full URLs with bare host/path tokens (`furaffinity.net/user/x`),
which are retried as `https://…` before the raw fallback.

Downstream (deliberately out of scope so far): a provider-side
`artist_identifier` strategy (live `/artists.json?url=…` search; needs the
`LookupStrategy` version bump) and artist-tag post searches derived from
leads (a policy decision about auto-derived search terms).

Every provider post the catalog persists — via `catalog fetch`, metadata sync, candidate lookup,
or discovery — teaches that provider's registered index at the shared post-commit boundary
(origin `api`, confirmation time). Index writes are failure-contained: they can never fail or
roll back a catalog write, and rolled-back transactions teach nothing. Gelbooru and Sankaku
indexes therefore grow into persistent caches of encountered knowledge without any bulk crawl.

## danbooru (community snapshot bootstrap)

```bash
uv run catalog index import catalog-output/catalog.sqlite3 \
   --provider danbooru \
   --artifact catalog-output/catalog-indexes/danbooru/downloads/posts-snapshot.parquet --json
```

Danbooru has no e621-style daily export; per `docs/research/booru-investigation.md`
the projection bootstraps from a community snapshot parquet
(`nyanko-devs/danbooru2026` `metadata/posts-snapshot.parquet`, 4.1 GB, ~11.7M
rows — operator-supplied; no `--download`). The snapshot is bootstrap material,
not current truth: the revision identifies digest + builder + scope, misses
record their revision and fall through to live lookups, and teach-on-result
maintains encountered knowledge. Because the snapshot carries
`tag_string_artist`, the danbooru target also serves the artist-name methods
(the e621 posts export cannot). pyarrow (runtime dependency) streams the
parquet with bounded memory. Incremental API refresh and `pixiv_id` foreign-id
lookups are recorded follow-ups.


The e621 daily database exports (posts, artists; gzipped CSV with published SHA-256,
listed at `/db_exports.json`) and the danbooru community snapshot parquet are the first
artifact sources; per-provider refresh strategies (watermark/sync) are planned
follow-ups; the design is `docs/plans/search-indexing-design.md` and
`docs/research/booru-investigation.md`.
