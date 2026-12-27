# Catalog growth: where the bytes are and what each pass adds

Recorded 2026-12-26 from a read-only measurement of the live catalog on 2026-12-25
(schema 61, 6.38 GiB). Evidence only: no method below is decided, and nothing was
written to the catalog.

## What this is

The catalog does not grow exponentially. It grows as objects x attributes x
observations, and the constants are large: 63% of the file is tag storage, and under
the current write path one re-observation pass over the Sankaku posts would add about
half the file again. The catalog has been built in one pass so far, so the multiplier
has not shown yet; it appears with the first recurring sync.

## Method

- Page-level scan of the live file (`dbstat`, streamed one page at a time) for bytes
  per table and index; `COUNT(*)` per table; targeted queries for row shapes and
  re-observation counts.
- The write paths were read in source to find where rows are appended per observation.
- Projections apply the measured bytes-per-row to a hypothetical pass. They are not a
  measured pass.

## Where the bytes are

| Table | Rows | Bytes per row | Total | Share |
| --- | --- | --- | --- | --- |
| `post_tag_observations` | 12.0M | 266 B | 2.97 GiB | 46.5% |
| `post_tags` | 10.9M | 104 B | 1.05 GiB | 16.5% |
| `raw_payloads` | 57k | 16.8 KiB | 0.91 GiB | 14.3% |
| the other 130 tables | | | 1.45 GiB | 22.7% |

Indexes are 35.7% of the file. There are no free pages and `auto_vacuum` is off, so
the file never shrinks after a delete without a `VACUUM`.

- Posts carry 53.8 tags on average (Sankaku 60.8; the widest post has 1,109). Each
  link costs about 370 B across the two tag tables, about 20 KB of tag storage per
  post at first sight.
- The two tag tables are 4.4x the raw reports they were derived from.
- Sankaku holds 83.4% of tag links (9.05M of 10.86M) and 79% of raw bytes.

## Row anatomy

`post_tag_observations` (266 B per row):

| Part | MiB | Share |
| --- | --- | --- |
| table | 1,485.6 | 48.9% |
| index `(post_tag_id, observed_at)` | 529.2 | 17.4% |
| uniqueness index `(post_tag_id, observation_digest)` | 1,025.1 | 33.7% |

- The 64-hex-character `observation_digest` is one of the two identity columns.
- `provider_spelling` equalled the tag's own name in all 300,000 rows sampled.
- In the same sample `translated_label` was always NULL and `native_category_code`
  was never set; `native_category` was set in 10.9% of rows.

`post_tags` (104 B per row): table 755.5 MiB, uniqueness index `(post_id, tag_id)`
185.1 MiB, index `(tag_id)` 138.5 MiB. `first_seen_at` and `last_seen_at` are
27-character timestamps: 54 of the roughly 73 payload bytes.

## What each re-observation pass adds

The tag observation digest includes `observed_at`
(`src/media_catalog/persistence/metadata.py:325-342`), and the page writer calls it
for every `post_tag` item (`src/media_catalog/remote_sync/persistence.py:214-229`). So
every sync writes one new row per tag on a post, changed or not. Revisions are the
contrast: they dedupe on content (`persistence/catalog.py:283`, `:659`), while their
observation rows are still appended each time (`:311`, `:692`). The
danbooru-family adapter spec already makes unchanged re-observation idempotent for
pools and commentary; tag observations are the place where the digest includes the
clock.

Evidence that the catalog is one pass deep: 180,764 of 201,710 posts have exactly one
tag generation, 13,546 have two or more (at most 11), and there is one
`post_revision_observations` row and one `media_occurrence_revision_observations` row
beyond the first per object.

Projected cost of one pass over all 148,895 Sankaku posts, from measured per-row
costs:

| Source | Added per pass | New information |
| --- | --- | --- |
| tag observation rows | 2.24 GiB | none for unchanged tags |
| raw reports | 0.72 GiB | none beyond the signatures: all 148,895 Sankaku occurrences carry signed URLs, so each fetch yields new bytes |
| `api_refresh` location checks | about 0.1 GiB | none: one row per occurrence per pass (`remote_sync/persistence.py:456`; the digest includes `checked_at`, `locations/checks.py:118`) |
| revision and metadata observations | 0.07 GiB | none: 166 B per object |
| total | about 3.1 GiB | 48% of the current file |

Over the whole catalog the tag rows alone are 2.69 GiB per pass (41.5%).

Other facts behind the table:

- `raw_payloads` is content-addressed by SHA-256, stored verbatim as JSON, and
  append-only; no code path deletes from `raw_payloads` or `raw_observations`.
- Sankaku post reports: 3,385 payloads, 740.6 MiB, median 382.6 KiB, largest 7.1 MiB.
  Candidate-lookup reports: 75,005 payloads, 95.6 MiB.
- `location_checks` holds 47,097 rows (all `local_pickup`) at 796 B per row; 61% of
  its bytes are its ten indexes. There are no `api_refresh` rows yet.

## Methods

| Method | Effect | Cost |
| --- | --- | --- |
| Make tag re-observation idempotent | a pass drops from about 3.1 GiB to about 0.9 GiB | small code change plus a spec delta mirroring the pool requirement; no migration |
| Narrow the tag rows (rebuild) | one-time drop of roughly 2.6 GiB, 4.1 GiB to 1.5 GiB (estimate) | two table rebuilds, reader changes, test re-pins |
| Store raw reports compressed, losslessly | raw 0.91 GiB to an estimated 160 MiB (estimate) | no compression library is a dependency today; the spec says "unmodified response bytes", so the encoding must be recorded and the exact bytes recoverable |
| Retention for superseded refresh reports | bounds raw growth | spec change: source reports are currently never deleted |
| Record `api_refresh` only when the status changes | about 0.1 GiB per pass to near zero | small |

Measured compressibility (read-only samples, zlib level 6): Sankaku post reports 7.6x
(every 50th payload, average 173 KiB) and 6.1x (the 30 largest, average 2.0 MiB);
candidate-lookup reports 2.5x; post reports from other providers 3.1x; all other kinds
5.1x. Weighted by bytes this gives about 160 MiB for the whole raw store.

Two traps in the first method:

- If the digest simply drops `observed_at`, existing digests will not match and the
  first re-observation inserts one row per link. Compare against the latest observation
  row instead, or recompute the digests in the rebuild.
- If `position` stays in the identity, a reordered tag list writes rows for every tag
  that shifted.

## Checks for any new method

- **Recurring syncs:** cost per pass is (objects seen) x (rows written per object) x
  (bytes per row). A row written for an object that did not change is the thing to
  design out first.
- **Derived and pairwise structures** (similarity, identity, label pairs): store
  bounded-degree edges or post-to-entity assignments and derive pairs at read time.
  `post_match_candidates` costs 626 B per row; all pairs within one artist is 13.2M
  rows (about 7.7 GiB, more than the whole catalog), and all pairs within one tag is
  92.7 billion (the largest tag is on 130,124 posts, the largest artist at 1,088).
- **Raw reports:** append-only and byte-identical only when nothing at all changed.
  A source whose responses carry signatures or timestamps yields a new payload per
  fetch.
- **Backups:** full file copies (one is 6.2 GB today), so every GiB in the catalog is
  one GiB in every retained copy.

## Open question

The first method trades per-tag provenance for size. For an unchanged tag,
`post_tags.last_seen_at` and the post's revision observation row (which points to the
raw report carrying the full tag string) still record that the tag was seen. Whether
"this exact tag was seen on this post at time T from raw report R" must remain
queryable per tag for unchanged tags is undecided, and decides the method's shape.

## Limitations

- One catalog, measured once, after a single load: the per-pass numbers are
  projections from per-row costs, not a measured second pass.
- The `api_refresh` row cost is extrapolated from `local_pickup` rows with 51-character
  locators; refresh rows carry longer URLs.
- Compression ratios come from samples (35 to 300 payloads per class).
- Row-shape percentages come from the first 200,000 to 300,000 observation rows.
