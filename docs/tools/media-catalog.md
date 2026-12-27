# `catalog` usage guide

`catalog` builds an offline, platform-neutral SQLite catalog from local data sources. The first
supported sources are databases created by `x-likes` and bookmark JSON exported by xarchive.
Importing never contacts X or downloads media.

## Setup

Use Python 3.13 and `uv` from the repository root:

```bash
uv sync
uv run catalog --help
```

Keep source exports and catalog databases private. The repository ignores `catalog-output/` and
`private-exports/`; custom paths inside the repository are not automatically ignored.

## Create and inspect a catalog

```bash
uv run catalog init catalog-output/catalog.sqlite3
uv run catalog schema catalog-output/catalog.sqlite3
uv run catalog doctor catalog-output/catalog.sqlite3
```

`doctor` runs SQLite integrity and foreign-key checks. Stop catalog commands before copying the
database for backup so its WAL sidecar is fully checkpointed.

## Import existing likes

First create a legacy database with `x-likes`, then import it without modifying the source:

```bash
uv run catalog ingest x-likes-db catalog-output/catalog.sqlite3 \
  /private/x-likes/likes.sqlite3
```

Accounts, profile metadata, posts, unavailable/tombstone state, liked observations, media URLs,
raw JSON, and existing locally calculated MD5/SHA-256/pHash values are retained. Existing media
paths are non-owning references; files are not copied. Missing referenced files produce warnings.

## Import xarchive bookmarks

```bash
uv run catalog ingest xarchive catalog-output/catalog.sqlite3 \
  /private/bookmarks.json
```

The importer retains raw bookmark objects and normalizes posts, real account fields, folders,
ordered media, video variants, replies, and quotes. Missing account fields remain null; it does not
invent `User <id>` names or `user_<id>` handles.

Every exact source file is identified by SHA-256. Repeating the same import is a reported no-op.
Overlapping newer exports reconcile by platform/native ID and report inserted, updated, existing,
skipped, and failed counts without duplicating liked/bookmarked events.

## Search and statistics

```bash
uv run catalog stats catalog-output/catalog.sqlite3
uv run catalog stats catalog-output/catalog.sqlite3 --event bookmarked
uv run catalog search catalog-output/catalog.sqlite3 "artist name"
uv run catalog search catalog-output/catalog.sqlite3 "watercolor" --event liked
```

Search covers post text and the latest author handle, display name, and bio. It uses SQLite FTS5
when available and otherwise reports `search_backend: like` while retaining the same result shape.

Add `--json` to any command for structured output:

```bash
uv run catalog stats catalog-output/catalog.sqlite3 --event bookmarked --json
```

Default output and errors show source/catalog basenames rather than absolute private paths. Raw
profile and post content is not printed by inspection or import summaries.

## Discover external links offline

Back up the catalog, then derive links already present in normalized profiles/posts and retained
X/xarchive JSON:

```bash
uv run catalog discover-links catalog-output/catalog.sqlite3
uv run catalog links catalog-output/catalog.sqlite3 --platform pixiv
uv run catalog links catalog-output/catalog.sqlite3 --subject-kind account --object-kind account
uv run catalog links catalog-output/catalog.sqlite3 --subject-kind post --subject-id 42
uv run catalog links catalog-output/catalog.sqlite3 --state unresolved --json
```

Discovery never follows redirects or contacts a site. It keeps the original URL, conservative
canonical URL, source field/JSON path, algorithm versions, and recognized instance-qualified ID.
Shorteners, link hubs, personal sites, malformed URLs, and unsupported routes remain visible with a
bounded resolution state instead of being guessed. Repeating discovery is safe: observations,
references, candidates, and evidence use stable identities, while each run retains its own counts.
Distinct URL aliases remain attached to the same semantic reference instead of replacing one
another. Link output includes `identifier_kind`: `stable_id` values may support matching, while
mutable `handle` or `slug` values and `hash`/`opaque` identifiers remain typed reference evidence —
except as attribution candidates: an artist-record URL recognizing to a handle creates a reviewable
`attribution:ID` candidate (artist claims that account identity) without materializing an account.

## Run automated identity resolution

The resolution policy resolves well-supported identity propositions from evidence combinations on
its own; the review queue stays for what it abstains on. One pass materializes machine-consumable
evidence (alias agreement between acquired profile metadata and retained names, temporal
handle-window classifications, reciprocal links, portfolio md5 overlap) and evaluates conservative
rules: R1 declared link + independent alias agreement + no conflicts → confirm; R2 reciprocal
declaration → confirm (self-referential profile links never count: a link resolving to the
account's own identity restates the claim, and a squatter satisfies it as well as the artist);
R3 current handle ownership with the claim inside the observed window → bind;
R4 historical claims stay temporally unresolved (never classified); R5 portfolio overlap is
evidence standalone but feeds R8 — declared link + verified work overlap → confirm (≥3 distinct
works shared between the entity's attributed works and the account's posts, the account side
file-verified); R6 current-profile bind — the sole current handle holder's display name matches a
retained artist name — and R7 current-profile reciprocal — the current holder's links resolve to
the artist's own claimed record — bind temporally-unresolved claims (acquisition history too
young for a window). Conflicts always gate.

```bash
# Simulate: reports per-rule resolutions with evidence, writes no decisions
uv run catalog resolve run catalog-output/catalog.sqlite3 --dry-run --json

# Operator-gated apply: the digest binds the apply to the validated report
uv run catalog resolve run catalog-output/catalog.sqlite3 --apply \
  --acknowledge-dry-run <digest-from-the-dry-run-report> --json

# Integrated workflow: evaluate and apply in one run (no per-batch
# acknowledgement; for use after the operator's initial validation of the policy)
uv run catalog resolve run catalog-output/catalog.sqlite3 --auto --json

# Scope evaluation/decisions to pending candidates touching one identity
uv run catalog resolve run catalog-output/catalog.sqlite3 --identity-id 42 --dry-run --json

# Read-only summary of identities, candidate lanes, policy rule reach, and evidence
uv run catalog resolve report catalog-output/catalog.sqlite3 --json
```

Run it after acquisition and discovery passes — before review. Machine decisions write through the
same reviewed confirm/bind machinery as operator decisions, carry author `policy`, the policy
version, the rule id, and the consumed inputs as provenance, and are outranked by any later
operator decision on the same candidate (append-only replay; reversal costs one decision). The
pending queue shrinks to the genuinely ambiguous; queue pages name which siblings the policy
settled and with which rule.

## Inspect and review matches

Profile links can produce account candidates; links from posts to artworks/posts can produce post
source candidates. They are separate claims—post-source evidence does not establish artist identity.

```bash
uv run catalog matches catalog-output/catalog.sqlite3 --state pending
uv run catalog matches catalog-output/catalog.sqlite3 --kind post --json
uv run catalog match-show catalog-output/catalog.sqlite3 post:1
uv run catalog match-review catalog-output/catalog.sqlite3 post:1 \
  --decision confirm --note "checked source metadata" --expected-revision 0
uv run catalog match-review catalog-output/catalog.sqlite3 account:1 \
  --decision reject --note "different artist"
```

Scores are deterministic review-order hints, never confirmations. Decisions are append-only;
reconsidering a candidate adds history. Use the `review_revision` shown by `match-show` as
`--expected-revision` to reject a concurrent stale decision. Reversing an account confirmation
rebuilds active identity memberships from the remaining confirmed pair decisions. Confirming a
supported `stable_id` account reference may create a metadata-empty local account and identity
membership, but never invents a handle, display name,
bio, or transitive pair confirmation. Conflicting existing identity groups are reported for review.

Current discovery records manually supplied broad relation/variation facts but does not fetch media,
calculate MD5/pHash, compare pixels, choose originals, crawl accounts, or pull additional works.
Those are boundaries for future network adapters and image/work matching. Booru hashes and source
URLs are evidence, not proof of authorship. Keep private exports and catalog backups out of version
control, and run `catalog doctor` after restoring or migrating a catalog.

## Synchronize Pixiv, booru, and e621 metadata

Metadata synchronization is explicit, finite, and separate from media acquisition. Each command
records an auditable run, sanitized request attempts, retained JSON responses, normalized records,
and (for listings) an opaque committed checkpoint. It never requests an image URL or creates an
asset. Back up the catalog before its first migration to this feature.

```bash
uv run catalog metadata pixiv-profile catalog-output/catalog.sqlite3 1001 --json
uv run catalog metadata pixiv-artwork catalog-output/catalog.sqlite3 2001 --json
uv run catalog metadata pixiv-account-artworks catalog-output/catalog.sqlite3 1001 \
  --max-requests 3 --max-pages 2 --max-records 500 --max-seconds 60

uv run catalog metadata danbooru-post catalog-output/catalog.sqlite3 3001
uv run catalog metadata danbooru-artist catalog-output/catalog.sqlite3 4001
uv run catalog metadata danbooru-pool catalog-output/catalog.sqlite3 17001
uv run catalog metadata danbooru-commentary catalog-output/catalog.sqlite3 12436862
uv run catalog metadata danbooru-list catalog-output/catalog.sqlite3 artist_a \
  --max-requests 3 --max-pages 2 --max-records 500

uv run catalog metadata e621-post catalog-output/catalog.sqlite3 5001 --json
uv run catalog metadata e621-notes catalog-output/catalog.sqlite3 6623509
uv run catalog metadata e621-artist catalog-output/catalog.sqlite3 7001
uv run catalog metadata e621-tag catalog-output/catalog.sqlite3 artist_tag
uv run catalog metadata e621-alias catalog-output/catalog.sqlite3 old_artist_tag
uv run catalog metadata e621-list catalog-output/catalog.sqlite3 artist_tag \
  --max-requests 3 --max-pages 2 --max-records 500 --max-seconds 60
```

The corresponding `aibooru-post`, `aibooru-artist`, and `aibooru-list` commands use an independent
platform identity. All defaults are finite and can be lowered. A listing stopped at a budget
boundary reports `status: paused`; continue only from its committed checkpoint:

```bash
uv run catalog metadata pixiv-account-artworks catalog-output/catalog.sqlite3 1001 \
  --resume-from 12 --max-requests 3 --max-pages 2 --max-records 500

uv run catalog metadata e621-list catalog-output/catalog.sqlite3 artist_tag \
  --resume-from 12 --max-requests 3 --max-pages 2 --max-records 500
```

Catalog commands automatically load `~/.config/media-catalog/credentials.env` (or
`$XDG_CONFIG_HOME/media-catalog/credentials.env`) and `.env` in the current directory.
Existing environment variables take precedence, followed by the local `.env`, then the central
file. Missing files are fine; no `--env-file` or shell exports are needed. Keep the central
directory mode `0700` and file mode `0600`; the ignored project `.env` can also link to it.
An existing file that cannot be read stops the command with an error; `--help` still works.
Use dotenv `NAME=value` entries with optional quotes or `export`; values are literal, with no
shell execution or `${VARIABLE}` expansion. Add only the providers you use.

Pixiv refresh authentication reads `PIXIV_REFRESH_TOKEN`, `PIXIV_CLIENT_ID`, and
`PIXIV_CLIENT_SECRET`; client values are deliberately not embedded here. Booru credentials are
optional for public records and use `DANBOORU_LOGIN` plus `DANBOORU_API_KEY`, or the corresponding
`AIBOORU_LOGIN` and `AIBOORU_API_KEY`. Credentials are resolved at request time and excluded from
request identities, database diagnostics, structured output, and retained provider payloads.
e621 credentials are optional external environment references named `E621_USERNAME` and
`E621_API_KEY`; they are never accepted as CLI flags. When both are present they are supplied as
ephemeral Basic authentication, while the credential values remain outside request identities,
diagnostics, structured output, and retained provider payloads. e621 requests use a descriptive
User-Agent and enforce a one-second minimum interval; the provider's listing page ceiling is 320.
Pixiv uses an unofficial app API and may need adapter updates when its contract changes. Provider
permissions, deletions, and rate limits remain typed outcomes rather than guessed records.

The e621 operations retain the complete response as a raw observation and write normalized,
versioned post, media, tag, alias, artist, relationship, score/count, flag, and availability facts.
The post operation records original, sample, and preview representations without requesting their
URLs. Tag categories are dynamic: the neutral category is used where it is lossless, while the
native category/code remains recoverable for species, lore, contributor, invalid, and future values.
Alias observations are append-only history with status, timestamps, IDs, and provenance; an alias is
not silently treated as a current artist name. The list operation uses at most 320 records per page
and stores an opaque `b<ID>` continuation toward older posts, rather than a durable numeric page.

### Gelbooru metadata — metadata-only, requires operator authorization

Gelbooru supports two explicit metadata transports: credentialed JSON DAPI (for posts, tags, and
bounded listings) and anonymous HTML (for single-post pages). Both transports are metadata-only:
they never request an image URL, download media, or create an asset or acquisition row.

```bash
# DAPI post — requires GELBOORU_USER_ID and GELBOORU_API_KEY environment variables
uv run catalog metadata gelbooru-dapi-post catalog-output/catalog.sqlite3 12370900 --json
uv run catalog metadata gelbooru-dapi-notes catalog-output/catalog.sqlite3 953320

# DAPI tag metadata
uv run catalog metadata gelbooru-dapi-tag catalog-output/catalog.sqlite3 artist_tag --json

# DAPI bounded listing — pid/limit pagination, max 100 entries per page
uv run catalog metadata gelbooru-dapi-list catalog-output/catalog.sqlite3 listing \
  --max-requests 3 --max-pages 2 --max-records 500 --max-seconds 60 \
  --resume-from 12

# HTML single-post — no credentials required
uv run catalog metadata gelbooru-html-post catalog-output/catalog.sqlite3 12370900
```

**Credential setup:** Set `GELBOORU_USER_ID` and `GELBOORU_API_KEY` as environment variables.
Both must be present for DAPI operations; the adapter fails before any network access if either is
missing or empty. HTML operations never use credentials. Credentials are joined into the DAPI query
parameters only at the final HTTP boundary and are scrubbed from request identities, database
diagnostics, structured output, and retained provider payloads.

**Transport selection:** The command name encodes the transport. `gelbooru-dapi-*` commands use the
credentialed DAPI JSON adapter; `gelbooru-html-post` uses the anonymous HTML adapter. There is no
silent fallback — choosing the wrong transport for the data you need is a user decision, not an
automatic correction.

**Pacing and page limits:** Gelbooru enforces a 2-second minimum interval between requests and a
100-entry maximum page size for DAPI listings. Listing continuation uses `pid`/`limit` pagination
with an opaque checkpoint stored in the database. Resume is only supported for `gelbooru-dapi-list`
operations. The `--resume-from` flag is rejected for all other Gelbooru commands.

**Provenance and raw retention:** Each synchronization run retains the raw response before
normalization. DAPI and HTML observations for the same post coexist as separate transport-identified
raw records under one reconciled post identity. Run metadata records the transport key/version,
request identity, adapter version, and schema version. Raw payloads are never opened by inspection
commands.

**Raw-versus-normalized behavior:** The current-projection policy implements omission-never-erases:
a later HTML observation never erases DAPI-proven facts (original URL, declared MD5, dimensions,
post status); a later DAPI observation fills gaps an HTML-only view lacked. Disagreeing mutable facts
(resolved to the newer observation) keep both raw payloads for audit. Declared MD5 remains a provider
assertion until the separate asset workflow verifies bytes.

**Privacy:** Credentials are resolved from environment variables only, never from CLI arguments or
configuration files. The `authenticated_query()` method joins credentials at the final DAPI boundary
and does not mutate the base query dict. Transport exceptions are sanitized via `sanitize_exception()`
which scrubs credential values from error messages. The HTML adapter operates without credentials,
cookies, or browser automation.

**Typed failures:** Gelbooru operations produce typed outcomes. DAPI transport can produce all
outcomes: `success`, `unavailable`, `authentication_required`, `authorization_denied`,
`rate_limited`, `transient_provider`, `response_too_large`, `malformed_response`, and
`budget_exhausted`. HTML transport produces: `success`, `unavailable`, `authorization_denied`,
`rate_limited`, `transient_provider`, `response_too_large`, and `malformed_response`. Challenge
pages (missing tag-list and Posted:/Uploader: markers) yield `authorization_denied`. Oversized
response bodies raise `response_too_large`. Malformed JSON or HTML without identity markers raises
`malformed_response`.

**Resume limits:** Listing operations (`gelbooru-dapi-list`) store a fully scoped `pid` continuation
checkpoint. The continuation records the operation, listing target, query scope (unfiltered only),
sort (`id-desc`), transport, direction (`forward`), page boundary (`pid`/`last_pid`/`limit` plus the
last-seen post id for audit), and continuation/adapter/schema versions. Resume validates every one of
those dimensions before network access — mismatched target, unadmitted query or sort, wrong
transport or direction, inconsistent boundary, or stale version material all raise `ValueError`
without contacting Gelbooru. Resume is only supported from a committed checkpoint; complete runs
cannot be re-opened. Because `pid` offsets can shift when the provider adds or removes posts, resume
is a bounded observation rather than gap-free historical enumeration; each checkpoint retains the
last-seen post id so drift stays auditable through raw provenance.

**Troubleshooting:** If DAPI returns `authentication_required` or `authorization_denied`, verify
both `GELBOORU_USER_ID` and `GELBOORU_API_KEY` are set and valid. If HTML returns
`authorization_denied`, Gelbooru may be presenting a challenge page (Cloudflare or similar) — the
HTML adapter cannot bypass authentication. If a listing pauses at a budget boundary, use
`--resume-from <run_id>` to continue from the committed checkpoint. Raw observations can be
inspected offline with `catalog metadata run-show`.

**⚠ Automation-policy risk:** Gelbooru's terms of service restrict automated access. Credentials do
not grant permission to crawl or recursively fetch posts. The metadata adapter is designed for
explicit, bounded, per-post requests — not scheduled or recursive crawling. The operator must
confirm personal-use or other authorization before enabling live Gelbooru synchronization. Live
smoke tests are disabled by default and require `GELBOORU_LIVE_SMOKE=acknowledged` plus external
credentials to run.

Inspect past runs without network access or credentials:

```bash
uv run catalog metadata runs catalog-output/catalog.sqlite3 --json
uv run catalog metadata run-show catalog-output/catalog.sqlite3 12 --json
```

Pixiv accounts and artworks use stable numeric IDs; names remain temporal metadata. Artwork page
order, original/translated tags, URL variants, and Ugoira archive/frame timing are metadata only.
Danbooru-family uploader IDs create uploader accounts, while artist records remain neutral
attribution entities with names and URLs. A booru `source` or `pixiv_id` is evidence, not an
automatic creator, account, post-equivalence, or work match. Provider MD5 remains a declared
occurrence assertion until the separate asset workflow verifies bytes.

Adapter fixtures live under `tests/fixtures/metadata_adapters/`. Regenerate only minimal responses,
replace personal names and URLs, remove credentials/cookies, retain no media bytes, and update the
manifest capture date plus adapter/schema version. Expected mappings were reviewed against
gallery-dl 1.32.2 commit `2e88d6ae29780dbed02e4a5172a1aa0a1b1c91b5` as a comparison oracle;
gallery-dl is not imported or executed by normal tests.

## Label candidate pairs

```bash
uv run catalog label catalog-output/catalog.sqlite3 --media-root catalog-output/media
```

The label page prefers verified local originals. For providers with a media request policy,
remote images and videos are fetched through the local server with the provider's required
headers, including Gelbooru's Referer. The server admits only catalog-selected media URLs and
allowed redirects, limits display requests to 128 MiB and 30 seconds, and supports single video
byte ranges. Displaying remote media does not acquire an asset or change catalog records.
Sankaku display requests use native-client media headers and renew expired signed URLs through
the authenticated adapter in memory. A CDN 403 triggers at most one renewal; the returned post,
occurrence key, and declared MD5 must still match. Renewed delivery URLs are cached briefly in
memory; API bearer tokens never go to the CDN. The source link opens the stable provider post.
Providers without a media policy retain direct browser loading and the original-source link.

### Pool co-membership family

Posts the provider declares to be in the same pool (`post_pool_observations`, recorded
from payload `pools[]` and backfilled by `catalog reprocess`) enqueue as `pool_member`
pairs — within one platform only, since pool ids are per-platform namespaces. A pool can
hold re-encodes, variants, and separate pages, so co-membership never proves a verdict;
like `provider_parent`, it hands you the content question.

#### Verdict semantics

`same` = the same picture in a different encoding: transcode (jpg vs png), re-compression,
resolution change — information-preserving transforms. Byte-identical pairs (identical md5)
never reach the queue; they auto-confirm as `same`. `variant` = different content of one work:
crop, effects, background or lighting change, censoring, edits, alt versions (composition
fixed, details changed), sketch vs finished. `different` = a different work: same scene
re-drawn at another angle, separate captures, same-artist pieces, set members. `unsure` parks
the pair for revisit — prefer it plus a note over a confident wrong press. Set membership
(pools, parent/child) is an inherent property the providers declare; the verdicts are only
about what is in the frame.


### Audit sampling and calibration

```bash
uv run catalog label catalog-output/catalog.sqlite3 --media-root catalog-output/media --audit 30 --seed 0
uv run catalog label-stats catalog-output/catalog.sqlite3 --json
```

Every ordinary label comes from an enqueue signal, so error below the thresholds is invisible.
`--audit N` serves a deterministic seeded sample split across three populations: a slice of
auto-confirmed identical-md5 pairs (re-verify the auto rule), unlabeled same-artist backlog
pairs the current builds have not yet reached, and random cross-artist negatives. Verdicts
record through the ordinary flow under `audit_*` signals. `label-stats` reports per-family
counts, same-or-variant rates, and Wilson 95% intervals — each audit pass tightens the
bounds on the auto rules.

## Tag subjects with operator labels

```bash
uv run catalog tag create catalog-output/catalog.sqlite3 ai-generated --description "nature fact"
uv run catalog tag apply catalog-output/catalog.sqlite3 ai-generated --file-seed 123 --by imi
uv run catalog tag show catalog-output/catalog.sqlite3 --file-seed 123
uv run catalog tag search catalog-output/catalog.sqlite3 ai-generated
```

Operator labels are free-form local facts on any subject — file seeds, posts, assets, works.
They are never provider tags (the tag tables stay observation-anchored), and `catalog tag` is
distinct from `catalog label` (the interactive pair-calibration server). Labels can be created
and retired freely; retiring keeps history. Applying and revoking append assertions attributed
to the operator — the current state is the latest assertion, so history stays reconstructable.
Because a label about content is about the bytes, a label covers identical content regardless of
platform: search returns directly labeled subjects plus identical-content subjects (file seeds
sharing a verified md5/sha256 pair, posts sharing an md5), each marked `direct` or
`identical-content`. Variants and crops never inherit. Use labels as nature facts, review
queues, or arbitrary groupings — the vocabulary is yours.

## Look up cross-platform candidates

Candidate lookup is an explicit bridge between retained catalog facts and supported provider
searches. Start with a network-free plan. A seed is a stable catalog reference, not a handle:
`post:ID`, `account:ID`, `file:ID` (a bare local file seed), or `hash:ID` (a bare MD5 you
supplied):

```bash
uv run catalog lookup plan catalog-output/catalog.sqlite3 post:42 \
  --provider danbooru --strategy source_post_url --strategy verified_md5 --json
```

The plan lists supported strategies, exclusions, immutable limits, and private-material digests. It
does not print source URLs, hashes, search text, rendered request URLs, or credentials. Weak artist
searches require one explicitly selected term and remain non-authoritative leads:

```bash
uv run catalog lookup plan catalog-output/catalog.sqlite3 account:7 \
  --provider aibooru --strategy artist_exact_name --search-term selected_artist_name
```

Strategy strength is uneven, so prefer stronger bridges first: `external_post_id` (a provider's
first-class foreign-ID field, such as Danbooru's `pixiv_id:` metatag) is the strongest;
`declared_md5`/`verified_md5` are exact-content matches; `source_post_url` is the weakest — an
exact string match against uploader-entered URLs that handle volatility and spelling variance
defeat (0 of 10 probed bookmarks matched on Danbooru, 2026-10-05). Treat its hits as weak evidence
only, never the sole basis for a review decision. e621 has no foreign-ID metatag, so its
`external_post_id` renders the known pixiv source URL spellings (bare and `/en/`) as separate
bounded `source:` requests.

Execute only after reviewing the finite plan inputs:

```bash
uv run catalog lookup run catalog-output/catalog.sqlite3 post:42 \
  --provider danbooru --strategy source_post_url --strategy verified_md5 \
  --max-requests 3 --max-pages 3 --max-results 200 --max-seconds 60 --json
```

A bare MD5 the catalog has never retained can anchor its own lookup. `workflow hash --live` records
the value as a hash seed (one row per value, reused by later runs), searches one provider under
`declared_md5`, and claims no local file: nobody hashed bytes for that value, so hits are
declared-hash candidates, never verified exact bytes. A SHA-256 with no retained post or file
anchor is refused, because no lookup strategy consumes SHA-256 material. Without `--live` the
workflow only scans and suggests the command.

```bash
uv run catalog workflow hash catalog-output/catalog.sqlite3 072b69605a05873a2443626b7600ed69 \
  --live --lookup-provider danbooru --json
uv run catalog lookup plan catalog-output/catalog.sqlite3 hash:3 \
  --provider e621 --strategy declared_md5 --json
```

Danbooru-family credentials use the same environment variables as metadata synchronization. Each
strategy receives its own durable run, retained response observations, result associations, and
committed continuation. A stopped run can be inspected and resumed under newly authorized limits:

```bash
uv run catalog lookup runs catalog-output/catalog.sqlite3 --status paused --json
uv run catalog lookup show catalog-output/catalog.sqlite3 15 --json
uv run catalog lookup resume catalog-output/catalog.sqlite3 15 \
  --provider danbooru --max-requests 2 --max-pages 2 --max-results 100 --max-seconds 60
```

e621 supports only these bounded strategies: `source_post_url`, `external_post_id`,
`declared_md5`, `verified_md5`, `artist_exact_name`, and `artist_alias`:

```bash
uv run catalog lookup plan catalog-output/catalog.sqlite3 post:42 \
  --provider e621 --strategy source_post_url --strategy declared_md5 --strategy verified_md5 --json
uv run catalog lookup plan catalog-output/catalog.sqlite3 account:7 \
  --provider e621 --strategy artist_exact_name --strategy artist_alias \
  --search-term selected_artist_name --json
```

Arbitrary fuzzy or unrestricted e621 text search (`artist_text`) is rejected during planning and
does not make a provider request. Exact names, aliases, tags, hashes, uploaders, and matching posts
remain evidence; they do not establish account identity or authorship. Cross-database alias mapping
is a later capability, not an implicit lookup step.

Gelbooru declares three bounded strategies: `source_post_url`, `declared_md5`, and `verified_md5`,
rendered as exact credentialed DAPI tag queries (`source:`/`md5:`). Its `source:` match is
substring-based, so hits are weak evidence like every source-URL lookup. Gelbooru has no
foreign-ID metatag and no artist-record endpoint, so `external_post_id` and the artist strategies
are excluded during planning rather than approximated:

```bash
uv run catalog lookup plan catalog-output/catalog.sqlite3 post:42 \
  --provider gelbooru --strategy declared_md5 --json
```

### Whole-catalog cross-check

`catalog crosscheck` batch-checks a selected corpus across the live providers using the
same candidate-lookup machinery, with durable per-item state (`crosscheck_batches` /
`crosscheck_items`), per-provider lanes (each lane sequential and paced on its own WAL
connection — provider lookups overlap, writes serialize, items never collide), and budgets
that stop at item boundaries:

```bash
uv run catalog crosscheck catalog-output/catalog.sqlite3 --corpus hash-material \
  --provider danbooru --provider gelbooru --provider aibooru \
  --max-requests 60 --max-minutes 10 --json
```

The corpus is explicit: `hash-material` (default — subjects with md5 or foreign-id query
material; metadata-only bookmarks never sweep silently), `downloaded` (posts with acquired
assets), `file-seeds` (bare-file discovery seeds, e.g. from `catalog ingest folder`;
verified md5 is their only query material), or `all` (every post; metadata-only subjects
are labeled as such in reporting).
Items are subject × provider × strategy with state `checked / matched / skipped / failed /
pending` and a reason for non-checked states — including `fresh-run-reused` (a complete
run with the same material digest and versions is never re-queried),
`no-query-material`, rate limits with their `retry_after`, and provider errors. Re-run the
same command to resume: completed items are reused, pending items run. Matches are
recorded exactly as candidate-lookup results (run provenance) — never confirmed
relationships. `--recheck {unsearched,stale,force}` mirrors discovery policy, with
`--stale-after 24h|7d` for the stale mode.


Single-post gelbooru DAPI fetches request typed tag info (`fields=tag_info`), so detail
observations land artist/character/copyright/general/meta categories instead of `unknown`;
listings stay flat. Gelbooru post `parent_id` and `title` normalize like the Danbooru family
(directional `parent_of` relation, post title).

### Sankaku artist sweep

```bash
uv run catalog metadata sankaku-sweep catalog-output/catalog.sqlite3 \
  --discover-names 50 --discover-requests 50 --pages-per-artist 2 --json
```

Bulk phase of the sankaku expansion plan: the catalog's top artist names (across
danbooru, e621, and sankaku itself, ranked by held posts) each get a bounded
keyset listing — already-complete names are skipped, failures are contained per
name, requests are paced at the platform floor. Every sweep ends with the md5
overlap report: how many sankaku posts carry an md5 known on another platform
versus md5s new to the catalog (the harvest candidates for later phases).
Single-artist listing remains `sankaku-list`.

### Sankaku artist record

```bash
uv run catalog metadata sankaku-artist catalog-output/catalog.sqlite3 butterchalk
```

The artist IS the provider's artist tag, addressed by its exact tagName — no numeric
artist ids exist in the catalog and there is no id-carrying leads channel. The
tag-search endpoint cannot serve this (its index knows only display spellings,
case-sensitively: `butterchalk` misses a tag displayed as `Butterchalk`, and displays
like `Kgt (Pixiv12957613)` are underivable from the tagName), so the fetch rides the
provider's own case-insensitive tag resolution: one bounded posts-keyset listing under
the name (`GET /v2/posts/keyset?tags=…&limit=20`), whose posts embed the full typed
artist tag records. Normalize scans those for the exact casefolded tagName; the opaque
tag id materializes as the attribution entity's native id, `name_ja` and tag
translations land as aliases, and a name whose listed posts never embed the record
fails `unavailable` honestly — never guessed.

## Materialize a seed for a non-recorded item

Items that were never synced still need a lookup entry point. `catalog seed create` ingests the
evidence bundle you have — one or more URLs where the item was found, an optional note, an
optional declared MD5 — and materializes a provenance-recorded stub post:

```bash
uv run catalog seed create catalog-output/catalog.sqlite3 \
  --url https://www.pixiv.net/artworks/150422897 \
  --url https://x.com/yyqw7151/status/1950567258528547071 --json
```

Every URL must resolve to a stable post identity, and URLs for one platform must agree on the
id. The bundle is retained as raw `operator_seed` import evidence; the stub carries
availability `unknown`, each URL as a `source_url` link and a typed `provider_id` reference,
and nothing else — no candidates, relations, or identity claims. The stub is then an ordinary
lookup seed (`catalog lookup plan ... post:<ID> --strategy external_post_id`), and a later real
sync of the same platform item enriches the stub in place. Re-running the same bundle is
idempotent.

When you hold the file itself, prefer its innate metadata — the strongest identity evidence
even if the bytes were altered downstream, because alteration later surfaces as a derivative
signal rather than being lost:

```bash
uv run catalog seed create catalog-output/catalog.sqlite3 \
  --url https://www.pixiv.net/artworks/150422897 \
  --file /path/to/found_artwork.png --media-root /path/to/media-root --json
```

The file's content hash joins the bundle identity (so re-running with changed bytes is a new
seed), a declared MD5 is verified against the bytes before any write, and the file adopts
through the existing managed-storage machinery into the designated media root — producing
verified SHA-256/MD5, detected dimensions, and a recorded perceptual hash linked to the stub's
occurrence, so `verified_md5` (and declared-MD5) lookup planning works from the stub too.

## Run a discovery session with a search policy

`catalog discover` plans and executes one bounded discovery session per subject — a post URL,
an existing post/account id, or an arbitrary local file (bare-file discovery starts from its
verified hashes). Planning is offline and reports every considered (source, method) pair as
provider lookups run only with `--live`, through the same bounded candidate-lookup machinery.
Registered local search indexes sit between them: offline `index`-kind targets ordered before
providers, with snapshot-scoped freshness and hits that bridge to normal fetches — see
[Local search indexes](../guides/local-search-indexes.md).

```bash
uv run catalog discover catalog-output/catalog.sqlite3 --url https://e926.net/posts/6823045
uv run catalog discover catalog-output/catalog.sqlite3 --post 42 --post 57 --live
uv run catalog discover catalog-output/catalog.sqlite3 --file /path/to/art.jpg --dry-run --json
uv run catalog discover catalog-output/catalog.sqlite3 --session 32
```

Every executed search is recorded in a durable attempt ledger keyed by subject × search target
× method × strategy version × query evidence, so a later run skips steps whose previous attempt
is still fresh (`skipped` naming the attempt) instead of re-querying providers. Failed,
interrupted, or budget-deferred work is never fresh and is retried. Control freshness and scope
with policy flags:

```bash
uv run catalog discover catalog-output/catalog.sqlite3 --post 42 --recheck force --live
uv run catalog discover catalog-output/catalog.sqlite3 --post 42 \
  --recheck stale --stale-after 30d --live
uv run catalog discover catalog-output/catalog.sqlite3 --post 42 \
  --exclude-source danbooru --method verified_md5 --live
uv run catalog discover catalog-output/catalog.sqlite3 --post 42 --search-mode trails
```

- `--recheck unsearched` (default) searches only what has no fresh successful attempt;
  `stale` also replans successes older than `--stale-after`; `force` re-executes everything.
- `--include-source`/`--exclude-source` restrict targets (valid names: `catalog` plus the
  provider keys); `--method` restricts methods; unknown names are rejected, never silently
  matched.
- `--search-mode trails` (default) follows known references, ids, and hashes only; artist/text
  search methods stay excluded unless active search is allowed (`--search-term` implies it).
- `--dry-run` reports the plan — including freshness skips — without executing anything.
- `--search-state` inspects a subject offline: per target × method, the latest attempt's time,
  outcome, scope, strategy version, and its freshness verdict under the given policy. Nothing
  is written and no session is created.

Steps that never started because the request/time budget ran out end `deferred` (not failed)
and resume on the next run. Sessions report `requests_used` and, when any step is deferred,
status `partial`. A zero-result search records the scope it searched — it never claims the item
does not exist on that source. Repeat subjects (`--post 42 --post 57 ...`) run sequentially
under one shared budget with per-subject progress on stderr and an aggregate report in JSON.


## Reprocess retained raw under a newer normalizer

Normalizer improvements do not require refetching: every retained provider response can be
replayed offline through the current adapter. A normalization attempt is identified by the
payload together with the adapter and schema versions; adapters bump their version whenever
normalization behavior changes (all four providers are now at `-v2`, covering this week's field
catch-ups), and planning treats either an adapter-version or a schema-version difference as
stale. Planning is read-only and bounded:

```bash
uv run catalog reprocess plan catalog-output/catalog.sqlite3 --provider danbooru --json
```

Each replay reconstructs the response envelope from the retained row, normalizes with zero
provider requests, and commits through the shared page writer under a `reprocess`-origin
remote run. Facts land at the retained raw's original observation time so current-value
resolution keeps ranking by when the source reported them; only the run rows carry the
replay's wall-clock time. The retained payload is never modified, prior interpretations stay
in history, identical facts dedup by observation digest, and replaying the same raw under the
same versions is skipped. Malformed historical payloads fail as typed outcomes and remain
inspectable for a later parser version. Retained lookup responses and import raws have no
metadata operation linkage and are out of scope.

```bash
uv run catalog reprocess run catalog-output/catalog.sqlite3 --provider danbooru \
  --raw-id 3153 --json
```

A provider source URL may support a directed `sourced_from` candidate. An MD5 calculated from
verified bytes may support `same_work` plus `exact_bytes`; provider-declared MD5 remains weaker
declared evidence. Names, aliases, tags, and uploaders never establish identity or authorship.
Results stay pending in the existing match-review ledger and are never auto-confirmed.

Lookup does not follow result links, enumerate an account, contact X, fetch media, calculate visual
similarity, or start metadata sync. After manually confirming a stable Pixiv account candidate, run
the existing `catalog metadata pixiv-account-artworks` command as a separate explicit operation.

## Export evidence-layer projections

Bounded, reproducible exports over the retained evidence — a stated recipe, not a convenient
dump. Planning is read-only; execution writes JSONL/CSV data files plus a manifest sidecar into
a directory of your choice, never touching the catalog and never contacting a provider:

```bash
uv run catalog export plan catalog-output/catalog.sqlite3 --kind posts --json
uv run catalog export run catalog-output/catalog.sqlite3 --kind assets \
  --out-dir exports/ --format jsonl --format csv --json
```

Two projection kinds exist today. `assets` emits one row per verified asset — content identity
(`verified_sha256`; exact byte-duplicates collapse to one row with a representation-link
count), locally verified byte and image facts, and bounded legacy-assertion counts. `posts`
emits one row per post — platform identity, current mutable facts with the raw-observation
pointer behind them, occurrence summary, and participants with roles and review states (a
`--platform` filter restricts the selection). Output is privacy-safe by construction: fields
are deny-by-default allowlists, no storage paths or raw payloads are emitted, and URLs appear
as origin and path only.

An `attribution-disagreements` kind turns the export surface into a review worklist: one row
per linked post pair (`reposted_from`, `same_work`) whose artist attributions — account
participants with artist/author roles plus tag-implied attribution entities — no confirmed
identity joins. Rows carry both ends' identities, the linking relationship, and a
`name_match` hint that is weak evidence only; pairs joined by a confirmed identity,
pairs missing attribution on an end, rejected relationships, and rows beyond the limit are
excluded with counted reasons. The report writes nothing and settles nothing.

Finally, `post-field-sources` answers "which source supplied each field": one row per post
with retained metadata observations, carrying every field's complete value history
(value, observation time, raw-observation pointer) with the newest observation marked
current under the stated policy — dissenting values stay in the row, and a later null
never erases an earlier value. Posts without retained observations are excluded with a
counted reason.

Finally, exports carry their evidence cutoff: every manifest records `as_of` — `all_retained`
by default, or an explicit `--as-of 2026-06-01T00:00:00Z` cutoff on `post-field-sources`,
which reconstructs field histories from observations at or before the cutoff and
re-resolves current values within that set (the cutoff participates in the spec digest:
different cutoffs are different recipes). Other kinds refuse a timestamp cutoff today; their
current columns resolve against all retained observations by construction. See
`docs/decisions/temporal-semantics.md` for the five-timestamp vocabulary and the
reconstruction rules.

The manifest sidecar (`<kind>-projection.manifest.json`) is the audit record: projection kind
and schema version, all six stated policies (selection, ordering, dedup,
preferred-representation, field-source, URL handling), source schema version, tool version,
generation timestamp, per-file row counts and content digests, inclusion/exclusion counts with
bounded reasons, and two deterministic digests — `spec_digest` over the recipe itself and
`selection_digest` over the ordered stable identifiers of the included rows. Re-running the
same projection against unchanged evidence reproduces both digests and byte-identical data
files; a change in evidence moves the selection digest. Exports are bounded (`--limit`,
default 10,000) and rows beyond the limit are reported as `excluded_by_limit`. Variant-family
grouping and per-field source exports arrive with the Phase D relationship model; the
manifest's policy slots already carry explicit placeholders so recipes stay comparable.

## Works and relationships (kernel Phase D)

Work anchors and typed relationships join separately observed versions of a work without
silent identity assumptions. Works are minimal deterministic anchors — one per post with
media occurrences, no image-specific facts:

```bash
uv run catalog works materialize catalog-output/catalog.sqlite3 --json
```

Relationships are typed, provenance-bearing conclusions with an epistemic status
(`observed`, `verified`, `derived`, `inferred`, `reviewed`) and a review state
(`pending`/`confirmed`/`rejected`, the candidate vocabulary). Symmetric kinds like
`same_bytes` and `same_work` store endpoints in canonical order with a deterministic
relationship key, so re-materialization is idempotent; directional kinds keep the
derivative, child, page, or thumbnail on the subject side. Evidence rides the existing
match-evidence ledger; review decisions and status transitions are append-only; and
storage-level immutability is trigger-enforced from migration 0015 (identity fields never
change; rows are never deleted; evidence links, decisions, and history are fully
immutable).

The deterministic seeder materializes the kinds already provable from retained evidence,
offline and idempotently — `same_bytes` from verified SHA-256 content deduplication,
`thumbnail_of` from provider-declared sample/preview variant roles, `reposted_from` from
provider-declared source URLs resolving to another catalog post, and `parent_of` from
retained provider-declared post parent relations:

```bash
uv run catalog relationships seed catalog-output/catalog.sqlite3 --json
uv run catalog relationships list catalog-output/catalog.sqlite3 --kind thumbnail_of --json
uv run catalog relationships show catalog-output/catalog.sqlite3 --relationship-id 7 --json
uv run catalog relationships review catalog-output/catalog.sqlite3 --relationship-id 7 \
  --decision reject --note "miscited source" --json
```

Confirming a relationship transitions its status to `reviewed` with the prior status
recorded in history; reversing a decision appends a new decision rather than editing one;
rejected relationships are retained. Nothing seeded or reviewed establishes identity,
authorship, or same-work beyond what its evidence proves.

Confirmed match candidates cross into this model explicitly:
`catalog relationships materialize` turns a confirmed post candidate into a reviewed
relationship under a fixed mapping (`sourced_from`/`repost_of` → `reposted_from` between
the posts; `same_work`/`variant_of`/`derived_from` between the posts' work anchors),
attaches the candidate's whole evidence bundle, and records a decision naming the
candidate. Work anchors for posts with occurrences are ensured lazily under
the same deterministic rule as `catalog works materialize`, so the two
commands have no required order; only a target post with no representations
to anchor is refused (`work_anchor_missing`). Re-running attaches new
evidence but never duplicates anything; pending or rejected candidates,
unresolved kinds, and reference-only targets are refused with typed reasons;
matchers and lookups never materialize anything on their own:

```bash
uv run catalog relationships materialize catalog-output/catalog.sqlite3 --json
uv run catalog relationships materialize catalog-output/catalog.sqlite3 \
  --candidate post:7 --json
```

The `works` export projection groups each work's representations with a stated preference
policy (thumbnail and preview roles excluded, upstream original preferred, then largest
verified area):

```bash
uv run catalog export run catalog-output/catalog.sqlite3 --kind works --out-dir exports/ --json
```

## Expand a reviewed artist library

Library expansion connects a stable catalog account or provider attribution to bounded metadata
enumeration. Check which enumeration operations apply to a stable target first — the capabilities
view is offline and reports the provider, capability key and version, operation, and adapter and
schema versions, or an explicit unsupported marker with a bounded reason:

```bash
uv run catalog library capabilities catalog-output/catalog.sqlite3 --target account:12 --json
```

Planning is offline and read-only:

```bash
uv run catalog library plan catalog-output/catalog.sqlite3 account:12 --json
uv run catalog library plan catalog-output/catalog.sqlite3 post:42 \
  --target account:12 --selection-note "selected the credited creator" --json
```

The plan reports the supported provider operation, target revision, confirmed-review or explicit
authority, ambiguity, exclusions, limits, and any retained count estimate. It never searches by
handle, display name, artist tag, alias, or free text, and it never treats a booru uploader as the
artist. Related accounts or posts that are only pending or rejected match candidates appear in
the exclusions with their review state (`review_state_pending`, `review_state_rejected`) instead of
being silently omitted; they never become expansion targets. Multiple eligible targets require
`--target`; an explicit override also requires a bounded selection note. A changed account
snapshot, attribution record, review relationship, authorship record, or capability makes the old
plan stale before a remote run is created. A later count probe is an observation, not a target
change, so it does not invalidate an existing plan.

Count probing and enumeration are separate explicit commands:

```bash
uv run catalog library probe catalog-output/catalog.sqlite3 account:12 --json
uv run catalog library run catalog-output/catalog.sqlite3 account:12 \
  --max-requests 3 --max-pages 3 --max-records 200 --max-seconds 60 --json
```

Pixiv count probing makes one profile request and retains `profile.total_illusts` with its raw
observation. Danbooru and AIBooru currently report an unknown/unsupported count without making a
request because no committed fixture-backed count contract is available. Neither probe nor run
requests media bytes. Provider credentials use the same environment configuration as
`catalog metadata`.

For e621, choose a retained attribution whose provider identity is an exact current artist tag
(`tag:ID`), then pass its catalog reference explicitly; the canonical tag is rendered privately
only when the run requests e621 pages:

```bash
uv run catalog library run catalog-output/catalog.sqlite3 account:12 \
  --target attribution:34 --selection-note "selected the reviewed e621 artist tag" \
  --max-requests 3 --max-pages 3 --max-records 200 --max-seconds 60 --json
```

e621 uses the optional external `E621_USERNAME` and `E621_API_KEY` references for ephemeral Basic
authentication, never CLI flags. It enforces the provider minimum one-second interval, and a
paused run can be resumed with `catalog library resume ... EXECUTION_ID` from its committed
keyset checkpoint.

An offline e621 plan reports a provider `post_count` only when one current retained artist-category
tag observation unambiguously identifies the selected canonical tag. Aliases, stale or missing tag
observations, extra filters, and arbitrary multi-tag searches have an unknown estimate; e621 has no
generic count contract, and planning never lists posts merely to estimate a count. A resumed run
continues from its secret-free `b<ID>` boundary without recursive expansion, liked/bookmarked
inheritance, or automatic identity/authorship conclusions.

Each run stores an immutable plan, a remote-run origin, resume lineage, and a per-post association.
Discovered posts receive no liked/bookmarked event and are never recursively expanded. Pixiv
account listings contain post summaries but no page/media occurrences; those posts are reported as
`details_required` and need a separate explicit `catalog metadata pixiv-artwork POST_ID` request
before media can be selected.

Inspect or resume durable state with:

```bash
uv run catalog library runs catalog-output/catalog.sqlite3 --json
uv run catalog library show catalog-output/catalog.sqlite3 EXECUTION_ID --json
uv run catalog library resume catalog-output/catalog.sqlite3 EXECUTION_ID --json
```

`show` reports the stable target, authority provenance, plan/probe/remote outcome, limits,
exclusions, incomplete-detail count, and an `expansion_plan_id` media filter. Once details exist,
browse only occurrences associated with that expansion and pass the returned selector unchanged
to acquisition. The immutable plan keeps the estimate known when it was created, so an older plan
may show an unknown estimate alongside a newer retained probe count; probe history is authoritative
for that later observation.

```bash
uv run catalog media list catalog-output/catalog.sqlite3 \
  --expansion-plan-id PLAN_ID --json
uv run catalog assets download-plan catalog-output/catalog.sqlite3 \
  --library-plan PLAN_ID --variant original --json
uv run catalog assets download-plan catalog-output/catalog.sqlite3 \
  --select OCCURRENCE_ID:VARIANT --json
```

`--library-plan` resolves the whole committed expansion offline: available occurrences are
selected under the fixed criteria (`--variant`, `--availability`, `--max-items`), posts flagged
`details_required` are counted instead of selected, and occurrences beyond the item limit are
reported as `excluded_by_limit` rather than silently dropped. The preview's selection digest
matches an equivalent explicit `--select` plan. e621 requires an explicit `--variant` of
`original`, `sample`, or `preview`; its generic default is reported as an unsupported-variant
exclusion per item. Planning stays offline, and `catalog assets download` remains the separate
explicit network step.

Normal output omits rendered artist queries, provider URLs, raw response bodies, credentials,
signed media parameters, and private paths. Expansion does not choose quality, download files, or
write managed storage.

### Identity portfolio holdings report

```bash
uv run catalog library portfolio catalog-output/catalog.sqlite3 --identity 2 --json
uv run catalog library portfolio catalog-output/catalog.sqlite3 --identity 2 --identity 5 --json
```

The offline, read-only companion to expansion: for each confirmed identity, enumerate every
member's works — attribution entities' posts through retained tag links, accounts' posts through
participation — resolve them into work components (mirrors and reviewed-same copies collapse into
one row naming every holding member side), and classify each component's coverage:
`file_verified` (some occurrence's bytes are verified anywhere in the catalog), `metadata_only`
(occurrences exist, none verified), or `listed_without_occurrence` (the member's post exists with
no media occurrence). Uncovered components carry acquisition-candidate occurrence references the
existing `catalog assets download-plan --select` accepts unchanged. The report issues no provider
request and writes nothing; per-identity totals summarize the portfolio for deliberate harvesting.


## Browse synchronized media

Metadata sync creates posts and media occurrences, but does not download their files. Use the
read-only media browser to find stable occurrence IDs and named variants without opening the SQLite
database directly:

```bash
uv run catalog media list catalog-output/catalog.sqlite3 --platform pixiv --limit 50 --json
uv run catalog media list catalog-output/catalog.sqlite3 --author pixiv:1001 --linked no --json
uv run catalog media list catalog-output/catalog.sqlite3 --post pixiv:2001 --availability available
uv run catalog media show catalog-output/catalog.sqlite3 42 --json
```

For an e621 expansion, keep the returned `--expansion-plan-id` and pass the stable
`OCCURRENCE_ID:original`, `OCCURRENCE_ID:sample`, or `OCCURRENCE_ID:preview` selector unchanged into
the acquisition plan. Browsing is target-scoped and offline; it does not fetch missing details or
media.

`--author` uses `PLATFORM:NATIVE_ACCOUNT_ID`; `--post` accepts either a positive catalog post ID or
`PLATFORM:NATIVE_POST_ID`. These identifiers are stable—handles and display names remain temporal
metadata. Listings are ordered by `media_occurrence_id`; when `has_more` is true, pass the returned
`continuation` to `--after` for the next page. `--linked yes|no` filters on whether the occurrence
has an asset association.

List and detail output identify acquisition variants such as `primary`, `original`, `preview`, or
`archive`, together with the same eligibility and exclusion reasons used by download planning. They
deliberately omit remote and signed media URLs, URL hosts, request data, raw payloads, credentials,
and every managed, legacy, or source path. Browsing requires an existing current-schema catalog and
never migrates it, creates storage layout, contacts a provider, or downloads bytes.

Provider values under `declared` remain source assertions. Values under linked assets are locally
calculated or verified facts and do not overwrite declared values when they disagree. Author roles,
raw-observation IDs, source classifications, asset relationships, and verification methods retain
the evidence needed to interpret those facts without exposing private paths.

An eligible variant can be passed unchanged into explicit acquisition:

```bash
uv run catalog assets download-plan catalog-output/catalog.sqlite3 \
  --select 42:original --json
```

## Download selected remote media into managed storage

Media acquisition is a separate, explicit operation. Import, discovery, search, matching, and every
`catalog metadata` command remain metadata-only and never request media bytes. First inspect the
occurrence IDs and named variants produced by metadata sync, then make a read-only plan:

```bash
uv run catalog assets download-plan catalog-output/catalog.sqlite3 \
  --select 42:original --select 43:preview --max-items 10 --json
```

`--select` takes `OCCURRENCE_ID` or `OCCURRENCE_ID:VARIANT`; the default variant is `primary`.
Planning opens the current catalog read-only, performs no HTTP request, creates no managed-root
layout, and does not expose rendered/signed media URLs. It reports excluded, already-satisfied, and
eligible items plus stable policy and target digests. If the selected URL, variant, provider policy,
source observation, or compatible declared claim changes before execution, the item is recorded as
stale without making a request. The read-only `download-plan` command refuses a catalog with live
WAL writers (use a backup); the executing `download` command instead plans through the supported
snapshot of the open catalog, so committed writes from a concurrently running process — the labeling
server, say — are planned against, not rejected.

Create a dedicated existing directory for managed media, make a catalog backup, then execute with
finite limits:

```bash
mkdir -p /private/catalog-media
uv run catalog assets download catalog-output/catalog.sqlite3 \
  --media-root /private/catalog-media \
  --select 42:original --select 43:preview \
  --max-items 10 --max-item-bytes 134217728 --max-total-bytes 268435456 \
  --max-attempts 3 --max-seconds 300 --max-redirects 5 \
  --max-quarantine-bytes 134217728 --concurrency 1
```

The initial executor is deliberately serial. All item, byte, attempt, elapsed, redirect, quarantine,
and concurrency limits are immutable on the recorded run and must be positive (the quarantine byte
budget may be zero). A `partial` or `failed` requested run exits nonzero. Inspect redacted history or
retry only eligible failed/interrupted items with:

```bash
uv run catalog assets download-runs catalog-output/catalog.sqlite3 --json
uv run catalog assets download-run-show catalog-output/catalog.sqlite3 12 --json
uv run catalog assets download-retry catalog-output/catalog.sqlite3 12 \
  --media-root /private/catalog-media
```

`download-retry` inherits the predecessor's limits, links the new run to it, preserves every prior
attempt, skips completed/satisfied items, and excludes non-retryable failures by default. Use
`--include-nonretryable` only for an intentional reattempt. A process-left `running` attempt is first
closed as interrupted. A retained partial resumes only with a recorded strong ETag, `Range`,
`If-Range`, a matching 206 response, the exact expected starting offset, and a coherent total size.
Weak/missing/changed validators, invalid ranges, or a server that ignores the range never cause byte
representations to be concatenated; acquisition safely restarts from byte zero or records a
source-changed failure.

### Interleaved refresh-and-download for signed-URL channels

```bash
uv run catalog assets download-fresh catalog-output/catalog.sqlite3 \
  --media-root /private/catalog-media --platform sankaku \
  --max-items 100 --max-total-bytes 2147483648 --max-seconds 300 --json
uv run catalog assets download-fresh catalog-output/catalog.sqlite3 \
  --media-root /private/catalog-media --platform sankaku --identity 2 --json
```

Sankaku's signed media tokens die within ~25-40 minutes of issuance regardless of their
`e=`/`expires=` parameters (measured live; plan doc §11), so batched refresh-then-download fails
wholesale. This command interleaves at item granularity: each post's metadata is refreshed through
the platform's own adapter (full remote-run ledger, raw retention, platform pacing floor) and its
download is planned and executed from those fresh URLs before the next post refreshes.

Selection is deliberate harvesting, not post-id order: posts whose unverified occurrences belong
to work components with no file-verified occurrence anywhere in the catalog (uncovered works) are
attempted first, then new representations of already-covered works — deterministic within each
tier. `--identity` (repeatable) restricts the harvest to confirmed identities' members' posts;
occurrences whose declared MD5 is already file-verified are skipped by default with a reported
count (`--include-known-md5` overrides), because downloading known-identical bytes adds no work.
Posts already fully verified are skipped without a refresh request — repeated invocations
advance. One dead item never stops the batch; the three budgets are checked between items.

The summary reports files, hashes, and works separately: `downloaded` (occurrences),
`new_verified_md5s` (distinct MD5 values newly file-verified), and `new_work_components`
(distinct work components that gained their first file-verified occurrence through this
operation) — mirrors and re-encodes of already-verified works inflate the first two but never
the work count.

Provider request policies are versioned and fail closed:

- Pixiv media is restricted to `i.pximg.net` and uses the required
  `Referer: https://app-api.pixiv.net/` behavior. API refresh credentials are not forwarded to the
  media CDN.
- Danbooru media is restricted to the configured instance plus `cdn.donmai.us`, and sends the
  descriptive catalog User-Agent with the site Referer — the CDN enforces the site bot policy and
  answers 403 to browser or library-default agents (verified live 2026-11-08).
- Sankaku media is restricted to the observed `v.sankakucomplex.com` CDN with native-client
  media headers. Signed-link renewal is a display-only operation; acquisition still uses its
  explicitly selected URL and does not silently renew a stale acquisition plan.
- AIBooru media is restricted to its configured instance and explicit `safe.aibooru.online`,
  `general.aibooru.online`, `aibooru.download`, and `cdn.aibooru.download` hosts.
- e621 media accepts only returned HTTPS URLs on the bounded `static1.e621.net` through
  `static9.e621.net` host set, sends the descriptive e621 User-Agent and referer, and validates
  every redirect against that same set. URLs are never reconstructed from an MD5.
- Gelbooru media is restricted to `img4.gelbooru.com` (the only host observed on the
  wire; `img1..img3` are rejected until a live capture shows them) and sends the required
  `Referer: https://gelbooru.com/` — without it the CDN answers with a redirect to an
  HTML page.
- Rule34 media is restricted to `api-cdn.rule34.xxx`; its DAPI needs credentials but the
  image CDN does not. Safebooru media is served from the `safebooru.org` base host itself.

Every danbooru-family policy additionally sends the catalog's identifying User-Agent
(`data-processing-tools/0.1 (metadata-only catalog)`), matching the metadata adapters.
Every redirect hop is manually checked. HTTP, downgrade, user-info, IP-literal, unexpected-port,
and off-policy destinations are rejected before requesting them. Credential values, cookies,
authorization headers, signed query values, and rendered request URLs are excluded from acquisition
plans, attempts, diagnostics, and normal structured output. Metadata-adapter credentials remain
configured as described above; the current public media-CDN recipes do not persist or forward them.

Complete bytes are staged under catalog-owned opaque names, hashed locally with SHA-256 and MD5,
and inspected under byte/pixel/frame limits for MIME type, dimensions, frame count, and versioned
pHash where supported. Permitted unsupported media may be stored as `downloaded_exact_only`.
Provider hashes, sizes, MIME types, and dimensions remain declared source assertions; verified local
facts are stored separately with comparison records. Only compatible original/primary claims are
treated as exact hash claims. An exact SHA-256/MD5 disagreement is never linked as success: bounded
bytes are retained in opaque quarantine when budget permits, otherwise metadata-only mismatch
evidence remains.

For e621, only the returned `original` representation is compared with declared MD5, size, MIME/
extension, and dimensions. `sample` and `preview` retain only their own locally verified facts;
they do not inherit original claims. An exact hash mismatch is quarantined under the acquisition
byte budget and is not published or linked into CAS as a successful asset; size, MIME, and dimension
disagreements remain explicit verification evidence. Metadata synchronization and library expansion
remain media-free; acquisition requires a separate reviewed browse selector and explicit download
plan.

CAS publication uses the same immutable SHA-256 layout, managed-root lock, no-follow checks, and
durable directory synchronization as local adoption. Assets, locations, calculated fingerprints,
request-digest provenance, and occurrence links are committed only after durable publication.
Identical bytes share one CAS object. If publication succeeds just before a database interruption,
the verified SHA-256 left on the run item lets a retry validate and reconcile the existing CAS object
without downloading it again; a corrupt or colliding target fails closed.

gallery-dl remains a behavioral reference for provider quirks, throttling, retries, and fixtures—not
the catalog's downloader or storage implementation. Importing its Python downloader would couple
the catalog to extractor/job/path state and would bypass per-attempt budgets and descriptor-bound
staging. A future subprocess bridge may place completed files and metadata sidecars in an isolated
source directory, but those files are untrusted input: they must pass the ordinary local adoption or
acquisition inspection, hash comparison, quarantine, CAS publication, and provenance boundary.
gallery-dl's download archive is not proof that bytes are valid or already represented in this
catalog.

The default test suite is fully offline. Maintainers can opt into one hard-bounded request per
provider with `MEDIA_CATALOG_LIVE_ACQUISITION=1` plus externally supplied
`MEDIA_CATALOG_LIVE_PIXIV_MEDIA_URL` and/or `MEDIA_CATALOG_LIVE_DANBOORU_MEDIA_URL`. These smoke
tests allow at most 32 MiB, one attempt, two redirects, and 30 elapsed seconds; no URL or credential
is stored in the repository.

## Adopt existing local media

Asset adoption copies files already referenced by the catalog into immutable, SHA-256-addressed
managed storage. It is offline: it never downloads a remote-only occurrence. Before the first
adoption, stop catalog commands and make a backup of the catalog and its source database. The
source tree is read-only to the adopter and remains your recovery input.

Use separate, non-overlapping source and media roots. Start with a read-only plan:

```bash
uv run catalog assets plan catalog-output/catalog.sqlite3 \
  --source-root /private/x-likes --media-root /private/catalog-media
uv run catalog assets adopt catalog-output/catalog.sqlite3 \
  --source-root /private/x-likes --media-root /private/catalog-media \
  --max-files 100 --max-bytes 134217728 --max-pixels 100000000 --max-frames 100
```

Planning opens the catalog without migration and creates no database sidecar or media-root layout.
It reports the number and known total size of eligible references so you can allow for the temporary
disk cost of copying source bytes. If the schema is old, first back it up and run a normal mutating
command such as `catalog schema` to apply migrations, then plan again. Plan and verify also fail
closed when the catalog still has uncheckpointed WAL frames: stop mutating catalog processes,
complete the normal checkpoint/backup workflow, and retry instead of deleting SQLite sidecars.

Adoption verifies SHA-256 and MD5 before decoding, applies hard byte/pixel/frame limits, and stores
supported raster dimensions and a versioned pHash. Other valid content is retained as exact-only.
Managed files have paths derived only from SHA-256; duplicate bytes share one file while distinct
occurrence/source paths remain recorded. An imported exact-hash disagreement is a failure and does
not silently replace the imported assertion.

Inspect results and managed storage with:

```bash
uv run catalog assets list catalog-output/catalog.sqlite3
uv run catalog assets show catalog-output/catalog.sqlite3 1 --json
uv run catalog assets duplicates catalog-output/catalog.sqlite3
uv run catalog assets runs catalog-output/catalog.sqlite3
uv run catalog assets failures catalog-output/catalog.sqlite3
uv run catalog assets verify catalog-output/catalog.sqlite3 \
  --media-root /private/catalog-media --json
```

Rerunning adoption is safe: completed bytes, locations, occurrence links, and provenance are reused.
Each item commits independently, so a stopped run can leave valid completed files and may leave a
staging entry. Verification is strictly read-only and reports valid, missing, corrupt, orphaned,
unsafe, and stale-staging entries; it never repairs or deletes them. Preserve reported staging and
orphan files until you have inspected the interrupted run and restored or backed up the catalog.
The current fail-closed cleanup policy can retain a verified staging hard-link even after success,
because pathname unlink cannot atomically prove inode ownership under substitution. If this run
created the CAS target, the residue shares its inode and costs only another directory entry. If the
target already existed, or failure happened before publication, residue can retain a full staged
copy, so reserve suitable disk headroom. Removal belongs to a future explicit repair workflow.
Absolute roots are redacted from normal human and JSON output.
Legacy asset-level paths from older catalogs are never printed by asset list/show; only their
ambiguous/unassociated classification and bounded counts are exposed.

### e621 boundaries, privacy, and troubleshooting

Keep the catalog database and raw observations private: normal output redacts credentials, rendered
queries and URLs, raw response bodies, signed parameters, and local paths. e621 credentials are
resolved only from `E621_USERNAME` and `E621_API_KEY` immediately before a request and are not
stored in runs, identities, diagnostics, or payloads. The required User-Agent identifies this
application; it is not a browser impersonation.

Common outcomes are deliberate:

- A 401/403 means credentials or provider authorization need attention; set both environment
  variables or retry anonymously when the record is public. Secret values are never echoed.
- A 429 means the provider or an intermediate service is rate limiting; a 503 may be rate limiting
  or a transient provider failure. Lower finite limits, retain the committed checkpoint, and resume
  after the enforced one-second pacing interval.
- A 404, deleted flag, or null representation URL is retained as typed unavailable/deleted state;
  do not derive a URL from the MD5.
- A stale lookup/expansion plan must be replanned after its retained tag, alias, target, or
  capability version changes. A rejected acquisition host/variant requires selecting the returned
  occurrence variant, not editing its URL.

Automatic identity or authorship from e621 tags, aliases, artist records, or uploaders is out of
scope. Generic filtered counts, cross-database alias mapping, Gelbooru support, and unrestricted
fuzzy search remain future work. Live e621 smoke tests are disabled by default and are not required
for offline operation.

## Back up and restore the catalog

`catalog backup` takes an online, consistent snapshot via SQLite `VACUUM INTO` — safe while other
processes (the labeling server, a discovery run) hold the catalog open, committed WAL frames
included. Each backup is a timestamped file plus a JSON manifest recording the schema version,
per-table row counts, the managed-root registry (identities, location counts, byte totals), and
the backup file's SHA-256. Media bytes are not copied: roots are content-addressed and
operator-managed; keep separate copies of media trees.

```bash
uv run catalog backup catalog-output/catalog.sqlite3 --keep 5 --json
uv run catalog restore catalog-output/catalog-backups/20261108T164315Z.sqlite3 \
   --to /tmp/recovered.sqlite3 --verify --json
uv run catalog restore catalog-output/catalog-backups/20261108T164315Z.sqlite3 \
   --to /tmp/recovered.sqlite3 --verify --media-root /private/catalog-media --json
```

The default destination is `<catalog-stem>-backups/` beside the catalog; `--dest` overrides it and
`--keep N` prunes the oldest complete backups beyond N (never the newest verified one). Restore is
verify-first: the manifest digest must match before anything is written, an existing target needs
`--force`, `--verify` runs `integrity_check` plus foreign-key checks and compares row counts to the
manifest, and each `--media-root` re-verifies that tree against the restored catalog through the
asset verifier (restore = re-verify fingerprints). A tampered backup is refused by digest before
any target file appears.

`catalog doctor` reports backup state from the conventional directory: no backups is reported
neutrally, but the latest backup whose digest no longer matches fails the doctor — that is the
recovery path silently rotting.


## Review queue, localhost UI, and identity corrections

The `review` command group exposes the artist-grouped identity review queue and the localhost
artist identity review UI (strictly separate from the pair-labeling UI):

```bash
# Terminal/JSON view of the shared artist-grouped review queue
uv run catalog review queue catalog-output/catalog.sqlite3 \
  --state pending --artist "name@platform" --limit 50 --json

# Launch the localhost artist identity review UI (default port 8791)
uv run catalog review ui catalog-output/catalog.sqlite3 \
  --media-root catalog-output/media --port 8791
```

Inspect identity memberships, conflicts, and append-only undo/split corrections via `identity`:

```bash
uv run catalog identity show catalog-output/catalog.sqlite3 42 --json
uv run catalog identity conflicts catalog-output/catalog.sqlite3 --limit 200 --json

# Append a reversal decision without deleting history
uv run catalog identity undo catalog-output/catalog.sqlite3 \
  --ledger account_candidate_decisions --decision-id 505 --state pending \
  --note "target unavailable" --json

# Split an identity by reversing confirmed edges crossing the cut
uv run catalog identity split catalog-output/catalog.sqlite3 42 \
  --detach-account 123 --detach-entity 456 --note "separate creators" --json

# Classify NULL attribution_urls.url_kind rows (never emits 'domain')
uv run catalog identity backfill-url-kinds catalog-output/catalog.sqlite3 --json
```

## Holdings, observations, raw payloads, and locations

These read-only and append-only inspection surfaces operate zero-copy on live catalogs:

```bash
# Catalog-wide coverage classes, staleness counters, and changes since DATE
uv run catalog holdings catalog-output/catalog.sqlite3 \
  --since 2026-12-01 --platform sankaku --json

# Browse retained collection events (likes, bookmarks, imports) with provenance
uv run catalog observations catalog-output/catalog.sqlite3 \
  --event bookmarked --platform x --limit 50 --json

# Inspect retained raw observations and redacted, size-bounded payload previews
uv run catalog raw list catalog-output/catalog.sqlite3 --platform pixiv --limit 50 --json
uv run catalog raw show catalog-output/catalog.sqlite3 1234 --max-bytes 65536 --json
```

Track transient local pickup sightings, remote/CAS checks, and append-only source revisions
without registering ephemeral local source folders as `managed_roots`:

```bash
# Match discovery_file_seeds to media_occurrences (dry-run by default; zero bytes copied)
uv run catalog locations link-seeds catalog-output/catalog.sqlite3 --json
uv run catalog locations link-seeds catalog-output/catalog.sqlite3 --apply --json

# Re-check local_pickup sightings and append check observations
uv run catalog locations verify catalog-output/catalog.sqlite3 --hash-mode stat --limit 200 --json

# Inspect location checks and append-only post/occurrence/source revision timelines
uv run catalog locations list catalog-output/catalog.sqlite3 --kind local_pickup --status present --json
uv run catalog locations show catalog-output/catalog.sqlite3 --occurrence-id 123 --json
uv run catalog locations revisions catalog-output/catalog.sqlite3 --kind occurrence --id 123 --json
uv run catalog locations backfill-revisions catalog-output/catalog.sqlite3 --json
```

## Intent-driven workflows

`catalog workflow` composes existing catalog services across the seven audited input types
(offline/dry-run by default; read-only intents open zero-copy `mode=ro` connections):

```bash
uv run catalog workflow archive catalog-output/catalog.sqlite3 \
  --source export.json --source-kind xarchive --json
uv run catalog workflow file catalog-output/catalog.sqlite3 path/to/file.png --json
uv run catalog workflow url catalog-output/catalog.sqlite3 https://x.com/i/status/1607560497536307200 --json
uv run catalog workflow hash catalog-output/catalog.sqlite3 <md5-or-sha256> --json
uv run catalog workflow subject catalog-output/catalog.sqlite3 "artist_name" --json
uv run catalog workflow expand catalog-output/catalog.sqlite3 account:4495 --json
uv run catalog workflow review catalog-output/catalog.sqlite3 --json
```

Supported live/apply flags include `--apply-resolve --acknowledge-dry-run <digest>` / `--auto`
(`archive`, `subject`), `--apply-links` / `--live --lookup-provider <provider>` (`file`),
`--live` (`url`, `hash`, `expand`), and `--resume-from <id>` (`archive`, `expand`), all bounded
by `--max-requests`, `--max-pages`, `--max-records`, `--max-seconds`, `--batch-size`,
`--max-batches`, and `--max-candidates`.

Note on provider coverage: `catalog lookup` admits `danbooru`, `aibooru`, `sharkgone`, `e621`,
`gelbooru`, and `sankaku` (Sankaku supports MD5 lookup only and requires credentials live).
`catalog fetch` supports single-post anonymous retrieval for `x.com`/`twitter.com` status URLs
via `adapters/x/`.

## Recovery and reconciliation

- A malformed import rolls back normalized records, records a failed import run, and retains a
  bounded diagnostic and failure counts.
- Source databases and JSON exports remain unchanged; keep them as recovery inputs.
- Run `catalog doctor` after importing or restoring a backup.
- Likes and bookmarks are separate observations. A post present in both sources remains one X post
  with independently queryable `liked` and `bookmarked` provenance.

The existing online `x-likes` workflow remains documented in [its guide](x-likes.md). Explicit
selected-media acquisition is documented above; perceptual similarity decisions and image/work
matching remain later catalog changes, not hidden behavior of metadata commands.
