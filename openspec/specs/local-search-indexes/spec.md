# local-search-indexes Specification

## Purpose

Registered provider lookup databases (local search indexes) act as offline
discovery targets — disposable, refreshable search infrastructure whose hits
are leads for the normal fetch pipeline, never catalog facts.

## Requirements
### Requirement: index registration binds a provider lookup database

A registered index SHALL bind a unique target name, the provider platform key
used for fetch routing, the index format, the private path to its SQLite
file, and the snapshot revision recorded inside it. Registration SHALL
validate that the file exists, is readable, and self-reports the expected
format and provider. The target name — not the filesystem path — SHALL be
the target's identity in the ledger, policies, and reports: changing the
path (moved file, new artifact location) updates the registration without
creating a new target or resetting search history. Index maintenance
(register/list/import) SHALL be separate commands from discovery; discovery
only reads.

#### Scenario: register validates the projection

- **WHEN** `catalog index register` points at a file that is missing, not a
  lookup-v1 projection, or self-reports a different provider
- **THEN** registration fails naming the problem and nothing is recorded

#### Scenario: moving the file preserves the target

- **WHEN** a registered index file moves and the registration's path is
  updated to the new location
- **THEN** the target name, prior search attempts, and freshness state are
  unchanged and later runs search the same target


### Requirement: imports build a verified rebuildable projection

`catalog index import` SHALL build the lookup-v1 projection from a raw
provider artifact (e621 daily DB export: gzipped CSV with published SHA-256;
the danbooru snapshot importer is a follow-up once a concrete artifact and
its layout are verified) into a temporary database, verify the artifact
checksum when one is supplied, record snapshot identity (source digest,
revision, import scope, built-at, builder version, record counts, high-water
marks) in `index_meta`, and swap it into place transactionally. The snapshot
revision SHALL identify the actual searchable scope — artifact digest plus
builder version plus `full` when the artifact was consumed to EOF, or the
bounded prefix size otherwise — so a bounded import and a full import of the
same artifact are different snapshots. The raw artifact is
**retained untouched, separate from the derived projection**: the importer
records the artifact's path and digest and never modifies or deletes it;
the projection is rebuildable from the artifact, never the reverse.
Importing writes nothing into the primary catalog beyond the registration
row.

#### Scenario: expanding a bounded import replans prior misses

- **WHEN** a bounded import answered zero results for a subject and a full
  import of the same artifact then runs
- **THEN** the subject's index searches are not fresh under the expanded
  scope and execute again

#### Scenario: checksum mismatch refuses import

- **WHEN** the supplied artifact hash does not match its published checksum
- **THEN** import fails before any projection is built or swapped

#### Scenario: downloaded artifact is checksum-verified against the listing

- **WHEN** `catalog index import --download` fetches the export and the
  downloaded bytes do not match the provider listing's published checksum
- **THEN** the download fails, nothing is imported, and no partial artifact
  file remains

#### Scenario: operator checksum with --download pins the exact export revision

- **WHEN** `catalog index import --download --checksum X` runs and the
  provider listing no longer names checksum X for the export
- **THEN** the import refuses before any transfer instead of silently
  downloading the listing's current revision

#### Scenario: re-running the download is the refresh

- **WHEN** `--download` runs again and the listing still names the same
  checksum as the retained artifact
- **THEN** the artifact is reused without a second download


#### Scenario: legacy multi-URL source elements split into per-URL keys

- **WHEN** a source array element packs several URLs (newline-separated or
  concatenated with no separator)
- **THEN** each embedded URL becomes its own normalized source-URL lookup key

#### Scenario: absent optional export columns are reported

- **WHEN** the export lacks an optional column the builder understands (the
  real e621 posts export has no `tag_string_artist`)
- **THEN** the import completes, the result and projection report the absent
  columns, and no silent data drop occurs

#### Scenario: rebuilt projection replaces atomically

- **WHEN** an import completes while a discovery session holds the previous
  projection open
- **THEN** the running session sees the old snapshot to its end and later
  sessions see the new revision

### Requirement: index targets are ordinary policy-governed search targets

Registered indexes SHALL appear in discovery planning as `index`-kind targets
with one decision row per (index, method), governed by the same
include/exclude, method, and recheck policy as every other target, with the
same explanations in `--dry-run` and `--search-state`. Index steps SHALL
execute offline — without `--live` and without consuming request budget —
ordered after the local catalog steps and before provider steps. Attempt
versions SHALL embed the snapshot revision, so a refreshed snapshot makes
prior index attempts non-fresh and replans them.

#### Scenario: index steps run offline before providers

- **WHEN** a subject with an md5 and a source URL is discovered without
  `--live` against a registered e621 index
- **THEN** the index md5 and source-url steps execute and complete offline,
  and provider steps remain planned

#### Scenario: refreshed snapshot replans index searches

- **WHEN** an index whose revision changed is searched again under the
  default recheck mode
- **THEN** the prior successful attempts are not fresh and the steps execute
  again under the new revision

### Requirement: index hits are leads, never facts

Index lookups SHALL record hits as session-scoped leads (provider, provider
post id, md5, source URLs) with the snapshot revision — including zero-result
searches, which record their snapshot and scope without asserting
nonexistence. Index rows SHALL NOT create posts, occurrences, assets, or
observations. In live sessions, index hits SHALL feed the same bounded
follow-up generation as provider-lookup hits, so only the normal fetch
pipeline writes catalog facts with provenance.

#### Scenario: index hit bridges to a normal fetch

- **WHEN** an index step finds provider post 12345 in a live session
- **THEN** the session plans a `fetch_post` follow-up for that provider post
  id and no catalog record is created by the index step itself

### Requirement: remote results teach the index at a shared post-commit boundary

Teaching SHALL live at the shared post-commit boundary where provider posts
are persisted — the normalized-page persistence layer — so that `catalog
fetch`, direct metadata sync, candidate lookup, and discovery all teach
registered indexes whenever they persist a provider post, with no per-entry
point wiring. The post's identity (provider post id, md5, provider source
URLs including the canonical URL, artist tags) SHALL be upserted into that
provider's registered index with API origin and confirmation time. Each
teach batch SHALL be one transaction against the projection: it either lands
whole or rolls back completely, never committing a partial batch. A landed
batch that changed content SHALL bump the projection's teach overlay
generation — the generation rides the target's version alongside the base
snapshot revision, so taught content invalidates prior attempts (including
zero-result ones); a pure reconfirmation SHALL leave the generation, and
therefore freshness, unchanged. Every landed batch SHALL be recorded in a
durable per-projection teach log for inspection. Teaching SHALL be
failure-contained: index writes run after the catalog commit, are wrapped so
any error becomes at most a bounded diagnostic, and can never fail, roll
back, or delay catalog success. With no registered index the hook SHALL be a
no-op.

#### Scenario: a fetched post becomes searchable locally

- **WHEN** a gelbooru post is fetched during a live session and gelbooru has
  a registered index
- **THEN** a later offline discovery for that post's md5 finds it in the
  gelbooru index without any network request

#### Scenario: taught content invalidates a prior miss

- **WHEN** an index search completed with zero results and a remote result
  later teaches the exact md5 or source URL that would now hit
- **THEN** the prior attempt is not fresh under the bumped overlay
  generation and the search executes again, finding the taught row

#### Scenario: failed teach batch leaves no partial rows

- **WHEN** a teach batch fails partway through
- **THEN** the projection is rolled back to its pre-batch state — no rows,
  no generation bump, no teach-log entry — and the catalog write that
  triggered it remains committed

### Requirement: download artifacts are prunable without touching references

`catalog index prune` SHALL report download artifacts that no registered
projection references (stale `.part` temp files, superseded exports) and
SHALL only delete them when `--apply` is given. Files referenced by a
registered projection's snapshot identity SHALL never be pruned. With
`--apply`, files modified within an in-flight grace window (one hour)
SHALL be skipped rather than deleted — an import registers its artifact
only after the build finishes — and `--apply` SHALL be refused while any
registration of the provider is broken or records no artifact path.

#### Scenario: prune reports by default and deletes only unreferenced files

- **WHEN** the downloads directory holds the referenced artifact, a stale
  `.part` file, and an old export, and `prune` runs without `--apply`
- **THEN** the unreferenced files are reported and nothing is deleted; with
  `--apply` exactly the unreferenced files are deleted

### Requirement: artist exports build identifier-resolution projections

`catalog index import --provider e621 --export artists` SHALL build a lookup-v1
projection of the e621 artists export (artist entries, other names, canonicalized
active/inactive URLs) registered as its own index target with its own snapshot revision,
retaining the raw export untouched under the provider's downloads directory. Refreshing
the artists projection SHALL NOT invalidate other targets' attempts. Post teach material
SHALL NOT be written into artist projections, even under a shared provider.

#### Scenario: importing the artists export serves artist_identifier

- **WHEN** the artists export is imported and registered (default target
  `e621-artists`)
- **THEN** the target serves exactly `artist_identifier` and a subject whose
  source URL matches an artist entry's listed URL resolves to that artist entry
  offline

#### Scenario: posts projections do not serve artist_identifier

- **WHEN** discovery plans index methods against a posts-only projection
- **THEN** `artist_identifier` is excluded naming that the index does not serve
  the method

### Requirement: artist identifier lookups record leads, never facts

`artist_identifier` index steps SHALL probe the seed's account identities (participating
account profile URLs; x/twitter status URLs derive `https://x.com/<handle>` — the handle
is the stable identity) and recorded source URLs offline, and record matching artist
entries as session-scoped leads (provider, artist native id, name, other names, matched
URL, active flag, snapshot revision) in the catalog. They SHALL NOT create posts,
occurrences, assets, or observations, and SHALL NOT plan fetch follow-ups. Zero-result
searches SHALL record their snapshot like every index method, so a refreshed artists
export replans them.

#### Scenario: a subject's source URL identifies an e621 artist offline

- **WHEN** a post seed carries a source URL that the artists export lists for
  artist `shiuk` and discovery runs without `--live`
- **THEN** the `e621-artists` index step completes offline and records an
  artist lead naming `shiuk` with the matched URL and snapshot revision

#### Scenario: artists re-import invalidates prior identifier searches

- **WHEN** an `artist_identifier` attempt recorded zero results under revision R
  and the artists export is re-imported under a new revision
- **THEN** the attempt is not fresh and the step executes again

#### Scenario: URL probes match across www spellings

- **WHEN** a stored URL key and a probe differ only in the `www.` host
  prefix for `source_post_url` or `artist_identifier`
- **THEN** the lookup still matches either spelling without changing the
  stored canonical form

#### Scenario: x/twitter status URLs match in one canonical form

- **WHEN** a probe carries the handle spelling (`x.com/<handle>/status/N`)
  and the stored key the canonical spelling (`x.com/i/status/N`), or vice
  versa, for `source_post_url`
- **THEN** the lookup still matches: canonicalization normalizes the
  handle decoration away and probe folding covers legacy stored spellings

### Requirement: danbooru community snapshots bootstrap posts projections

`catalog index import --provider danbooru --artifact <parquet>` SHALL build a
lookup-v1 posts projection from a danbooru community snapshot parquet,
streaming with bounded memory, reusing the proven URL extraction and
canonicalization, recording the artifact path and digest, a scope-aware
revision, and absent-column reporting. Because the snapshot carries
`tag_string_artist`, the danbooru projection SHALL also serve the
artist-name methods.

#### Scenario: snapshot import serves md5, source-URL, and artist lookups

- **WHEN** the snapshot is imported and registered (target `danbooru`)
- **THEN** md5, canonical source-URL, provider-id, and artist-name lookups
  resolve offline against it

#### Scenario: bootstrap snapshot never claims currency

- **WHEN** a subject misses the danbooru projection
- **THEN** the miss records its snapshot revision and scope and live provider
  lookups remain the fall-through path
### Requirement: Artist lead matched URLs are plausible profiles

Lead recording SHALL validate that x/twitter matched URLs are
handle-shaped — a single path segment that is not a reserved intent path,
within bounded length and handle character set — and SHALL report rejected
implausible URLs as an exclusion rather than recording them as leads.

#### Scenario: intent page URL rejected

- **WHEN** an index hit's matched URL is `https://x.com/i`

- **THEN** no lead is recorded for that URL and the rejection is reported as
  an exclusion

#### Scenario: valid handle URL recorded

- **WHEN** the matched URL is `https://x.com/Some_Handle`

- **THEN** the lead records it as before

### Requirement: Artist lead promotion fetches retained entities with provenance
The system SHALL provide an operator-gated, request-budgeted promotion of recorded artist
leads into retained attribution entities: each promotion executes one bounded
artist-record fetch for the lead's provider and artist native id, persisting the entity with
its URLs, names, and tag links through the normal attribution persistence path. Each
promotion SHALL be traceable end to end — the lead (with its session and index snapshot
revision), the promotion's remote run (requests, adapter identity, budgets), and the
resulting attribution entity — through an explicit association recording the promotion
outcome. Promotion SHALL be idempotent: one promotion per lead, and a lead whose provider
and artist id already promoted skips with the prior promotion named, while failed
promotions remain retryable. The command SHALL stop at a lead boundary when its request
budget is exhausted and report promoted, skipped, and failed counts with per-lead reasons.
Promotion SHALL NOT be planned by discovery: it is an operator-invoked follow-up, and
promoted entities SHALL remain ordinary attribution entities usable by every later stage.

#### Scenario: an operator promotes a lead

- **WHEN** the operator promotes a recorded artist lead and the provider's artist fetch
  succeeds
- **THEN** a retained attribution entity exists for the artist with its URLs, names, and
  provider tag link, and the promotion association names the lead, the remote run, and the
  entity

#### Scenario: the duplicate pair skips

- **WHEN** two leads name the same provider artist id and the first promotes successfully
- **THEN** the second lead skips with the prior promotion named and no second fetch runs

#### Scenario: a failed promotion retries

- **WHEN** a promotion's fetch fails and the operator re-invokes the command
- **THEN** the failed lead is attempted again

#### Scenario: the request budget stops at a lead boundary

- **WHEN** the command's request budget cannot fit another artist fetch
- **THEN** the command stops before starting the next lead and names the boundary

#### Scenario: a promoted entity feeds the link pass

- **WHEN** an artist entity is promoted with its URLs and the link pass runs
- **THEN** the entity's URLs surface as attribution-subject link observations like any
  retained entity's

#### Scenario: promotion is never discovery-planned

- **WHEN** discovery records artist leads from identifier index steps
- **THEN** it plans no promotion follow-up; only an operator invocation promotes

### Requirement: A danbooru artists dump builds the identifier-resolution projection
The system SHALL build the same artist identifier-resolution projection the e621 artists
exporter builds — artist entries, artist names, and artist URLs in the lookup-v1 format,
serving exactly the `artist_identifier` method — from a danbooru public dump (the canonical
`danbooru_public` export or a mirror thereof): an archive or directory carrying an
`artists.json` and an `artist_urls.json`, each JSONL, joined by artist id. The import SHALL
canonicalize URLs with the existing export canonicalization, retain deleted artists with the
entry-active flag false, carry the dump's digest in the snapshot revision so a fresh dump
re-imports as a new revision, and register the projection under the provider's artists target
name alongside the posts target. An operator SHALL bound the import for testing.

#### Scenario: The dump builds a serving danbooru artists index

- **WHEN** the operator imports a danbooru artists dump for a provider-registered catalog
- **THEN** the `danbooru-artists` target serves `artist_identifier` lookups resolving
  canonicalized artist URLs to entries carrying name, other names, and the active flag

#### Scenario: A fresh dump is a new revision

- **WHEN** the operator re-imports a newer dump
- **THEN** the snapshot revision changes and prior identifier searches replan under the
  existing freshness semantics

#### Scenario: Deleted artists stay visible

- **WHEN** the dump marks an artist deleted
- **THEN** the entry imports with its active flag false rather than being dropped

#### Scenario: Bounded import for testing

- **WHEN** the operator bounds the import to the first N dump rows
- **THEN** the projection serves those entries and reports the bounded scope, never sharing a
  revision identity with the full import

#### Scenario: The posts target is unaffected

- **WHEN** the artists index registers
- **THEN** the provider's posts target and its methods remain unchanged

### Requirement: Lexical retrieval probes the artist indexes as leads
The system SHALL provide offline lexical retrieval over the registered artist identifier
indexes — probing catalog identifiers against each index's primary names and aliases through
the measured normalization ladder — recording hits as session-scoped artist leads carrying the
provider, artist native id, names, the provider artist-page URL marked as generated or
observed, the active flag read from the artist record, and the index's snapshot revision.
Every lead SHALL retain its discovery provenance: the originating catalog identifier's kind
and stable reference, its raw spelling, the matched index name, the matched normalization
rung, and whether the match was against a primary name or an alias — one lead per provider
artist with every distinct supporting catalog match recorded on it, never a redundant lead per
match. Retrieval SHALL be read-only against the index projections, SHALL run without network
access, and SHALL treat cross-provider key agreement as evidence distinct from same-provider
ambiguity. A refreshed index (new snapshot revision) SHALL be probed by the same retrieval
unchanged, and lead promotion SHALL reference the lead so the discovery evidence stays
reachable from the retained entity.

#### Scenario: A name probe records a lead

- **WHEN** the lexical retrieval probes a catalog identifier whose rung key matches an index
  artist name
- **THEN** a lead records with the artist-page URL marked as generated, the index's snapshot
  revision, and an origin naming the probing identifier's kind, stable reference, raw
  spelling, matched index name, and rung, awaiting operator promotion

#### Scenario: Index retrieval is offline and read-only

- **WHEN** lexical retrieval runs
- **THEN** no network access occurs and the index projection files are read unchanged

#### Scenario: Cross-provider agreement is visible

- **WHEN** the same catalog identifier matches entries on both provider indexes
- **THEN** the retrieval reports the agreement alongside per-provider hits

#### Scenario: Multiple distinct matches retain without redundant leads

- **WHEN** two different catalog identifiers — a tag and an entity name, or two spellings —
  both match the same index artist
- **THEN** one lead records with two origin rows carrying each identifier's kind, reference,
  and raw spelling, rather than either discarding a match or recording two leads

#### Scenario: Primary and alias matches are distinguished

- **WHEN** a lead's match came through the index artist's alias rather than its primary name
- **THEN** the origin records which name kind matched, alongside the matched name itself

#### Scenario: Promotion keeps the discovery evidence reachable

- **WHEN** a promoted lead becomes a retained attribution entity
- **THEN** the promotion references the lead row, and the lead's origins remain queryable
  behind it

