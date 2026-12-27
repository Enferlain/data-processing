# Storage engine benchmark: first measurement pass

Recorded 2026-12-25. Tracking: `data-processing-9xn` — this is the first measurement
pass only; the four "Decisions requiring benchmark evidence" in
`storage-reference-data-agenda.md` stay open. Nothing here is a decision.

## What this is

A bounded, reproducible measurement of three storage engines over the same rows of
four Danbooru export tables, against workloads derived from the agenda's benchmark
matrix. Two of the four tables (`artists`, `artist_urls`) were loaded whole; the two
large ones (`post_votes`, `media_metadata`) were loaded as **prefixes** — the first N
rows of each id-ordered export, which is not a random sample. The numbers for the two
whole tables are machine-bound only; every number for `post_votes` and
`media_metadata` is sample-bound as well.

## Method

Harness: `scripts/storage-bench/bench.py`. Reproduce with

```bash
uv run --with duckdb python scripts/storage-bench/bench.py
```

(run from the repository root; writes `tmp/storage-bench/report.json`, deletes the
built stores afterwards). Without `--with duckdb` the DuckDB leg is skipped with an
explicit report line.

- **Ingest.** Each table is streamed from gzip, one JSON object per line, never
  extracted. A parse-only pass (gzip + `json.loads` + tuple building) sets the floor
  every store pays; each store then repeats the ingest while writing.
- **Stores**, built in `tmp/storage-bench/stores/` from the same rows:
  `sqlite` — one file, `INTEGER PRIMARY KEY` on `id`, indexes on every column a
  lookup uses (`artists.name`, `artist_urls.artist_id`, `artist_urls.url`,
  `post_votes.post_id`, `post_votes.user_id`); bulk-loaded with journal and sync off,
  queried with default settings (2 MiB page cache, no mmap). `parquet` — one
  zstd-compressed file per table written with pyarrow defaults, one row group per
  50,000 rows, rows in export (id) order, default dictionary encoding and statistics;
  queried through `pyarrow.dataset` filters. `duckdb` — one native database file,
  tables created from the same arrow batches, `CREATE INDEX` on `id` and on the same
  lookup columns, default `threads`/`memory_limit`. `parquet_ram` — the Parquet lookup
  columns read into memory once plus a Python dict from key to row positions (a
  materialized-local variant; point lookups only).
- **Representation.** Columns are typed as in the export (`other_names` as a string
  list in arrow/DuckDB, as JSON text in SQLite); `media_metadata.metadata` is kept as
  compact JSON text in every store (its values are nested and of mixed types, and the
  table is unjoinable to catalog posts, so it is a scan/filter workload only).
- **Workloads** (identical SQL on SQLite and DuckDB, equivalent arrow compute on
  Parquet; results consumed into Python objects):

  | Workload | Kind | Statement |
  | --- | --- | --- |
  | `artist_by_id`, `artist_by_name` | point | artist row by primary key / exact name |
  | `artist_urls_by_artist_id`, `artist_urls_by_url` | point | all URL rows of one artist / row by exact URL, `ORDER BY id` |
  | `post_votes_by_post_id`, `post_votes_by_user_id` | point | votes of one post / of one user, `ORDER BY id` |
  | `portfolio_point` | point | one artist LEFT JOIN its URLs, `ORDER BY url id` |
  | `portfolio_join_all` | scan | every artist LEFT JOIN `artist_urls`, `GROUP BY`, URL count, 692,149 result rows |
  | `media_metadata_filter` | scan | `count(*) WHERE instr(metadata, '"File:FileType":"PNG"') > 0` |
  | `media_metadata_aggregate` | scan | `count(*), count(DISTINCT media_asset_id), min(id), max(id)` |

  Point workloads run 50 keys each, drawn evenly from a stride-17 reservoir of the
  sample (all keys are hits; misses were not measured). Every workload returned the
  same result digest on SQLite, Parquet and DuckDB (checked by the harness).
- **Measurements.** Load time = ingest + write + indexes until the store is closed.
  Size on disk = file sizes after close. Peak RSS = `VmHWM` after resetting the
  high-water mark at phase start (`/proc/self/clear_refs`). *Cold* = store files
  flushed and evicted from the page cache (`posix_fadvise(DONTNEED)`, verified once
  with `fincore(1)` outside the harness: 0 resident pages afterwards) and a fresh
  connection, then the **first call**. *Warm* = median over 5 passes after the cold
  pass (per-key latency over all keys and passes for point workloads). *Bytes read*
  = one untimed instrumented pass; Parquet reads are counted through a pyarrow
  filesystem wrapper; the SQL stores have no bytes figure because this kernel does
  not expose `/proc/self/io`.

## Environment

| | |
| --- | --- |
| Machine | WSL2 (Linux 6.18.40.1-microsoft-standard-WSL2), AMD Ryzen 9 3950X (16 cores, 32 threads), 47.0 GiB RAM |
| Filesystems | scratch: ext4 on the WSL2 virtual disk; dataset: 9p mount of a Windows drive (`/mnt/f`) |
| Software | CPython 3.14.5, SQLite 3.53.1 (Python module), pyarrow 26.0.1, DuckDB 2.0.1 via `uv run --with duckdb` (ephemeral; `pyproject.toml`/`uv.lock` unchanged) |
| Run | 2026-12-25, 330 s wall, scratch peak 2,531 MiB, other processes active on the machine (not controlled) |

Three runs were taken at these bounds: `run1.log` (SQLite + Parquet, DuckDB absent),
`run2-duckdb.log` and the canonical `run3-canonical.log` (all stores; differs from
run 2 only by an added in-memory index-size field). Run-to-run differences between
runs 2 and 3 were within ±10% for loads (SQLite 45.6 → 48.2 s, Parquet 38.0 → 39.0 s,
DuckDB 44.1 → 47.5 s) and scans; treat smaller gaps as noise. All tables below use
run 3; logs and the three reports stay under `tmp/storage-bench/` (gitignored).

## Sample bounds

| Table | Rows loaded | Full rows (profiling note) | Fraction | gzip MiB read | JSON MiB | Parse-only rows/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `artists` | 692,149 | 692,149 | whole table | 30.1 | 146.1 | 177,074 |
| `artist_urls` | 3,215,057 | 3,215,057 | whole table | 75.3 | 566.6 | 249,649 |
| `post_votes` | 1,000,000 | 106,744,100 | 0.94% | 16.4 | 161.9 | 258,630 |
| `media_metadata` | 300,000 | ≈ 39,855,820 (extrapolated there) | 0.75% | 33.0 | 425.0 | 37,890 |
| total | 5,207,206 | | | 154.7 | 1,299.6 | |

The two prefixes are biased, as every prefix of these id-ordered exports is: the first
1,000,000 `post_votes` rows span `created_at` 2019-06-03 … 2019-08-08 (two months of a
4.5-year table) and contain only 3,378 distinct users and 369,899 distinct posts, so
`post_votes_by_user_id` returns about 490 rows per key (24,613 rows per 50-key pass);
the first 300,000 `media_metadata` rows are asset ids 1 … 300,000 (2005-era files, 90%
JPEG, 20,350 PNG rows = the filter result).

## Results

### Load, size, memory

| Store | Load s | Rows/s | Size MiB | × JSON | × gzip | RSS at start → peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| parse-only pass (floor) | 28.6 | — | — | — | — | 116 peak |
| `sqlite` | 48.2 | 108,081 | 1,208.5 | 0.930 | 7.81 | 132 → 306 |
| `parquet` | 39.0 | 133,463 | 164.6 | 0.127 | 1.06 | 309 → 577 |
| `duckdb` | 47.5 | 109,599 | 1,157.5 | 0.891 | 7.48 | 1,741 → 3,826 |
| `parquet_ram` | materialize 10.2 | — | ≈ 777 MiB RAM by accounting | — | — | 1,409 → 3,208 |

RSS "at start" includes everything earlier phases left in the process (the DuckDB and
`parquet_ram` phases ran after the other stores), so the deltas are the comparable
part: SQLite +174, Parquet +268, DuckDB +2,085 MiB.

Where the bytes go (MiB; the DuckDB split comes from a separate throwaway run with the
same ingestion code and bounds, adding the indexes one at a time):

| Table | SQLite data | SQLite indexes | Parquet | DuckDB data | DuckDB indexes |
| --- | ---: | ---: | ---: | ---: | ---: |
| `artists` | 75.9 | 13.3 (`name`) | 34.1 | 38.3 | 40.0 (`id` 5.8, `name` 34.2) |
| `artist_urls` | 342.8 | 172.6 (`artist_id` 36.8, `url` 135.8) | 80.2 | 133.8 | 262.0 (`id` 39.0, `artist_id` 58.8, `url` 164.2) |
| `post_votes` (1 M) | 76.7 | 24.9 (`post_id` 12.5, `user_id` 12.4) | 19.8 | 29.3 | 40.7 (`id` 11.5, `post_id` 24.0, `user_id` 5.2) |
| `media_metadata` (300 k) | 502.3 | — | 30.6 | 611.5 — `metadata` column stored **Uncompressed** | 2.5 (`id`) |
| total | 997.7 | 210.8 | 164.6 | 812.8 | 345.2 |

Facts worth carrying forward:

- Loads fall in a 19% band (39.0–48.2 s, 108–133 k rows/s), and 59–73% of every load
  is the shared gzip + Python JSON parse floor. At this bound the engine is not the
  bottleneck of a rebuild; the single-threaded Python reader is.
- The DuckDB file is as large as the SQLite file (0.89 × JSON): 30% of it is ART
  indexes (the `url` index alone, 164.2 MiB, is twice the whole Parquet file of that
  table) and its largest column was left uncompressed by DuckDB's automatic
  compression choice. The zstd Parquet store is 7.3× smaller than either.
- The Parquet store with pyarrow's default zstd settings is 6% **larger** than the
  source gzip JSONL (1.06×; the exports are gzip). A level sweep on raw JSON text
  (ratio to raw, 16 MiB prefix chunks, pyarrow codecs vs `zlib` level 6) put zstd-1
  within ±8% of gzip-6 on all four tables; higher levels helped `artist_urls`
  (0.129 → 0.114 at level 9, 0.092 at 19) and `media_metadata` (0.065 → 0.044, 0.036)
  but not `post_votes` (0.099 → 0.106, 0.070). The compression level is an untested
  lever for every Parquet size number below.

### Point lookups

50 keys per workload, all hits; warm = median per-key latency (p95 in parentheses);
cold = first key after eviction.

| Workload | Rows / pass | SQLite warm | SQLite cold | DuckDB warm | DuckDB cold | Parquet warm | Parquet cold | Parquet bytes / key | `parquet_ram` warm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `artist_by_id` | 50 | 11.5 µs (13.6) | 3.21 ms | 1.88 ms (2.47) | 10.56 ms | 7.94 ms (10.44) | 20.35 ms | 1.8 MiB | 13.3 µs |
| `artist_by_name` | 50 | 12.1 µs (14.9) | 1.74 ms | 1.78 ms (2.39) | 13.39 ms | 27.43 ms (32.96) | 79.86 ms | 24.1 MiB | 14.0 µs |
| `artist_urls_by_artist_id` | 240 | 13.8 µs (26.9) | 3.41 ms | 1.91 ms (2.60) | 22.10 ms | 47.49 ms (63.91) | 60.12 ms | 34.6 MiB | 17.9 µs |
| `artist_urls_by_url` | 51 | 11.5 µs (17.4) | 2.53 ms | 1.74 ms (2.41) | 18.53 ms | 69.58 ms (78.78) | 90.07 ms | 49.8 MiB | 8.6 µs |
| `post_votes_by_post_id` | 363 | 18.8 µs (51.6) | 5.73 ms | 1.98 ms (2.71) | 25.50 ms | 21.07 ms (25.93) | 38.42 ms | 13.7 MiB | 41.0 µs |
| `post_votes_by_user_id` | 24,613 | 409 µs (3.94 ms) | 12.97 ms | 5.17 ms (34.02) | 51.28 ms | 23.51 ms (27.32) | 33.81 ms | 13.7 MiB | 785 µs |
| `portfolio_point` | 242 | 16.3 µs (40.7) | 3.82 ms | 2.58 ms (3.34) | 28.57 ms | 53.34 ms (67.47) | 61.01 ms | 35.2 MiB | not run |

- SQLite answers every indexed lookup in 12–19 µs warm (409 µs where a key returns
  ~490 rows); its first call after eviction costs 1.7–13 ms — 140–300× warm (32× for
  the ~490-row user lookups), paid once per touched page.
- DuckDB point lookups cost 1.7–5.2 ms each, 105–165× SQLite (13× for the ~490-row
  user lookups): per-statement overhead dominates, not the index. Its cold penalty
  is 5.6–13× warm for the first call.
- Parquet on disk is not a point-lookup structure in this layout: 8–70 ms and
  1.8–49.8 MiB read per key, 690–6,000× SQLite. Only the leading `id` column is
  pruned by row-group statistics (`artist_by_id` reads 1.8 MiB, consistent with one
  50,000-row group of the six projected columns [INFERENCE from sizes]); every other
  key column reads all row groups of the projected columns — a `url` lookup reads
  49.8 of the 80.2 MiB file, a `name` lookup 24.1 of 34.1 MiB.
- `parquet_ram` restores SQLite-class latency (9–41 µs) at the cost of materializing:
  272.1 MiB of arrow buffers plus Python indexes of 192.1 MiB (dict tables) + 313.2 MiB
  (key objects) for the three lookup tables, in 10.2 s; the process grew by 1,799 MiB
  during the leg (transient Python lists included). Per table / key column:
  `artists` 40.1 MiB read in 0.05 s (`id` index 0.39 s, 38.5 MiB; `name` 0.86 s,
  49.1 MiB); `artist_urls` 169.4 MiB in 0.11 s (`artist_id` 1.67 s, 36.9 MiB; `url`
  4.98 s, 350.7 MiB); `post_votes` 62.6 MiB in 0.04 s (`post_id` 1.20 s, 29.9 MiB;
  `user_id` 0.21 s, 0.2 MiB — only 3,378 distinct users in the prefix).

### Scans and the join

| Workload | SQLite cold / warm | DuckDB cold / warm | Parquet cold / warm | Parquet bytes read |
| --- | ---: | ---: | ---: | ---: |
| `portfolio_join_all` (692,149 rows) | 3.584 s / 2.672 s | 0.616 s / 0.507 s | 0.689 s / 0.624 s | 26.2 MiB |
| `media_metadata_filter` (20,350 rows) | 1.146 s / 0.872 s | 0.557 s / 0.114 s | 0.429 s / 0.286 s | 25.5 MiB |
| `media_metadata_aggregate` | 0.271 s / 0.221 s | 0.010 s / 0.007 s | 0.070 s / 0.033 s | 1.8 MiB |

- The columnar engines beat SQLite on every scan: the full artists × URLs join +
  aggregate 4.3–5.3× warm, the JSON filter 3.0–7.6× warm, the two-column aggregate
  6.7–32× warm.
- Column pruning is visible in the bytes: the aggregate reads 1.8 MiB of a 30.6 MiB
  file (6%); the filter must read the whole compressed JSON column (25.5 MiB) because
  the JSON text is not projected into typed columns.
- DuckDB pays the largest cold penalty on the filter (0.557 s vs 0.114 s warm, 4.9×);
  for Parquet the cold/warm gap on scans is 1.1–2.1×.

## What the numbers do and do not say about the gated decisions

No decision is made here. Per decision in the agenda:

1. **Engine per layer (operational catalog).** *Do not say:* anything about the
   operational catalog — no read-write, transactional, concurrency or backup workload
   was run, so there is no evidence for or against SQLite there, and catalog size
   plays no role in any number above. *Do say:* for the rebuildable lookup-sidecar
   role, indexed SQLite serves 12–19 µs warm lookups from a store 0.93× JSON / 7.8×
   gzip, and DuckDB as configured here does not replace it (1.7–5.2 ms per lookup,
   equal file size, 12× the load memory). DuckDB's case is scans, not lookups.
2. **Parquet layout vs SQLite lookup sidecars.** *Do say:* with the default id-ordered
   50k-row-group layout, on-disk Parquet point lookups are 690–6,000× slower than
   SQLite and read 1.8–49.8 MiB per key, while the same file is 7.3× smaller and
   loads in 19% less time; on scans the Parquet/pyarrow path is 3.0–7.6× faster than
   SQLite (6.7× on the aggregate). *Do not say:* whether a lookup-key-sorted layout,
   smaller row groups, page indexes or bloom filters close the lookup gap — none was
   varied; the harness exposes only the row-group size.
3. **Remote vs materialized local.** *Do say:* local bytes read are a lower bound on
   remote transfer per query: a single `url` lookup would move ≥ 49.8 MiB, the join
   26.2 MiB, the id-column aggregate 1.8 MiB (6% of its file); materializing the
   three lookup tables costs 10.2 s and ≈ 0.76 GiB resident and gives 9–41 µs lookups.
   *Do not say:* anything about network latency, bandwidth, HTTP range granularity,
   HTTP caching or revision pinning — no remote leg was run.
4. **Publishable index format.** *Do say:* an id-sorted Parquet file is compact,
   self-describing and cheap to build, and an in-memory key index over it is a
   matter of seconds for tables of this size. *Do not say:* what the immutable public
   base should be, or anything about the private overlay (`origin='api'`): no update,
   merge or overlay workload was measured.

## Limitations

- **Prefix, not random.** `post_votes` (0.94%) and `media_metadata` (0.75%) are the
  oldest rows of their tables; sizes per row, value distributions, lookup result sizes
  and the distinct-user count are all prefix properties and will differ table-wide.
  `artists` and `artist_urls` are complete, so their numbers are not sample-bound.
- **Single machine, WSL2.** ext4 scratch on a virtual disk; dataset read through 9p;
  other processes were active; run-to-run noise ≈ ±10%.
- **Cache state.** "Cold" means evicted from the *guest* page cache; the Windows host
  may still serve the virtual disk from its own cache, so cold figures are not
  physical-disk figures. "Warm" means guest page cache only — no application cache
  beyond SQLite's 2 MiB default.
- **Bytes read only for Parquet.** This kernel hides `/proc/self/io`; logical reads
  for the SQL stores were not obtained.
- **Default tunings.** pyarrow zstd defaults (6% above source gzip), DuckDB default
  threads/memory limit, SQLite default page size and cache; none tuned. DuckDB's
  memory (+2.1 GiB to load 1.3 GiB of JSON) is the one figure that may not scale
  linearly.
- **Ingest is Python.** Single-threaded gzip + `json.loads` is 59–73% of each load;
  absolute load numbers say more about the reader than about the engines.
- **Not measured:** remote-hosted Parquet, PostgreSQL, ClickHouse, the operational
  catalog, MD5 lookups (none of the four tables carries md5), alias (`other_names`)
  lookups, lookup misses, typed/timestamp projections, Parquet layout variants
  (sort key, row-group size, compression level, page index, bloom filters), DuckDB
  reading Parquet instead of its native format, concurrent access, larger-than-RAM
  data.
- DuckDB ran in an ephemeral `uv --with` environment and its per-table file split
  comes from a separate run; `media_metadata` stays unjoinable to catalog posts.

## What a full-scale run needs

Not requested by this pass; listed so the next step can be approved on its cost.
Extrapolations are linear from measured bytes per row and are marked [INFERENCE].

- **Disk.** [INFERENCE] All four tables whole (5.6 GiB gzip, ≈ 78 GB JSON): SQLite
  ≈ 76 GiB (≈ 65 GiB of it the `media_metadata` JSON text), Parquet ≈ 6 GiB,
  DuckDB ≈ 88 GiB with its uncompressed `metadata` column and 107 M-row ART indexes;
  all three at once ≈ 170 GiB on the ext4 volume (738 GiB free at run time). Building
  one store per invocation (`--stores`) and deleting between runs brings the peak
  down to the largest single store.
- **Time.** [INFERENCE] Parse floor ≈ 25 min per pass at the measured rates (post_votes
  ≈ 7 min, media_metadata ≈ 17.5 min), so ≈ 100 min of ingest for four passes plus
  index builds on 107 M rows plus the workload passes — a half to a full day
  unattended. The Parquet point passes must use far fewer keys: each lookup's cost
  grows with file size, and 50 keys × 7 passes at full size would take hours.
- **Memory.** DuckDB needs an explicit `memory_limit` once the JSON volume exceeds
  RAM-sized buffers [INFERENCE from +2.1 GiB for 1.3 GiB]; `parquet_ram` is not
  meaningful for the two large tables (Python indexes cost about twice the arrow
  bytes).
- **Harness work first:** a stride/random sampling option so bounded runs are not
  prefixes; Parquet layout knobs (sort columns, compression level, page index, bloom
  filters) and a DuckDB-over-Parquet leg; a kernel with `/proc/<pid>/io` (or strace)
  for SQL bytes read; host-level cache control for true cold numbers; an MD5 lookup
  workload (needs the posts table or `post_replacements`); remote (HF), PostgreSQL and
  ClickHouse legs; an operational-catalog read-write workload if decision 1 is ever to
  be data-driven.
- **Operator go** for the scratch budget, the unattended time and — if remote legs
  are added — network use.
