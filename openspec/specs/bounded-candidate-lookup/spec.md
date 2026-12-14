## Purpose

Lets users search supported providers for cross-platform account and post leads under explicit budgets, while preserving provenance and requiring review before any identity or relationship conclusion.

## Requirements

### Requirement: Candidate lookup is explicit, planned, and finite
The system SHALL require an existing catalog account or post seed, one or more named lookup strategies, an allowlisted provider target, and positive request, result, page, and elapsed-time limits before executing network lookup. Planning and dry-run output MUST be read-only and network-free, MUST identify unsupported strategies before execution, and MUST NOT expose rendered request URLs.

#### Scenario: Plan lookup from an X post
- **WHEN** a user plans source-URL and exact-hash lookup for an existing X post
- **THEN** the plan reports the eligible strategies, target providers, immutable limits, and exclusions without contacting a provider or modifying the catalog

#### Scenario: Provider lacks a requested capability
- **WHEN** a requested provider does not support a selected lookup strategy
- **THEN** planning excludes that strategy with a stable reason instead of substituting an unapproved query

### Requirement: Lookup strategies preserve evidence semantics
The system SHALL distinguish canonical source-post URL, embedded stable post ID, provider-declared hash, locally verified exact hash, artist-record URL, alias, handle, and display-name evidence. Exact hashes and post references MAY support post relationship candidates but MUST NOT establish account identity or authorship. Name, handle, alias, artist-tag, and uploader results MUST remain weak leads unless separate stable account evidence exists.

#### Scenario: Booru post cites the X seed
- **WHEN** a bounded source lookup returns a booru post whose retained source is the canonical X seed post
- **THEN** the system may create a directed post-source candidate with the source lookup and provider observation attached as evidence

#### Scenario: Exact hash finds a booru post
- **WHEN** a provider-declared MD5 equals the verified MD5 of an X occurrence
- **THEN** the system may create an exact-byte post candidate but does not infer that the booru uploader, artist tag, and X author are the same identity

#### Scenario: Artist name resembles an X name
- **WHEN** an artist-name or alias query returns a similarly named booru artist record without a stable account reference
- **THEN** the result remains a weak lookup lead and does not create or confirm an account identity candidate

### Requirement: Lookup runs are durable and resumable
The system SHALL persist immutable run limits, sanitized request attempts, retained raw observations, typed outcomes, committed result associations, and a continuation only after each page commits. A paused, interrupted, rate-limited, or retryable run SHALL resume without duplicating committed results or skipping an uncommitted page.

#### Scenario: Result budget stops a page sequence
- **WHEN** the next committed result would exceed the run's result limit
- **THEN** the run pauses at a durable boundary and preserves a continuation that can resume under a new explicitly authorized run

#### Scenario: Provider rate limit interrupts lookup
- **WHEN** a provider returns a rate-limit response with an allowlisted retry time
- **THEN** the run records a typed paused outcome and does not busy-wait or advance its committed continuation

#### Scenario: Repeat an unchanged lookup
- **WHEN** the same provider results are observed again
- **THEN** raw observations and run provenance remain auditable while candidate and evidence identities are not duplicated

### Requirement: Existing review decisions remain authoritative
Lookup SHALL feed compatible results into the existing typed account/post candidate and evidence ledger. It MUST preserve prior pending, confirmed, and rejected decisions, and MUST NOT recreate a rejected candidate under a new identity from unchanged evidence. A lookup-fed candidate is resolved either by the automated identity-resolution policy when one of its rules' full evidence combinations holds and no conflict exists, or by an operator decision through explicit confirmation; lookup itself never resolves, and the policy never overrides a recorded operator decision.

#### Scenario: Lookup strengthens a rejected candidate
- **WHEN** a later run adds new evidence to a previously rejected post candidate
- **THEN** the evidence generation advances while the rejection and its decision history remain intact for explicit reconsideration

#### Scenario: Lookup finds an artist profile URL
- **WHEN** a booru artist record contains a stable Pixiv account URL
- **THEN** that URL may produce a typed account reference and review candidate, while the artist record itself remains attribution evidence rather than an account

#### Scenario: The policy resolves a lookup-fed candidate only under its rules
- **WHEN** a lookup-fed candidate's evidence satisfies a resolution rule's full combination and no conflict exists
- **THEN** the policy confirms it through the reviewed-confirm machinery with machine-decision provenance; otherwise the candidate remains pending for operator review

### Requirement: Lookup does not become expansion or acquisition
The system SHALL NOT recursively follow result links, enumerate a discovered account's posts, download media, calculate similarity, select a preferred occurrence, or label newly found posts liked or bookmarked. A confirmed stable account or post target MAY be handed explicitly to existing metadata synchronization in a separate operation.

#### Scenario: Result exposes another external link
- **WHEN** a returned record contains an additional supported platform URL
- **THEN** the system retains it as evidence but does not traverse it during the lookup run

#### Scenario: User confirms a Pixiv account candidate
- **WHEN** review confirms a stable Pixiv account target found by lookup
- **THEN** the user can explicitly start the existing bounded Pixiv metadata sync without the lookup run automatically enumerating or downloading anything

### Requirement: Lookup inspection is bounded and redacted
The CLI SHALL provide plan, execute, resume, run-list, and run-show operations with stable human and JSON output. Normal output and errors MUST omit credentials, headers, cookies, raw payloads, private paths, signed query values, and rendered request URLs while retaining provider, strategy, seed, counts, limits, typed outcomes, evidence identifiers, and review references.

#### Scenario: Inspect a failed authenticated lookup
- **WHEN** a lookup fails because credentials are absent or rejected
- **THEN** inspection reports the provider, strategy, typed authentication outcome, and bounded diagnostic without exposing credential values or private configuration paths

### Requirement: Candidate lookup supports bounded e621 evidence searches
Candidate lookup SHALL allow e621 as an explicit provider for supported source-post URL, embedded
external post ID, declared MD5, locally verified MD5, exact artist-name, and approved artist-alias
strategies. It SHALL preserve e621 result provenance and MUST NOT treat a tag, alias, uploader,
hash, similar name, or matching post as proof of account identity or authorship.

#### Scenario: e621 post cites the X seed
- **WHEN** a bounded source lookup returns an e621 post whose retained source identifies the seed post
- **THEN** the result may support a directed post-source candidate with the e621 observation attached as evidence

#### Scenario: Verified MD5 finds an e621 post
- **WHEN** an e621 post's declared original-file MD5 equals a locally verified seed occurrence MD5
- **THEN** the result may support an exact-byte post candidate while artist tags and uploader remain separate evidence

#### Scenario: Exact artist name or approved alias returns attribution
- **WHEN** a bounded exact-name or approved-alias lookup resolves an e621 artist-category tag or artist record
- **THEN** the result is retained as provider attribution evidence and creates no account candidate unless a separate stable account reference is recognized

#### Scenario: Unsupported text search is excluded
- **WHEN** the requested strategy would require arbitrary fuzzy or unrestricted tag search beyond the declared e621 capability
- **THEN** planning returns a stable exclusion and makes no provider request

### Requirement: Non-recorded items enter through an explicit materialize-a-seed operation
The system SHALL provide an explicit operator materialize-a-seed operation that turns the
evidence bundle present at the time — one or more URLs where the item was found, an optional
local file, an optional note, and optional declared values — into a provenance-recorded stub
post. The bundle SHALL be retained as raw import evidence under an `operator_seed` import run;
the stub SHALL carry availability `unknown`, every supplied URL as a `source_url` reference and
as a typed `provider_id` reference, and no snapshot or media claims. URL inputs MUST resolve to
stable post identities and be pairwise consistent per platform, and violations MUST fail closed
before any write. When a local file is supplied, its content hash SHALL be part of the bundle
identity, the file SHALL be registered as a local occurrence source, and the bytes SHALL pass
through the existing adoption machinery into the operator-designated managed root so the
resulting asset carries verified hashes, detected dimensions, and a versioned perceptual hash
at verified status. Materialization MUST be idempotent, MUST NOT create candidates,
relationships, review decisions, or identity conclusions, and the resulting stub SHALL be a
valid lookup seed exactly like a recorded post.

#### Scenario: Seed a non-recorded pixiv item
- **WHEN** the operator materializes a seed from a pixiv artwork URL
- **THEN** the stub post exists with availability `unknown`, the retained bundle as its raw
  observation, and a typed pixiv reference that `external_post_id` planning accepts

#### Scenario: Seed with the local file the operator holds
- **WHEN** the operator supplies the file and a managed media root
- **THEN** the bytes adopt into managed storage with verified SHA-256/MD5, detected
  dimensions, and a versioned perceptual hash linked to the stub's occurrence, and
  `verified_md5` planning accepts the stub

#### Scenario: Conflicting URLs fail closed
- **WHEN** two supplied URLs resolve to different stable post ids on the same platform
- **THEN** the operation fails with a bounded diagnostic and writes nothing

#### Scenario: Re-running the same bundle
- **WHEN** the operator materializes the same bundle again
- **THEN** the existing import run is reused and no duplicate posts, references, raw
  observations, or assets are written

#### Scenario: Seed materialization decides nothing
- **WHEN** a stub is created
- **THEN** no match candidates, relations, decisions, or identity claims exist for it, and
  later real observations enrich the same stub in place

### Requirement: Candidate lookup supports bounded Sankaku md5 evidence searches

Candidate lookup SHALL allow Sankaku as an explicit provider for the
`declared_md5` and `verified_md5` strategies only, under the same bounded run
contract, pacing floor, and candidate-only outcomes as every other lookup
provider. A Sankaku post whose declared MD5 equals the query material MAY
support an exact-byte post candidate; artist tags, source URLs, and uploader
identity MUST NOT establish account identity or authorship.

#### Scenario: Verified MD5 finds a Sankaku post

- **WHEN** a Sankaku md5 lookup returns a post whose declared MD5 equals the
  locally verified seed occurrence MD5
- **THEN** the result may support an exact-byte post candidate while artist
  tags and uploader remain separate evidence

#### Scenario: Artist strategy on Sankaku is excluded

- **WHEN** a lookup plan requests an artist-name or alias strategy against
  Sankaku
- **THEN** planning excludes it with a stable reason and no Sankaku request
  is made

#### Scenario: Sankaku joins a crosscheck batch

- **WHEN** `catalog crosscheck` runs with the Sankaku provider lane over
  md5-bearing subjects
- **THEN** items execute under the batch's budgets and lane pacing with
  per-item outcomes recorded, and matches land as candidates exactly like
  the other md5 providers
### Requirement: e621 artist lookups carry the artist record without promoting name retrieval

e621 artist-strategy lookups SHALL resolve tag identity on their first
bounded page (unchanged), and when the tag resolves SHALL fetch the
provider's matching artist record as a continuation page whose normalized
result carries the record's URLs and other names **on the attribution
entity** (persisted attribution evidence), not as account-candidate
material. Name-retrieved artist-record URLs SHALL NOT create account
identity candidates at lookup time; they surface through the entity's
attribution claims in the reviewed link pass. Each page SHALL be a real
provider response retained independently as a raw observation, the bounded
budget SHALL count every page, and a paused run SHALL resume at its
continuation.

#### Scenario: exact-name lookup retains a URL-bearing record page

- **WHEN** an e621 `artist_exact_name` lookup resolves an artist-category tag
  and the provider's artist record for that name carries URLs
- **THEN** the lookup's results include the tag-keyed attribution and a
  record-keyed attribution whose entity retains the record's URLs, and no
  account candidate is created from the name-retrieved URLs

#### Scenario: no artist record exists

- **WHEN** the tag resolves but the provider returns no artist record for the
  name
- **THEN** the lookup completes with the tag result only, without error
